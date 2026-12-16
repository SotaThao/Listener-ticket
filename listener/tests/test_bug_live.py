"""Bug live canary: grant validation, the read-only GitHub wrapper and the one-turn-per-kind
authorisation row. Offline; runs on Windows and Linux.

editor_live imports `pwd` (POSIX only). The shim is installed only while the production modules are
imported, then removed, so other tests keep seeing the real platform. `validate` and `LiveBug` never
call `pwd`; only `load` does, and it is not exercised here (it needs the gw-01 host)."""

import contextlib
import copy
import sys
import tempfile
import types
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.helpers import FAKE_TOKEN, NOW, config, message

with contextlib.ExitStack() as _stack:
    if "pwd" not in sys.modules:
        try:
            import pwd  # noqa: F401
        except ImportError:
            sys.modules["pwd"] = types.ModuleType("pwd")
            _stack.callback(sys.modules.pop, "pwd", None)
    from tg_triage import bug_live, editor_live
    from tg_triage import editor_receipts as e
    from tg_triage.bug_live import LiveBug, LiveEvidence
    from tg_triage.config import AssistantConfig, CodeReproBoardConfig, CodeReproConfig, TelegramConfig
    from tg_triage.editor_live import ReadOnlyGitHub, fingerprint, validate
    from tg_triage.github_issues import GitHubIssues
    from tg_triage.scenario_plans import _ref
    from tg_triage.store import Store

CHAT, OPS, SENDER = -1001234567890, -1009876543210, 4242
REPO, REPO_ID, ACTOR = "PersonalProjectJob/telegram-agent", 1411467012, "bug-bot"
T = NOW.timestamp() + 60          # the frozen "now" of every test below


def grant(**change):
    g = dict(id="a" * 32, start=int(T) - 3600, end=int(T) + 3600, chat=CHAT, ops=OPS, sender=SENDER,
             repo=REPO, repo_id=REPO_ID, actor=ACTOR, pins=dict(issue="1" * 64, append="2" * 64),
             actions=[dict(action="select_tab", target_ref="tab-a", subject_ref="row-1",
                           control_ref="ctl-1", path="/dashboard")],
             documents=[], policy_sha="b" * 64)
    g.update(change)
    return g


def canary_config(**change):
    base = config("live")
    telegram = replace(base.telegram, chat_ids=(CHAT,), ops_chat_id=OPS, listen_all_groups=False,
                       session_path="/var/lib/tg-bug/tg.session")
    fields = dict(
        telegram=telegram, db_path="/var/lib/tg-bug/tg.sqlite3", gh_repo=REPO,
        decision_rules_enabled=True,
        assistant=AssistantConfig(enabled=True, authority="decide", mode="live", decide_chat_ids=(CHAT,)),
        code_repro=CodeReproConfig(enabled=True))
    fields.update(change)
    return replace(base, **fields)


class FrozenClock:
    """Replaces the `time` module of the module under test; both only call time.time()."""
    time = staticmethod(lambda: T)


