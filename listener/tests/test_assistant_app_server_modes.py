"""Three follow-ups of Stream B: content refusals, the grouped-facts conclusion, and Q2's claim rules.

End-to-end here means a scripted fake relay (`FakeAppServer`, the JSON-RPC shapes of codex app-server
0.169.1 over a socketpair) -> the real `bind_decide_chat` adapter -> the real `AssistantExtractor`. Times
come from fake clocks. No credential, network, provider or production data is used.
"""
from contextlib import contextmanager
from dataclasses import replace
import json
import logging
import socket
import unittest
from unittest.mock import patch

from tg_triage import assistant, assistant_app_server as adapter
from tg_triage.app_server_quota import COOLDOWN_S
from tg_triage.assistant_app_server import bind_decide_chat
from tg_triage.assistant_extractor import _BreakerView, batch_fingerprint
from tg_triage.codex_app_server import (
    _CONTENT_REFUSED, _REFUSED, _handshake, _turn_failure, _turn_error_kind, _turn_unclassified,
)
from tg_triage.config import AssistantAppServerConfig
from tg_triage.router_transport import RouterError
from tg_triage.rules_extraction import parse_grouped_facts, partition_and_extract
from tg_triage.telegram_io import _repro_start_gate
from tests import test_assistant_app_server_wiring as wiring
from tests.helpers import message
from tests.test_assistant_integration import Provider, proposal
from tests.test_codex_app_server import FakeAppServer

SENTINEL = "SENTINEL-REFUSAL-TEXT-DO-NOT-LOG"
reply = wiring.reply
Binder = wiring.Binder
gate_busy = wiring.gate_busy


def failed(info, text=SENTINEL):
    return {"status": "failed", "error": {"message": text, "additionalDetails": text, "codexErrorInfo": info}}


def final(value):
    """A concluding turn: the object itself, as the strict schema makes the model write it."""
    return {"text": json.dumps(value)}


def step(text):
    return {"text": json.dumps({"calls": [], "result_json": text})}


class KindTests(unittest.TestCase):
    """The structured codexErrorInfo only (string or one-key object); never message text or an HTTP status."""

    def failure(self, info, text=SENTINEL):
        return _turn_failure({"message": text, "codexErrorInfo": info})

    def test_every_content_refusal_keeps_the_unsupported_kind_and_is_flagged(self):
        self.assertEqual(_CONTENT_REFUSED, {"cyberPolicy", "misalignmentPolicyViolation", "inferenceHookDenied"})
        for name in sorted(_CONTENT_REFUSED):
            for info in (name, {name: {}}, {name: {"detail": "x"}}):
                with self.subTest(info=info):
                    error = self.failure(info)
                    self.assertEqual(error.kind, "unsupported")  # Code Repro and the smoke read `kind`
                    self.assertIs(getattr(error, "refused", False), True)

    def test_model_and_protocol_errors_are_unsupported_without_the_flag(self):
        for name in sorted(_REFUSED - _CONTENT_REFUSED):
            for info in (name, {name: {}}):
                with self.subTest(info=info):
                    error = self.failure(info)
                    self.assertEqual(error.kind, "unsupported")
                    self.assertFalse(getattr(error, "refused", False))

    def test_text_and_status_never_make_a_refusal(self):
        cases = (
            {"httpConnectionFailed": {"httpStatusCode": 403}},  # a 403 is auth, not a refusal
            {"httpConnectionFailed": {"httpStatusCode": 451}},
            "other", "serverOverloaded", "usageLimitExceeded", "unauthorized", "contextWindowExceeded",
            None, [], ["cyberPolicy"], {"cyberPolicy": {}, "other": {}}, {}, 7, "CyberPolicy", " cyberPolicy",
        )
        for info in cases:
            with self.subTest(info=info):
                self.assertFalse(getattr(self.failure(info, text="cyberPolicy refused"), "refused", False))
        self.assertFalse(getattr(_turn_failure(None), "refused", False))
        self.assertFalse(getattr(_turn_failure("cyberPolicy"), "refused", False))  # not a dict: nothing structured
        self.assertEqual(self.failure({"httpConnectionFailed": {"httpStatusCode": 403}}).kind, "auth")


