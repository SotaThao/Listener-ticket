"""Explicit, synchronous Bug rehearsal for an isolated Listener. No live entry point."""
from dataclasses import dataclass
import json
import time

from . import editor_receipts as e
from .editor_publish import EditorHost, history_for
from .scenario_drill import fingerprint, sealed_read
from .scenario_plans import _ref, latest_plan


@dataclass(frozen=True)
class Evidence:
    pairs: tuple
    runtime: tuple
    text: str
    current: object

    def publish(self, pipeline, title, body, *, topic, check=None, **target):
        def guard():
            return (pipeline.editor.rehearsal is True and self.current()
                    and (check is None or check() is True))

        def final(rendered, links):
            return guard() and len(links) == 2 and all(links) and len(set(links)) == 2

        e.need(guard())
        return pipeline.editor.send(pipeline, e.Draft(title, body, self.text), self.pairs,
                                    topic=topic, runtime=self.runtime, check=guard, before=final, **target)


def _normalize(text):
    return " ".join(text.casefold().split()).strip(" .!?")


def _root(db, source, number, repo):
    rows = db.execute("""SELECT DISTINCT r.topic_id FROM messages m JOIN rules_sources r
        USING(chat_id,message_id) JOIN rules_scenario_plans p ON p.topic_id=r.topic_id AND p.revision=1
        WHERE m.chat_id=? AND m.message_id=? AND m.decision='issue' AND m.type='bug'
        AND m.issue_number=? AND m.issue_url=? LIMIT 2""",
        (source.chat_id, source.reply_to_id, number, f"https://github.com/{repo}/issues/{number}")).fetchall()
    e.need(len(rows) == 1)
    return rows[0][0]


