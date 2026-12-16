"""GD2 worker: read-only input, own state, planner safety, per-job actor claims, no GitHub/Telegram."""
import ast
import base64
import hashlib
import json
import sqlite3
import tempfile
import time
import unittest
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tg_triage import bug_actor, code_repro_store as jobs, gd2_worker as w, rules_creation_store as creation
from tg_triage.config import ConfigError, Gd2Config, load_config, parse_gd2
from tg_triage.scenario_plans import _fact, _ref, compose_plan

from tests.helpers import config

REPO = "Owner/Repo"
APPROVAL = "a" * 32
SHA = "b" * 40
NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
ACTION = dict(action="select_tab", target_ref="t1", subject_ref="s1", control_ref="c1")
PNGS = {w.NAMES[0]: w._PNG + b"before", w.NAMES[1]: w._PNG + b"after"}


def bug_plan(topic, intent="bug"):
    src = _ref("source", -1, 1)
    facts = [_fact("object", "POS", [src]), _fact("observed", "khong in duoc receipt", [src])]
    if intent == "bug":
        facts.append(_fact("expected", "in duoc", [src]))
    return compose_plan(topic, 1, 1, intent, facts, intake_ref="intake:x")


def make_listener_db(path, rows):
    """rows: (job, issue, outcome, status, runtime_required). Real GD1 tables, written through the real store API."""
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("BEGIN")
    jobs.init_store(db)
    creation.init_store(db)
    for i, (job, issue, outcome, status, runtime) in enumerate(rows):
        creation.insert_intent(db, intent_id=f"intent:{job}", topic_id=f"topic:{job}", caller="single",
                               source_chat_id=-1, anchor_message_id=i + 1, repo=REPO, plan={}, fingerprint=f"fp{i}", now=NOW)
        jobs.enqueue_create(db, job_id=job, intent_id=f"intent:{job}", source_refs=[(-1, i + 1)], now=NOW)
    for job, issue, outcome, status, runtime in rows:
        if status == "queued":
            continue
        db.execute("UPDATE code_repro_jobs SET status='running',worker_epoch=?,started_at=? WHERE job_id=?",
                   ("epoch" + job, jobs.utc_timestamp(NOW), job))
        jobs.finish_job(db, job, "epoch" + job, jobs.TerminalRun(
            run_id="run" + job, outcome=outcome, pins={}, result={"modules": [{"id": "mod-a"}]}), now=NOW)
    for job, issue, outcome, status, runtime in rows:
        db.execute("UPDATE code_repro_runs SET issue_number=?,repo=? WHERE job_id=?", (issue, REPO, job))
        db.execute("UPDATE code_repro_jobs SET runtime_required=? WHERE job_id=?", (runtime, job))
    db.execute("UPDATE code_repro_runs SET published_at=finished_at WHERE issue_number IS NOT NULL")
    db.execute("UPDATE rules_creation_intents SET state='done',write_kind='create'")
    db.execute("COMMIT")
    db.close()


class Ctx:
    """Real shape of ScenarioContext.inspect_case/supplements."""

    def __init__(self, plan):
        self.plan = plan

    def inspect_case(self):
        return dict(plan=json.loads(json.dumps(self.plan)), guidance="guide", knowledge_sha="k" * 64, reads=[])

    def supplements(self):
        return []


class Tools:
    """Real shape of CaseTools.call results."""
    ledger = type("L", (), {"proven": staticmethod(lambda *a: True)})()

    def call(self, name, args):
        if name == "find_modules":
            return dict(ok=True, tool=name, untrusted_data={"fe_webapp": [{"id": "mod-a"}]})
        if name == "get_module":
            return dict(ok=True, tool=name, untrusted_data={})
        page = dict(target="fe_webapp", path=args["path"], lines=["const tab = 1;", "render(tab);"],
                    **{"from": args["from"], "to": args["from"] + 1})
        return dict(ok=True, tool="read_file", untrusted_data=page)


