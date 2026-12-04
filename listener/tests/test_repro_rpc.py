import threading
import unittest

from tg_triage.repro_rpc import ReproRpcArbiter
from tg_triage.router_transport import RouterError


class ReproRpcTests(unittest.TestCase):
    def start_repro(self, arbiter):
        entered, release, stop = (threading.Event() for _ in range(3))
        errors = []

        def call():
            try:
                with arbiter.repro(stop):
                    entered.set()
                    if not release.wait(3):
                        errors.append("RPC did not finish")
            except RouterError as error:
                errors.append(error.kind)

        thread = threading.Thread(target=call, daemon=True)
        thread.start()

        def cleanup():
            stop.set()
            release.set()
            thread.join(3)
            self.assertFalse(thread.is_alive())

        self.addCleanup(cleanup)
        with arbiter._changed:
            self.assertTrue(arbiter._changed.wait_for(lambda: arbiter._waiting_since is not None, 2))
        return entered, release, stop, thread, errors

    def test_three_distinct_foreground_admissions_grant_one_nonblocking_rpc(self):
        arbiter = ReproRpcArbiter()
        arbiter.foreground_pending(True)
        entered, release, _, thread, errors = self.start_repro(arbiter)
        for _ in range(3):
            with arbiter.foreground():
                self.assertFalse(entered.is_set())
        self.assertTrue(entered.wait(2))
        with arbiter.foreground():
            self.assertTrue(thread.is_alive())
        release.set()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

    def test_aged_request_obeys_shared_cooldown_and_releases_priority_on_cancel(self):
        now = [0.0]
        arbiter = ReproRpcArbiter(clock=lambda: now[0])
        arbiter.foreground_pending(True)
        with self.assertRaises(RouterError), arbiter.foreground():
            raise RouterError("rate_limited", retry_after=60)
        entered, _, stop, thread, errors = self.start_repro(arbiter)
        now[0] = 31.0
        with arbiter.foreground():
            self.assertFalse(entered.is_set())
        now[0] = 61.0
        with arbiter.foreground():
            self.assertFalse(entered.is_set())
        stop.set()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, ["cancelled"])
        entered, release, _, thread, errors = self.start_repro(arbiter)
        now[0] = 92.0
        with arbiter.foreground():
            pass
        self.assertTrue(entered.wait(2))
        release.set()
        thread.join(2)
        self.assertEqual(errors, [])
