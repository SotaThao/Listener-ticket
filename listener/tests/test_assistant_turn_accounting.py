"""Finding 7 (GATE 0b round 1): what counts as a model call on the App Server link.

Only a turn whose `turn/start` frame was written counts: the daily cap, the `model_usage` row and the
`classification_model_calls` capture row. A refusal before the connection, a failed connection and a failed
`thread/start` count for nothing. `gate_busy` has its own code. Tokens come from the protocol's own notice when the
server sent one, never from a guess, and no reasoning content is stored.

Fake relay over a socketpair, fake clocks, a temporary database. Nothing leaves the process.
"""
from contextlib import contextmanager
import json
import unittest

from tg_triage.codex_app_server import _token_usage
from tg_triage.config import AssistantAppServerConfig
from tg_triage.router_transport import RouterError
from tests import test_assistant_app_server_modes as modes
from tests.test_assistant_provider_usage import Fixture
from tests.test_assistant_app_server_wiring import gate_busy, reply

CAPPED = AssistantAppServerConfig(model="app-model", daily_cap=5)
LEAK = "REASONING-TEXT-MUST-NOT-BE-STORED"


class Accounting(Fixture):
    def failing_connect(self, error):
        @contextmanager
        def connect(path, cancel, case_timeout_s, *, not_after=None):
            raise error
            yield  # pragma: no cover

        from tg_triage.assistant_app_server import bind_decide_chat
        return lambda *args, **options: bind_decide_chat(*args, connect=connect, **options)

    def relay_with(self, *script, thread_error=None, account="keep"):
        """The scripted relay, with an optional JSON-RPC error answered to `thread/start` of each connection and
        an optional account (None: the server is signed out)."""
        class Servers(list):
            def append(self, server):
                server.thread_error = thread_error
                if account != "keep":
                    server.account = account
                super().append(server)

        self.servers = Servers(self.servers)
        return self.relay(*script)

    def assert_nothing_counted(self, runtime):
        self.assertEqual(self.usage(), [])
        self.assertEqual(self.rows("classification_model_calls"), [])
        self.assertEqual(runtime.cap._calls, 0)  # the daily cap is still whole


