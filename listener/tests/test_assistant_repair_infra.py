"""Finding 1 (GATE 0b round 2): an infrastructure failure of the repair call decides the turn.

The first reply was rejected (schema or guard); the one repair then meets auth, unsupported, rate_limited, gate_busy
or `other`. The outcome is WAIT_INFRA without spending an attempt, the earlier rejection stays in the per-call
capture rows only, and only the shared quota and the busy gate keep the Q2 priority. `model_refused` still ends the
turn as one failed attempt, and no other provider is tried after it.

Scripted fake relay or scripted binder -> real adapter/extractor. Nothing leaves the machine.
"""
import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from tg_triage.router_transport import RouterError
from tests import test_assistant_app_server_modes as modes
from tests import test_assistant_app_server_wiring as wiring

reply = wiring.reply


def unproven():
    return replace(reply(state="APPEND", rule="R6", target=dict(number=17, basis="search"), relation="duplicate"))


def flagged(kind, **flags):
    error = RouterError(kind)
    for name, value in flags.items():
        setattr(error, name, value)
    return error


# (label, relay `info` for the repair turn or None, binder error or None, expected last error class, keeps Q2)
FAILURES = (
    ("rate_limited", "usageLimitExceeded", None, "rate_limited", True),
    ("auth", "unauthorized", None, "auth", False),
    ("unsupported", "modelNotFound", None, "unsupported", False),
    ("other", "other", None, "other", False),
    ("gate_busy", None, flagged("transient", gate_busy=True), "gate_busy", True),
    # The backend itself failed (a timeout or an I/O error of the transport) while the repair still had budget.
    ("transient", "serverOverloaded", None, "transient", False),
    ("transient_io", None, flagged("transient"), "transient", False),
)


class RepairInfra(modes.Relay):
    FIRST = {"schema": lambda: modes.step("this is not an object"), "guard": lambda: modes.step(unproven().content)}

    def run_case(self, first, info, error):
        if error is None:
            bind = self.relay(self.FIRST[first](), modes.failed(info))
        else:
            first_reply = (replace(reply(), content="not json at all") if first == "schema"
                           else unproven())
            bind = wiring.Binder(first_reply, error)
        runtime = self.runtime(bind)
        job = self.job()
        job["guard_ctx"] = replace(job["guard_ctx"], tool_targets={17: "open"})
        with patch("tg_triage.router_transport.deepseek_chat", side_effect=AssertionError("another provider")):
            result = self.decide(runtime, job)
        return runtime, job, result

    def calls(self):
        return [row["error_class"] for row in self.rows("classification_model_calls")]


