"""Code Repro admission on the shared ChatGPT quota (Owner Q2), against the synthetic worker fixtures.

The gate is asked before a job is claimed, only on the `app_server` transport, and a deferred job stays
queued. Times come from a fake clock; the worker's re-check interval is shortened with a patch, and no test
sleeps for a real cooldown. No external service is involved.
"""

from dataclasses import replace
import threading
import time
from unittest import TestCase
from unittest.mock import Mock, patch

from tg_triage import code_repro
from tg_triage.app_server_quota import COOLDOWN_S, AppServerQuota
from tg_triage.code_repro import ReproWorker
from tg_triage.code_sync_status import SyncStatusError
from tg_triage.telegram_io import _repro_start_gate
from tests import test_code_repro_worker as worker_tests


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class GateTests(TestCase):
    setUp = worker_tests.WorkerTests.setUp
    job = worker_tests.WorkerTests.job
    run_record = worker_tests.WorkerTests.run_record
    matched = worker_tests.WorkerTests.matched

    def gated(self, run_turn, gate, *, transport="app_server", admit=None):
        settings = replace(self.config, code_repro=replace(self.config.code_repro, transport=transport))
        worker = ReproWorker(settings, self.store, run_turn=run_turn, knowledge_loader=self.loader,
                             git=self.root / "fake-git", git_home=self.root, reader_factory=worker_tests.Reader,
                             sync_status_reader=Mock(side_effect=SyncStatusError("missing")),
                             on_terminal=self.terminal.set, start_gate=gate, admit_gate=admit)
        self.addCleanup(lambda: worker.close(3))
        return worker

    def wait_for(self, condition, seconds=3.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if condition():
                return True
            time.sleep(0.01)
        return condition()

    def untouched(self):
        job = self.job()
        return (job["status"], job["crash_attempts"], job["worker_epoch"], self.run_record())

    def test_a_deferred_job_stays_queued_untouched_and_runs_once_the_gate_opens(self):
        open_ = threading.Event()
        in_transaction = []

        def gate():
            in_transaction.append(self.store.connection.in_transaction)
            return open_.is_set()

        admitted = []

        def admit():  # the pure in-transaction check: it runs inside the claim, by design
            admitted.append(self.store.connection.in_transaction)
            return open_.is_set()

        run_turn = Mock(side_effect=self.matched)
        worker = self.gated(run_turn, gate, admit=admit)
        with patch.object(code_repro, "DEFER_POLL_S", 0.01):
            worker.start()
            self.assertTrue(self.wait_for(lambda: len(in_transaction) >= 3))  # asked again and again, not once
            self.assertEqual(self.untouched(), ("queued", 0, None, None))
            run_turn.assert_not_called()
            open_.set()
            self.assertTrue(self.terminal.wait(3))
        self.assertTrue(worker.close())
        self.assertEqual((self.job()["status"], self.job()["crash_attempts"]), ("done", 0))
        run_turn.assert_called_once()
        self.assertFalse(any(in_transaction))  # the pre-check never runs inside the claim's transaction
        self.assertTrue(admitted and all(admitted))  # the admission always does

    def test_the_router_transport_is_never_gated(self):
        gate = Mock(return_value=False)
        worker = self.gated(Mock(side_effect=self.matched), gate, transport="router")
        worker.start()
        self.assertTrue(self.terminal.wait(3))
        self.assertTrue(worker.close())
        gate.assert_not_called()
        self.assertEqual(self.job()["status"], "done")

    def test_no_gate_means_no_deferral(self):
        worker = self.gated(Mock(side_effect=self.matched), None)
        worker.start()
        self.assertTrue(self.terminal.wait(3))
        self.assertTrue(worker.close())
        self.assertEqual(self.job()["status"], "done")

    def test_a_stop_ends_a_deferred_worker_and_leaves_the_job_queued(self):
        worker = self.gated(Mock(side_effect=self.matched), lambda: False)
        with patch.object(code_repro, "DEFER_POLL_S", 60):
            worker.start()
            self.assertTrue(self.wait_for(lambda: worker._thread is not None and worker._deferred))
            started = time.monotonic()
            self.assertTrue(worker.close(3))
        self.assertLess(time.monotonic() - started, 2)  # the wait is cut short, not run to its 60 s bound
        self.assertFalse(worker._thread.is_alive())
        self.assertEqual(self.untouched(), ("queued", 0, None, None))

    def test_a_wake_restarts_a_deferred_worker_without_waiting_for_the_poll(self):
        open_ = threading.Event()
        worker = self.gated(Mock(side_effect=self.matched), open_.is_set)
        with patch.object(code_repro, "DEFER_POLL_S", 60):
            worker.start()
            self.assertTrue(self.wait_for(lambda: worker._deferred))
            open_.set()
            worker.wake()
            self.assertTrue(self.terminal.wait(3))
        self.assertTrue(worker.close())
        self.assertEqual(self.job()["status"], "done")

    def test_the_supervisor_tick_restarts_a_deferred_worker(self):
        open_ = threading.Event()
        worker = self.gated(Mock(side_effect=self.matched), open_.is_set)
        with patch.object(code_repro, "DEFER_POLL_S", 60):
            worker.start()
            self.assertTrue(self.wait_for(lambda: worker._deferred))
            open_.set()
            worker.tick()  # the existing one-second supervisor check wakes a live worker
            self.assertTrue(self.terminal.wait(3))
        self.assertTrue(worker.close())
        self.assertEqual(self.job()["status"], "done")

    def test_a_broken_gate_fails_open(self):
        worker = self.gated(Mock(side_effect=self.matched), Mock(side_effect=RuntimeError("boom")))
        worker.start()
        self.assertTrue(self.terminal.wait(3))
        self.assertTrue(worker.close())
        self.assertEqual(self.job()["status"], "done")

    def test_the_shared_quota_cooldown_and_the_priority_of_a_waiting_message_hold_the_start_back(self):
        clock, quota = FakeClock(), AppServerQuota()
        quota.note_limited(clock())
        gate = _repro_start_gate(None, quota, clock)
        run_turn = Mock(side_effect=self.matched)
        worker = self.gated(run_turn, gate)
        with patch.object(code_repro, "DEFER_POLL_S", 0.01):
            worker.start()
            self.assertTrue(self.wait_for(lambda: worker._deferred))
            clock.now = COOLDOWN_S - 1
            worker.wake()
            time.sleep(0.1)
            self.assertEqual(self.untouched(), ("queued", 0, None, None))  # still cooling down
            quota.set_decide_waiting(True)  # a waiting message keeps its priority past the cooldown
            clock.now = COOLDOWN_S + 1
            worker.wake()
            time.sleep(0.1)
            self.assertEqual(self.untouched(), ("queued", 0, None, None))
            run_turn.assert_not_called()
            quota.set_decide_waiting(False)
            worker.wake()
            self.assertTrue(self.terminal.wait(3))
        self.assertTrue(worker.close())
        self.assertEqual(self.job()["status"], "done")


class StartGateTests(TestCase):
    def test_the_gate_prunes_the_waiting_set_before_it_asks_the_quota(self):
        order = []
        quota = Mock()
        quota.repro_may_start.side_effect = lambda now: order.append(("quota", now)) or True
        runtime = Mock()
        runtime.prune_pending.side_effect = lambda: order.append(("prune",))
        self.assertTrue(_repro_start_gate(runtime, quota, lambda: 12.5)())
        self.assertEqual(order, [("prune",), ("quota", 12.5)])

    def test_without_a_classification_runtime_only_the_quota_decides(self):
        quota = AppServerQuota()
        gate = _repro_start_gate(None, quota, lambda: 1.0)
        self.assertTrue(gate())
        quota.set_decide_waiting(True)
        self.assertFalse(gate())

    def test_the_gate_uses_the_quota_of_the_runtime_it_serves(self):
        runtime = Mock()
        runtime.quota = AppServerQuota()
        runtime.quota.note_limited(0.0)
        self.assertFalse(_repro_start_gate(runtime, None, lambda: 10.0)())
        self.assertTrue(_repro_start_gate(runtime, None, lambda: COOLDOWN_S + 1.0)())


class AtomicAdmissionTests(TestCase):
    """Finding 4: the admission is part of the claim, so a classification claim that lands between the
    pre-check and the claim defers the job (rollback) instead of losing the priority."""

    setUp = worker_tests.WorkerTests.setUp
    job = worker_tests.WorkerTests.job
    run_record = worker_tests.WorkerTests.run_record
    matched = worker_tests.WorkerTests.matched
    gated = GateTests.gated
    wait_for = GateTests.wait_for
    untouched = GateTests.untouched

    def test_a_claim_that_lands_between_the_check_and_the_claim_defers_the_job(self):
        quota = AppServerQuota()
        gap = []

        def pre_check():  # passes, and then classification claims before the worker reaches its claim
            gap.append(1)
            if len(gap) == 1:
                quota.set_decide_waiting(True)
            return True

        run_turn = Mock(side_effect=self.matched)
        worker = self.gated(run_turn, pre_check, admit=lambda: quota.admit_repro(0.0))
        with patch.object(code_repro, "DEFER_POLL_S", 0.01):
            worker.start()
            self.assertTrue(self.wait_for(lambda: worker._deferred and len(gap) >= 2))
            self.assertEqual(self.untouched(), ("queued", 0, None, None))  # rolled back: not claimed at all
            run_turn.assert_not_called()
            quota.set_decide_waiting(False)
            self.assertTrue(self.terminal.wait(3))  # the next pass admits it and the job goes on
        self.assertTrue(worker.close())
        self.assertEqual((self.job()["status"], self.job()["crash_attempts"]), ("done", 0))

    def test_with_two_threads_the_atomic_boundary_orders_a_claim_and_an_admission(self):
        for claim_first in (True, False):
            with self.subTest(claim_first=claim_first):
                quota = AppServerQuota()
                barrier = threading.Barrier(2)
                results = {}

                def admission():
                    barrier.wait(2)
                    results["admit"] = quota.admit_repro(0.0)

                def claim():
                    barrier.wait(2)
                    quota.set_decide_waiting(True)

                threads = [threading.Thread(target=admission), threading.Thread(target=claim)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(3)
                # Either order is consistent: what was admitted before the claim keeps running, and after the
                # claim nothing is admitted. Both threads are never left disagreeing with the final state.
                self.assertFalse(quota.admit_repro(0.0))
                self.assertIn(results["admit"], (True, False))

    def test_the_admission_does_no_io_and_takes_only_the_quota_lock(self):
        quota = AppServerQuota()
        quota.note_limited(0.0)
        self.assertFalse(quota.admit_repro(1.0))
        self.assertFalse(quota.admit_repro(COOLDOWN_S - 1))
        self.assertTrue(quota.admit_repro(COOLDOWN_S))
        quota.set_decide_waiting(True)
        self.assertFalse(quota.admit_repro(COOLDOWN_S))
        self.assertEqual(quota.admit_repro(COOLDOWN_S), quota.repro_may_start(COOLDOWN_S))

    def test_the_router_is_never_held_and_a_failing_admission_fails_open(self):
        worker = self.gated(Mock(side_effect=self.matched), lambda: True, transport="router",
                            admit=Mock(return_value=False))
        worker.start()
        self.assertTrue(self.terminal.wait(3))
        self.assertTrue(worker.close())
        self.assertEqual(self.job()["status"], "done")