class FailuresBeforeTheTurnCountForNothing(Accounting):
    def test_a_failed_connection_spends_no_cap_and_leaves_no_row(self):
        runtime = self.runtime(self.failing_connect(RouterError("transient")), app=CAPPED)
        self.assertEqual(self.decide(runtime, self.job())[2], "infra")
        self.assert_nothing_counted(runtime)

    def test_gate_busy_has_its_own_code_is_infrastructure_and_counts_nothing(self):
        runtime = self.runtime(self.failing_connect(gate_busy()), app=CAPPED)
        groups, run_id, outcome = self.decide(runtime, self.job())
        self.assertEqual(outcome, "infra")
        self.assert_nothing_counted(runtime)
        run, = self.rows()
        self.assertEqual(run["error_class"], "gate_busy")  # not "transient": the audit can tell the cause

    def test_a_failed_thread_start_spends_no_cap_and_leaves_no_row(self):
        for code in (-32000, -32603):
            with self.subTest(code=code):
                self.setUp()
                runtime = self.runtime(self.relay_with(modes.step(reply().content),
                                                       thread_error={"code": code, "message": "no"}), app=CAPPED)
                self.assertEqual(self.decide(runtime, self.job())[2], "infra")
                self.assert_nothing_counted(runtime)
                self.assertEqual(self.turns(), 0)  # no turn/start was ever sent

    def test_a_signed_out_account_is_an_auth_failure_before_any_turn(self):
        runtime = self.runtime(self.relay_with(modes.step(reply().content), account=None), app=CAPPED)
        groups, run_id, outcome = self.decide(runtime, self.job())
        self.assertEqual(outcome, "infra")
        self.assert_nothing_counted(runtime)
        self.assertEqual(self.rows()[0]["error_class"], "auth")

    def test_a_turn_deadline_that_has_already_passed_counts_nothing(self):
        runtime = self.runtime(self.relay(modes.step(reply().content)), app=CAPPED)
        job = self.job()
        job["deadline"] = self.clock() - 1  # the clock ran out before the first call
        runtime.decide(job)  # the turn ends on its own budget; whatever it is called, nothing was sent
        self.assert_nothing_counted(runtime)
        self.assertEqual(self.servers, [])

    def test_the_adapter_reports_reached_only_after_turn_start(self):
        from tg_triage.assistant_app_server import bind_decide_chat  # noqa: F401  (documents the unit under test)
        messages = [{"role": "system", "content": "s"}, {"role": "user", "content": '{"x":1}'}]
        options = dict(workspace="/w", model="app-model", link_timeout_s=60, quota_clock=lambda: 0.0)
        sent = []
        bind = self.relay_with(thread_error={"code": -32000, "message": "no"})
        with bind("/run/x.sock", quota=self.quota, **options) as bound:
            bound.on_turn_sent = lambda: sent.append(1)
            with self.assertRaises(RouterError):
                bound("app-model", messages, tools=(), tool_choice="auto", timeout=10)
            self.assertIs(bound.reached, False)  # the connection worked, `thread/start` did not
            self.assertEqual(sent, [])
        bind = self.relay_with(modes.failed("serverOverloaded"))
        with bind("/run/x.sock", quota=self.quota, **options) as bound:
            bound.on_turn_sent = lambda: sent.append(1)
            with self.assertRaises(RouterError):
                bound("app-model", messages, tools=(), tool_choice="auto", timeout=10)
            self.assertIs(bound.reached, True)  # the turn went out; the server then failed it
            self.assertEqual(sent, [1])

    def test_local_admission_refusals_spend_no_cap_either(self):
        # The shared quota cooling, no consent, and images that do not fit: refused before any connection.
        self.quota.note_limited(self.clock())
        runtime = self.runtime(self.relay(modes.step(reply().content)), app=CAPPED)
        self.decide(runtime, self.job())
        self.assert_nothing_counted(runtime)
        self.assertEqual(self.servers, [])  # not even a connection


class ASentTurnCounts(Accounting):
    def test_a_turn_that_failed_on_the_server_still_counts_once_everywhere(self):
        runtime = self.runtime(self.relay(modes.failed("serverOverloaded")), app=CAPPED)
        self.decide(runtime, self.job())
        self.assertEqual([row["outcome"] for row in self.usage()], ["transient"])
        self.assertEqual(len(self.rows("classification_model_calls")), 1)
        self.assertEqual(runtime.cap._calls, 1)

    def test_every_turn_of_a_multi_turn_run_counts_once(self):
        step_call = {"text": json.dumps({"calls": [{"name": "get_messages", "arguments_json": '{"ids":[42]}'}],
                                         "result_json": None})}
        runtime = self.runtime(self.relay(step_call, modes.step(reply().content)), app=CAPPED)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual([row["outcome"] for row in self.usage()], ["ok", "ok"])
        self.assertEqual(len(self.rows("classification_model_calls")), 2)
        self.assertEqual(runtime.cap._calls, 2)

    def test_a_schema_repair_retry_is_a_second_counted_turn(self):
        runtime = self.runtime(self.relay(modes.step("not json at all"), modes.final(json.loads(reply().content))),
                               app=CAPPED)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual([row["outcome"] for row in self.usage()], ["schema", "ok"])
        self.assertEqual(runtime.cap._calls, 2)

    def test_the_cap_still_blocks_when_it_is_spent_by_sent_turns(self):
        capped = self.runtime(self.relay(modes.step(reply(44).content)),
                              app=AssistantAppServerConfig(model="app-model", daily_cap=1))
        self.assertEqual(self.decide(capped, self.job(44))[2], "done")
        self.assertEqual(self.decide(capped, self.job(45))[2], "infra")
        self.assertEqual(len(self.usage()), 1)  # the second one never reached the server


