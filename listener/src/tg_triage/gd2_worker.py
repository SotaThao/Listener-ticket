"""GĐ2 worker: an opt-in case toolbox or the existing Bug-only path.

Separate process from the Listener. It reads the Listener database read-only, keeps its own state in
`[gd2] db_path`, and stops at "pair stored" unless publishing is explicitly enabled. No Telegram writes."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
import base64
import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from . import gd2_session, gd2_cases, gd2_intake, gd2_runbook, gd2_toolbox, main_project
from .bug_planner import plan_bug
from .code_repro_store import V1_READY, utc_timestamp
from .config import ConfigError, parse_gd2
from .gd2_runbook import CaptureRun, NAMES
from .scenario_drill import measure_list
from .scenario_plans import _digest, _ref, latest_plan

LOG = logging.getLogger(__name__)
_KEYS = ("target_ref", "subject_ref", "control_ref")
_READS = frozenset({"find_modules", "get_module", "search_code", "read_file", "list_dir"})
_OPEN = ("queued", "planned", "captured", "uploaded")
_PNG = b"\x89PNG\r\n\x1a\n"

_SCHEMA = """CREATE TABLE IF NOT EXISTS gd2_jobs(
    repo TEXT NOT NULL, issue_number INTEGER NOT NULL CHECK(issue_number>0), topic_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('queued','planned','captured','uploaded','published','failed','skipped')),
    attempts INTEGER NOT NULL DEFAULT 0, claims INTEGER NOT NULL DEFAULT 0, reason TEXT,
    plan TEXT, result TEXT, verdict TEXT CHECK(verdict IS NULL OR verdict IN ('OBSERVED','NOT_OBSERVED')),
    before_sha TEXT, after_sha TEXT,
    created_at REAL NOT NULL, updated_at REAL NOT NULL, uploads TEXT, edit_sha TEXT, published_sha TEXT, section_sha TEXT,
    PRIMARY KEY(repo, issue_number))"""
# Append-only: every capture START is a row, so retries count toward the hourly cap and the ticket/run
# are durable before the browser runs (a retry can read back a pair that was stored after a timeout).
_CAPTURES = """CREATE TABLE IF NOT EXISTS gd2_captures(
    id INTEGER PRIMARY KEY AUTOINCREMENT, repo TEXT NOT NULL, issue_number INTEGER NOT NULL,
    job TEXT NOT NULL, run TEXT NOT NULL, ticket TEXT NOT NULL, started_at REAL NOT NULL,
    outcome TEXT CHECK(outcome IS NULL OR outcome IN ('stored','abandoned')))"""


def open_readonly(path):
    """The Listener database is only ever opened this way: any write raises OperationalError."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)  # autocommit: reads stay short
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def candidates(conn, repo, limit=50, *, known=(), policy=None, telegram=None, issue=None):
    """Bug issues GD1 created whose Code Repro run finished 'ok' with no runtime decision pending."""
    if limit <= 0:
        return []
    params, scope = [repo], ""
    if policy is not None:
        start, end = (utc_timestamp(datetime.fromtimestamp(policy[k], timezone.utc)) for k in ("start", "end"))
        scope = """AND i.state='done' AND i.write_kind='create' AND i.repo=j.repo
                   AND j.created_at>=? AND j.created_at<? AND r.published_at>=? AND r.published_at<?"""
        params.extend((start, end, start, end))
    if issue is not None:
        scope += " AND r.issue_number=?"
        params.append(issue)
    try:
        rows = conn.execute(f"""SELECT r.issue_number, i.topic_id, r.result, i.source_chat_id
            FROM code_repro_jobs j
            JOIN code_repro_runs r ON r.job_id=j.job_id AND r.worker_epoch=j.worker_epoch
            JOIN rules_creation_intents i ON i.intent_id=j.intent_id
            WHERE j.kind='create' AND j.status='done' AND r.outcome='ok' AND j.repo=? AND r.repo=j.repo
              AND r.issue_number IS NOT NULL AND {V1_READY}
            {scope} ORDER BY r.finished_at, r.run_id""", params)
    except sqlite3.OperationalError as exc:
        if issue is None and "no such table" in str(exc):
            return []  # GD1 has not created its tables yet
        raise
    found, seen = [], set(known)
    for row in rows:
        number, chat = row["issue_number"], row["source_chat_id"]
        if issue is None and number in seen:
            continue
        if telegram and (chat >= 0 or chat == telegram.ops_chat_id or
                         (not telegram.listen_all_groups and chat not in telegram.chat_ids)):
            continue
        try:
            plan = latest_plan(conn, row["topic_id"])
        except (ValueError, sqlite3.Error):
            if issue is not None:
                raise  # No irreversible transition when a recheck cannot read its evidence.
            continue  # discovery can still enqueue other issues
        if plan and plan["intent"] == "bug" and plan["state"] in ("READY", "APPEND"):
            found.append(dict(issue_number=number, topic_id=row["topic_id"], result=row["result"],
                              binding_digest=plan["binding_digest"]))
            seen.add(number)
            if len(found) >= limit:
                break
    return found


def module_hints(result, *, target=None):
    try:
        mods = json.loads(result).get("modules", [])
        return [m["id"] for m in mods if type(m) is dict and (not target or m.get("target") == target)
                and type(m.get("id")) is str and 0 < len(m["id"]) <= 120][:3]
    except (TypeError, ValueError, AttributeError):
        return []