class ValidateTests(unittest.TestCase):
    def check(self, g=None, cfg=None):
        with patch.object(editor_live, "time", FrozenClock):
            return validate(grant() if g is None else g, canary_config() if cfg is None else cfg)

    def rejected(self, g=None, cfg=None):
        with self.assertRaises(e.Hold):
            self.check(g, cfg)

    def test_well_formed_grant_is_accepted(self):
        g = grant()
        self.assertIs(self.check(g), g)

    def test_wrong_repo_or_repo_id_is_rejected(self):
        self.rejected(grant(repo="PersonalProjectJob/other"))
        self.rejected(grant(repo="personalprojectjob/telegram-agent"))     # must equal GH_REPO exactly
        self.rejected(grant(repo_id=REPO_ID + 1))
        self.rejected(cfg=canary_config(gh_repo="PersonalProjectJob/other"))

    def test_more_than_one_chat_is_rejected(self):
        base = canary_config()
        self.rejected(cfg=replace(base, telegram=replace(base.telegram, chat_ids=(CHAT, CHAT - 1))))
        self.rejected(cfg=replace(base, assistant=replace(base.assistant, decide_chat_ids=(CHAT - 1,))))
        self.rejected(grant(chat=CHAT - 1))

    def test_listen_all_groups_is_rejected(self):
        base = canary_config()
        self.rejected(cfg=replace(base, telegram=replace(base.telegram, listen_all_groups=True)))

    def test_enabled_board_is_rejected(self):
        base = canary_config()
        board = replace(base.code_repro.board, enabled=True)
        self.rejected(cfg=replace(base, code_repro=replace(base.code_repro, board=board)))

    def test_window_must_be_open_and_at_most_one_day(self):
        self.rejected(grant(end=int(T)))                         # end <= now
        self.rejected(grant(start=int(T) - 7200, end=int(T) - 3600))
        self.rejected(grant(start=int(T) + 10, end=int(T) + 20))  # not started
        self.rejected(grant(start=int(T) - 10, end=int(T) - 10 + 86401))
        self.check(grant(start=int(T) - 10, end=int(T) - 10 + 86400))

    def test_bad_id_policy_and_shape_are_rejected(self):
        for change in (dict(id="A" * 32), dict(id="a" * 31), dict(id="g" * 32),
                       dict(policy_sha="b" * 63), dict(policy_sha="B" * 64), dict(policy_sha="z" * 64),
                       dict(sender=-1), dict(chat=1), dict(pins=dict(issue="1" * 64)),
                       dict(pins=dict(issue="1" * 64, append="x")), dict(actions=[]),
                       dict(actor="bad actor!")):
            with self.subTest(change=change):
                self.rejected(grant(**change))
        extra = grant()
        extra["extra"] = 1
        self.rejected(extra)

    def test_database_must_live_in_the_dedicated_directory(self):
        self.rejected(cfg=canary_config(db_path="/var/lib/tg-triage/tg.sqlite3"))


class ReadOnlyGitHubTests(unittest.TestCase):
    def setUp(self):
        self.real = GitHubIssues("sandbox/triage", FAKE_TOKEN)
        self.wrapped = ReadOnlyGitHub(self.real)

    def test_every_mutation_holds_without_reaching_github(self):
        with patch.object(self.real, "create_issue") as create, \
                patch.object(self.real, "add_comment") as comment, \
                patch.object(self.real, "refresh_issue") as refresh:
            for call in (lambda: self.wrapped.create_issue(object()),
                         lambda: self.wrapped.add_comment(7, "body"),
                         lambda: self.wrapped.add_comment(7, "body", evidence=True),
                         lambda: self.wrapped.refresh_issue(7, "sha", "title", "marker", object(),
                                                            expected_labels=())):
                with self.assertRaises(e.Hold):
                    call()
        for fake in (create, comment, refresh):
            fake.assert_not_called()

    def test_read_methods_pass_through(self):
        self.assertEqual(self.wrapped.repo, "sandbox/triage")
        for name in ("lifecycle_snapshot", "verify_created_issue", "authenticated_comment_author",
                     "read_repro_ticket", "private_creation_destination_verified", "issue_node",
                     "list_comments", "get_comment"):
            with self.subTest(name=name), patch.object(self.real, name, return_value="sentinel") as fake:
                wrapped = ReadOnlyGitHub(self.real)
                self.assertEqual(getattr(wrapped, name)(1), "sentinel")
                fake.assert_called_once_with(1)

    def test_no_other_writing_surface_is_copied(self):
        for name in ("create_issue", "add_comment", "refresh_issue"):
            self.assertIsNot(getattr(self.wrapped, name).__func__, getattr(self.real, name).__func__)


# --- one turn per (grant, kind) ---------------------------------------------------------------

ROOT = "topic-root"
ISSUE = 77
SHA = "c" * 40
BINDING = "d" * 64