class Classifier:
    """Real _ask boundary: receives the request body, returns parse(json_text)."""
    settings = type("S", (), {"model": "m"})()
    think = False

    def __init__(self, forge=False):
        self.forge, self.calls = forge, 0

    def _ask(self, body, parse, attempts):
        self.calls += 1
        data = json.loads(body["messages"][1]["content"])
        if "proof_ref" not in body["format"]["properties"]:
            return parse(json.dumps(dict(choice=1, module=1, line=1)))
        ref = "evidence:" + "0" * 64 if self.forge else data["git"]["ref"]
        return parse(json.dumps(dict(choice=1, proof_ref=ref, line=1)))


def good_exchange(log):
    def exchange(service, packet):
        log.append((service, packet["op"]))
        ticket = packet["ticket"]
        files = {n: dict(sha256=hashlib.sha256(b).hexdigest(), size=len(b)) for n, b in PNGS.items()}
        sample = dict(action=ticket["action"]["action"], role="owner", safe=True,
                      before=dict(active=False, control=True, subject=True, ready=True),
                      after=dict(active=True, control=True, subject=False, ready=True))
        if service == "gd2play":
            return dict(status="CAPTURED", files=files, sample=sample)
        return dict(files=files, sample=sample, frames={n: base64.b64encode(b).decode() for n, b in PNGS.items()})
    return exchange


class WorkerCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.listener = str(self.dir / "listener.sqlite3")
        make_listener_db(self.listener, [("j1", 11, "ok", "done", 0), ("j2", 12, "ok", "done", 0),
                                         ("j3", 13, "failed", "done", 0), ("j4", 14, "ok", "queued", 0),
                                         ("j5", 15, "ok", "done", 1), ("j6", 16, "ok", "done", 0)])
        self.now = time.time()
        policy = dict(approval=APPROVAL, start=int(NOW.timestamp()) - 100, end=int(self.now) + 100000, max_jobs=20,
                      views=[dict(action=ACTION, path="src/dashboard/x.tsx")])
        (self.dir / "policy.json").write_text(json.dumps(policy))
        (self.dir / "actions.json").write_text(json.dumps([dict(ACTION, path="src/dashboard/x.tsx"),
                                                           dict(ACTION, subject_ref="zz", path="src/dashboard/y.tsx")]))
        self.gd2 = Gd2Config(enabled=True, db_path=str(self.dir / "gd2.sqlite3"), listener_db_path=self.listener,
                             policy_path=str(self.dir / "policy.json"), actions_path=str(self.dir / "actions.json"),
                             poll_seconds=1, max_attempts=2, max_captures_per_hour=10)
        self.config = replace(config(), gh_repo=REPO, gd2=self.gd2,
                              telegram=replace(config().telegram, chat_ids=(-1,)))
        plans = {"topic:j1": bug_plan("topic:j1"), "topic:j2": bug_plan("topic:j2"),
                 "topic:j3": bug_plan("topic:j3"), "topic:j4": bug_plan("topic:j4"),
                 "topic:j5": bug_plan("topic:j5"), "topic:j6": bug_plan("topic:j6", "task")}
        patcher = patch.object(w, "latest_plan", lambda conn, topic: plans[topic])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.log = []

    def worker(self, classifier=None, exchange=None, gd2=None):
        config_ = replace(self.config, gd2=gd2 or self.gd2)

        @contextmanager
        def session(conn, row):
            plan = bug_plan(row["topic_id"])
            yield w.ReadOnlySession(Ctx(plan), Tools(), {"fe_webapp": SHA}, policy_ref="t",
                                    hints=w.module_hints(row["result"]))

        worker = w.Gd2Worker(config_, classifier=classifier or Classifier(), session_factory=session,
                             exchange=exchange or good_exchange(self.log), clock=lambda: self.now)
        worker.store = w.Gd2Store(config_.gd2.db_path)
        self.addCleanup(worker.store.close)
        return worker

    def rows(self, worker):
        return {r["issue_number"]: r for r in worker.store.db.execute("SELECT * FROM gd2_jobs")}