class TokensComeFromTheProtocol(Accounting):
    NOTICE = {"total": {"inputTokens": 120, "cachedInputTokens": 80, "outputTokens": 30,
                        "reasoningOutputTokens": 12, "totalTokens": 150},
              "last": {"inputTokens": 1, "outputTokens": 1}, "modelContextWindow": 200000}

    def test_the_usage_row_and_the_capture_row_carry_the_reported_counts(self):
        runtime = self.runtime(self.relay({**modes.step(reply().content), "usage": self.NOTICE}), app=CAPPED)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        row, = self.usage()
        self.assertEqual((row["prompt_tokens"], row["completion_tokens"], row["cache_hit_tokens"]), (120, 30, 80))
        call, = self.rows("classification_model_calls")
        self.assertEqual((call["prompt_tokens"], call["completion_tokens"], call["cached_tokens"],
                          call["reasoning_tokens"]), (120, 30, 80, 12))

    def test_without_a_notice_the_counts_are_zero_and_never_invented(self):
        runtime = self.runtime(self.relay(modes.step(reply().content)), app=CAPPED)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        row, = self.usage()
        self.assertEqual((row["prompt_tokens"], row["completion_tokens"], row["cache_hit_tokens"]), (0, 0, 0))
        call, = self.rows("classification_model_calls")
        self.assertIsNone(call["reasoning_tokens"])

    def test_a_malformed_notice_is_ignored_and_no_reasoning_content_is_stored(self):
        notice = {"total": {"inputTokens": "many", "outputTokens": -4, "cachedInputTokens": True,
                            "reasoningOutputTokens": 3.5, "reasoningText": LEAK}, "reasoning": LEAK}
        runtime = self.runtime(self.relay({**modes.step(reply().content), "usage": notice}), app=CAPPED)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        row, = self.usage()
        self.assertEqual((row["prompt_tokens"], row["completion_tokens"], row["cache_hit_tokens"]), (0, 0, 0))
        dump = json.dumps(self.usage()) + json.dumps(self.rows("classification_model_calls"), default=str)
        self.assertNotIn(LEAK, dump)

    def test_each_turn_of_a_run_reports_its_own_counts(self):
        step_call = {"text": json.dumps({"calls": [{"name": "get_messages", "arguments_json": '{"ids":[42]}'}],
                                         "result_json": None}),
                     "usage": {"total": {"inputTokens": 10, "outputTokens": 2}}}
        runtime = self.runtime(self.relay(step_call, {**modes.step(reply().content),
                                                      "usage": {"total": {"inputTokens": 25, "outputTokens": 7}}}),
                               app=CAPPED)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual([(row["prompt_tokens"], row["completion_tokens"]) for row in self.usage()],
                         [(10, 2), (25, 7)])