class CanaryCase(unittest.TestCase):
    """Real Store and real LiveBug/LiveEditor. Mocked at the real boundaries only: the sandboxed
    capture actor (`exchange`), the list measurement, the pixel readback, the model planner, the
    plan/history projections and the host check that `load` performs on gw-01."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "bug.sqlite3", clock=lambda: NOW)
        self.addCleanup(self.store.close)
        with self.store.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS rules_sources (
                topic_id TEXT NOT NULL, ref INTEGER NOT NULL, chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL, PRIMARY KEY(topic_id,ref),
                UNIQUE(topic_id,chat_id,message_id))""")
        self.g = grant()
        self.cfg = canary_config()
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(bug_live, "time", FrozenClock))
        stack.enter_context(patch.object(editor_live, "time", FrozenClock))
        stack.enter_context(patch.object(bug_live, "load", lambda path, config: self.g))
        self.bug = LiveBug(self.store, self.cfg, self.g)
        self.pipeline = SimpleNamespace(editor=self.bug.editor, store=self.store)
        self.captures = []
        self.verdict, self.capture_error = "OBSERVED", None
        for target, new in (("exchange", self.exchange), ("measure_list", lambda spec, sample: self.verdict),
                            ("read_pair", self.read_pair), ("latest_plan", lambda db, root: self.plan),
                            ("history_for", lambda *args: self.prior)):
            stack.enter_context(patch.object(bug_live, target, new))
        stack.enter_context(patch("tg_triage.bug_trial._root", lambda db, source, number, repo: ROOT))
        stack.enter_context(patch.object(LiveBug, "_plan", self.plan_call))
        self.plan = dict(intent="bug", state="READY", revision=1, objectives=[dict(id="o1")], facts=[],
                         source_refs=[_ref("source", CHAT, 10)], binding_digest=BINDING)
        self.prior = [dict(rehearsal=False, verified=True, kind="issue", issue=ISSUE, media="verified")]
        self.selected = dict(action="select_tab", target_ref="tab-a", control_ref="ctl-1",
                             subject_ref="row-1", binding_digest=BINDING, proof=dict(location=dict(sha=SHA)))
        self.source_message(ROOT, message(10, "app lỗi không hiện thẻ", sender_id=SENDER,
                                          received_at=NOW, mentions_listener=True))

    # collaborators ------------------------------------------------------------------------
    def exchange(self, who, packet):
        self.assertEqual((who, packet["op"]), ("gd2play", "capture"))
        self.captures.append(packet["ticket"])
        if self.capture_error:
            raise self.capture_error
        return dict(status="CAPTURED", sample=f"sample-{len(self.captures)}",
                    files={name: dict(size=10, sha256="e" * 64) for name in editor_live.NAMES})

    def read_pair(self, ticket, meta, sample):
        return tuple((e.Asset(("runtime", ticket["job"], ticket["run"], i, name), "png", 10, "e" * 64),
                      bytes([i])) for i, name in enumerate(editor_live.NAMES, 1))

    def plan_call(self, pipeline, root, plan, permitted, turn, append_text):
        return SimpleNamespace(inspect_case=lambda: "case"), dict(self.selected)

    def source_message(self, topic, msg):
        self.store.enqueue(msg)
        with self.store.transaction() as db:
            db.execute("INSERT INTO rules_sources VALUES(?,?,?,?)", (topic, msg.message_id, msg.chat_id, msg.message_id))
        return msg

    # helpers ------------------------------------------------------------------------------
    def rows(self, kind=None):
        with self.store.read_snapshot() as db:
            return db.execute("""SELECT kind,checkpoint,verdict,assets FROM bug_canary
                WHERE (? IS NULL OR kind=?)""", (kind, kind)).fetchall()

    def issue(self):
        return self.bug.prepare(self.pipeline, ROOT, self.store_source(10), number=None)

    def store_source(self, message_id):
        with self.store.read_snapshot() as db:
            row = db.execute("""SELECT chat_id,message_id,text,reply_to_id,sender_id,received_at
                FROM messages WHERE message_id=?""", (message_id,)).fetchone()
        return message(row[1], row[2], sender_id=row[4], reply_to_id=row[3], received_at=NOW,
                       mentions_listener=True)

    def reply(self, message_id=20, text="vẫn lỗi như cũ"):
        if not self.store_has(message_id):
            self.source_message(f"topic-reply-{message_id}", message(message_id, text, sender_id=SENDER, reply_to_id=10,
                                                     received_at=NOW, mentions_listener=True))
        return self.bug.prepare(self.pipeline, f"topic-reply-{message_id}", self.store_source(message_id), number=ISSUE)

    def store_has(self, message_id):
        with self.store.read_snapshot() as db:
            return db.execute("SELECT 1 FROM messages WHERE message_id=?", (message_id,)).fetchone() is not None

    def finish_issue_row(self, verdict="OBSERVED"):
        """The state a completed issue write leaves behind (what `append` measures against)."""
        signature = fingerprint([{k: self.selected[k] for k in ("action", "target_ref", "control_ref", "subject_ref")},
                                 SHA, self.g["policy_sha"]])
        with self.store.transaction() as db:
            db.execute("INSERT INTO bug_canary VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (self.g["id"], "issue", "job-issue", "run-issue", ROOT, None, signature,
                        "cp", verdict, "as"))

    def intent_for(self, evidence, kind):
        return e.Intent("intent", REPO, REPO_ID, ACTOR, "private", kind, evidence.number, "marker", (),
                        tuple(a for a, _ in evidence.pairs), int(T) + 100, 2, 240000, "hash")