class SelectionAndReadOnly(WorkerCase):
    def test_selects_only_bug_issues_with_verified_code_repro(self):
        conn = w.open_readonly(self.listener)
        self.addCleanup(conn.close)
        self.assertEqual(sorted(c["issue_number"] for c in w.candidates(conn, REPO)), [11, 12])
        self.assertEqual(w.candidates(conn, "other/repo"), [])

    def test_listener_db_is_read_only_and_untouched(self):
        conn = w.open_readonly(self.listener)
        self.addCleanup(conn.close)
        with self.assertRaises(sqlite3.OperationalError):
            conn.execute("DELETE FROM code_repro_jobs")
        before = hashlib.sha256(Path(self.listener).read_bytes()).hexdigest()
        worker = self.worker()
        worker.sweep()
        self.assertEqual(before, hashlib.sha256(Path(self.listener).read_bytes()).hexdigest())

    def test_missing_gd1_tables_yield_nothing(self):
        empty = str(self.dir / "empty.sqlite3")
        sqlite3.connect(empty).close()
        conn = w.open_readonly(empty)
        self.addCleanup(conn.close)
        self.assertEqual(w.candidates(conn, REPO), [])


class Lifecycle(WorkerCase):
    def test_capture_stores_redacted_pair_and_is_idempotent(self):
        worker = self.worker()
        self.assertEqual(worker.sweep(), {"captured": 2})
        rows = self.rows(worker)
        self.assertEqual(sorted(rows), [11, 12])
        row = rows[11]
        result = json.loads(row["result"])
        self.assertEqual(row["verdict"], "NOT_OBSERVED")
        self.assertEqual(row["before_sha"], hashlib.sha256(PNGS[w.NAMES[0]]).hexdigest())
        self.assertEqual(result["files"][w.NAMES[1]]["sha256"], row["after_sha"])
        self.assertTrue(result["files"][w.NAMES[0]]["path"].endswith(w.NAMES[0]))
        self.assertEqual(self.log.count(("gd2play", "capture")), 2)
        worker.sweep()
        worker.sweep()
        self.assertEqual(self.log.count(("gd2play", "capture")), 2)
        worker.store.reset(REPO, 11, self.now)
        worker.sweep()
        self.assertEqual(self.log.count(("gd2play", "capture")), 3)

    def test_each_capture_uses_its_own_job_id(self):
        tickets = []
        inner = good_exchange(self.log)

        def exchange(service, packet):
            tickets.append(packet["ticket"])
            return inner(service, packet)

        self.worker(exchange=exchange).sweep()
        jobs_seen = {t["job"] for t in tickets}
        self.assertEqual(len(jobs_seen), 2)
        self.assertEqual({t["approval"] for t in tickets}, {APPROVAL})

    def test_capture_failure_is_retried_then_failed(self):
        calls = []

        def broken(service, packet):
            calls.append(service)
            raise OSError("socket down")

        worker = self.worker(exchange=broken)
        worker.sweep()
        self.assertEqual({r["state"] for r in self.rows(worker).values()}, {"planned"})
        worker.sweep()
        self.assertEqual({r["state"] for r in self.rows(worker).values()}, {"failed"})
        self.assertEqual(calls.count("gd2play"), 4)  # two issues x two attempts; read-backs go to gd2store
        worker.sweep()
        self.assertEqual(calls.count("gd2play"), 4)

    def test_crash_in_intermediate_state_fails_after_cap(self):
        worker = self.worker()
        worker.store.enqueue(REPO, 11, "topic:j1", self.now)
        for _ in range(2):
            self.assertTrue(worker.store.begin(REPO, 11, 2, self.now))  # attempt started, process died
        self.assertFalse(worker.store.begin(REPO, 11, 2, self.now))
        self.assertEqual(worker.store.get(REPO, 11)["state"], "failed")

    def test_forged_proof_is_rejected_and_nothing_is_captured(self):
        worker = self.worker(classifier=Classifier(forge=True))
        worker.sweep()
        self.assertEqual(self.log, [])
        self.assertEqual({r["state"] for r in self.rows(worker).values()}, {"queued"})
        self.assertEqual({r["reason"] for r in self.rows(worker).values()}, {"ValueError"})

    def test_hourly_cap_defers_without_consuming_attempts(self):
        worker = self.worker(gd2=replace(self.gd2, max_captures_per_hour=1))
        self.assertEqual(worker.sweep(), {"captured": 1, "planned": 1})
        self.assertEqual(self.log.count(("gd2play", "capture")), 1)
        self.assertEqual(self.rows(worker)[12]["attempts"], 0)

    def test_no_approved_action_or_closed_window_defers_without_attempts(self):
        actions = self.dir / "actions.json"
        good = actions.read_text()
        actions.write_text(json.dumps([dict(ACTION, subject_ref="zz", path="src/dashboard/y.tsx")]))
        worker = self.worker()
        self.assertEqual(worker.sweep(), {"queued": 2})
        self.assertEqual({r["attempts"] for r in self.rows(worker).values()}, {0})
        self.assertEqual(self.log, [])
        actions.write_text(good)
        policy = json.loads((self.dir / "policy.json").read_text())
        (self.dir / "policy.json").write_text(json.dumps(dict(policy, start=int(self.now) + 50, end=int(self.now) + 90)))
        self.assertEqual(worker.sweep(), {"queued": 2})
        self.assertEqual(self.log, [])
        (self.dir / "policy.json").write_text(json.dumps(policy))
        self.assertEqual(worker.sweep(), {"captured": 2})

    def test_hourly_cap_counts_every_capture_start_including_retries(self):
        def broken(service, packet):
            self.log.append((service, packet["op"]))
            raise OSError("down")

        worker = self.worker(exchange=broken, gd2=replace(self.gd2, max_captures_per_hour=3, max_attempts=9))
        for _ in range(5):
            worker.sweep()
        self.assertEqual(self.log.count(("gd2play", "capture")), 3)
        self.assertEqual(worker.store.captures_since(self.now - 3600), 3)

    def test_timed_out_capture_is_read_back_not_repeated(self):
        inner = good_exchange(self.log)
        stored = {}

        def exchange(service, packet):
            if service == "gd2play":
                self.log.append((service, "capture"))
                stored["ticket"] = packet["ticket"]
                raise TimeoutError("90s")  # the actor goes on to store the pair
            if not stored.get("ready"):
                raise ValueError("bug_actor_denied")  # nothing stored yet
            return inner(service, packet)

        worker = self.worker(exchange=exchange, gd2=replace(self.gd2, max_attempts=9))
        worker.sweep()
        self.assertEqual({r["state"] for r in self.rows(worker).values()}, {"planned"})
        starts = self.log.count(("gd2play", "capture"))
        stored["ready"] = True  # the pair has now been stored by the actor
        self.assertEqual(worker.sweep(), {"captured": 2})
        self.assertEqual(self.log.count(("gd2play", "capture")), starts)  # no second capture, no second pair

    def test_timeout_then_immediate_readback_finishes_in_same_attempt(self):
        inner = good_exchange(self.log)

        def exchange(service, packet):
            if service == "gd2play":
                self.log.append((service, "capture"))
                raise TimeoutError("90s")
            return inner(service, packet)

        worker = self.worker(exchange=exchange)
        self.assertEqual(worker.sweep(), {"captured": 2})
        self.assertEqual(self.log.count(("gd2play", "capture")), 2)

    def test_ticket_and_run_are_persisted_before_the_browser_runs(self):
        seen = []

        def exchange(service, packet):
            if service == "gd2play":
                row = worker.store.db.execute("SELECT job,run,outcome FROM gd2_captures WHERE job=?",
                                              (packet["ticket"]["job"],)).fetchone()
                seen.append(tuple(row))
                self.assertEqual(packet["ticket"]["kind"], "gd2")
            return good_exchange(self.log)(service, packet)

        worker = self.worker(exchange=exchange)
        worker.sweep()
        self.assertEqual(len(seen), 2)
        self.assertTrue(all(o is None for _, _, o in seen))

    def test_single_instance_lock(self):
        worker = self.worker()
        with w.SingleInstance(self.gd2.db_path):
            with self.assertRaises(RuntimeError):
                worker.run(once=True)
        with patch.object(w.Gd2Worker, "sweep", return_value={}):
            self.assertEqual(worker.run(once=True), 0)  # released after the first holder exits

    def test_locked_listener_db_does_not_kill_the_worker(self):
        locked = sqlite3.OperationalError("database is locked")
        worker = self.worker()
        with patch.object(w, "candidates", side_effect=locked):
            self.assertIsInstance(worker.sweep(), dict)  # discovery held, sweep survives
        sleeps, calls = [], []

        def sweep():
            calls.append(1)
            if len(calls) == 1:
                raise locked
            return {}

        def stop(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 2:
                raise KeyboardInterrupt

        worker.sleep = stop
        with patch.object(w.Gd2Worker, "sweep", side_effect=sweep):
            with self.assertRaises(KeyboardInterrupt):
                worker.run()
        self.assertEqual(len(calls), 2)
        self.assertGreater(sleeps[0], sleeps[1])  # backed off after the failure, normal poll after success

    def test_locked_database_while_reading_a_plan_skips_only_that_row(self):
        with patch.object(w, "latest_plan", side_effect=sqlite3.OperationalError("database is locked")):
            conn = w.open_readonly(self.listener)
            self.addCleanup(conn.close)
            self.assertEqual(w.candidates(conn, REPO), [])


class NoGitHubNoTelegram(WorkerCase):
    def test_strict_github_fake_is_never_called_and_module_has_no_such_imports(self):
        from tg_triage.github_issues import GitHubIssues
        names = [n for n in dir(GitHubIssues) if not n.startswith("_") and callable(getattr(GitHubIssues, n))]
        self.assertTrue(names)
        with contextlib_stack(patch.object(GitHubIssues, n, side_effect=AssertionError("GitHub call")) for n in names):
            self.assertEqual(self.worker().sweep(), {"captured": 2})
        tree = ast.parse(Path(w.__file__).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported.add((node.module or "") + "|" + ",".join(a.name for a in node.names))
            elif isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
        text = " ".join(imported)
        for forbidden in ("github_issues", "telegram_io", "editor", "telethon", "bug_live"):
            self.assertNotIn(forbidden, text)


@contextmanager
def contextlib_stack(managers):
    import contextlib
    with contextlib.ExitStack() as stack:
        for m in managers:
            stack.enter_context(m)
        yield


class DisabledAndConfig(unittest.TestCase):
    def test_absent_or_disabled_is_noop(self):
        self.assertEqual(parse_gd2({}), Gd2Config())
        self.assertEqual(parse_gd2({"enabled": False, "db_path": "x"}), Gd2Config())
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "gd2.sqlite3"
            with patch.object(w.Gd2Worker, "run", side_effect=AssertionError("must not run")):
                self.assertEqual(w.main(replace(config(), gd2_raw={"enabled": False, "db_path": str(db)})), 0)
            self.assertFalse(db.exists())
        self.assertFalse(config().gd2.enabled)

    def test_enabled_table_validation(self):
        table = dict(enabled=True, db_path="a", listener_db_path="b", actions_path="c")
        parsed = parse_gd2(table)
        self.assertEqual((parsed.enabled, parsed.max_attempts, parsed.poll_seconds), (True, 3, 60))
        for bad in (dict(table, extra=1), dict(table, max_attempts=0), {k: v for k, v in table.items() if k != "db_path"}):
            with self.assertRaises(ConfigError):
                parse_gd2(bad)


class ListenerNeverFailsOnGd2(unittest.TestCase):
    EXAMPLE = Path(__file__).resolve().parents[2] / "config" / "listener.example.toml"

    def test_listener_config_loads_with_invalid_gd2(self):
        base = self.EXAMPLE.read_text(encoding="utf-8")
        loaded = None
        for bad in ('[gd2]\nenabled = "yes"\nmax_attempts = 0\nbogus = 1\n', "gd2 = 5\n"):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "l.toml"
                path.write_text(base + "\n" + bad if bad.startswith("[") else bad + base, encoding="utf-8")
                loaded = load_config(path, validate_only=True)
                self.assertFalse(loaded.gd2.enabled)
        with self.assertRaises(ConfigError):  # only the gd2-worker entry point rejects it
            w.main(replace(loaded, gd2_raw={"enabled": "yes"}))


class ActorClaims(unittest.TestCase):
    def ticket(self, job, approval=APPROVAL, kind="gd2"):
        return dict(approval=approval, job=job * 64, kind=kind)

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        patcher = patch.object(bug_actor, "sync")  # os.O_DIRECTORY is POSIX-only; durability is not under test
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_legacy_policy_issue_and_append_both_succeed(self):
        bug_actor.claim(self.folder, self.ticket("1", kind="issue"), {})
        bug_actor.claim(self.folder, self.ticket("2", kind="append"), {})
        for kind, job in (("issue", "3"), ("append", "4")):
            with self.assertRaises(ValueError):  # each kind is still single-use
                bug_actor.claim(self.folder, self.ticket(job, kind=kind), {"max_jobs": 50})

    def test_legacy_receipt_counts_as_one_use_of_its_kind_only(self):
        (self.folder / (APPROVAL + "-issue")).write_text("x")  # written by the previous bug_actor
        with self.assertRaises(ValueError):
            bug_actor.claim(self.folder, self.ticket("1", kind="issue"), {})
        bug_actor.claim(self.folder, self.ticket("2", kind="append"), {})

    def test_gd2_kind_budget_is_independent_and_bounded_by_the_policy(self):
        policy = {"max_jobs": 2}
        bug_actor.claim(self.folder, self.ticket("1", kind="issue"), policy)
        bug_actor.claim(self.folder, self.ticket("2", kind="append"), policy)
        bug_actor.claim(self.folder, self.ticket("3"), policy)
        bug_actor.claim(self.folder, self.ticket("4"), policy)
        with self.assertRaises(ValueError):
            bug_actor.claim(self.folder, self.ticket("5"), policy)
        self.assertEqual(len(list(self.folder.iterdir())), 4)

    def test_unlimited_bug_grant_keeps_replay_protection_and_legacy_limits(self):
        policy = {"max_jobs": "unlimited"}
        self.assertFalse(w.Gd2Worker._budget_used(None, policy))
        for index in range(40):
            bug_actor.claim(self.folder, dict(self.ticket("1"), job=f"{index:064x}"), policy)
        with self.assertRaises(FileExistsError):
            bug_actor.claim(self.folder, dict(self.ticket("1"), job="0"*64), policy)
        for kind in ("issue", "append"):
            bug_actor.claim(self.folder, self.ticket("2", kind=kind), policy)
            with self.assertRaises(ValueError):
                bug_actor.claim(self.folder, self.ticket("3", kind=kind), policy)

    def test_default_gd2_budget_is_one_and_a_job_is_single_use(self):
        bug_actor.claim(self.folder, self.ticket("1"), {})
        with self.assertRaises(ValueError):
            bug_actor.claim(self.folder, self.ticket("2"), {})
        with self.assertRaises(FileExistsError):
            bug_actor.claim(self.folder, self.ticket("1"), {"max_jobs": 5})

    def test_other_approval_has_its_own_budget_and_bad_limit_is_denied(self):
        bug_actor.claim(self.folder, self.ticket("1"), {})
        bug_actor.claim(self.folder, self.ticket("1", approval="c" * 32), {})
        for bad in (0, True, "2", 10**9):
            with self.assertRaises(ValueError):
                bug_actor.claim(self.folder, self.ticket("9", approval="d" * 32), {"max_jobs": bad})

    def test_checked_accepts_the_gd2_kind(self):
        policy = dict(approval=APPROVAL, start=int(time.time()) - 5, end=int(time.time()) + 500,
                      views=[dict(action=dict(ACTION), path="p")])
        ticket = dict(approval=APPROVAL, policy=bug_actor.digest(policy), job="e" * 64, run="f" * 32,
                      action=dict(ACTION), kind="gd2", deadline=int(time.time()) + 100)
        self.assertEqual(bug_actor.checked(policy, ticket), policy["views"][0])
        with self.assertRaises(ValueError):
            bug_actor.checked(policy, dict(ticket, kind="other"))


if __name__ == "__main__":
    unittest.main()

class WebappPlanning(WorkerCase):
    def scoped(self, selected, interaction="select_tab"):
        class Catalog:
            def _get_module(self, target, name):
                paths = {"services": ["src/dashboard/x.tsx"], "community": ["src/feed"]}
                if name in paths:
                    return dict(id=name, fe_paths=paths[name])

        class ScopedTools(Tools):
            def call(self, name, args):
                if name == "find_modules":
                    return dict(ok=True, tool=name, untrusted_data={"fe_webapp": ["community", "services"]})
                if name == "get_module":
                    return dict(ok=True, tool=name, untrusted_data=dict(module=Catalog()._get_module(None, args["id"])))
                if name == "search_code":
                    return dict(ok=True, tool=name, untrusted_data={"hits": []})
                return super().call(name, args)

        class Router(Classifier):
            def _ask(self, body, parse, attempts):
                context = json.loads(body["messages"][1]["content"])
                self.options = context["options"]
                if not context["git"]:
                    return parse(json.dumps(dict(choice=1, line=1, module=selected, interaction=interaction,
                                                 expectation="visible")))
                return super()._ask(body, parse, attempts)

        @contextmanager
        def session(conn, row):
            tester = dict(id="test-generator", sha=SHA, sha256="b"*64, guidance="Compare one control", lines=[2])
            yield w.ReadOnlySession(Ctx(bug_plan(row["topic_id"])), ScopedTools(), {"fe_webapp": SHA, "be": SHA},
                                    policy_ref="test", catalog=Catalog(), tester=tester)
        worker = self.worker(classifier=Router())
        worker.session_factory = session
        return worker

    def test_wrong_module_never_substitutes_the_only_approved_view(self):
        worker = self.scoped(1)
        self.assertEqual(worker.sweep(), {"skipped": 2})
        for row in self.rows(worker).values():
            plan = json.loads(row["plan"])
            self.assertEqual((plan["module"], row["reason"]), ("community", "no_approved_view"))
            self.assertEqual((plan["skill"], plan["source_sha"]), ("test-generator", SHA))
            self.assertTrue(plan["observed_ref"] and plan["object_ref"])
            self.assertNotIn("khong in", row["plan"])
        self.assertEqual(self.log, [])

    def test_unresolved_or_write_plan_never_reaches_browser(self):
        for module, interaction, reason in ((0, "unknown", "module_unresolved"),
                                            (2, "requires_write", "unsupported_scenario")):
            worker = self.scoped(module, interaction)
            for row in self.rows(worker).values():
                worker.store.reset(REPO, row["issue_number"], self.now)
            self.assertEqual(worker.sweep(), {"skipped": 2})
            self.assertEqual({r["reason"] for r in self.rows(worker).values()}, {reason})
        self.assertEqual(self.log, [])

    def test_registry_is_scoped_before_model_budget_even_when_action_is_33rd(self):
        worker = self.scoped(2)
        path = Path(self.gd2.actions_path)
        extra = [dict(ACTION, path="src/elsewhere.tsx", target_ref=f"id{i}") for i in range(32)]
        path.write_text(json.dumps(extra + json.loads(path.read_text())))
        f = Path(self.gd2.policy_path)
        policy = json.loads(f.read_text())
        policy["views"] += [dict(action={k: v for k, v in a.items() if k != "path"}) for a in extra]
        f.write_text(json.dumps(policy))
        self.assertEqual(worker.sweep(), {"captured": 2})
        self.assertEqual(worker.classifier.options, [dict(ACTION, path="src/dashboard/x.tsx")])
        for row in self.rows(worker).values():
            self.assertEqual(json.loads(row["plan"])["module"], "services")
