"""Finding 4 (GATE 0b round 1), assistant side: running -> waiting is one atomic transition, and a half-open
probe that meets the usage limit again waits the one shared 900 s, not a doubled breaker cooldown.

Fake clocks and recording fakes only; no thread sleeps.
"""
import unittest
from unittest.mock import patch

from tg_triage.app_server_quota import COOLDOWN_S, AppServerQuota
from tg_triage.assistant_loop import CircuitBreaker
from tg_triage.router_transport import RouterError
from tg_triage.telegram_io import _repro_admit_gate, _repro_start_gate
from tests import test_assistant_app_server_wiring as wiring

reply = wiring.reply
gate_busy = wiring.gate_busy


class RecordingQuota(AppServerQuota):
    """Remembers every value the extractor wrote to the shared priority flag, in order."""

    def __init__(self):
        super().__init__()
        self.writes = []

    def set_decide_waiting(self, waiting):
        self.writes.append(bool(waiting))
        super().set_decide_waiting(waiting)


class Limited(wiring.Binder):
    """A chat that meets the server's usage limit the way the real adapter reports it: it notes the shared quota."""

    def __init__(self, quota, clock, *script):
        super().__init__(*script)
        self.quota, self.clock = quota, clock

    def chat(self, model, messages, **options):
        item = self.script[0]
        if isinstance(item, RouterError) and item.kind == "rate_limited":
            self.quota.note_limited(self.clock())
        return super().chat(model, messages, **options)


class AtomicTransitionTests(wiring.Base):
    def setUp(self):
        super().setUp()
        self.quota = RecordingQuota()

    def test_running_becomes_waiting_without_a_gap_on_a_first_gate_busy_or_rate_limit(self):
        for label, error in (("gate_busy", gate_busy()), ("rate_limited", RouterError("rate_limited"))):
            with self.subTest(label):
                self.setUp()
                runtime = self.runtime(wiring.Binder(error))
                self.decide(runtime, self.job())
                self.assertTrue(self.quota.writes)
                self.assertNotIn(False, self.quota.writes)  # never a moment with neither claim
                self.assertTrue(self.quota.decide_waiting)

    def test_a_finished_turn_ends_its_claim_once_and_a_crash_does_not_leave_it_open(self):
        runtime = self.runtime(wiring.Binder(reply()))
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(self.quota.writes, [True, False])  # running, then released
        self.assertFalse(self.quota.decide_waiting)
        # An exception inside the turn: the `finally` releases the claim.
        broken = self.runtime(wiring.Binder(reply(43)))
        with patch("tg_triage.assistant.run_turn", side_effect=RuntimeError("boom")),              self.assertRaises(RuntimeError):
            self.decide(broken, self.job(43))
        self.assertFalse(self.quota.decide_waiting)
        self.assertEqual(broken._app_running, set())


class HalfOpenRateLimitTests(wiring.Base):
    def test_the_breaker_unit_opens_for_the_shared_900_seconds_in_every_state(self):
        now = [0.0]
        breaker = CircuitBreaker("app_server", clock=lambda: now[0])
        breaker.record_failure("rate_limited")
        now[0] = 900
        self.assertEqual(breaker.state, "half_open")
        self.assertTrue(breaker.allow())
        breaker.record_failure("rate_limited")  # the probe meets the limit again
        self.assertEqual(breaker.state, "open")
        now[0] = 900 + 899
        self.assertEqual(breaker.state, "open")
        now[0] = 900 + 900
        self.assertEqual(breaker.state, "half_open")  # not 1800 s later
        # Other failures keep the doubling of a failed probe.
        breaker.record_failure("transient")
        self.assertEqual(breaker.state, "open")
        now[0] += 1799
        self.assertEqual(breaker.state, "open")
        now[0] += 1
        self.assertEqual(breaker.state, "half_open")

    def test_a_limited_probe_frees_classification_and_code_repro_at_the_same_moment(self):
        quota = AppServerQuota()
        binder = Limited(quota, lambda: self.clock(), RouterError("rate_limited"), RouterError("rate_limited"),
                         reply())
        self.quota = quota
        runtime = self.runtime(binder)
        start, admit = _repro_start_gate(runtime, quota, runtime.clock), _repro_admit_gate(runtime, quota, runtime.clock)
        job = self.job()
        self.assertEqual(self.decide(runtime, job)[2], "infra")  # t = 0: the limit
        self.assertFalse(start())
        self.clock.advance(COOLDOWN_S)  # the cooldown is over and so is the breaker: the probe goes out
        self.assertEqual(self.decide(runtime, job)[2], "infra")  # ... and meets the limit again
        self.assertEqual(len(binder.calls), 2)
        self.assertEqual(runtime.breakers["app_server"].state, "open")
        self.clock.advance(COOLDOWN_S - 1)  # t = 1799: both are still waiting
        self.assertEqual(self.decide(runtime, job)[2], "infra")
        self.assertEqual(len(binder.calls), 2)  # nothing was sent
        self.assertFalse(start())
        self.assertFalse(admit())
        self.clock.advance(1)  # t = 1800: the quota is free and so is the breaker (a doubled one would not be)
        self.assertFalse(quota.blocked(runtime.clock()))
        self.assertEqual(runtime.breakers["app_server"].state, "half_open")
        self.assertFalse(start())  # classification's claim still goes first
        self.assertEqual(self.decide(runtime, job)[2], "done")
        self.assertTrue(start())  # then Code Repro continues, and no claim outlives the message
        self.assertTrue(admit())
        self.assertFalse(quota.decide_waiting)


if __name__ == "__main__":
    unittest.main()