class Gd2Store:
    """The worker's own state. One row per (repo, issue_number)."""

    def __init__(self, path):
        self.path = path
        self.db = sqlite3.connect(str(path), isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute(_SCHEMA)
        if "uploads" not in {r[1] for r in self.db.execute("PRAGMA table_info(gd2_jobs)")}:
            # SQLite cannot extend the old state CHECK in place. Keep all jobs and capture history.
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                self.db.execute("ALTER TABLE gd2_jobs RENAME TO gd2_jobs_v1")
                self.db.execute(_SCHEMA)
                self.db.execute("""INSERT INTO gd2_jobs
                    (repo,issue_number,topic_id,state,attempts,claims,reason,plan,result,verdict,
                     before_sha,after_sha,created_at,updated_at)
                    SELECT repo,issue_number,topic_id,state,attempts,claims,reason,plan,result,verdict,
                           before_sha,after_sha,created_at,updated_at FROM gd2_jobs_v1""")
                self.db.execute("DROP TABLE gd2_jobs_v1")
        if "section_sha" not in {r[1] for r in self.db.execute("PRAGMA table_info(gd2_jobs)")}:
            self.db.execute("ALTER TABLE gd2_jobs ADD COLUMN section_sha TEXT")
        if "intake" not in {r[1] for r in self.db.execute("PRAGMA table_info(gd2_jobs)")}:
            self.db.execute("ALTER TABLE gd2_jobs ADD COLUMN intake TEXT")
        self.db.execute(_CAPTURES)
        self.db.execute(gd2_runbook.SCHEMA)

    def close(self):
        self.db.close()

    def get(self, repo, number):
        return self.db.execute("SELECT * FROM gd2_jobs WHERE repo=? AND issue_number=?", (repo, number)).fetchone()

    def enqueue(self, repo, number, topic, now, *, intake=None):
        self.db.execute("""INSERT OR IGNORE INTO gd2_jobs(repo,issue_number,topic_id,state,created_at,updated_at,intake)
            VALUES(?,?,?,'queued',?,?,?)""", (repo, number, topic, now, now, json.dumps(intake) if intake else None))

    def open_rows(self, publish=False):
        states = _OPEN if publish else _OPEN[:2]
        slots = ",".join("?" for _ in states)
        return self.db.execute(f"SELECT * FROM gd2_jobs WHERE state IN ({slots}) ORDER BY created_at, issue_number",
                               states).fetchall()

    def reset(self, repo, number, now):
        """Operator recapture keeps both verified publication digests for guarded replacement."""
        self.db.execute("""UPDATE gd2_jobs SET state='queued',attempts=0,reason=NULL,plan=NULL,result=NULL,verdict=NULL,
            before_sha=NULL,after_sha=NULL,uploads=NULL,edit_sha=NULL,updated_at=?
            WHERE repo=? AND issue_number=?""", (now, repo, number))

    def begin(self, repo, number, limit, now):
        """Count one attempt at the current stage; past the cap the row fails instead of retrying forever."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            moved = self.db.execute("""UPDATE gd2_jobs SET attempts=attempts+1,updated_at=? WHERE repo=? AND issue_number=?
                AND state IN (?,?,?,?) AND attempts<?""", (now, repo, number, *_OPEN, limit)).rowcount
            if not moved:
                self.db.execute("""UPDATE gd2_jobs SET state='failed',reason='max_attempts',updated_at=? WHERE repo=? AND issue_number=?
                    AND state IN (?,?,?,?)""", (now, repo, number, *_OPEN))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return bool(moved)

    def advance(self, repo, number, old, new, now, **columns):
        reason = columns.pop("reason", None)
        names = "".join(f",{k}=?" for k in columns)
        self.db.execute(f"""UPDATE gd2_jobs SET state=?,attempts=0,reason=?,updated_at=?{names}
            WHERE repo=? AND issue_number=? AND state=?""", (new, reason, now, *columns.values(), repo, number, old))

    def fail_attempt(self, repo, number, limit, reason, now):
        self.db.execute("""UPDATE gd2_jobs SET reason=?,updated_at=?,
            state=CASE WHEN attempts>=? THEN 'failed' ELSE state END
            WHERE repo=? AND issue_number=? AND state IN (?,?,?,?)""", (reason, now, limit, repo, number, *_OPEN))

    def checkpoint_upload(self, row, previous, receipt):
        changed = self.db.execute("""UPDATE gd2_jobs SET uploads=? WHERE repo=? AND issue_number=?
            AND state='captured' AND result=? AND uploads IS ?""",
            (receipt, row["repo"], row["issue_number"], row["result"], previous)).rowcount
        gd2_session.need(changed == 1)

    def reserve_edit(self, row, digest):
        changed = self.db.execute("""UPDATE gd2_jobs SET edit_sha=? WHERE repo=? AND issue_number=?
            AND state=? AND ((state='uploaded' AND uploads=?) OR
                (state='planned' AND uploads IS NULL AND verdict IS NULL AND result=? AND plan=? AND intake=?))
            AND edit_sha IS NULL""", (digest, row["repo"], row["issue_number"], row["state"], row["uploads"],
                                       row["result"], row["plan"], row["intake"])).rowcount
        gd2_session.need(changed == 1)

    def clear_edit(self, row, digest):
        self.db.execute("""UPDATE gd2_jobs SET edit_sha=NULL WHERE repo=? AND issue_number=?
            AND state IN ('uploaded','planned') AND edit_sha=?""", (row["repo"], row["issue_number"], digest))

    def stored_ticket(self, row):
        result = json.loads(row["result"])
        ticket, = self.db.execute("""SELECT ticket FROM gd2_captures WHERE repo=? AND issue_number=?
            AND job=? AND run=? AND outcome='stored'""",
            (row["repo"], row["issue_number"], result["job"], result["run"])).fetchall()
        return json.loads(ticket[0])

    def skip(self, repo, number, reason, now):
        self.db.execute("""UPDATE gd2_jobs SET state='skipped',reason=?,updated_at=? WHERE repo=? AND issue_number=?
            AND state IN ('queued','planned','captured','uploaded')""", (reason, now, repo, number))

    def captures_since(self, since):
        return self.db.execute("SELECT count(*) FROM gd2_captures WHERE started_at>?", (since,)).fetchone()[0]

    def start_capture(self, row, make_ticket, now):
        """Reserve the ticket and its journal together. A failed reservation consumes no capture quota."""
        repo, number = row["repo"], row["issue_number"]
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute("UPDATE gd2_captures SET outcome='abandoned' WHERE repo=? AND issue_number=? AND outcome IS NULL",
                            (repo, number))
            claims = self.db.execute("SELECT count(*) FROM gd2_captures WHERE repo=? AND issue_number=?",
                                     (repo, number)).fetchone()[0] + 1
            ticket = make_ticket(claims)
            ident = self.db.execute("""INSERT INTO gd2_captures(repo,issue_number,job,run,ticket,started_at)
                VALUES(?,?,?,?,?,?)""", (repo, number, ticket["job"], ticket["run"],
                                          json.dumps(ticket, sort_keys=True), now)).lastrowid
            if ticket["action"].get("live"):
                # The browser has not observed anything yet. Charge the session now,
                # but only journal an evidence request after it returns a receipt.
                return ident, ticket, None, None
            journal = CaptureRun(self.db, self.path, ident, row, ticket)
            request = journal.capture()
        return ident, ticket, journal, request

    def unfinished_capture(self, repo, number):
        row = self.db.execute("""SELECT id,ticket FROM gd2_captures WHERE repo=? AND issue_number=? AND outcome IS NULL
            ORDER BY id DESC LIMIT 1""", (repo, number)).fetchone()
        return (row["id"], json.loads(row["ticket"])) if row else (None, None)

    def finish_capture(self, ident):
        self.db.execute("UPDATE gd2_captures SET outcome='stored' WHERE id=?", (ident,))


class SingleInstance:
    """Advisory lock next to the worker DB: `--once` and the service cannot run at the same time."""

    def __init__(self, db_path):
        self.path = str(db_path) + ".lock"
        self.handle = None

    def __enter__(self):
        self.handle = open(self.path, "a+b")
        try:
            try:
                import fcntl
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except ImportError:  # Windows development hosts
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.handle.close()
            raise RuntimeError("gd2_already_running") from None
        return self

    def __exit__(self, *exc):
        self.handle.close()  # Closing the descriptor releases the lock.


_SKILL_PATH = ".claude/skills/test-generator/SKILL.md"
# Reviewed subset for a single, read-only comparison. The full skill also covers
# authoring files and executing suites. Never grant those capabilities via the prompt.
_SKILL_DIGEST = "1edefff9464fd1c345e9515def709c3e124543df2240ff1b73ecc3848a028bcb"


def tester_guidance(reader, sha):
    """Read only the fixed BE skill at the same trusted Git pin as CaseTools."""
    lines = reader.read_file(sha, _SKILL_PATH)
    raw = ("\n".join(lines) + "\n").encode()
    if hashlib.sha256(raw).hexdigest() != _SKILL_DIGEST:
        raise ValueError("test_generator_review_required")
    # Sources, role, coverage, expected result and inconclusive checks.
    numbers = (2, 24, 26, 27, 30, 40, 50, 63, 64, 69)
    return {"id": "test-generator", "sha": sha, "sha256": _SKILL_DIGEST,
            "lines": list(numbers), "guidance": "\n".join(lines[n - 1] for n in numbers)}


class ReadOnlySession:
    """What bug_planner needs from a ScenarioSession, built over read-only data. Writes nothing.

    `context` is a ScenarioContext (plan, supplements, read tools); `tools` offers call() and ledger."""

    def __init__(self, context, tools, pins, *, policy_ref, hints=(), tester=None, graph=None, catalog=None,
                 business_reader=None, project_scope=None):
        self._ctx, self._tools, self._pins = context, tools, dict(pins)
        self._project_scope = project_scope
        self.webapp_catalog = catalog
        self._business_reader = business_reader
        self._hints = list(hints)
        self._tester, self._graph = tester, graph or {}
        self._plan = context.inspect_case()["plan"]
        self._objectives = {o["id"] for o in self._plan["objectives"]}
        self._methods = {k: ["context", "source_lookup"] for k in self._objectives}
        self._scope = _digest([policy_ref, self._pins])

    def inspect_case(self):
        case = self._ctx.inspect_case()
        if self._project_scope is not None:
            case["project_scope"] = self._project_scope
        case["supplements"] = self._ctx.supplements()
        return dict(case, v1=dict(module_hints=list(self._hints)), methods=deepcopy(self._methods),
                    source_pins=dict(self._pins), graph_hints=deepcopy(self._graph), graph_is_evidence=False,
                    tester=deepcopy(self._tester))

    def business_docs(self):
        """Offer only regular Markdown entries from the approved backend tree."""
        if not self._business_reader or "be" not in self._pins:
            return {}
        from .code_redact import is_denied
        from .gd2_toolbox import BUSINESS_COMMIT, BUSINESS_TREE
        root = "docs/modules/business"
        entries = self._business_reader._tree(BUSINESS_COMMIT, (root,))
        if root not in entries or entries[root].oid != BUSINESS_TREE:
            raise ValueError("invalid_guidance")
        docs = {path[len(root)+1:-3]: path for path, entry in sorted(entries.items())
                if entry.regular and path.startswith(root + "/") and path.endswith(".md")
                and not is_denied(path) and re.fullmatch(r"[a-zA-Z0-9_./-]+", path)}

        if len(docs) != 155:
            raise ValueError("invalid_guidance")
        return docs

    def read_business(self, key):
        from .gd2_toolbox import BUSINESS_COMMIT
        # No caller can supply a filesystem path, revision or repository.
        path = self.business_docs().get(key)
        if not path:
            raise ValueError("unknown_reference")
        return "\n".join(self._business_reader.read_file(BUSINESS_COMMIT, path))

    def search_source(self, objective_ref, name, args):
        from .scenario_enrichment import _clean
        if objective_ref not in self._objectives or name not in _READS or type(args) is not dict:
            raise ValueError("unsupported_tool")
        result = self._tools.call(name, deepcopy(args))
        if name == "read_file" and result.get("ok") and result.get("tool") == "read_file":
            page = result["untrusted_data"]
            if page["lines"] and all(self._tools.ledger.proven(page["target"], page["path"], page[k])
                                     for k in ("from", "to")):
                sha = self._pins[page["target"]]
                lines = [_clean(line[:4096], 500) for line in page["lines"]]
                loc = {k: page[k] for k in ("target", "path", "from", "to")}
                loc.update(sha=sha, method="source_lookup", excerpt_digest=_digest(lines), approved=False)
                ref = _ref("evidence", self._plan["topic_ref"], self._plan["binding_digest"],
                           objective_ref, self._scope, loc)
                return dict(ref=ref, location=loc, untrusted_lines=lines)
        return result


class _NoUsage:
    """Model usage is not accounted in the Listener database from this process."""

    def record_model_usage(self, *args, **kwargs):
        return None


class _Context:
    def __init__(self, ctx):
        self._ctx = ctx
        self.ledger = ctx._tools.ledger

    def call(self, name, args):
        return self._ctx.call(name, args)


@contextmanager
def live_session(config, conn, row):
    """Real read boundary: trusted Git clones + the Knowledge bundle, bound to the read-only connection."""
    import tempfile
    from . import codegraph_indexer as graph
    from .code_tools import ALLOWED_REFS, GITHUB_REPOS, GitReader, pin_targets
    from .scenario_plans import ScenarioContext

    settings = config.code_repro

    class Shim:  # ScenarioContext only needs a lock and a connection.
        _lock = threading.RLock()
        connection = conn

    with tempfile.TemporaryDirectory() as home:
        readers = {t.name: GitReader(t, git="/usr/bin/git", home=home, timeout_s=settings.tool_call_timeout_s)
                   for t in settings.repos}
        sync = graph.read_ready_sync_status(settings.sync_status)
        pins = pin_targets(readers, {k: sync.repos[GITHUB_REPOS[k]].refs[ALLOWED_REFS[k]] for k in readers})
        ctx = ScenarioContext(Shim, row["topic_id"])
        ctx.load_tools(settings=settings, repo=config.gh_repo, readers=readers, pins=pins)
        tester = (None if json.loads(row["intake"]).get("toolbox")
                  else tester_guidance(readers["be"], pins["be"].sha40))
        shas = {k: p.sha40 for k, p in pins.items()}
        observed = graph.read_projection(graph.PROJECTION, shas)
        hints = {}
        if observed:
            for k, target in observed["targets"].items():
                anchors = target.get("anchors")
                if isinstance(anchors, list):
                    hints[k] = [a["anchor"] for a in anchors if isinstance(a, dict)
                                and a.get("status") == "observed" and isinstance(a.get("anchor"), dict)][:3]
        yield ReadOnlySession(ctx, _Context(ctx), shas, policy_ref="gd2-worker",
                              hints=json.loads(row["intake"])["hints"], tester=tester, graph=hints,
                              catalog=ctx._tools._catalog, business_reader=readers.get("be"))


class Gd2Worker:
    def __init__(self, config, *, classifier, session_factory=None, exchange=None, clock=time.time, sleep=time.sleep,
                 project=None):
        self.config, self.cfg = main_project.ledger_config(config), config.gd2
        self.project = project
        if project is not None:
            if config is not project.config or session_factory is not None:
                raise ConfigError("project QA requires a bound source")
            session_factory = project.session
        self.classifier = classifier
        self.live_sources = session_factory is None
        self.toolbox = gd2_toolbox.load()
        if project is not None and not self.toolbox:
            raise ConfigError("project QA requires the verified GĐ2 toolbox")
        self.codex_loop = (os.environ.get("TG_GD2_CODEX_LOOP") == "1"
                           and (project is None or config.code_repro.transport == "app_server"))
        if self.codex_loop and (not self.toolbox or os.environ.get("TG_GD2_CODEX_CONSENT") != "1"
                               or os.environ.get("TG_GD2_REFERENCE_READS") != "1"):
            raise ConfigError("gd2 codex loop requires verified assets and explicit consent")
        self.session_factory = session_factory or (lambda conn, row: live_session(self.config, conn, row))
        self.exchange = exchange or gd2_session.exchange
        self.clock, self.sleep = clock, sleep
        self.store = None
        self.publisher = None
        if self.cfg.publish:
            if (not self.cfg.enabled or self.cfg.repo != config.gh_repo or config.mode != "live"
                    or (getattr(config, "main_project", None)
                        and self.cfg.repo_id != config.main_project["choice"]["id"])):
                raise ConfigError("gd2.publish requires a live worker and gd2.repo matching GH_REPO")
            from .gd2_publish import Publisher
            self.publisher = Publisher(config, clock=self.clock)

    def _reload_main(self):
        # Reload only the main route, at a sweep boundary. A staged or damaged file
        # must hold the worker, even when the previous configuration was valid.
        if self.project is not None or not getattr(self.config, "source_path", None):
            return True
        current = main_project.load(self.config.secrets.dir)
        if current and (current["pending"] or current["choice"]["public"]):
            return False
        if current != self.config.main_project:
            from .config import load_config
            fresh = load_config(self.config.source_path)
            fresh = replace(fresh, gd2=parse_gd2(fresh.gd2_raw))
            if (fresh.main_project != current or fresh.gd2.db_path != self.cfg.db_path
                    or not fresh.gd2.enabled or fresh.mode != "live"
                    or (fresh.gd2.publish and (fresh.gd2.repo != fresh.gh_repo
                        or current and fresh.gd2.repo_id != current["choice"]["id"]))):
                return False
            from .gd2_publish import Publisher
            self.publisher = Publisher(fresh, clock=self.clock) if fresh.gd2.publish else None
            self.config, self.cfg = main_project.ledger_config(fresh), fresh.gd2
        return True

    def _policy(self):
        if self.project is not None:
            raise ValueError("the primary browser policy does not cover this project")
        policy = json.loads(Path(self.cfg.policy_path).read_bytes())
        gd2_session.need(type(policy) is dict and re.fullmatch(r"[0-9a-f]{32}", str(policy.get("approval"))))
        return policy

    def _options(self, policy):
        actions = json.loads(Path(self.cfg.actions_path).read_bytes())
        views = [v["action"] for v in policy["views"]]
        return [o for o in actions if {k: o[k] for k in ("action", *_KEYS)} in views]

    def sweep(self):
        """One pass: enqueue eligible issues, then advance every open row. Returns {state: count}."""
        if self.project is not None:
            # Validate the Git pin before starting a ticket's queue deadline.
            self.project.preflight()
            if self.codex_loop and not gd2_intake.project_folders(self.project.repo_id):
                raise ConfigError("project QA requires its own ticket folders for the Codex loop")
        gd2_runbook.recover(self.store.db, self.store.path)
        now = self.clock()
        held = False
        conn = open_readonly(self.cfg.listener_db_path)
        try:
            try:
                if self.toolbox:
                    held = gd2_cases.discover(self, conn, now)
                else:
                    policy, repo = self._policy(), self.config.gh_repo
                    known = {r[0] for r in self.store.db.execute("SELECT issue_number FROM gd2_jobs WHERE repo=?", (repo,))}
                    for found in candidates(conn, repo, known=known, policy=policy,
                                            telegram=self.config.telegram):
                        intake = dict(approval=policy["approval"], policy=gd2_session.digest(policy),
                                      binding_digest=found["binding_digest"], hints=module_hints(found["result"]))
                        self.store.enqueue(repo, found["issue_number"], found["topic_id"], now, intake=intake)
            except sqlite3.Error as exc:
                held = True
                LOG.warning("gd2 discovery held (%s)", type(exc).__name__)
            for row in self.store.open_rows(self.cfg.publish):
                # A project assessment has no pending publisher. Only discovery of
                # a new APPEND revision may requeue this completed source check.
                if self.project is not None and not self.publisher and row["state"] == "planned" and row["result"]:
                    continue
                try:
                    self.advance(conn, row)
                    if (self.toolbox and os.getenv("TG_GD2_FOLDER_SINCE")
                            and (self.project is None or gd2_intake.project_folders(self.project.repo_id))):
                        current = self.store.get(row["repo"], row["issue_number"])
                        if current["state"] != row["state"]:
                            gd2_intake.note_ticket(conn, current, scope=self.project.scope if self.project else None)
                except Exception as exc:  # Never log the raw error: it may carry source text.
                    held = True
                    LOG.warning("gd2 issue=%s held (%s)", row["issue_number"], type(exc).__name__)
        finally:
            conn.close()
        if self.project is not None and held:
            raise RuntimeError("project_qa_held")
        return {r[0]: r[1] for r in self.store.db.execute("SELECT state,count(*) FROM gd2_jobs GROUP BY state")}

    def _fresh(self, conn, row, policy):
        if (self.project is None and getattr(self.config, "source_path", None)
                and main_project.load(self.config.secrets.dir) != self.config.main_project):
            raise ConfigError("main project changed during GĐ2")
        if self.project is not None:
            self.project.check()
            if row["plan"] and json.loads(row["plan"]).get("source_sha") != self.project.run["commit"]:
                return False
        if self.toolbox:
            if not gd2_cases.fresh(self, conn, row, policy):
                return False
            if policy is None:
                return True
            if self._policy() != policy or not policy["start"] <= self.clock() < policy["end"]:
                return False
            if not row["plan"]:
                return True
            plan = json.loads(row["plan"])
            if plan.get("action") == "scenario":
                # gd2_cases.fresh has already bound the exact invocation to this grant.
                return "dynamic" in policy
            return (plan.get("binding_digest") == json.loads(row["intake"])["binding_digest"]
                    and any(all(opt[k] == plan[k] for k in ("action", *_KEYS))
                            and opt["path"] == plan.get("source_path") for opt in self._options(policy)))
        if self._policy() != policy or not policy["start"] <= self.clock() < policy["end"]:
            return False
        bound = json.loads(row["intake"] or "{}")
        current = candidates(conn, row["repo"], limit=2, policy=policy, telegram=self.config.telegram,
                             issue=row["issue_number"])
        if len(current) != 1 or current[0]["topic_id"] != row["topic_id"]:
            return False
        head = current[0]
        plan = json.loads(row["plan"] or "{}")
        return bool(bound.get("approval") == policy["approval"]
                    and bound.get("policy") == gd2_session.digest(policy)
                    and head["binding_digest"] == bound.get("binding_digest")
                    and (not plan or (plan.get("binding_digest") == head["binding_digest"]
                         and any(all(opt[k] == plan[k] for k in ("action", *_KEYS))
                                 and opt["path"] == plan.get("source_path") for opt in self._options(policy)))))

    def advance(self, conn, row):
        repo, number, limit = row["repo"], row["issue_number"], self.cfg.max_attempts
        if repo != self.config.gh_repo or (self.cfg.publish and main_project.destination(self.config) != self.cfg.repo):
            return
        intake = json.loads(row["intake"] or "{}")
        if bool(intake.get("toolbox")) != bool(self.toolbox):
            return  # Rolling back must never treat an assessment as a Bug.
        now = self.clock()
        if self.toolbox:
            limit = min(limit, 1 + gd2_toolbox.LIMITS.max_retries)
            policy = self._policy() if intake.get("invocation", {}).get("view") else None
        else:
            policy = self._policy()
            options = self._options(policy)
            if not policy["start"] <= now < policy["end"] or not options:
                return
        if row["state"] == "queued" and self.toolbox:
            ident, prior = self.store.unfinished_capture(repo, number)
            if prior and prior["action"].get("live") and "steps" not in prior["action"]:
                # The disconnected actor never received a commit-capable ticket.
                # Close its reservation, never re-run an interrupted browser session.
                with self.store.db:
                    self.store.db.execute("BEGIN IMMEDIATE")
                    self.store.skip(repo, number, "browser_interrupted", now)
                    self.store.db.execute("UPDATE gd2_captures SET outcome='abandoned' WHERE id=? AND outcome IS NULL",
                                          (ident,))
                return
        if not self._fresh(conn, row, policy):
            self.store.skip(repo, number, "stale_binding", now)
            return
        if row["state"] == "queued":
            if not self.store.begin(repo, number, limit, now):
                return
            try:
                if self.toolbox:
                    plan = gd2_cases.plan(self, conn, row, policy)
                    row = self.store.get(repo, number)
                    if plan is None:
                        return  # A native tool checkpointed the capture. Resume at the stored stage.
                    if plan.get("method") == "ui_read":
                        policy = self._policy()
                else:
                    plan = self._plan(conn, row, policy, options)
                result = gd2_cases.result(row, plan) if self.toolbox and plan.get("method") == "source_lookup" else None
                if result is not None and self.project is not None:
                    gd2_session.need(self._fresh(conn, row, policy))
                    result = self.project.with_evidence(result, plan)
            except Exception as exc:
                self.store.fail_attempt(repo, number, limit, type(exc).__name__, self.clock())
                raise
            if "blocked" in plan:
                self.store.advance(repo, number, "queued", "skipped", self.clock(), plan=json.dumps(plan, sort_keys=True),
                                   reason=plan["blocked"])
                return
            self.store.advance(repo, number, "queued", "planned", self.clock(),
                               plan=json.dumps(plan, sort_keys=True), result=result)
            row = self.store.get(repo, number)
        if self.toolbox and policy is None:
            gd2_session.need(row["state"] == "planned")
            return gd2_cases.publish(self, conn, row, limit)
        if row["state"] == "planned":
            if not self._fresh(conn, row, policy):
                self.store.skip(repo, number, "stale_binding", self.clock())
                return
            if ((self._budget_used(policy) or self._hourly_full())
                    and self.store.unfinished_capture(repo, number)[1] is None):
                return  # Deferred, not an attempt.
            if not self.store.begin(repo, number, limit, now):
                return
            try:
                self._capture(row, policy)
            except Exception as exc:
                self.store.fail_attempt(repo, number, limit, type(exc).__name__, self.clock())
                raise
        if self.toolbox:
            row = self.store.get(repo, number)
            invocation = json.loads(row["intake"]).get("invocation", {})
            if row["state"] == "captured" and invocation.get("loop") and not invocation.get("reviewed"):
                if not self.store.begin(repo, number, limit, self.clock()):
                    return
                try:
                    gd2_cases.review_capture(self, conn, row, policy)
                except Exception as exc:
                    self.store.fail_attempt(repo, number, limit, type(exc).__name__, self.clock())
                    raise
                return
        if self.publisher:
            for stage in ("captured", "uploaded"):
                row = self.store.get(repo, number)
                if row["state"] != stage or self.clock() >= policy["end"]:
                    continue
                if not self._fresh(conn, row, policy):
                    self.store.skip(repo, number, "stale_binding", self.clock())
                    return
                def check():
                    return self._fresh(conn, row, policy)
                if not self.store.begin(repo, number, limit, self.clock()):
                    return
                try:
                    if stage == "captured":
                        ticket = self.store.stored_ticket(row)
                        uploads = self.publisher.upload(conn, row, ticket, self.exchange, policy, check=check,
                                                        store=self.store)
                        self.store.advance(repo, number, stage, "uploaded", self.clock(), uploads=json.dumps(uploads))
                    else:
                        verified, section_sha = self.publisher.edit(conn, row, self.store, check=check,
                                                                    end=policy["end"])
                        self.store.advance(repo, number, stage, "published", self.clock(),
                                           published_sha=verified, section_sha=section_sha)
                except Exception as exc:
                    self.store.fail_attempt(repo, number, limit, type(exc).__name__, self.clock())
                    raise

    def _plan(self, conn, row, policy, options):
        with self.session_factory(conn, row) as session:
            return self._bug_plan(session, conn, row, policy, options)

    def _bug_plan(self, session, conn, row, policy, options, *, guidance=None):
        refs = {o[k] for o in options for k in _KEYS}

        def authorize():
            return self._fresh(conn, row, policy)

        selected = plan_bug(session, self.classifier, actor="owner", actions=options,
                            allowed_refs=refs, authorize=authorize, guidance=guidance)
        if "blocked" in selected:
            return selected
        return dict(**selected.get("provenance", {}), action=selected["action"], objective_ref=selected["objective_ref"],
                    binding_digest=selected["binding_digest"], proof_ref=selected["proof"]["ref"],
                    source_sha=selected["proof"]["location"]["sha"], source_path=selected["proof"]["location"]["path"],
                    **{k: selected[k] for k in _KEYS})

    def _hourly_full(self):
        hourly = self.cfg.max_captures_per_hour
        return hourly != "unlimited" and self.store.captures_since(self.clock() - 3600) >= hourly

    def _budget_used(self, policy):
        limit = policy.get("max_jobs", 1)
        if limit == "unlimited":
            return False
        if type(limit) is not int or not 1 <= limit <= 100000:
            raise ValueError("invalid max_jobs")
        used, = self.store.db.execute("""SELECT count(*) FROM gd2_captures
            WHERE json_extract(ticket,'$.approval')=?""", (policy["approval"],)).fetchone()
        return used >= limit

    def _reserve(self, row, policy, action):
        if self._budget_used(policy) or self._hourly_full():
            return None
        def make(claims):
            return dict(approval=policy["approval"], policy=gd2_session.digest(policy),
                        job=_digest([policy["approval"], row["repo"], row["issue_number"], claims]),
                        run=secrets.token_hex(16), action=action, kind="gd2",
                        deadline=min(int(self.clock()) + 240, policy["end"]))
        return self.store.start_capture(row, make, self.clock())

    def _capture(self, row, policy, *, browser=None):
        repo, number = row["repo"], row["issue_number"]
        plan = json.loads(row["plan"])
        action = plan.get("scenario") or {k: plan[k] for k in ("action", *_KEYS)}
        ident, prior = self.store.unfinished_capture(repo, number)
        if action.get("live"):
            # A sealed live receipt is never an executable plan. After a disconnect
            # only read the exact pair back, even if the worker has retry budget left.
            gd2_session.need(prior is not None and prior["action"] == action)
            ticket = prior
            journal = CaptureRun(self.store.db, self.store.path, ident, row, ticket)
            if browser is None:
                if not self._readback(row, ident, ticket, journal):
                    raise ValueError("live_capture_unconfirmed")
                return
            request = journal.capture()
        elif prior is not None:
            gd2_session.need(prior["action"] == action)
            journal = CaptureRun(self.store.db, self.store.path, ident, row, prior)
            if self._readback(row, ident, prior, journal):
                return  # An earlier start already stored its pair: never take a second one.
            if action.get("write", "none") != "none":
                # A lost response can follow a successful POST. Keep the reservation
                # for reconciliation, even if the actor never reached the screenshots.
                raise ValueError("qa_write_unconfirmed")

        if not action.get("live"):
            reserved = self._reserve(row, policy, action)
            if reserved is None:
                return
            ident, ticket, journal, request = reserved
        try:
            with request as call:
                capture = (browser.commit(ticket) if browser is not None
                           else self.exchange("gd2play", dict(op="capture", ticket=ticket)))
                call.error = "invalid_response"
                gd2_session.need(capture["status"] == "CAPTURED")
                call.result["files_digest"] = gd2_session.digest(capture["files"])
            self._store_pair(row, ident, ticket, journal)
        except Exception:
            # A client timeout does not stop the actor: it may still store the pair for this very job.
            if not self._readback(row, ident, ticket, journal):
                raise

    def _readback(self, row, ident, ticket, journal):
        try:
            self._store_pair(row, ident, ticket, journal, recovery=True)
            return True
        except Exception:
            return False

    def _store_pair(self, row, ident, ticket, journal, *, recovery=False):
        with journal.read(recovery=recovery) as call:
            request = dict(op="read", ticket=ticket)
            if recovery and ticket["action"]["action"] == "scenario" and self.clock() >= ticket["deadline"]:
                request = gd2_session.upload_read(self._policy(), ticket, self.clock())
            stored = self.exchange("gd2store", request)
            call.error = "invalid_pair"
            verdict, out = self._verify_pair(ticket, stored, journal.expected_digest)
            outcome = {"verdict": gd2_session.bug_verdict(ticket["action"], verdict)}
            if json.loads(row["intake"] or "{}").get("intent", "bug") != "bug":
                outcome = {"observation": "visible" if verdict == "OBSERVED" else "hidden"}
            call.verified(files=out, **outcome)
        result = dict(run=ticket["run"], job=ticket["job"], files=out, **outcome)
        # The publisher must never see a captured row without its matching stored ticket.
        with self.store.db:
            self.store.db.execute("BEGIN IMMEDIATE")
            journal.checkpoint()  # A transient queue failure must not orphan a completed pair.
            self.store.advance(row["repo"], row["issue_number"], "planned", "captured", self.clock(), verdict=outcome.get("verdict"),
                               before_sha=out[NAMES[0]]["sha256"], after_sha=out[NAMES[1]]["sha256"],
                               result=json.dumps(result, sort_keys=True))
            self.store.finish_capture(ident)

    @staticmethod
    def _verify_pair(ticket, stored, expect):
        files = stored["files"]
        gd2_session.need(set(files) == set(NAMES) and (expect is None or gd2_session.digest(files) == expect))
        action = ticket["action"]
        verdict = (gd2_session.measure(action, stored["sample"]) if action["action"] == "scenario"
                   else measure_list(dict(role="owner", action=action["action"]), stored["sample"]))
        gd2_session.need(verdict in ("OBSERVED", "NOT_OBSERVED"))
        raw = {}
        for name in NAMES:
            data = base64.b64decode(stored["frames"][name], validate=True)
            gd2_session.need(data.startswith(_PNG) and hashlib.sha256(data).hexdigest() == files[name]["sha256"])
            gd2_session.need(type(files[name]["size"]) is int and files[name]["size"] == len(data))
            raw[name] = data
        viewport = any("format" in f for f in files.values())
        if viewport:
            from . import bug_vault
            gd2_session.need(bug_vault.viewport_pair(files))
            bug_vault.validate(raw, files)
        else:
            gd2_session.need(raw[NAMES[0]] != raw[NAMES[1]])
        out = {n: dict(path=str(gd2_session.VAULT / ticket["run"] / n), sha256=files[n]["sha256"],
                       size=files[n]["size"]) for n in NAMES}
        if viewport:
            for name in NAMES:
                out[name]["format"] = files[name]["format"]
        return verdict, out

    def run(self, once=False):
        failures = 0
        with SingleInstance(self.cfg.db_path):
            self.store = Gd2Store(self.cfg.db_path)
            try:
                while True:
                    try:
                        if self._reload_main():
                            self.sweep()
                        elif once:
                            return 1
                        failures = 0
                    except Exception as exc:  # e.g. 'database is locked': log the type, back off, carry on
                        failures += 1
                        LOG.warning("gd2 sweep held (%s)", type(exc).__name__)
                        if once:
                            return 1
                    if once:
                        return 0
                    self.sleep(min(self.cfg.poll_seconds * 2 ** failures, 600) if failures else self.cfg.poll_seconds)
            finally:
                self.store.close()


def main(config, once=False):
    """Entry for `gd2-worker`. The Listener only keeps the raw [gd2] table; it is validated here."""
    config = replace(config, gd2=parse_gd2(config.gd2_raw)) if config.gd2_raw else config
    if not config.gd2.enabled:
        LOG.info("gd2 worker disabled")
        return 0
    if config.mode != "live" or not config.code_repro.enabled or not config.decision_rules_enabled:
        raise ConfigError("gd2 requires live mode, decision rules and Code Repro")
    from .provider import build_provider
    from .usage import UsageRecorder
    classifier = build_provider(config, usage=UsageRecorder(_NoUsage(), config))
    return Gd2Worker(config, classifier=classifier).run(once=once)