class InfrastructureAfterARepair(RepairInfra):
    def test_the_last_infrastructure_failure_decides_wait_infra_after_schema_or_guard(self):
        for first in ("schema", "guard"):
            for label, info, error, klass, keeps in FAILURES:
                with self.subTest(first=first, failure=label):
                    self.setUp()
                    runtime, job, result = self.run_case(first, info, error)
                    self.assertEqual(result, (None, 1, "infra"))
                    self.assertEqual((self.attempt_failures(runtime, job), runtime.attempts.status(job["fingerprint"])),
                                     (0, "WAIT_INFRA"))  # not RETRY, not DONE
                    row, = self.rows()
                    self.assertEqual((row["error_class"], row["final_state"]), (klass, "HOLD"))
                    self.assertNotEqual(row["decision_rule"], "guard_target")  # the old guard result is not returned
                    # The earlier rejection is kept in the per-call rows as a fixed code.
                    self.assertEqual(self.calls(), ["schema" if first == "schema" else "guard_target", klass])

    def test_only_the_shared_quota_and_the_busy_gate_keep_the_code_repro_priority(self):
        for label, info, error, klass, keeps in FAILURES:
            with self.subTest(failure=label):
                self.setUp()
                self.run_case("schema", info, error)
                self.assertEqual(self.quota.decide_waiting, keeps)

    def test_the_breakers_follow_each_kind_and_the_first_rejection_is_not_counted_alone(self):
        for label, info, error, klass, keeps in FAILURES:
            with self.subTest(failure=label):
                self.setUp()
                runtime, job, _ = self.run_case("schema", info, error)
                breaker = runtime.breakers["app_server"]
                recorded = len(breaker._failures)
                if label == "auth":
                    self.assertEqual(breaker.state, "open")  # a real link problem: 3600 s
                elif label == "unsupported":
                    self.assertEqual(breaker.state, "open")
                elif label == "rate_limited":
                    self.assertEqual(breaker.state, "open")  # the shared 900 s
                elif label.startswith("transient"):  # one backend failure: counted, below the opening threshold
                    self.assertEqual((breaker.state, recorded), ("closed", 1))
                else:  # gate_busy and `other` say nothing about the link
                    self.assertEqual((breaker.state, recorded), ("closed", 0))

    def test_one_repair_only_and_no_other_provider_is_tried(self):
        for label, info, error, klass, keeps in FAILURES:
            with self.subTest(failure=label):
                self.setUp()
                runtime = self.runtime(self.relay(modes.step("this is not an object"), modes.failed(info or "other")))
                if error is not None:
                    continue
                self.decide(runtime, self.job())
                self.assertEqual(self.turns(), 2)  # the answer and its single repair

    def test_an_upstream_transient_after_a_tool_step_still_waits_for_infra(self):
        step = replace(reply(), content="", tool_calls=(wiring.decide_tests.ToolCall(
            "c1", "get_messages", json.dumps({"ids": [42]})),), finish_reason="tool_calls")
        runtime = self.runtime(wiring.Binder(step, flagged("transient")))
        job = self.job()
        self.assertEqual(self.decide(runtime, job)[2], "infra")
        self.assertEqual(self.attempt_failures(runtime, job), 0)

    def test_a_transient_after_the_hosts_own_budget_ran_out_keeps_turn_budget_semantics(self):
        class Slow(wiring.Binder):
            def chat(binder, model, messages, **options):
                if len(binder.calls) == 1:  # the repair call: the turn budget is gone when the transport fails
                    self.clock.advance(10 ** 6)
                return super().chat(model, messages, **options)

        for host_deadline, outcome, state, spent, error in (
                (False, "infra", "WAIT_INFRA", 0, "transient"),
                (True, "model_error", "RETRY", 1, "turn_budget_exhausted")):
            with self.subTest(host_deadline=host_deadline):
                self.setUp()
                runtime = self.runtime(Slow(unproven(), flagged("transient", host_deadline=host_deadline)))
                job = self.job()
                job["guard_ctx"] = replace(job["guard_ctx"], tool_targets={17: "open"})
                self.assertEqual(self.decide(runtime, job)[2], outcome)
                self.assertEqual(self.attempt_failures(runtime, job), spent)
                self.assertEqual(runtime.attempts.status(job["fingerprint"]), state)
                self.assertEqual(self.calls(), ["guard_target", error])
                self.assertEqual(self.rows()[0]["error_class"], error)

    def test_a_failed_deepseek_fallback_keeps_wait_infra_and_the_shared_quota_claim(self):
        for first in ("schema", "guard"):
            with self.subTest(first=first):
                self.setUp()
                bind = self.relay(self.FIRST[first](), modes.failed("usageLimitExceeded"))
                runtime = self.runtime(bind, hosted=True)
                job = self.job()
                job["guard_ctx"] = replace(job["guard_ctx"], tool_targets={17: "open"})
                def denied(*args, on_request_sent, **kwargs):
                    on_request_sent()
                    raise RouterError("auth")

                with patch("tg_triage.assistant_extractor.read_key", return_value="synthetic"), \
                     patch("tg_triage.router_transport.deepseek_chat", side_effect=denied) as fallback:
                    self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
                fallback.assert_called_once()
                self.assertEqual(runtime.attempts.status(job["fingerprint"]), "WAIT_INFRA")
                self.assertEqual(self.attempt_failures(runtime, job), 0)
                self.assertTrue(self.quota.decide_waiting)
                self.assertEqual(self.calls(), [first if first == "schema" else "guard_target", "rate_limited", "auth"])

    def test_the_previous_providers_guard_cannot_replace_the_fallbacks_schema_failure(self):
        runtime = self.runtime(self.relay(self.FIRST["guard"](), modes.failed("usageLimitExceeded")), hosted=True)
        job = self.job()
        job["guard_ctx"] = replace(job["guard_ctx"], tool_targets={17: "open"})
        with patch("tg_triage.assistant_extractor.read_key", return_value="synthetic"), \
             patch("tg_triage.router_transport.deepseek_chat", return_value=replace(reply(), content="not JSON")):
            self.assertEqual(self.decide(runtime, job)[2], "model_error")
        self.assertEqual(runtime.attempts.status(job["fingerprint"]), "RETRY")
        self.assertEqual(self.attempt_failures(runtime, job), 1)
        self.assertFalse(self.quota.decide_waiting)
        self.assertEqual(self.calls(), ["guard_target", "rate_limited", "schema", "schema"])

    def test_a_refusal_after_the_rejection_is_still_one_failed_attempt(self):
        for first in ("schema", "guard"):
            with self.subTest(first=first):
                self.setUp()
                runtime, job, result = self.run_case(first, "cyberPolicy", None)
                self.assertEqual(result, (None, 1, "model_error"))
                self.assertEqual((self.attempt_failures(runtime, job), runtime.attempts.status(job["fingerprint"])),
                                 (1, "RETRY"))
                self.assertEqual(self.calls()[-1], "model_refused")

    def test_a_failure_before_any_rejection_and_a_second_bad_answer_keep_their_old_result(self):
        runtime = self.runtime(self.relay(modes.step("not an object"), modes.step("still not an object")))
        job = self.job()
        self.assertEqual(self.decide(runtime, job)[2], "model_error")
        self.assertEqual(self.attempt_failures(runtime, job), 1)
        self.setUp()
        runtime = self.runtime(self.relay(modes.failed("usageLimitExceeded")))
        job = self.job()
        self.assertEqual(self.decide(runtime, job)[2], "infra")
        self.assertEqual(self.attempt_failures(runtime, job), 0)


if __name__ == "__main__":
    unittest.main()