class IssueTurnTests(CanaryCase):
    def test_changed_measurement_authorises_the_issue_once(self):
        reason, evidence = self.issue()
        self.assertIsNone(reason)
        self.assertIsInstance(evidence, LiveEvidence)
        self.assertEqual(evidence.kind, "issue")
        row, = self.rows("issue")
        self.assertEqual((row[0], row[2]), ("issue", "OBSERVED"))
        self.assertTrue(row[1] and row[3])
        self.assertTrue(self.bug.approved(self.intent_for(evidence, "issue")))

    def test_capture_failure_does_not_consume_the_turn(self):
        self.capture_error = RuntimeError("sandbox actor down")
        self.assertEqual(self.issue(), ("bug_unverified", None))
        self.assertEqual(self.rows(), [])
        self.capture_error = None
        reason, evidence = self.issue()
        self.assertIsNone(reason)
        self.assertEqual(evidence.kind, "issue")
        self.assertEqual(len(self.captures), 2)
        self.assertTrue(self.bug.approved(self.intent_for(evidence, "issue")))

    def test_failed_capture_status_does_not_consume_the_turn(self):
        with patch.object(bug_live, "exchange", lambda who, packet: dict(status="FAILED")):
            self.assertEqual(self.issue(), ("bug_unverified", None))
        self.assertEqual(self.rows(), [])
        self.assertIsNone(self.issue()[0])

    def test_completed_write_rejects_a_second_attempt_without_measuring(self):
        self.assertIsNone(self.issue()[0])
        before = list(self.captures)
        self.assertEqual(self.issue(), ("bug_unverified", None))
        self.assertEqual(self.captures, before)
        self.assertEqual(len(self.rows("issue")), 1)

    def test_a_lease_left_by_a_crash_never_authorises_and_is_replaced(self):
        # Crash after the lease was inserted and before the measurement completed.
        with self.store.transaction() as db:
            db.execute("INSERT INTO bug_canary VALUES(?,?,?,?,?,?,?,NULL,NULL,NULL)",
                       (self.g["id"], "issue", "stale-job", "stale-run", ROOT, None, "sig"))
        pairs = self.read_pair(dict(job="stale-job", run="stale-run"), None, None)
        lease = e.Intent("intent", REPO, REPO_ID, ACTOR, "private", "issue", None, "marker", (),
                         tuple(a for a, _ in pairs), int(T) + 100, 2, 240000, "hash")
        self.assertFalse(self.bug.approved(lease))
        reason, evidence = self.issue()
        self.assertIsNone(reason)
        self.assertEqual([row[1] is not None for row in self.rows("issue")], [True])
        self.assertTrue(self.bug.approved(self.intent_for(evidence, "issue")))

    def test_lease_is_not_a_write_authorisation_while_capturing(self):
        seen = []
        original = self.exchange

        def capture(who, packet):
            with self.store.read_snapshot() as db:
                seen.append(db.execute("SELECT checkpoint,assets FROM bug_canary").fetchall())
            return original(who, packet)

        with patch.object(bug_live, "exchange", capture):
            self.assertIsNone(self.issue()[0])
        self.assertEqual([tuple(row) for row in seen[0]], [(None, None)])

    def test_approval_is_bound_to_the_measured_assets_and_target(self):
        _, evidence = self.issue()
        good = self.intent_for(evidence, "issue")
        self.assertTrue(self.bug.approved(good))
        self.assertFalse(self.bug.approved(replace(good, issue=ISSUE)))
        other = (replace(good.assets[0], digest="f" * 64), good.assets[1])
        self.assertFalse(self.bug.approved(replace(good, assets=other)))
        self.assertFalse(self.bug.approved(replace(good, repo_id=REPO_ID + 1)))
        self.assertFalse(self.bug.approved(replace(good, visibility="public")))


