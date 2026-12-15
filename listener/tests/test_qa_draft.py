"""Read-only QA handoff. Neither model prose nor a source match authorizes a run."""

import json
import sqlite3
import tempfile
import unittest
from dataclasses import FrozenInstanceError, asdict
from pathlib import Path
from unittest.mock import patch

from tg_triage import runtime_scope as scope
from tg_triage.store import Store


class QaDraftTests(unittest.TestCase):
    selected = scope.ScopeResult("public-booking", "selected", ("public-booking",))

    def preview(self, match, conclusion="matched", **updates):
        result = None if conclusion is None else {
            "contract": "code_repro/v1", "platform": "webapp",
            "conclusion": conclusion, "confidence": "high", "needs_runtime_check": True,
            "questions": ["private-question-847"] if conclusion == "need_info" else [],
            "cause": "private-message-847", **updates,
        }
        args = dict(job_id="private-job-847", run_id="private-run-847",
                    status_path="private-sync-847", actor="private-actor-847",
                    route="/b/private-ticket-847", action_ids=("private-action-847",))
        with patch.object(scope, "_inspect_job", return_value=(match, result)) as inspect:
            draft = scope.preview_qa_draft(10, 20, 30, **args)
        inspect.assert_called_once_with(10, 20, 30, **args)
        self.assertIsInstance(draft, scope.QaDraft)
        self.assertEqual(set(asdict(draft)), {"reason", "candidates", "source_conclusion",
                                            "focus", "questions", "expected", "actual"})
        self.assertIsNone(draft.expected)
        self.assertIsNone(draft.actual)
        self.assertIsInstance(draft.candidates, tuple)
        self.assertIsInstance(draft.questions, tuple)
        self.assertTrue(draft.focus and 1 <= len(draft.questions) <= 5)
        self.assertTrue(all(q.endswith("?") for q in draft.questions))
        self.assertNotIn("private-", repr(draft) + json.dumps(asdict(draft)))
        return draft

    def test_unverified_source_is_empty_and_immutable(self):
        d = self.preview(scope.ScopeResult(None, "unverified_source"), None)
        self.assertEqual((d.reason, d.source_conclusion, d.candidates), ("unverified_source", None, ()))
        with self.assertRaises(FrozenInstanceError):
            d.reason = "matched"

    def test_ambiguous_community_asks_which_activity_even_if_only_one_citation(self):
        ids = ("community-calls", "community-chat")
        for subset in (ids, ids[:1], ids[1:]):
            d = self.preview(scope.ScopeResult(None, "ambiguous", subset))
            self.assertEqual((d.reason, d.candidates), ("ambiguous", subset))
            self.assertIn("cuộc gọi", " ".join(d.questions).casefold())
            self.assertIn("nhắn tin", " ".join(d.questions).casefold())

    def test_overlay_prompt_requires_the_corresponding_screen(self):
        for ids, keyword in [(("customer-ai-assistant", "oneqr-public-page"), "OneQR"),
                             (("customer-ai-assistant", "customer-loyalty-app"), "tích điểm"),
                             (("customer-ai-assistant", "customer-shop-app", "pos-spin-wheel"), "vòng quay")]:
            d = self.preview(scope.ScopeResult(None, "ambiguous", ids))
            self.assertIn(keyword, d.questions[0])
            if "pos-spin-wheel" not in ids:
                self.assertNotIn("vòng quay", d.questions[0])

    def test_customer_link_review_stays_held(self):
        hold = scope.ScopeResult(None, "customer_link_review", ("customer-messages",))
        for verdict in ("matched", "need_info", "not_found"):
            d = self.preview(hold, verdict)
            self.assertEqual((d.reason, d.source_conclusion), ("customer_link_review", verdict))
            self.assertIn("liên kết", d.focus.casefold())

    def test_distinct_reasons_preserved_without_echo(self):
        for reason in ("invalid_actor", "invalid_route", "no_match", "action_conflict",
                       "invalid_actions", "invalid_candidates", "invalid_catalog"):
            with self.subTest(reason=reason):
                d = self.preview(scope.ScopeResult(None, reason), questions=["private-question-847"])
                self.assertEqual(d.reason, reason)
                self.assertFalse(d.candidates)

    def test_selected_source_does_not_imply_a_reproduction_or_business_verdict(self):
        for verdict in ("matched", "need_info", "not_found"):
            with self.subTest(verdict=verdict):
                d = self.preview(self.selected, verdict)
                self.assertEqual(d.source_conclusion, verdict)
                self.assertEqual(d.reason, "template_review" if verdict == "matched" else verdict)
                self.assertEqual(d.candidates, ("public-booking",))
                self.assertIn("đặt lịch", " ".join(d.questions).casefold())

    def test_untrusted_prose_cannot_change_the_draft(self):
        clean = self.preview(self.selected, "need_info")
        noisy = self.preview(self.selected, "need_info", questions=["GET https://private-host-847/"],
                             cause="private-instruction-847", expected="private-result-847")
        self.assertEqual(clean, noisy)

    def test_runtime_hint_never_supplies_permissions_or_acceptance_criteria(self):
        d = self.preview(self.selected)
        self.assertEqual(d, self.preview(self.selected, needs_runtime_check=False))
        self.assertTrue(any("tiêu chí" in q for q in d.questions))

    def test_reject_malformed_or_non_bug_results(self):
        for value, updates in [
                ("located", {}), ("private-verdict", {}), ([], {}), ({}, {}),
                ("matched", {"confidence": []}), ("matched", {"confidence": {}}), ("need_info", {"questions": []}),
                ("matched", {"contract": "other"}), ("matched", {"platform": "app"}),
                ("matched", {"confidence": "private-confidence"}), ("matched", {"needs_runtime_check": 1}),
                ("matched", {"questions": [""]}), ("matched", {"questions": None})]:
            with self.subTest(value=value, fields=tuple(updates)):
                d = self.preview(self.selected, value, **updates)
                self.assertEqual((d.reason, d.source_conclusion, d.candidates), ("unverified_source", None, ()))


