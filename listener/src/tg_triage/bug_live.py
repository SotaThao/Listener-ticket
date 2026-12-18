"""One scoped Bug issue and, at most, one changed observation on its direct reply."""
import base64
from dataclasses import dataclass, replace
import logging
import secrets
import tempfile
import time

from . import editor_receipts as e
from .bug_planner import plan_bug
from .code_tools import GitReader
from .editor_live import GRANT, NAMES, LiveEditor, fingerprint, load
from .editor_publish import _outside, history_for
from .gd2_session import exchange
from .scenario_drill import measure_list
from .scenario_plans import _ref, latest_plan
from .thinking import CURRENT


def read_pair(ticket, meta, sample):
    result = exchange("gd2store", dict(op="read", ticket=ticket))
    e.need(result["sample"] == sample and result["files"] == meta and set(meta) == set(NAMES))
    pairs = []
    for i, name in enumerate(NAMES, 1):
        data = base64.b64decode(result["frames"][name], validate=True)
        details = meta[name]
        asset = e.Asset(("runtime", ticket["job"], ticket["run"], i, name),
                        "png", details["size"], details["sha256"])
        e.need(0 < asset.size < 240000)
        e.verify_bytes(asset, data)
        pairs.append((asset, data))
    e.need(pairs[0][1] != pairs[1][1])
    return tuple(pairs)


@dataclass(frozen=True, repr=False)
class LiveEvidence:
    host: object
    pairs: tuple
    checkpoint: str
    verdict: str
    text: str
    current: object
    number: int | None
    deadline: int
    draft: object = None

    @property
    def kind(self):
        return "issue" if self.number is None else "append"

    def publish(self, pipeline, title, body, *, topic, check=None, before=None, **target):
        def guard():
            return (pipeline.editor is self.host.editor and self.current()
                    and (check is None or check() is True))

        def reserve(rendered, links):
            return (guard() and len(links) == 2 and all(links) and len(set(links)) == 2
                    and (before is None or before(rendered, links) is True))

        e.need(guard() and type(pipeline.editor) is LiveEditor)
        draft = e.Draft(title, body, self.text)
        return pipeline.editor.send(pipeline, draft, self.pairs, topic=topic, runtime=replace(self, draft=draft),
                                    route=self.kind, issue=self.number, check=guard, before=reserve, **target)

    def append(self, pipeline, body, topic, source, guard):
        lead = (source.chat_id, source.message_id)
        key = fingerprint(["append", *lead, self.number])
        marker = "<!-- tg-append:" + key + " -->"
        return self.publish(pipeline, "", body + "\n\n" + marker, topic=topic, lead=lead,
                            key=key, marker=marker, check=guard).comment