class TokensSurviveAFailedTurn(Accounting):
    NOTICE = {"total": {"inputTokens": 90, "cachedInputTokens": 40, "outputTokens": 5, "reasoningOutputTokens": 3}}

    def failed(self, info, **extra):
        return {**modes.failed(info), **extra}

    def test_counts_reported_before_the_failure_reach_usage_and_capture_with_the_original_reason(self):
        for info, outcome, flag in (("serverOverloaded", "transient", None), ("cyberPolicy", "model_refused", "refused"),
                                    ("other", "other", "unclassified"), ("usageLimitExceeded", "rate_limited", None)):
            with self.subTest(info=info):
                self.setUp()
                runtime = self.runtime(self.relay(self.failed(info, usage=self.NOTICE)), app=CAPPED)
                self.decide(runtime, self.job())
                row, = self.usage()
                self.assertEqual((row["outcome"], row["prompt_tokens"], row["completion_tokens"],
                                  row["cache_hit_tokens"]), (outcome, 90, 5, 40))
                call, = self.rows("classification_model_calls")
                self.assertEqual((call["error_class"], call["prompt_tokens"], call["completion_tokens"],
                                  call["cached_tokens"], call["reasoning_tokens"]), (outcome, 90, 5, 40, 3))
                run, = self.rows()
                self.assertEqual((run["tokens_in"], run["tokens_out"]), (90, 5))
                self.assertNotIn(modes.SENTINEL, json.dumps(self.usage()) + json.dumps(
                    self.rows("classification_model_calls"), default=str))

    def test_the_structured_flags_and_the_breaker_behaviour_are_unchanged(self):
        runtime = self.runtime(self.relay(self.failed("cyberPolicy", usage=self.NOTICE)), app=CAPPED)
        groups, run_id, outcome = self.decide(runtime, self.job())
        self.assertEqual(outcome, "model_error")  # one failed attempt, as before
        self.assertEqual(runtime.breakers["app_server"].state, "closed")
        self.setUp()
        runtime = self.runtime(self.relay(self.failed("unauthorized", usage=self.NOTICE)), app=CAPPED)
        self.assertEqual(self.decide(runtime, self.job())[2], "infra")
        self.assertEqual(runtime.breakers["app_server"].state, "open")

    def test_no_notice_means_zero_and_a_notice_of_another_turn_or_thread_is_ignored(self):
        runtime = self.runtime(self.relay(self.failed("serverOverloaded")), app=CAPPED)
        self.decide(runtime, self.job())
        row, = self.usage()
        self.assertEqual((row["prompt_tokens"], row["completion_tokens"], row["cache_hit_tokens"]), (0, 0, 0))
        self.assertIsNone(self.rows("classification_model_calls")[0]["reasoning_tokens"])
        for extra in ({"usage_turn": "some-other-turn"}, {"usage_thread": "some-other-thread"}):
            with self.subTest(extra=extra):
                self.setUp()
                runtime = self.runtime(self.relay(self.failed("serverOverloaded", usage=self.NOTICE, **extra)),
                                       app=CAPPED)
                self.decide(runtime, self.job())
                row, = self.usage()
                self.assertEqual((row["prompt_tokens"], row["completion_tokens"]), (0, 0))  # not this turn's

    def test_each_turn_of_a_run_counts_its_own_failed_or_finished_turn(self):
        step_call = {"text": json.dumps({"calls": [{"name": "get_messages", "arguments_json": '{"ids":[42]}'}],
                                         "result_json": None}),
                     "usage": {"total": {"inputTokens": 10, "outputTokens": 2}}}
        runtime = self.runtime(self.relay(step_call, self.failed("serverOverloaded", usage=self.NOTICE)), app=CAPPED)
        self.decide(runtime, self.job())
        self.assertEqual([(r["outcome"], r["prompt_tokens"], r["completion_tokens"]) for r in self.usage()],
                         [("ok", 10, 2), ("transient", 90, 5)])


class ProtocolUsageParser(unittest.TestCase):
    def read(self, value):
        usage = {}
        _token_usage(value, usage)
        return usage

    def test_only_non_negative_integers_of_the_known_fields_are_read(self):
        self.assertEqual(self.read({"total": {"inputTokens": 5, "outputTokens": 0, "cachedInputTokens": 2,
                                              "reasoningOutputTokens": 1, "totalTokens": 99}}),
                         {"prompt_tokens": 5, "completion_tokens": 0, "cached_tokens": 2, "reasoning_tokens": 1})
        self.assertEqual(self.read({"last": {"inputTokens": 7}}), {"prompt_tokens": 7})  # no total: the last block
        for bad in (None, [], "x", {"total": None}, {"total": {"inputTokens": -1}},
                    {"total": {"inputTokens": True}}, {"total": {"inputTokens": 10 ** 12}}):
            with self.subTest(bad=str(bad)):
                self.assertEqual(self.read(bad), {})


if __name__ == "__main__":
    unittest.main()