class BugTrial:
    """Host capabilities are injected only by the local test harness, never by Telegram."""

    def __init__(self, queue, host):
        self.queue, self.host = queue, host

    def prepare(self, pipeline, topic, source, *, number=None):
        try:
            return self._prepare(pipeline, topic, source, number)
        except Exception:
            # No text fallback. The operator can inspect the stage and any pending lease.
            return "trial_unverified", None

    def _prepare(self, pipeline, topic, source, number):
        q, host = self.queue, self.host
        editor = pipeline.editor
        e.need(isinstance(editor, EditorHost) and editor.rehearsal is True and editor.store is pipeline.store)
        append = number is not None
        if source.has_attachment or not host.permitted():
            return "trial_not_allowed", None
        def matches(db):
            rows = db.execute("""SELECT m.chat_id,m.message_id,m.text,m.reply_to_id FROM messages m
                JOIN rules_sources r USING(chat_id,message_id) WHERE r.topic_id=? LIMIT 2""", (topic,)).fetchall()
            return (len(rows) == 1 and tuple(rows[0]) ==
                    (source.chat_id, source.message_id, source.text, source.reply_to_id))

        with pipeline.store.read_snapshot() as db:
            path = db.execute("PRAGMA database_list").fetchone()[2]
            e.need(path and path == q.db.execute("PRAGMA database_list").fetchone()[2])
            e.need(matches(db))
            root = _root(db, source, number, editor.repo) if append else topic
            plan = latest_plan(db, root)
            e.need(plan and plan["intent"] == "bug" and plan["state"] == "READY"
                   and plan["revision"] == 1 and len(plan["objectives"]) == 1)
            if append:
                prior = history_for(db, root, 1, plan["binding_digest"])
                e.need(len(prior) == 1 and prior[0]["rehearsal"] and prior[0]["verified"]
                       and prior[0]["kind"] == "issue" and prior[0]["issue"] == number
                       and prior[0]["media"] == "verified")
                delta = _normalize(source.text)
                if not delta or any(delta == _normalize(f["text"]) for f in plan["facts"]):
                    return "trial_unchanged", None
            else:
                e.need(plan["source_refs"] == [_ref("source", source.chat_id, source.message_id)])
        # APPEND can only retest the same objective. It must not mint a receipt or
        # a second committed scenario before the comment has been read back.
        session, grant, view = host.case(pipeline, root, plan)
        sealed = sealed_read(session, grant, view)
        if append and not host.same_case(source.text, view, sealed["action"]):
            return "trial_scope", None
        event = _ref("append", source.chat_id, source.message_id) if append else plan["event_ref"]
        binding = dict(sealed, operation_id=fingerprint(["bug-trial", event]),
                       trial_event=event, trial_target=number, trial_plan=plan["binding_digest"],
                       trial_source=fingerprint(source.text), job_id=fingerprint([sealed["job_id"], event]))
        lease = q.add(binding, start=True)
        run = lease["runtime"]

        def fresh():
            with pipeline.store.read_snapshot() as db:
                ok = matches(db) and latest_plan(db, root) == plan
                if append:
                    ok = (ok and _root(db, source, number, editor.repo) == root
                          and history_for(db, root, 1, plan["binding_digest"]) == prior)
            return (ok and host.permitted() and time.time() < lease["deadline"]
                    and sealed_read(session, grant, view) == sealed)

        try:
            while lease["stage"] != "done":
                e.need(fresh())
                stage = q.begin(lease)
                if stage == "play":
                    capture = host.play(view, binding["action"])
                    if capture.get("status") != "CAPTURED":
                        q.recover(stopped_epoch=lease["epoch"])
                        return ("trial_not_allowed" if capture.get("status") == "ROLE_CHANGED"
                                else "trial_unverified"), None
                    sample = capture["sample"]
                if stage == "store":
                    host.persist(run, capture)
                files = capture["files"]
                proof = dict(domain="rehearsal", origin=stage, lease_hash=fingerprint(lease),
                             before_sha256=files["01-before.png"]["sha256"],
                             after_sha256=files["02-after.png"]["sha256"], sample_hash=fingerprint(sample))
                if stage != "play":
                    frames = host.read(run, files)
                q.advance(lease, stage, proof, sample=sample)
        except Exception:
            # A synchronous adapter has returned. Retain uncertain work for reconciliation.
            q.recover(stopped_epoch=lease["epoch"])
            raise
        verdict = q.result(lease)
        if verdict not in ("OBSERVED", "NOT_OBSERVED"):
            return "trial_inconclusive", None
        if append:
            # Compare measured facts, not timestamps, wording or a new pair of PNGs.
            previous = q.db.execute("SELECT * FROM rehearsal WHERE operation_id=?",
                (fingerprint(["bug-trial", plan["event_ref"]]),)).fetchone()
            e.need(previous and json.loads(previous["binding"])["trial_plan"] == plan["binding_digest"])
            if q.result(q._lease(previous)) == verdict:
                return "trial_unchanged", None

        def current():
            return fresh() and q.result(lease) == verdict and host.read(run, files) == frames

        pairs = []
        for i, name in enumerate(("01-before.png", "02-after.png"), 1):
            data = frames[name]
            asset = e.Asset(("runtime", binding["job_id"], run, i, name), "png", len(data), files[name]["sha256"])
            e.verify_bytes(asset, data)
            pairs.append((asset, data))
        sha = binding["source_pins"]["fe_webapp"]["sha40"]
        observed = verdict == "OBSERVED"
        result = "Tái hiện được" if observed else "Không tái hiện được trong lượt này"
        action = "chọn " + view["tab"] if binding["action"] == "select_tab" else "tìm " + view["query"]
        text = (f"\n\n### Kiểm tra Webapp mô phỏng · {result}\n"
                f"- Git mẫu {sha} · vai {binding['role']} · lượt {run}\n"
                f"- Mở {view['title']}, {action}. Đối chứng {view['items'][1]} vẫn hiển thị.\n"
                f"- {view['items'][0]} {'vẫn hiện' if observed else 'đã ẩn'}. "
                "Căn cứ là hiện tượng được báo. Chưa xác minh quy tắc nghiệp vụ.\n"
                "![Trước]({{file:0}})\n![Sau]({{file:1}})")
        return None, Evidence(tuple(pairs), (fingerprint(binding), verdict), text, current)