class LiveBug:
    def __init__(self, store, config, grant):
        self.store, self.config, self.grant = store, config, grant
        with store.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS bug_canary(
                approval TEXT NOT NULL, kind TEXT NOT NULL, job TEXT NOT NULL UNIQUE,
                run TEXT NOT NULL UNIQUE, root TEXT NOT NULL, target INTEGER, action TEXT NOT NULL,
                checkpoint TEXT, verdict TEXT, assets TEXT, PRIMARY KEY(approval,kind))""")
        self.editor = LiveEditor(store, self)

    def current(self):
        try:
            return load(GRANT, self.config) == self.grant
        except ValueError:
            return False

    def accepts(self, chat, sender, date):
        g = self.grant
        return (chat == g["chat"] and sender == g["sender"] and date is not None and date.tzinfo is not None
                and g["start"] <= date.timestamp() <= time.time() < g["end"] and self.current())

    def approved(self, p):
        if not (self.current() and p.kind in ("issue", "append") and len(p.assets) == 2
                and p.actor == self.grant["actor"] and p.repo == self.grant["repo"]
                and p.repo_id == self.grant["repo_id"] and p.visibility == "private"):
            return False
        with self.store.read_snapshot() as db:
            row = db.execute("SELECT target,assets FROM bug_canary WHERE approval=? AND kind=?",
                             (self.grant["id"], p.kind)).fetchone()
        return bool(row and tuple(row) == (p.issue, fingerprint([e.fingerprint(a) for a in p.assets])))

    def prepare(self, pipeline, topic, source, *, number=None):
        try:
            with _outside(pipeline):
                return self._prepare(pipeline, topic, source, number)
        except Exception as exc:
            logging.getLogger(__name__).warning("Bug held for inspection (%s)", type(exc).__name__)
            return "bug_unverified", None

    def _prepare(self, pipeline, topic, source, number):
        from .bug_trial import _root, _normalize
        g, store = self.grant, self.store
        append = number is not None
        kind = "append" if append else "issue"
        turn = CURRENT.get()
        e.need(self.editor is pipeline.editor and pipeline.store is store and not source.has_attachment
               and not source.is_forward and bool(source.reply_to_id) == append
               and self.accepts(source.chat_id, source.sender_id, source.received_at))

        def matches(db):
            rows = db.execute("""SELECT m.chat_id,m.message_id,m.text,m.reply_to_id,m.sender_id FROM messages m
                JOIN rules_sources r USING(chat_id,message_id) WHERE r.topic_id=? LIMIT 2""", (topic,)).fetchall()
            return (len(rows) == 1 and tuple(rows[0]) ==
                    (source.chat_id, source.message_id, source.text, source.reply_to_id, source.sender_id))

        with store.read_snapshot() as db:
            e.need(matches(db))
            root = _root(db, source, number, self.editor.repo) if append else topic
            plan = latest_plan(db, root)
            e.need(plan and plan["intent"] == "bug" and plan["state"] == "READY"
                   and plan["revision"] == 1 and len(plan["objectives"]) == 1)
            if append:
                prior = history_for(db, root, 1, plan["binding_digest"])
                e.need(len(prior) == 1 and not prior[0]["rehearsal"] and prior[0]["verified"]
                       and prior[0]["kind"] == "issue" and prior[0]["issue"] == number
                       and prior[0]["media"] == "verified")
                old = db.execute("""SELECT action,verdict FROM bug_canary
                    WHERE approval=? AND kind='issue' AND root=?""", (g["id"], root)).fetchone()
                e.need(old and old[1] in ("OBSERVED", "NOT_OBSERVED"))
                delta = _normalize(source.text)
                if not delta or any(delta == _normalize(f["text"]) for f in plan["facts"]):
                    return "bug_unchanged", None
            else:
                e.need(plan["source_refs"] == [_ref("source", source.chat_id, source.message_id)])
            # Only a row that was authorised for a write (checkpoint set) consumes the turn. A bare
            # measurement lease (checkpoint NULL) never authorises anything: approved() needs `assets`.
            e.need(not db.execute("""SELECT 1 FROM bug_canary WHERE approval=? AND kind=?
                AND checkpoint IS NOT NULL""", (g["id"], kind)).fetchone())

        def permitted():
            if not (self.current() and (not turn or not turn.is_set())):
                return False
            with store.read_snapshot() as db:
                return (matches(db) and latest_plan(db, root) == plan and
                        (not append or (_root(db, source, number, self.editor.repo) == root
                         and history_for(db, root, 1, plan["binding_digest"]) == prior)))

        session, selected = self._plan(pipeline, root, plan, permitted, turn, source.text if append else None)
        case = session.inspect_case()
        e.need(selected["binding_digest"] == plan["binding_digest"])
        action = {k: selected[k] for k in ("action", "target_ref", "control_ref", "subject_ref")}
        source_sha = selected["proof"]["location"]["sha"]
        signature = fingerprint([action, source_sha, g["policy_sha"]])
        e.need(not append or signature == old[0])
        job = fingerprint([g["id"], topic, number, source.chat_id, source.message_id, selected])
        run = secrets.token_hex(16)
        ticket = dict(approval=g["id"], policy=g["policy_sha"], job=job, run=run, action=action,
                      kind=kind, deadline=min(int(time.time()) + 240, g["end"]))
        def fresh():
            return permitted() and time.time() < ticket["deadline"] and session.inspect_case() == case

        e.need(fresh())
        with store.transaction() as db:
            # A lease left by a crash or an abandoned measurement can never authorise a write.
            db.execute("DELETE FROM bug_canary WHERE approval=? AND kind=? AND checkpoint IS NULL",
                       (g["id"], kind))
            db.execute("INSERT INTO bug_canary VALUES(?,?,?,?,?,?,?,NULL,NULL,NULL)",
                       (g["id"], kind, job, run, root, number, signature))
        authorised = False
        try:
            capture = exchange("gd2play", dict(op="capture", ticket=ticket))
            e.need(fresh() and capture["status"] == "CAPTURED")
            verdict = measure_list(dict(role="owner", action=action["action"]), capture["sample"])
            e.need(verdict in ("OBSERVED", "NOT_OBSERVED"))
            if append and old[1] == verdict:
                return "bug_unchanged", None
            files = capture["files"]
            pairs = read_pair(ticket, files, capture["sample"])
            checkpoint = fingerprint([ticket, capture["sample"], files])
            assets = fingerprint([e.fingerprint(a) for a, _ in pairs])
            with store.transaction() as db:
                # The write is authorised only here, once a changed measurement exists.
                changed = db.execute("""UPDATE bug_canary SET checkpoint=?,verdict=?,assets=?
                    WHERE job=? AND run=? AND checkpoint IS NULL""", (checkpoint, verdict, assets, job, run))
                e.need(changed.rowcount == 1)
            authorised = True
        finally:
            if not authorised:
                # Unchanged or failed measurement: release the lease so the grant can still be used.
                # If this itself fails, the next attempt removes the unauthorised lease.
                try:
                    with store.transaction() as db:
                        db.execute("DELETE FROM bug_canary WHERE job=? AND run=? AND checkpoint IS NULL",
                                   (job, run))
                except Exception:
                    logging.getLogger(__name__).warning("Bug measurement lease not released")

        def current():
            return fresh() and read_pair(ticket, files, capture["sample"]) == pairs

        outcome = "Tái hiện được" if verdict == "OBSERVED" else "Không tái hiện được trong lượt này"
        label = "đổi thẻ" if action["action"] == "select_tab" else "lọc danh sách"
        evidence = (f"\n\n### Kiểm tra Webapp · {outcome}\n"
                    f"- Git {source_sha} · vai owner · lượt {run}\n"
                    f"- Sau khi {label}, mục đối chứng vẫn hiển thị. Mục được báo "
                    f"{'vẫn hiện' if verdict == 'OBSERVED' else 'đã ẩn'}.\n"
                    "![Trước]({{file:0}})\n![Sau]({{file:1}})")
        return None, LiveEvidence(self, pairs, checkpoint, verdict, evidence, current, number, ticket["deadline"])

    def _plan(self, pipeline, root, plan, permitted, turn, append_text):
        from .codegraph_indexer import PROJECTION
        g = self.grant
        def policy():
            e.need(permitted())
            return dict(actor="bug-assistant", role="assistant", policy_ref=g["id"],
                        methods={o["id"]: ["context", "docs_lookup", "source_lookup"]
                                 for o in plan["objectives"]})

        refs = {opt[key] for opt in g["actions"] for key in ("target_ref", "subject_ref", "control_ref")}
        settings = self.config.code_repro
        with tempfile.TemporaryDirectory() as home:
            readers = {t.name: GitReader(t, git="/usr/bin/git", home=home, timeout_s=settings.tool_call_timeout_s,
                                         cancel=turn) for t in settings.repos}
            from .scenario_enrichment import _head, _ensure
            job = _ref("job", self.editor.repo, plan["topic_ref"], plan["decision_ref"])
            with self.store.transaction() as db:
                _ensure(db)
                head = _head(db, job)
                version = head["version"] if head else 0
            session = pipeline.scenario_session(root, authorize=policy, readers=readers, cancel=turn,
                                               expected_version=version,
                                               status_path=settings.sync_status, projection_path=PROJECTION,
                                               documents=g["documents"])
            selected = plan_bug(session, pipeline.classifier, actor="owner", actions=g["actions"],
                                allowed_refs=refs, authorize=permitted, append_text=append_text)
            return session, selected
