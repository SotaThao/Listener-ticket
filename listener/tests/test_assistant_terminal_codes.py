"""Finding 3 (GATE 0b round 1): `model_refused` and `other` that arrive after a schema or guard repair
decide the outcome of the turn. The earlier diagnosis stays only in the filtered per-call capture rows.

Scripted fake relay -> real adapter -> real extractor; nothing leaves the machine.
"""
import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from tests import test_assistant_app_server_modes as modes
from tests import test_assistant_app_server_wiring as wiring

reply = wiring.reply


def unproven():
    """A decision the host can repair once: an APPEND target nobody proved this turn."""
    return replace(reply(state="APPEND", rule="R6", target=dict(number=17, basis="search"), relation="duplicate"))


class TerminalCodes(modes.Relay):
    FIRST = {
        "schema": lambda: modes.step("this is not an object"),
        "guard": lambda: modes.step(unproven().content),
    }

    def run_case(self, first, info, *, hosted=True):
        runtime = self.runtime(self.relay(self.FIRST[first](), modes.failed(info)), hosted=hosted)
        job = self.job()
        # A guard repair needs the unproven number to be a claimed target of this run only.
        job["guard_ctx"] = replace(job["guard_ctx"], tool_targets={17: "open"})
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.router_transport.deepseek_chat", side_effect=AssertionError("another provider")):
            result = self.decide(runtime, job)
        return runtime, job, result

    def calls(self):
        return [row["error_class"] for row in self.rows("classification_model_calls")]


class AfterARepairTests(TerminalCodes):
    def test_other_after_a_schema_or_guard_problem_is_infrastructure_and_spends_nothing(self):
        for first in ("schema", "guard"):
            for form, info in (("string", "other"), ("object", {"other": {}})):
                with self.subTest(first=first, form=form):
                    self.setUp()
                    runtime, job, result = self.run_case(first, info)
                    self.assertEqual(result, (None, 1, "infra"))
                    self.assertEqual((self.attempt_failures(runtime, job), runtime.attempts.status(job["fingerprint"])),
                                     (0, "WAIT_INFRA"))
                    row, = self.rows()
                    self.assertEqual((row["error_class"], row["final_state"]), ("other", "HOLD"))
                    self.assertNotEqual(row["decision_rule"], "guard_target")  # never turned into a guard
                    breaker = runtime.breakers["app_server"]
                    self.assertEqual((breaker.state, len(breaker._failures)), ("closed", 0))
                    self.assertNotIn("app_server", runtime._why_open)
                    self.assertFalse(self.quota.decide_waiting)
                    self.assertEqual(self.turns(), 2)  # the first answer and the repair: nothing after `other`
                    # The earlier diagnosis is kept, as fixed codes, in the per-call rows only.
                    self.assertEqual(self.calls(), ["schema" if first == "schema" else "guard_target", "other"])

    def test_a_refusal_after_a_schema_or_guard_problem_is_one_failed_attempt(self):
        for first in ("schema", "guard"):
            for form, info in (("string", "cyberPolicy"), ("object", {"misalignmentPolicyViolation": {}})):
                with self.subTest(first=first, form=form):
                    self.setUp()
                    runtime, job, result = self.run_case(first, info)
                    self.assertEqual(result, (None, 1, "model_error"))
                    self.assertEqual((self.attempt_failures(runtime, job), runtime.attempts.status(job["fingerprint"])),
                                     (1, "RETRY"))  # not DONE, which a guard result would have meant
                    row, = self.rows()
                    self.assertEqual((row["error_class"], row["final_state"]), ("model_refused", "HOLD"))
                    breaker = runtime.breakers["app_server"]
                    self.assertEqual((breaker.state, len(breaker._failures)), ("closed", 0))
                    self.assertEqual(self.turns(), 2)
                    self.assertEqual(self.calls()[-1], "model_refused")
                    self.assertNotIn(modes.SENTINEL, json.dumps(self.rows("classification_model_calls")))

    def test_the_usage_rows_name_each_outcome_once(self):
        self.run_case("schema", "other")
        with self.store._lock:
            rows = [tuple(r) for r in self.store.connection.execute(
                "SELECT provider, role, outcome FROM model_usage ORDER BY id")]
        self.assertEqual(rows, [("app_server", "decide", "schema"), ("app_server", "decide", "other")])

    def test_without_an_earlier_problem_nothing_changes(self):
        runtime = self.runtime(self.relay(modes.failed("other")))
        job = self.job()
        self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
        self.assertEqual(self.attempt_failures(runtime, job), 0)

    def test_a_grouped_facts_turn_follows_the_same_rule(self):
        snapshot = wiring.decide_tests._load_decision_rules()
        for info, infra, klass in (("other", True, "other"), ("cyberPolicy", False, "model_refused")):
            with self.subTest(info=info):
                self.setUp()
                runtime = self.runtime(self.relay(modes.step(json.dumps({"groups": "nope"})), modes.failed(info)),
                                       hosted=True, authority="propose", mode="live")
                bodies, sources = [], [modes.message(42, text="POS kẹt giấy")]
                modes.partition_and_extract(modes.Provider(), snapshot, sources, body_out=bodies)
                job = dict(provider=modes.Provider(), snapshot=snapshot, sources=sources, body=bodies[0],
                           parse=lambda raw: modes.parse_grouped_facts(raw, snapshot, [42]),
                           data=dict(images={}, documents=[], read_context=()), deadline=self.clock() + 180)
                with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
                     patch("tg_triage.thinking_transport.complete", side_effect=AssertionError("another provider")):
                    result = runtime.run(job)
                self.assertEqual((result.infra, result.error_class), (infra, klass))
                self.assertEqual(self.turns(), 2)
                self.assertEqual(runtime.breakers["app_server"].state, "closed")


if __name__ == "__main__":
    unittest.main()