class OtherKindTests(unittest.TestCase):
    """An explicit `other` (string or one-key object): 0.169.1 lowers BioPolicy and InvalidPrompt to it."""

    def test_only_the_structured_variant_counts(self):
        for info in ("other", {"other": {}}, {"other": {"detail": "x"}}):
            with self.subTest(info=info):
                error = _turn_failure({"message": "boring", "codexErrorInfo": info})
                self.assertEqual(error.kind, "transient")  # Code Repro and the smoke read the kind as before
                self.assertIs(getattr(error, "unclassified", False), True)
                self.assertFalse(getattr(error, "refused", False))
        for info in ("Other", " other", "otherwise", None, [], ["other"], {"other": {}, "x": {}}, {}, 7,
                     "serverOverloaded", "internalServerError", "flexUnavailable", "cyberPolicy",
                     {"httpConnectionFailed": {"httpStatusCode": 500}}):
            with self.subTest(info=info):
                self.assertFalse(getattr(_turn_failure({"message": "other", "codexErrorInfo": info}),
                                         "unclassified", False))
        self.assertFalse(_turn_unclassified(None))
        self.assertFalse(_turn_unclassified({"message": "other"}))  # text never decides
        self.assertEqual(_turn_error_kind({"codexErrorInfo": "other"}), "transient")


class Relay(wiring.Base):
    """A scripted fake relay behind the real adapter."""

    def setUp(self):
        super().setUp()
        # A subtest may call `setUp` again for a fresh fixture. The list is per fixture (what `turns` counts),
        # but closing is registered per pair when it is created, so no earlier pair is ever left behind.
        self.servers = []

    @staticmethod
    def close_pair(server, client):
        server.release.set()
        client.close()
        server.connection.close()
        server.join(2)

    def relay(self, *script):
        @contextmanager
        def connect(path, cancel, case_timeout_s, *, not_after=None):
            client, connection = socket.socketpair()
            server = FakeAppServer(connection, list(script))
            self.servers.append(server)
            self.addCleanup(self.close_pair, server, client)  # runs even when an assertion fails
            server.start()
            yield _handshake(client, cancel, case_timeout_s, not_after)

        return lambda *args, **options: bind_decide_chat(*args, connect=connect, **options)

    def turns(self):
        return sum(len(server.sent("turn/start")) for server in self.servers)

    def log_capture(self):
        records = []

        class Capture(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        handler = Capture(logging.DEBUG)
        root = logging.getLogger()
        before = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)

        def undo():
            root.removeHandler(handler)
            root.setLevel(before)

        self.addCleanup(undo)
        return records


class RefusalEndToEndTests(Relay):
    REFUSALS = ("cyberPolicy", "misalignmentPolicyViolation", "inferenceHookDenied")

    def test_a_content_refusal_fails_once_without_repair_breaker_or_other_provider(self):
        for name in self.REFUSALS:
            for form, info in (("string", name), ("object", {name: {}})):
                with self.subTest(name=name, form=form):
                    self.setUp()
                    records = self.log_capture()
                    runtime = self.runtime(self.relay(failed(info)), hosted=True)
                    job = self.job()
                    with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
                         patch("tg_triage.router_transport.deepseek_chat",
                               side_effect=AssertionError("another provider")) as hosted:
                        result = self.decide(runtime, job)
                    self.assertEqual(result, (None, 1, "model_error"))
                    hosted.assert_not_called()
                    self.assertEqual(self.turns(), 1)  # no repair turn
                    self.assertEqual(self.attempt_failures(runtime, job), 1)  # exactly one failed
                    self.assertEqual(runtime.attempts.status(job["fingerprint"]), "RETRY")
                    row, = self.rows()
                    self.assertEqual((row["error_class"], row["provider"], row["final_state"]),
                                     ("model_refused", "app_server", "HOLD"))
                    breaker = runtime.breakers["app_server"]
                    self.assertEqual((breaker.state, len(breaker._failures)), ("closed", 0))
                    self.assertNotIn("app_server", runtime._why_open)
                    self.assertFalse(self.quota.blocked(runtime.clock()))
                    self.assertFalse(self.quota.decide_waiting)  # the priority is gone
                    self.assertEqual(runtime._app_waiting, {})
                    self.assertFalse(any(SENTINEL in line for line in records))
                    self.assertNotIn(SENTINEL, json.dumps([dict(r) for r in self.rows("classification_model_calls")]))
                    self.assertNotIn(SENTINEL, json.dumps(self.rows()))

    def test_three_refusals_escalate_like_any_model_failure(self):
        runtime = self.runtime(self.relay(*[failed("cyberPolicy")] * 3))
        job = self.job()
        for advance in (0, 120, 600):
            self.clock.advance(advance)
            self.assertEqual(self.decide(runtime, job)[2], "model_error")
        self.assertEqual(runtime.attempts.status(job["fingerprint"]), "ESCALATED")

    def test_model_and_protocol_errors_stay_infrastructure_and_keep_the_breaker(self):
        for name in sorted(_REFUSED - _CONTENT_REFUSED):
            for form, info in (("string", name), ("object", {name: {}})):
                with self.subTest(name=name, form=form):
                    self.setUp()
                    runtime = self.runtime(self.relay(failed(info)))
                    job = self.job()
                    self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
                    self.assertEqual(self.attempt_failures(runtime, job), 0)
                    self.assertEqual(runtime.attempts.status(job["fingerprint"]), "WAIT_INFRA")
                    self.assertEqual(self.rows()[0]["error_class"], "unsupported")
                    self.assertEqual(runtime.breakers["app_server"].state, "open")
                    self.assertEqual(runtime._why_open["app_server"], "unsupported")
                    self.assertFalse(self.quota.decide_waiting)  # the link's own fault holds no priority

    def test_unsupported_still_falls_back_to_deepseek_for_text_only(self):
        runtime = self.runtime(self.relay(failed("modelNotFound")), hosted=True)
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.router_transport.deepseek_chat", return_value=reply()) as hosted:
            self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(hosted.call_count, 1)
        self.assertEqual(runtime.breakers["app_server"].state, "open")

    def test_an_http_403_is_auth_infrastructure_not_a_refusal(self):
        info = {"httpConnectionFailed": {"httpStatusCode": 403}}
        runtime = self.runtime(self.relay(failed(info, text="cyberPolicy")))
        job = self.job()
        self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
        self.assertEqual(self.rows()[0]["error_class"], "auth")
        self.assertEqual(self.attempt_failures(runtime, job), 0)
        self.assertEqual(runtime._why_open["app_server"], "auth")

    def test_a_refusal_after_tool_steps_still_fails_once(self):
        step_call = {"text": json.dumps({"calls": [{"name": "get_messages",
                                                    "arguments_json": json.dumps({"ids": [42]})}],
                                         "result_json": None})}
        runtime = self.runtime(self.relay(step_call, failed("cyberPolicy")))
        job = self.job()
        self.assertEqual(self.decide(runtime, job)[2], "model_error")
        self.assertEqual(self.attempt_failures(runtime, job), 1)
        self.assertEqual(runtime.breakers["app_server"].state, "closed")

    def test_the_relay_reply_of_a_normal_turn_is_a_decision(self):
        runtime = self.runtime(self.relay(step(reply().content)))
        self.assertEqual(self.decide(runtime, self.job())[2], "done")