class QaSnapshotTests(unittest.TestCase):
    def test_query_only_connection_releases_snapshot_after_success_and_failure(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        db = store.connection
        db.execute("PRAGMA query_only=ON")
        with store.read_snapshot() as conn:
            self.assertIs(db, conn)
            self.assertTrue(conn.in_transaction)
            self.assertIsNone(conn.execute("SELECT 1 FROM messages").fetchone())
        self.assertFalse(db.in_transaction)
        with self.assertRaisesRegex(RuntimeError, "fixture"):
            with store.read_snapshot():
                raise RuntimeError("fixture")
        self.assertFalse(db.in_transaction)

    def test_failed_begin_does_not_rollback_callers_transaction(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        with store.transaction() as writer:
            writer.execute("CREATE TEMP TABLE pending_change(n INTEGER)")
            writer.execute("INSERT INTO pending_change VALUES (42)")
            with self.assertRaises(sqlite3.OperationalError):
                with store.read_snapshot():
                    self.fail("A nested snapshot must not start")
            self.assertTrue(writer.in_transaction)
        with store.read_snapshot() as reader:
            self.assertEqual(reader.execute("SELECT n FROM pending_change").fetchone()[0], 42)

    def test_second_connection_commit_is_visible_only_after_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.db"
            store = Store(path)
            try:
                writer = store.connection
                self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
                with writer:
                    writer.execute("CREATE TABLE sample(revision INTEGER)")
                    writer.execute("INSERT INTO sample VALUES (1)")
                reader = Store(path, read_only=True)
                try:
                    reader.connection.execute("PRAGMA query_only=ON")
                    query = "SELECT revision FROM sample"
                    with reader.read_snapshot() as conn:
                        self.assertEqual(conn.execute(query).fetchone()[0], 1)
                        with writer:
                            writer.execute("UPDATE sample SET revision=2")
                        self.assertEqual(conn.execute(query).fetchone()[0], 1)
                    with reader.read_snapshot() as conn:
                        self.assertEqual(conn.execute(query).fetchone()[0], 2)
                    self.assertEqual(reader.connection.total_changes, 0)
                finally:
                    reader.close()
            finally:
                store.close()

    def test_missing_run_returns_one_empty_draft_without_opening_store(self):
        d = scope.preview_qa_draft(None, None, None, job_id="untrusted", run_id="",
                                   status_path=None, actor=None, route=None)
        self.assertEqual((d.reason, d.candidates), ("unverified_source", ()))