class AppendTurnTests(CanaryCase):
    def setUp(self):
        super().setUp()
        self.finish_issue_row("OBSERVED")

    def test_unchanged_verdict_does_not_consume_the_turn(self):
        self.verdict = "OBSERVED"                       # same as the issue measurement
        self.assertEqual(self.reply(20), ("bug_unchanged", None))
        self.assertEqual(self.rows("append"), [])
        self.verdict = "NOT_OBSERVED"                   # a later, changed reply under the same grant
        reason, evidence = self.reply(21, "đã sửa nhưng thẻ ẩn")
        self.assertIsNone(reason)
        self.assertEqual((evidence.kind, evidence.number), ("append", ISSUE))
        row, = self.rows("append")
        self.assertEqual(row[2], "NOT_OBSERVED")
        self.assertTrue(row[1] and row[3])
        self.assertTrue(self.bug.approved(self.intent_for(evidence, "append")))

    def test_unchanged_text_never_measures(self):
        self.plan["facts"] = [dict(text="Vẫn lỗi như cũ!")]
        self.assertEqual(self.reply(20, "vẫn lỗi như cũ"), ("bug_unchanged", None))
        self.assertEqual(self.captures, [])
        self.assertEqual(self.rows("append"), [])

    def test_capture_failure_does_not_consume_the_append(self):
        self.verdict = "NOT_OBSERVED"
        self.capture_error = RuntimeError("sandbox actor down")
        self.assertEqual(self.reply(20), ("bug_unverified", None))
        self.assertEqual(self.rows("append"), [])
        self.capture_error = None
        self.assertIsNone(self.reply(21, "thẻ đã ẩn rồi")[0])

    def test_completed_append_rejects_a_second_attempt(self):
        self.verdict = "NOT_OBSERVED"
        self.assertIsNone(self.reply(20)[0])
        before = list(self.captures)
        self.assertEqual(self.reply(21, "thẻ đã ẩn lần nữa"), ("bug_unverified", None))
        self.assertEqual(self.captures, before)
        self.assertEqual(len(self.rows("append")), 1)


class UnstagedPlaceholderTextTests(unittest.TestCase):
    """User text that looks like an editor placeholder must not block a plain GitHub write."""

    def setUp(self):
        from tg_triage import editor_publish
        self.publish = editor_publish
        self.calls = []
        github = SimpleNamespace(
            create_issue=lambda issue: self.calls.append(("issue", issue.body)) or (42, "https://x/42"),
            add_comment=lambda number, body: self.calls.append(("comment", number, body)) or 7)
        self.pipeline = SimpleNamespace(github=github, editor=None)
        self.media = SimpleNamespace(staged=[])

    def test_create_without_staged_media_keeps_literal_placeholder_text(self):
        issue = SimpleNamespace(title="t", body="lỗi đăng nhập {{file:0}}", labels=())
        number, url, sent = self.publish.create(self.pipeline, self.media, issue, topic=None)
        self.assertEqual((number, url), (42, "https://x/42"))
        self.assertIs(sent, issue)
        self.assertEqual(self.calls, [("issue", "lỗi đăng nhập {{file:0}}")])

    def test_comment_without_staged_media_keeps_literal_placeholder_text(self):
        result = self.publish.comment(self.pipeline, self.media, 5, "vẫn lỗi {{file:1}}", None, None)
        self.assertEqual(result, 7)
        self.assertEqual(self.calls, [("comment", 5, "vẫn lỗi {{file:1}}")])


if __name__ == "__main__":
    unittest.main()