class OtherEndToEndTests(Relay):
    """`other` against the other infrastructure codes and a clear refusal, fake relay to Assistant."""

    def test_an_explicit_other_stays_unclassified_infrastructure_and_goes_nowhere_else(self):
        for form, info in (("string", "other"), ("object", {"other": {}})):
            with self.subTest(form=form):
                self.setUp()
                records = self.log_capture()
                runtime = self.runtime(self.relay(failed(info)), hosted=True)
                job = self.job()
                with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
                     patch("tg_triage.router_transport.deepseek_chat",
                           side_effect=AssertionError("another provider")) as hosted:
                    result = self.decide(runtime, job)
                self.assertEqual(result, (None, 1, "infra"))
                hosted.assert_not_called()
                self.assertEqual(self.turns(), 1)  # the turn stops: no repair, no second link
                self.assertEqual(self.attempt_failures(runtime, job), 0)  # Q1: no attempt spent
                self.assertEqual(runtime.attempts.status(job["fingerprint"]), "WAIT_INFRA")
                row, = self.rows()
                self.assertEqual((row["error_class"], row["provider"], row["final_state"]),
                                 ("other", "app_server", "HOLD"))
                breaker = runtime.breakers["app_server"]
                self.assertEqual((breaker.state, len(breaker._failures)), ("closed", 0))  # the link learns nothing
                self.assertNotIn("app_server", runtime._why_open)
                self.assertFalse(self.quota.blocked(runtime.clock()))
                self.assertFalse(self.quota.decide_waiting)  # no priority over Code Repro
                self.assertEqual(runtime._app_waiting, {})
                self.assertFalse(any(SENTINEL in line for line in records))

    def test_the_message_waits_24_hours_without_spending_an_attempt_and_then_escalates(self):
        runtime = self.runtime(self.relay(*[failed("other")] * 3))
        job = self.job()
        for advance in (0, 3600, 7200):
            self.clock.advance(advance)
            self.assertEqual(self.decide(runtime, job)[2], "infra")
            self.assertEqual(self.attempt_failures(runtime, job), 0)
            self.assertFalse(self.quota.decide_waiting)
        self.clock.advance(86400)
        self.assertEqual(runtime.attempts.status(job["fingerprint"]), "ESCALATED")

    def test_message_text_never_makes_an_other(self):
        runtime = self.runtime(self.relay(failed("serverOverloaded", text="other")), hosted=True)
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.router_transport.deepseek_chat", return_value=reply()) as hosted:
            self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(hosted.call_count, 1)  # an ordinary transient: the consented text fallback still runs

    def test_the_other_infrastructure_codes_keep_their_own_paths(self):
        cases = (("serverOverloaded", "transient", False), ("internalServerError", "transient", False),
                 ("unauthorized", "auth", True), ("modelNotFound", "unsupported", True),
                 ("usageLimitExceeded", "rate_limited", False))
        for name, kind, opens in cases:
            with self.subTest(name=name):
                self.setUp()
                runtime = self.runtime(self.relay(failed(name)))
                job = self.job()
                self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
                self.assertEqual(self.rows()[0]["error_class"], kind)
                self.assertEqual(self.attempt_failures(runtime, job), 0)
                if kind == "rate_limited":
                    self.assertTrue(self.quota.blocked(runtime.clock()))
                    self.assertTrue(self.quota.decide_waiting)  # the shared quota: the priority is kept
                    self.assertEqual(runtime.breakers["app_server"].state, "open")
                elif opens:
                    self.assertEqual(runtime.breakers["app_server"].state, "open")
                    self.assertFalse(self.quota.decide_waiting)
                else:
                    self.assertEqual(len(runtime.breakers["app_server"]._failures), 1)  # a plain transient counts

    def test_a_clear_refusal_is_still_a_single_failed_attempt(self):
        runtime = self.runtime(self.relay(failed("cyberPolicy")))
        job = self.job()
        self.assertEqual(self.decide(runtime, job)[2], "model_error")
        self.assertEqual((self.rows()[0]["error_class"], self.attempt_failures(runtime, job)), ("model_refused", 1))

    def test_other_in_a_facts_turn_ends_the_turn_without_another_provider(self):
        for form, info in (("string", "other"), ("object", {"other": {}})):
            with self.subTest(form=form):
                self.setUp()
                snapshot = wiring.decide_tests._load_decision_rules()
                runtime = self.runtime(self.relay(failed(info)), hosted=True, authority="propose", mode="live")
                bodies = []
                sources = [message(42, text="POS kẹt giấy")]
                partition_and_extract(Provider(), snapshot, sources, body_out=bodies)
                job = dict(provider=Provider(), snapshot=snapshot, sources=sources, body=bodies[0],
                           parse=lambda raw: parse_grouped_facts(raw, snapshot, [42]),
                           data=dict(images={}, documents=[], read_context=()), deadline=self.clock() + 180)
                with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
                     patch("tg_triage.thinking_transport.complete", side_effect=AssertionError("another provider")):
                    result = runtime.run(job)
                self.assertTrue(result.infra)
                self.assertEqual((result.error_class, self.turns()), ("other", 1))
                self.assertEqual(runtime.breakers["app_server"].state, "closed")


class FactsModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = assistant._schema(assistant._snapshot())
        cls.strict = adapter.facts_strict_schema(cls.schema)

    def walk(self, node):
        yield node
        for option in node.get("anyOf", ()):
            yield from self.walk(option)
        for child in node.get("properties", {}).values():
            yield from self.walk(child)
        if "items" in node:
            yield from self.walk(node["items"])

    def test_the_strict_schema_closes_every_object_and_lists_every_property_as_required(self):
        objects = [node for node in self.walk(self.strict) if node.get("type") == "object"]
        self.assertGreater(len(objects), 10)
        for node in objects:
            self.assertIs(node["additionalProperties"], False)
            self.assertEqual(node["required"], list(node["properties"]))

    def test_optional_facts_become_nullable_and_the_real_ones_stay_as_they_are(self):
        facts = self.strict["properties"]["groups"]["items"]["properties"]["facts"]
        source = self.schema["properties"]["groups"]["items"]["properties"]["facts"]
        self.assertEqual(set(facts["properties"]), set(source["properties"]))
        for name, node in facts["properties"].items():
            self.assertTrue(any(option.get("type") == "null" for option in node["anyOf"]), name)
        group = self.strict["properties"]["groups"]["items"]
        self.assertEqual(group["required"], ["message_ids", "facts"])
        self.assertEqual(group["properties"]["message_ids"], self.schema["properties"]["groups"]["items"]
                         ["properties"]["message_ids"])  # required, so never wrapped in a null option

    def test_validation_only_keywords_are_left_to_the_parser(self):
        text = json.dumps(self.strict)
        for keyword in ("minLength", "maxLength", "minItems", "maxItems"):
            self.assertNotIn(keyword, text)

    def test_null_padding_is_removed_and_real_nulls_survive_only_where_the_contract_allows(self):
        facts = {name: None for name in self.schema["properties"]["groups"]["items"]["properties"]["facts"]
                 ["properties"]}
        facts["object"] = {"value": "POS", "source_ids": [42]}
        padded = {"groups": [{"message_ids": [42], "facts": facts}]}
        self.assertEqual(adapter.strip_facts_padding(padded, self.schema),
                         {"groups": [{"message_ids": [42], "facts": {"object": {"value": "POS", "source_ids": [42]}}}]})
        self.assertEqual(adapter.strip_facts_padding({"groups": [{"message_ids": None, "facts": {}}]}, self.schema),
                         {"groups": [{"message_ids": None, "facts": {}}]})  # a null that is not padding is kept

    def test_the_request_budget_covers_the_real_schema(self):
        out = adapter._facts_output(self.schema)
        self.assertEqual(out.name, "facts")
        self.assertGreater(out.max_request, 200 * 1024)
        self.assertGreater(out.slack, 0)
        decide = adapter._decide_output(False)
        self.assertEqual((decide.max_request, decide.slack), (adapter.MAX_REQUEST_BYTES, adapter._ESCAPE_SLACK))
        # The reserve is computed from the schema that is actually sent, so packet + reserve fills the frame.
        self.assertEqual(out.max_request + out.slack + adapter._frame_reserve(
            (self.strict, adapter._STEP_SCHEMA), out.intro, (out.conclude, out.step)), adapter._FRAME_LIMIT)

    def test_the_concluding_turn_is_the_one_without_tools_or_with_tool_choice_none(self):
        out = adapter._facts_output(self.schema)
        self.assertTrue(out.concluding((), None))
        self.assertTrue(out.concluding(("x",), "none"))
        self.assertFalse(out.concluding(("x",), None))
        self.assertFalse(out.concluding(("x",), "auto"))
        decide = adapter._decide_output(False)
        self.assertFalse(decide.concluding((), None))  # the decide contract keeps its own signal
        self.assertTrue(decide.concluding(("x",), "none"))

    def test_a_non_object_facts_schema_is_refused_before_connecting(self):
        with self.assertRaises(RouterError) as caught:
            with bind_decide_chat("/run/x.sock", workspace="/w", model="m", link_timeout_s=60,
                                  facts_schema={"type": "array"}):
                pass
        self.assertEqual(caught.exception.kind, "invalid_endpoint")


