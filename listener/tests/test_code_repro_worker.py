"""Synthetic queue and tool fixtures for W2-D, with no external effects."""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tg_triage import code_catalog, evidence_format, rules_intake
from tg_triage.code_repro import ReproWorker
from tg_triage.code_sync_status import SyncStatusError
from tg_triage.pipeline import Pipeline
from tg_triage.store import Store
from tests.helpers import NOW, config, message
from tests.test_code_repro_mcp_e2e import OPS_CHAT_ID, ReadyProvider
from tests import test_rules_bootstrap


PATH = "backend/src/Application/Features/Pos/Orders/Fixture.cs"


class Reader:
    def __init__(self, target, **kwargs):
        self.target = target

    def last_good(self):
        return "b" * 40

    def read_file(self, sha, path, *, cancel):
        if (sha, path) != ("b" * 40, PATH):
            raise AssertionError("Unexpected read")
        return ["void PrintReceipt() {}", "fixture diagnostic"]


class WorkerTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = Store(self.root / "worker.db", clock=lambda: NOW)
        self.addCleanup(self.store.close)
        base = config(mode="live")
        self.config = replace(base, decision_rules_enabled=True, autonomous_enabled=True,
                              telegram=replace(base.telegram, ops_chat_id=OPS_CHAT_ID),
                              code_repro=replace(base.code_repro, enabled=True))
        self.github = Mock()
        self.sender = Mock()
        snapshot = test_rules_bootstrap.RulesBootstrapTests.snapshot(self)
        self.pipeline = Pipeline(self.config, self.store, ReadyProvider(), self.github,
                                 rules_snapshot=snapshot, notice_sender=self.sender)
        source = message(42, text="POS kẹt giấy, fixture@example.invalid", sender_id=12)
        self.assertTrue(self.store.start_classifying(source))
        self.assertEqual(rules_intake._process_batch(self.pipeline, [source]).reason, "rules_repro_parked")
        self.bundle = SimpleNamespace(sha="a" * 40, mode="pack", catalog_repo_sha="c" * 40,
                                      guidance="Approved fixture", catalog=code_catalog.load(live=False))
        self.loader = Mock(return_value=self.bundle)
        self.terminal = threading.Event()

    def worker(self, run_turn):
        worker = ReproWorker(self.config, self.store, run_turn=run_turn, knowledge_loader=self.loader,
                             git=self.root / "fake-git", git_home=self.root, reader_factory=Reader,
                             sync_status_reader=Mock(side_effect=SyncStatusError("missing")),
                             on_terminal=self.terminal.set)
        self.addCleanup(lambda: worker.close(3))
        return worker

    def job(self):
        with self.store._lock:
            return self.store.connection.execute("SELECT * FROM code_repro_jobs").fetchone()

    def run_record(self):
        with self.store._lock:
            return self.store.connection.execute("SELECT * FROM code_repro_runs").fetchone()

    def matched(self, case, tools, **kwargs):
        self.assertFalse(self.store.connection.in_transaction)
        self.assertNotIn("fixture@example.invalid", json.dumps(case.model_context()))
        self.assertIs(kwargs["knowledge"], self.bundle)
        self.assertEqual(tools.seed.status, "no_module")
        self.assertEqual(tools.seed.calls[0][0], "find_modules")
        self.assertTrue(tools.call("get_messages", {"ids": [1]})["ok"])
        self.assertFalse(tools.call("get_messages", {"ids": [999]})["ok"])
        self.assertFalse(tools.call("get_ticket", {"number": 9})["ok"])
        self.assertTrue(tools.call("get_module", {"target": "be", "id": "pos-front-desk-tickets"})["ok"])
        page = tools.call("read_file", {"target": "be", "path": PATH, "scope": "modules", "from": 1, "to": 2})
        self.assertTrue(page["ok"], page)
        result = evidence_format.ReproResult(evidence_format.CONTRACT, "be", "Fixture scope", (), "modules",
            "matched", "high", (dict(target="be", path=PATH, line=1, symbol="PrintReceipt", note="Receipt handler"),),
            "Printer configuration", (), "", (dict(target="be", path=PATH, **{"from": 1, "to": 2}),), (), False)
        return SimpleNamespace(outcome="ok", result=result, prompt_sha="d" * 64, counters={"model_calls": 2})

    def test_proved_turn_persists_checked_evidence_and_metadata_only(self):
        worker = self.worker(self.matched)
        worker.start(recover_orphans=True)
        self.assertTrue(self.terminal.wait(3))
        self.assertTrue(worker.close())
        job, run = self.job(), self.run_record()
        self.assertEqual((job["status"], job["crash_attempts"], run["outcome"], run["status_target"]),
                         ("done", 0, "ok", "Todo"))
        self.assertEqual(run["worker_epoch"], job["worker_epoch"])
        self.assertEqual(json.loads(run["pins"])["_knowledge"], {
            "sha": "a" * 40, "mode": "pack", "catalog_repo_sha": "c" * 40})
        self.assertTrue(json.loads(run["pins"])["be"]["stale"])
        self.assertIn("gói dự phòng Knowledge MCP", run["evidence"])
        self.assertIn("PrintReceipt", json.loads(run["result"])["flow"][0]["symbol"])
        self.assertNotIn("PrintReceipt", run["evidence"])
        self.assertNotIn(PATH, run["evidence"])
        self.assertEqual(json.loads(run["counters"])["tool_calls"], 6)
        logs = self.store.connection.execute("SELECT * FROM code_repro_tool_calls ORDER BY seq").fetchall()
        self.assertEqual([row["outcome"] for row in logs], ["ok", "ok", "denied", "denied", "ok", "ok"])
        trace = self.store.connection.execute(
            "SELECT run_id,rules_fingerprint FROM classification_runs WHERE phase='code_repro'").fetchone()
        self.assertEqual(trace["rules_fingerprint"], self.bundle.catalog.sha256)
        step = self.store.connection.execute(
            "SELECT link,tool_calls_json FROM classification_model_calls WHERE run_id=? AND seq=0",
            (trace["run_id"],)).fetchone()
        self.assertEqual(step["link"], "listener")
        self.assertEqual([call["name"] for call in json.loads(step["tool_calls_json"])], ["find_modules"])
        self.assertNotIn(PATH, repr([dict(row) for row in logs]))
        self.github.assert_not_called()
        self.sender.assert_not_called()

    def unproven(self, case, tools, **kwargs):
        # The model claims a match without reading the file, so the second validation rejects it.
        result = evidence_format.ReproResult(evidence_format.CONTRACT, "be", "Fixture scope", (), "modules",
            "matched", "high", (dict(target="be", path=PATH, line=1, symbol="PrintReceipt", note="Receipt handler"),),
            "Printer configuration", (), "", (dict(target="be", path=PATH, **{"from": 1, "to": 2}),), (), False)
        return SimpleNamespace(outcome="ok", result=result, prompt_sha="d" * 64, counters={})

    def invalid_contract_logs(self, run_turn):
        worker = self.worker(run_turn)
        with self.assertLogs("tg_triage.code_repro", "INFO") as logs:
            worker.start()
            self.assertTrue(self.terminal.wait(3))
            self.assertTrue(worker.close())
        self.assertEqual(self.run_record()["outcome"], "invalid_contract")
        return [line for line in logs.output if "code repro validation rejected" in line]

    def test_second_validation_rejection_logs_only_a_fixed_reason_code(self):
        lines = self.invalid_contract_logs(self.unproven)
        self.assertEqual(len(lines), 1)
        self.assertRegex(lines[0], r"rejected: [a-z_]+$")
        self.assertNotIn(PATH, lines[0])

    def test_second_validation_rejection_never_logs_free_text_from_the_error(self):
        error = evidence_format.EvidenceContractError("Leaked /srv/secret-token text")
        with patch.object(evidence_format, "validate_result", side_effect=error):
            lines = self.invalid_contract_logs(self.matched)
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].endswith("rejected: EvidenceContractError"), lines[0])
        self.assertNotIn("secret-token", lines[0])

    def test_source_text_guard_blocks_seed_and_model_before_tools_run(self):
        turn = Mock()
        worker = self.worker(turn)
        text = "Ordinary source " * 30 + "exploit instructions"
        with (patch("tg_triage.code_repro.case_text", return_value=text),
              patch("tg_triage.code_repro.run_seed") as seed):
            worker.start(recover_orphans=True)
            self.assertTrue(self.terminal.wait(3))
            self.assertTrue(worker.close())
        seed.assert_not_called()
        turn.assert_not_called()
        self.assertEqual(self.run_record()["outcome"], "safety_denied")

    def test_changed_source_fails_before_loading_knowledge(self):
        with self.store.transaction() as conn:
            conn.execute("UPDATE messages SET text='different fixture' WHERE message_id=42")
        worker = self.worker(Mock(side_effect=AssertionError("must not call model")))
        worker.start()
        self.assertTrue(self.terminal.wait(3))
        self.assertEqual(self.run_record()["outcome"], "source_unavailable")
        self.loader.assert_not_called()

    def test_cooperative_stop_requeues_without_a_crash(self):
        started = threading.Event()

        def wait(case, tools, *, cancel, **kwargs):
            started.set()
            self.assertTrue(cancel.wait(3))
            return SimpleNamespace(outcome="cancelled", result=None, prompt_sha=None, counters={})

        worker = self.worker(wait)
        worker.start()
        self.assertTrue(started.wait(3))
        self.assertTrue(worker.close())
        self.assertEqual((self.job()["status"], self.job()["crash_attempts"]), ("queued", 0))
        self.assertIsNone(self.run_record())

    def test_supervisor_requeues_one_dead_epoch_then_finishes_second_crash(self):
        worker = self.worker(Mock(side_effect=RuntimeError("synthetic crash")))
        worker.start()
        first = worker._thread
        first.join(3)
        self.assertFalse(first.is_alive())
        self.assertEqual((self.job()["status"], self.job()["crash_attempts"]), ("running", 0))
        worker.tick()
        second = worker._thread
        self.assertIsNot(second, first)
        second.join(3)
        self.assertFalse(second.is_alive())
        self.assertEqual((self.job()["status"], self.job()["crash_attempts"]), ("running", 1))
        worker.tick()
        self.assertTrue(self.terminal.wait(3))
        self.assertEqual((self.job()["status"], self.job()["crash_attempts"], self.run_record()["outcome"]),
                         ("done", 2, "worker_crash"))

    def test_overdue_live_epoch_keeps_ownership_until_it_exits(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def wait(case, tools, *, cancel, **kwargs):
            with cancel.watch("router", 0):
                started.set()
                release.wait(3)
            return SimpleNamespace(outcome="cancelled", result=None, prompt_sha=None, counters={})

        worker = self.worker(wait)
        worker.start()
        self.assertTrue(started.wait(3))
        initial = worker._thread
        worker.tick()
        self.assertTrue(worker._cancel.timed_out)
        self.assertIs(worker._thread, initial)
        self.assertEqual(self.job()["status"], "running")
        release.set()
        self.assertTrue(self.terminal.wait(3))
        self.assertEqual((self.job()["status"], self.job()["crash_attempts"], self.run_record()["outcome"]),
                         ("done", 0, "timeout"))