class FactsEndToEndTests(Relay):
    def setUp(self):
        super().setUp()
        self.snapshot = wiring.decide_tests._load_decision_rules()
        self.schema = assistant._schema(assistant._snapshot())

    def runtime(self, bind, **options):
        options.setdefault("authority", "propose")
        options.setdefault("mode", "live")
        return super().runtime(bind, **options)

    def propose_job(self, sources=None, images=None, **extra):
        sources = sources or [message(42, text="POS kẹt giấy")]
        bodies = []
        provider = Provider()
        partition_and_extract(provider, self.snapshot, sources, images=images, body_out=bodies)
        ids = [m.message_id for m in sources]
        return dict(provider=provider, snapshot=self.snapshot, sources=sources, body=bodies[0],
                    parse=lambda raw: parse_grouped_facts(raw, self.snapshot, ids),
                    data=dict(images={}, documents=[], read_context=()), **extra)

    def padded(self, ids=(42,)):
        """The grouped facts as the strict schema makes the model write them: every fact present, null padding."""
        group = proposal(ids)["groups"][0]
        facts = {name: None for name in self.schema["properties"]["groups"]["items"]["properties"]["facts"]
                 ["properties"]}
        facts.update(group["facts"])
        return {"groups": [{"message_ids": list(ids), "facts": facts}]}

    def run_job(self, runtime, job):
        job["deadline"] = self.clock() + 180
        return runtime.run(job)

    def test_propose_concludes_on_the_app_server_with_the_strict_facts_schema(self):
        invalid = step(json.dumps({"groups": "nope"}))
        runtime = self.runtime(self.relay(invalid, final(self.padded())))
        result = self.run_job(runtime, self.propose_job())
        self.assertEqual((result.outcome, result.link, result.model_calls), ("ok", "app_server", 2))
        self.assertEqual(result.proposal["groups"][0]["message_ids"], [42])
        self.assertNotIn(None, result.proposal["groups"][0]["facts"].values())  # the padding is gone
        server, = self.servers
        first, second = server.sent("turn/start")
        self.assertEqual(first["outputSchema"], adapter._STEP_SCHEMA)  # a tool step
        self.assertEqual(second["outputSchema"], adapter.facts_strict_schema(self.schema))  # the repair turn
        self.assertNotIn("effort", second)
        self.assertEqual(self.rows()[0]["provider"], "app_server")
        self.assertIn(adapter._FACTS_INTRO, second["input"][0]["text"])
        self.assertNotIn(adapter._INTRO, second["input"][0]["text"])

    def test_the_decide_path_is_not_touched_by_the_new_mode(self):
        runtime = self.runtime(self.relay(step(reply().content)), authority="decide")
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        sent, = self.servers[0].sent("turn/start")
        self.assertIn(adapter._INTRO, sent["input"][0]["text"])
        self.assertNotIn(adapter._FACTS_INTRO, sent["input"][0]["text"])

    def test_shadow_runs_on_the_app_server_and_never_holds_the_quota_priority(self):
        runtime = self.runtime(self.relay(step(json.dumps(proposal((42,))))), mode="shadow")
        result = self.run_job(runtime, self.propose_job())
        self.assertEqual((result.outcome, result.link), ("ok", "app_server"))
        refused = self.runtime(self.relay(failed("modelNotFound")), mode="shadow")
        self.assertTrue(self.run_job(refused, self.propose_job()).infra)
        self.assertFalse(self.quota.decide_waiting)

    def test_topic_ref_keeps_its_own_id_space_and_never_accepts_a_plain_message_id(self):
        chat_id = message(42).chat_id
        ref_sources = [message(1, text="POS kẹt giấy")]  # ref 1 stands for message 42 of the topic
        keys = ((1, chat_id, 42),)
        topic = f"{chat_id}:42"

        def job(**extra):
            built = self.propose_job(ref_sources)
            built.update(id_space="topic_ref", topic_id=topic, source_keys=keys, **extra)
            return built

        good = self.runtime(self.relay(step(json.dumps(proposal((1,))))))
        result = self.run_job(good, job())
        self.assertEqual((result.outcome, result.link, result.proposal["groups"][0]["message_ids"]),
                         ("ok", "app_server", [1]))
        packet = self.servers[0].sent("turn/start")[0]["input"][0]["text"]
        self.assertIn("Source IDs are refs in this topic", packet)
        self.assertEqual(self.rows()[0]["id_space"], "topic_ref")
        # The same facts under the plain message id are not a valid answer in the topic_ref space.
        wrong = self.runtime(self.relay(step(json.dumps(proposal((42,)))), final(self.padded((42,)))))
        failure = self.run_job(wrong, job())
        self.assertNotEqual(failure.outcome, "ok")
        self.assertEqual(failure.error_class, "schema")

    def test_text_falls_back_to_deepseek_only_with_consent_and_the_variant_keeps_its_bounds(self):
        runtime = self.runtime(self.relay(failed("serverOverloaded")), hosted=True)
        job = self.propose_job()
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.thinking_transport.complete", return_value=proposal((42,))) as hosted:
            result = self.run_job(runtime, job)
        self.assertEqual((result.outcome, result.link, hosted.call_count), ("ok", "deepseek", 1))
        self.assertTrue(result.fallback)

    def test_without_a_configured_model_only_the_consented_fallback_is_used(self):
        binder = Binder()
        runtime = self.runtime(binder, hosted=True, app=AssistantAppServerConfig(model=""))
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.thinking_transport.complete", return_value=proposal((42,))) as hosted:
            result = self.run_job(runtime, self.propose_job())
        self.assertEqual((result.outcome, result.link, hosted.call_count), ("ok", "deepseek", 1))
        self.assertEqual((binder.binds, binder.calls), ([], []))
        # ... and with no fallback either there is no link at all: infrastructure, nothing sent.
        bare = self.runtime(binder, app=AssistantAppServerConfig(model=""), consent=False)
        self.assertTrue(self.run_job(bare, self.propose_job()).infra)
        self.assertEqual((binder.binds, binder.calls), ([], []))

    def test_images_need_their_own_consent_fit_whole_and_never_fall_back_to_text(self):
        png = wiring.decide_tests.PNG
        image_path = self.path.with_suffix(".png")
        image_path.write_bytes(png)

        def job():
            built = self.propose_job([message(42, text="POS kẹt giấy", has_image=True)], images={42: image_path})
            built["data"] = dict(images={42: image_path}, documents=[], read_context=())
            return built

        sent = self.runtime(self.relay(step(json.dumps(proposal((42,))))))
        self.assertEqual(self.run_job(sent, job()).outcome, "ok")
        request = self.servers[0].sent("turn/start")[0]["input"]
        self.assertEqual([part["type"] for part in request], ["text", "image"])
        # No image consent: the App Server is not used, and DeepSeek never gets an image case.
        binder = Binder()
        no_consent = self.runtime(binder, hosted=True, images=False)
        with patch("tg_triage.thinking_transport.complete", side_effect=AssertionError("image to text")):
            self.assertTrue(self.run_job(no_consent, job()).infra)
        self.assertEqual((binder.binds, binder.calls), ([], []))
        # Not all images fit: refused before any connection, a failed attempt (not infrastructure).
        small = self.runtime(binder, app=AssistantAppServerConfig(model="app-model", max_images=0), hosted=True)
        with patch("tg_triage.thinking_transport.complete", side_effect=AssertionError("image to text")):
            result = self.run_job(small, job())
        self.assertNotEqual(result.outcome, "ok")
        self.assertFalse(result.infra)
        self.assertEqual(result.error_class, "too_large")
        self.assertEqual(binder.calls, [])

    def test_a_content_refusal_in_a_facts_turn_fails_once_and_goes_nowhere_else(self):
        runtime = self.runtime(self.relay(failed("cyberPolicy")), hosted=True)
        with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
             patch("tg_triage.thinking_transport.complete", side_effect=AssertionError("another provider")):
            result = self.run_job(runtime, self.propose_job())
        self.assertEqual((result.outcome, result.error_class, result.infra), ("failed", "model_refused", False))
        self.assertEqual(self.turns(), 1)
        self.assertEqual(runtime.breakers["app_server"].state, "closed")


class PriorityClaimTests(wiring.Base):
    """Q2 with fake clocks: who holds Code Repro back, and for how long."""

    def gate(self, runtime):
        return _repro_start_gate(runtime, self.quota, runtime.clock)

    def test_the_link_s_own_faults_never_hold_code_repro_even_for_24_hours(self):
        for label, binder_error, options in (
                ("auth", RouterError("auth"), {}),
                ("unsupported", RouterError("unsupported"), {}),
                ("no consent", None, dict(consent=False)),
                ("cap", None, dict(app=AssistantAppServerConfig(model="app-model", daily_cap=1)))):
            with self.subTest(label):
                self.setUp()
                binder = Binder(*([binder_error] if binder_error else [reply(), reply(43)]))
                runtime = self.runtime(binder, **options)
                job = self.job(43)
                if label == "cap":
                    self.decide(runtime, self.job())  # spends the cap
                self.assertEqual(self.decide(runtime, job)[2], "infra")
                self.assertEqual(runtime.attempts.status(job["fingerprint"]), "WAIT_INFRA")
                gate = self.gate(runtime)
                for advance in (0, 3600, 20 * 3600):
                    self.clock.advance(advance)
                    self.assertTrue(gate(), (label, advance))  # Code Repro claims; the message still waits
                    self.assertFalse(self.quota.decide_waiting)
                self.assertEqual(runtime.attempts.status(job["fingerprint"]), "WAIT_INFRA")
                self.assertEqual(self.attempt_failures(runtime, job), 0)

    def test_a_real_quota_limit_blocks_both_until_the_waiting_message_has_run(self):
        runtime = self.runtime(Binder(RouterError("rate_limited"), reply()))
        job = self.job()
        # Classification meets the usage limit (the adapter notes the shared quota; the fake chat does not).
        self.assertEqual(self.decide(runtime, job), (None, 1, "infra"))
        self.quota.note_limited(runtime.clock())
        gate = self.gate(runtime)
        self.assertTrue(self.quota.decide_waiting)
        self.assertFalse(gate())  # cooling down
        self.clock.advance(COOLDOWN_S - 1)
        self.assertFalse(gate())
        self.clock.advance(1)  # exactly at the end of the cooldown
        self.assertFalse(self.quota.blocked(runtime.clock()))
        self.assertFalse(gate())  # classification goes first: Code Repro does not claim at the boundary
        self.assertEqual(self.decide(runtime, job)[2], "done")
        self.assertTrue(gate())  # now Code Repro continues
        self.assertFalse(self.quota.decide_waiting)

    def test_a_code_repro_rate_limit_blocks_classification_too_and_ends_with_the_cooldown(self):
        self.quota.note_limited(self.clock())  # Code Repro met the limit
        runtime = self.runtime(Binder(reply()))
        job = self.job()
        self.assertEqual(self.decide(runtime, job)[2], "infra")  # classification is held back as well
        self.assertTrue(self.quota.decide_waiting)
        self.clock.advance(COOLDOWN_S)
        self.assertFalse(self.gate(runtime)())
        self.assertEqual(self.decide(runtime, job)[2], "done")
        self.assertTrue(self.gate(runtime)())

    def test_a_busy_gate_holds_the_priority_without_a_breaker_record_and_the_job_goes_on(self):
        runtime = self.runtime(Binder(gate_busy(), gate_busy(), reply()))
        job = self.job()
        gate = self.gate(runtime)
        for _ in range(2):
            self.assertEqual(self.decide(runtime, job)[2], "infra")
            self.assertEqual(runtime.breakers["app_server"].state, "closed")
            self.assertEqual(len(runtime.breakers["app_server"]._failures), 0)
            self.assertTrue(self.quota.decide_waiting)
            self.assertFalse(gate())
            self.clock.advance(30)
        self.assertEqual(self.attempt_failures(runtime, job), 0)
        self.assertEqual(self.decide(runtime, job)[2], "done")
        self.assertTrue(gate())

    def test_a_running_turn_holds_the_priority_only_while_it_runs(self):
        seen = []

        class Watching(Binder):
            def chat(inner, model, messages, **options):
                seen.append((self.quota.decide_waiting, gate()))
                return super().chat(model, messages, **options)

        runtime = self.runtime(Watching(reply()))
        gate = self.gate(runtime)
        self.assertTrue(gate())
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(seen, [(True, False)])
        self.assertTrue(gate())
        self.assertFalse(self.quota.decide_waiting)

    def test_a_wait_that_turns_into_the_links_own_fault_drops_the_claim(self):
        runtime = self.runtime(Binder(RouterError("auth")))
        job = self.job()
        self.quota.note_limited(self.clock())
        self.assertEqual(self.decide(runtime, job)[2], "infra")
        self.assertTrue(self.quota.decide_waiting)
        self.clock.advance(COOLDOWN_S + 1)
        self.assertEqual(self.decide(runtime, job)[2], "infra")  # the retry now fails with auth
        self.assertFalse(self.quota.decide_waiting)
        self.assertTrue(self.gate(runtime)())

    def test_an_own_fault_breaker_drops_a_quota_claim_but_a_rate_limit_breaker_keeps_it(self):
        runtime = self.runtime(Binder())
        self.quota.note_limited(self.clock())
        job = self.job()
        self.assertEqual(self.decide(runtime, job)[2], "infra")
        self.clock.advance(COOLDOWN_S + 1)
        view = _BreakerView(runtime, runtime.breakers["app_server"])
        view.record_failure("rate_limited")  # the limit again: the breaker is the quota's
        self.assertTrue(self.quota.decide_waiting)
        self.assertFalse(self.gate(runtime)())
        view.record_success()
        view.record_failure("auth")  # now the link's own fault
        self.assertTrue(self.gate(runtime)())
        self.assertFalse(self.quota.decide_waiting)

    def test_one_messages_cleanup_never_clears_another_claim(self):
        self.quota.note_limited(self.clock())
        runtime = self.runtime(Binder(reply(), reply(43)))
        first, second = self.job(), self.job(43)
        self.decide(runtime, first)
        self.decide(runtime, second)
        self.assertEqual(len(runtime._app_waiting), 2)
        runtime._note_app_wait(first["fingerprint"], False, False)
        self.assertEqual(set(runtime._app_waiting), {second["fingerprint"]})
        self.assertTrue(self.quota.decide_waiting)
        runtime._end_run("not-running")
        self.assertTrue(self.quota.decide_waiting)

    def test_expiry_consent_loss_and_shutdown_drop_the_claim(self):
        for label in ("expiry", "consent", "shutdown", "fallback"):
            with self.subTest(label):
                self.setUp()
                self.quota.note_limited(self.clock())
                runtime = self.runtime(Binder(), hosted=label == "fallback")
                job = self.job()
                if label == "fallback":
                    with patch("tg_triage.assistant_extractor.read_key", return_value="test"), \
                         patch("tg_triage.router_transport.deepseek_chat", return_value=reply()):
                        self.assertEqual(self.decide(runtime, job)[2], "done")
                    self.assertFalse(self.quota.decide_waiting)
                    continue
                self.assertEqual(self.decide(runtime, job)[2], "infra")
                self.assertTrue(self.quota.decide_waiting)
                if label == "expiry":
                    self.clock.advance(86400)
                    self.assertTrue(self.gate(runtime)())  # prune runs inside the gate; the cooldown is long over
                    self.assertEqual(runtime.attempts.status(job["fingerprint"]), "ESCALATED")
                elif label == "consent":
                    runtime.config = replace(runtime.config, model=replace(
                        runtime.config.model, cloud_consent=False, cloud_image_consent=False))
                    runtime.prune_pending()
                else:
                    runtime.close()
                self.assertFalse(self.quota.decide_waiting)


if __name__ == "__main__":
    unittest.main()
