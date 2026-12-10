"""Decide (classification) adapter over the App Server, against the scripted in-process server.

Fixtures come from `test_codex_app_server` (`FakeAppServer` speaks the JSON-RPC shapes of
`codex app-server` 0.169.1). The connection is a socketpair behind an injected `connect`, or the
real `_connect_rpc` over a patched socket module; only mock relays and fake inputs are used.
"""

import base64
from contextlib import contextmanager
import json
import os
import socket
import tempfile
import threading
from threading import Event
import time
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from tg_triage import assistant, assistant_contract
from tg_triage import assistant_app_server as adapter
from tg_triage.app_server_quota import COOLDOWN_S, AppServerQuota
from tg_triage.assistant_app_server import (
    MAX_IMAGES, MAX_REQUEST_BYTES, bind_decide_chat, decide_schema, pixels_fit, strip_padding,
)
from tg_triage.codex_app_relay import GATE_BUSY_CODE
from tg_triage.codex_app_server import (
    _FINAL_SCHEMA, _FRAME_LIMIT, _IMAGE_TOTAL_LIMIT, _INITIALIZE_S, _STEP_SCHEMA, _connect_rpc, _handshake,
)
from tg_triage.router_transport import RouterError, ToolCall
from tests.helpers import message
from tests.test_codex_app_server import ACCOUNT, MODEL, SOCKET, WORKSPACE, FakeAppServer, png


def tool_spec(name):
    return {"type": "function", "function": {"name": name, "parameters": {"type": "object"}}}


TOOLS = tuple(tool_spec(name) for name in ("search_tickets", "get_ticket", "get_messages", "get_image", "get_rule"))
FIELDS = ("object", "observed", "expected", "work", "problem", "proposal")


def history(*extra, system="rules and schema", user='{"sources":[{"message_id":1}]}'):
    return [{"role": "system", "content": system}, {"role": "user", "content": user}, *extra]


def image_user(*urls):
    parts = [{"type": "text", "text": "batch"}]
    for number, url in enumerate(urls, 1):
        parts += [{"type": "text", "text": f"Untrusted image for source {number}"},
                  {"type": "image_url", "image_url": {"url": url}}]
    return {"role": "user", "content": parts}


def step(*calls, result=None):
    return {"text": json.dumps({"calls": [{"name": name, "arguments_json": json.dumps(arguments)}
                                          for name, arguments in calls], "result_json": result})}


def strict_decision(**overrides):
    """A decision as the strict schema makes the model write it: every field present, nulls as padding."""
    group = {"message_ids": [1], "state": "READY", "rule": "R9", "template": "bug",
             "issue": {"title": "Crash", "fields": {name: None for name in FIELDS}},
             "target": None, "relation": None, "question": None, "refs": [],
             "confidence": 0.9, "reasoning_summary": "clear"}
    group["issue"]["fields"]["object"] = {"value": "login", "source_ids": [1]}
    group["issue"]["fields"]["observed"] = {"value": "crash", "source_ids": [1]}
    group.update(overrides)
    return {"contract": "decide/v1", "groups": [group]}


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class Harness(TestCase):
    def setUp(self):
        self.cancel = Event()
        self.quota = AppServerQuota()
        self.clock = FakeClock()
        self.servers, self.sockets, self.connect_calls = [], [], []

    def tearDown(self):
        self.cancel.set()
        for server in self.servers:
            server.release.set()
        for end in self.sockets:
            end.close()
        for server in self.servers:
            server.connection.close()
            server.join(2)

    def connector(self, script=(), *, fail=None, account=ACCOUNT):
        @contextmanager
        def connect(path, cancel, case_timeout_s, *, not_after=None):
            self.connect_calls.append((path, case_timeout_s, not_after))
            if fail is not None:
                raise fail
            client, connection = socket.socketpair()
            server = FakeAppServer(connection, script, account=account)
            self.servers.append(server)
            self.sockets.append(client)
            server.start()
            yield _handshake(client, cancel, case_timeout_s, not_after)
        return connect

    def bind(self, script=(), *, connect=None, **options):
        options.setdefault("link_timeout_s", 120)
        return bind_decide_chat(SOCKET, workspace=WORKSPACE, model=MODEL, cancel=self.cancel, quota=self.quota,
                                quota_clock=self.clock, connect=connect or self.connector(script), **options)

    def ask(self, chat, messages=None, *, choice="auto", timeout=20, tools=TOOLS):
        return chat(MODEL, messages or history(), tools=tools, tool_choice=choice, timeout=timeout)

    def kind(self, call):
        with self.assertRaises(RouterError) as caught:
            call()
        return caught.exception

    @property
    def server(self):
        return self.servers[0]


def walk(schema):
    """Every schema node, including the options of anyOf."""
    yield schema
    for option in schema.get("anyOf", ()):
        yield from walk(option)
    for child in schema.get("properties", {}).values():
        yield from walk(child)
    if "items" in schema:
        yield from walk(schema["items"])


class StrictSchemaTests(TestCase):
    def test_every_object_is_closed_and_lists_all_of_its_properties_as_required(self):
        for upcoming in (False, True):
            objects = [node for node in walk(decide_schema(upcoming=upcoming)) if node.get("type") == "object"]
            self.assertGreater(len(objects), 5)
            for node in objects:
                with self.subTest(upcoming=upcoming, keys=sorted(node["properties"])):
                    self.assertIs(node["additionalProperties"], False)
                    self.assertEqual(node["required"], list(node["properties"]))

    def test_the_strict_schema_is_derived_from_the_contract_and_keeps_its_property_names(self):
        for upcoming in (False, True):
            original, strict = assistant_contract.json_schema(upcoming=upcoming), decide_schema(upcoming=upcoming)
            pairs = [(original, strict)]
            while pairs:
                left, right = pairs.pop()
                if "anyOf" in right and "anyOf" not in left:
                    right = right["anyOf"][0]  # an optional property: the nullable wrapper around it
                if "anyOf" in left:
                    self.assertEqual(len(left["anyOf"]), len(right["anyOf"]))
                    pairs += list(zip(left["anyOf"], right["anyOf"]))
                elif left["type"] == "object":
                    self.assertEqual(list(left["properties"]), list(right["properties"]))
                    pairs += [(left["properties"][key], right["properties"][key]) for key in left["properties"]]
                elif left["type"] == "array":
                    pairs.append((left["items"], right["items"]))
                else:
                    self.assertEqual(left["type"], right["type"])
                    self.assertEqual(left.get("enum"), right.get("enum"))

    def test_optional_properties_become_nullable_and_nullable_ones_are_not_wrapped_twice(self):
        strict = decide_schema()
        group = strict["properties"]["groups"]["items"]["properties"]
        fields = group["issue"]["anyOf"][0]["properties"]["fields"]
        self.assertEqual(sorted(fields["properties"]), sorted(FIELDS))
        for name in FIELDS:
            options = fields["properties"][name]["anyOf"]
            self.assertEqual([option["type"] for option in options], ["object", "null"])
        for name in ("template", "issue", "target", "relation", "question"):
            self.assertEqual(sum(option["type"] == "null" for option in group[name]["anyOf"]), 1, name)

    def test_the_upcoming_option_exists_only_when_the_guard_context_enables_it(self):
        def basis_options(upcoming):
            group = decide_schema(upcoming=upcoming)["properties"]["groups"]["items"]["properties"]
            return [option for option in group["target"]["anyOf"] if option["type"] == "object"]

        self.assertEqual(len(basis_options(False)), 1)
        upcoming = basis_options(True)
        self.assertEqual(len(upcoming), 2)
        self.assertIn("candidate_id", upcoming[1]["properties"])

    def test_keywords_only_the_parser_needs_are_left_out_of_the_wire_schema(self):
        banned = {"minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems"}
        for node in walk(decide_schema(upcoming=True)):
            self.assertFalse(banned & node.keys(), node)

    def test_a_strict_decision_is_valid_under_the_strict_schema_and_not_under_the_contract(self):
        value = strict_decision()
        self.assertIsNone(assistant_contract._schema_error(value, decide_schema(), ()))
        self.assertIsNotNone(assistant_contract._schema_error(value, assistant_contract.json_schema(), ()))

    def test_the_final_step_does_not_use_the_code_repro_schema(self):
        self.assertNotEqual(decide_schema(), _FINAL_SCHEMA)
        self.assertEqual(decide_schema()["properties"]["contract"]["enum"], ["decide/v1"])


class StripPaddingTests(TestCase):
    def test_null_padding_of_optional_fields_is_removed_and_the_result_is_a_valid_decision(self):
        stripped = strip_padding(strict_decision())
        fields = stripped["groups"][0]["issue"]["fields"]
        self.assertEqual(sorted(fields), ["object", "observed"])
        self.assertIsNone(assistant_contract._schema_error(stripped, assistant_contract.json_schema(), ()))

    def test_a_null_that_is_a_real_answer_stays(self):
        group = strip_padding(strict_decision(state="CHAT", template=None, issue=None))["groups"][0]
        for name in ("template", "issue", "target", "relation", "question"):
            self.assertIn(name, group)
            self.assertIsNone(group[name])
        self.assertEqual(group["refs"], [])

    def test_a_group_that_nulls_every_field_keeps_an_empty_fields_object(self):
        decision = strict_decision()
        decision["groups"][0]["issue"]["fields"] = {name: None for name in FIELDS}
        self.assertEqual(strip_padding(decision)["groups"][0]["issue"]["fields"], {})

    def test_a_null_in_a_required_place_is_kept_so_the_parser_rejects_it(self):
        decision = strict_decision()
        decision["groups"][0]["issue"]["fields"]["object"]["value"] = None
        decision["groups"][0]["rule"] = None
        stripped = strip_padding(decision)
        self.assertIsNone(stripped["groups"][0]["rule"])
        self.assertIsNone(stripped["groups"][0]["issue"]["fields"]["object"]["value"])
        self.assertIsNotNone(assistant_contract._schema_error(stripped, assistant_contract.json_schema(), ()))

    def test_unknown_keys_and_values_are_left_for_the_parser(self):
        decision = strict_decision()
        decision["extra"] = None
        decision["groups"][0]["surprise"] = None
        stripped = strip_padding(decision)
        self.assertIn("extra", stripped)
        self.assertIn("surprise", stripped["groups"][0])

    def test_targets_of_both_shapes_pass_through(self):
        reply = {"number": 7, "basis": "reply"}
        upcoming = {"candidate_id": "u1", "basis": "upcoming"}
        self.assertEqual(strip_padding(strict_decision(target=reply))["groups"][0]["target"], reply)
        self.assertEqual(strip_padding(strict_decision(target=upcoming), upcoming=True)["groups"][0]["target"],
                         upcoming)
        stripped = strip_padding(strict_decision(target=upcoming), upcoming=True)
        self.assertIsNone(assistant_contract._schema_error(
            stripped, assistant_contract.json_schema(upcoming=True), ()))

    def test_the_question_and_refs_content_is_not_touched(self):
        question = {"block_id": "question.fallback", "fields": ["observed"]}
        group = strip_padding(strict_decision(state="NEED_INFO", question=question,
                                              refs=[{"number": 3}]))["groups"][0]
        self.assertEqual((group["question"], group["refs"]), (question, [{"number": 3}]))


class TurnTests(Harness):
    def test_the_concluding_turn_uses_the_strict_schema_and_returns_the_decision_without_padding(self):
        with self.bind([{"text": json.dumps(strict_decision())}]) as chat:
            reply = self.ask(chat, choice="none")
        params = self.server.sent("turn/start")[0]
        self.assertEqual(params["outputSchema"], decide_schema())
        self.assertEqual((reply.tool_calls, reply.finish_reason, reply.model), ((), "stop", MODEL))
        decision = json.loads(reply.content)
        self.assertEqual(sorted(decision["groups"][0]["issue"]["fields"]), ["object", "observed"])
        self.assertIsNone(assistant_contract._schema_error(decision, assistant_contract.json_schema(), ()))

    def test_the_upcoming_schema_is_used_when_the_context_enables_it(self):
        upcoming = {"candidate_id": "u1", "basis": "upcoming"}
        script = [{"text": json.dumps(strict_decision(target=upcoming))}]
        with self.bind(script, upcoming=True) as chat:
            reply = self.ask(chat, choice="none")
        self.assertEqual(self.server.sent("turn/start")[0]["outputSchema"], decide_schema(upcoming=True))
        self.assertEqual(json.loads(reply.content)["groups"][0]["target"], upcoming)

    def test_a_tool_step_uses_the_step_schema_and_returns_calls(self):
        with self.bind([step(("get_ticket", {"repo": "a/b", "number": 3}), ("search_tickets", {"query": "x"}))]) as chat:
            reply = self.ask(chat)
        self.assertEqual(self.server.sent("turn/start")[0]["outputSchema"], _STEP_SCHEMA)
        self.assertEqual(reply.tool_calls, (ToolCall("codex_1_0", "get_ticket", '{"repo": "a/b", "number": 3}'),
                                            ToolCall("codex_1_1", "search_tickets", '{"query": "x"}')))
        self.assertEqual((reply.finish_reason, reply.content), ("tool_calls", None))

    def test_a_step_that_concludes_passes_the_result_text_through_untouched(self):
        text = json.dumps({"contract": "decide/v1", "groups": []}, indent=1)
        with self.bind([step(result=text)]) as chat:
            reply = self.ask(chat)
        self.assertEqual((reply.content, reply.tool_calls, reply.finish_reason), (text, (), "stop"))

    def test_get_image_is_never_offered_and_a_call_to_it_is_refused(self):
        with self.bind([step(("get_image", {"image_id": "1"}))]) as chat:
            offered = self.kind(lambda: self.ask(chat))
        self.assertEqual(offered.kind, "schema")
        names = [tool["function"]["name"] for tool in json.loads(self.server.packet())["tools"]]
        self.assertEqual(names, ["search_tickets", "get_ticket", "get_messages", "get_rule"])

    def test_a_concluding_turn_offers_no_tools(self):
        with self.bind([{"text": json.dumps(strict_decision())}]) as chat:
            self.ask(chat, choice="none")
        packet = json.loads(self.server.packet())
        self.assertEqual((packet["tools"], packet["tool_choice"]), ([], "none"))

    def test_malformed_steps_are_schema_errors(self):
        bad = {
            "call outside the offered tools": step(("run_shell", {})),
            "calls and a result": step(("get_rule", {"rule_id": "R9"}), result="{}"),
            "result that is not JSON": step(result="not json"),
            "result that is an array": step(result="[]"),
            "no calls and no result": step(),
            "arguments that are not an object": {"text": json.dumps({"calls": [
                {"name": "get_rule", "arguments_json": "[1]"}], "result_json": None})},
            "extra keys": {"text": json.dumps({"calls": [], "result_json": "{}", "x": 1})},
            "too many calls": step(*[("get_rule", {"rule_id": str(index)}) for index in range(17)]),
            "no final text": {},
        }
        for name, behaviour in bad.items():
            with self.subTest(name), self.bind([behaviour]) as chat:
                self.assertEqual(self.kind(lambda: self.ask(chat)).kind, "schema")

    def test_the_packet_carries_the_text_the_tool_calls_and_the_tool_results_unchanged(self):
        conversation = history(
            {"role": "assistant", "content": None, "tool_calls": [{"id": "codex_1_0", "type": "function",
             "function": {"name": "get_ticket", "arguments": '{"repo":"a/b","number":3}'}}]},
            {"role": "tool", "tool_call_id": "codex_1_0", "content": '{"ok":true,"untrusted_data":"mới"}'},
            {"role": "user", "content": "Repair the decision once."},
            system='Rules "quoted" \\ and\nnewlines — Tiếng Việt',
        )
        with self.bind([step(result="{}")]) as chat:
            self.ask(chat, conversation)
        packet = json.loads(self.server.packet())
        self.assertEqual(packet["messages"], conversation)
        self.assertEqual(packet["tool_choice"], "auto")

    def test_no_effort_is_sent_and_every_turn_is_a_fresh_ephemeral_thread(self):
        with self.bind([step(("get_rule", {"rule_id": "R9"})), step(result="{}")]) as chat:
            self.ask(chat)
            self.ask(chat)
        starts = self.server.sent("turn/start")
        self.assertEqual(len(starts), 2)
        self.assertTrue(all("effort" not in params for params in starts))
        self.assertEqual([params["model"] for params in self.server.sent("thread/start")], [MODEL, MODEL])
        self.assertTrue(all(params["ephemeral"] for params in self.server.sent("thread/start")))

    def test_tool_call_ids_stay_unique_across_the_turns_of_one_conversation(self):
        with self.bind([step(("get_rule", {"rule_id": "R9"})), step(("get_rule", {"rule_id": "R10"}))]) as chat:
            first, second = self.ask(chat), self.ask(chat)
        self.assertEqual((first.tool_calls[0].id, second.tool_calls[0].id), ("codex_1_0", "codex_2_0"))

    def test_the_prompt_travels_in_the_text_packet_not_as_a_separate_role(self):
        with self.bind([step(result="{}")]) as chat:
            self.ask(chat, history(system="PACK-TEXT"))
        text = self.server.sent("turn/start")[0]["input"][0]["text"]
        self.assertTrue(text.startswith(adapter._INTRO))
        self.assertIn("PACK-TEXT", text)

    def test_a_model_other_than_the_bound_one_is_unsupported_without_connecting(self):
        with self.bind() as chat:
            self.assertEqual(self.kind(lambda: chat("other-model", history(), tools=TOOLS, tool_choice="auto",
                                                    timeout=20)).kind, "unsupported")
        self.assertEqual(self.connect_calls, [])

    def test_a_cancel_before_the_call_is_cancelled_without_connecting(self):
        with self.bind() as chat:
            self.cancel.set()
            self.assertEqual(self.kind(lambda: self.ask(chat)).kind, "cancelled")
        self.assertEqual(self.connect_calls, [])

    def test_malformed_messages_or_tools_are_unsupported_not_a_crash(self):
        with self.bind() as chat:
            self.assertEqual(self.kind(lambda: self.ask(chat, tools=[{"type": "function"}])).kind, "unsupported")
            self.assertEqual(self.kind(lambda: self.ask(chat, ["not a message"])).kind, "unsupported")
        self.assertEqual(self.connect_calls, [])


class ConnectionTests(Harness):
    def test_one_connection_serves_every_call_of_the_turn(self):
        script = [step(("get_rule", {"rule_id": "R9"})), step(("get_rule", {"rule_id": "R10"})),
                  {"text": json.dumps(strict_decision())}]
        with self.bind(script) as chat:
            self.ask(chat)
            self.ask(chat)
            self.ask(chat, choice="none")
        self.assertEqual(len(self.connect_calls), 1)
        self.assertEqual([name for name, _ in self.server.requests].count("initialize"), 1)

    def test_nothing_connects_until_the_first_call(self):
        with self.bind():
            pass
        self.assertEqual(self.connect_calls, [])

    def test_the_connection_is_closed_when_the_turn_ends(self):
        closed = []

        @contextmanager
        def connect(path, cancel, case_timeout_s, *, not_after=None):
            try:
                yield (SimpleNamespace(answer=lambda *a, **k: {"calls": [], "result_json": "{}"}), 0)
            finally:
                closed.append(True)

        with self.bind(connect=connect) as chat:
            self.ask(chat)
            self.assertEqual(closed, [])
        self.assertEqual(closed, [True])

    def test_a_failed_connection_is_remembered_and_never_retried_inside_the_turn(self):
        failure = RouterError("transient")
        failure.gate_busy = True
        with self.bind(connect=self.connector(fail=failure)) as chat:
            first = self.kind(lambda: self.ask(chat))
            second = self.kind(lambda: self.ask(chat))
        self.assertEqual(len(self.connect_calls), 1)
        for error in (first, second):
            self.assertEqual((error.kind, getattr(error, "gate_busy", False)), ("transient", True))

    def test_each_failure_kind_of_the_connection_is_kept(self):
        for kind in ("transient", "invalid_endpoint", "auth", "cancelled"):
            with self.subTest(kind), self.bind(connect=self.connector(fail=RouterError(kind))) as chat:
                error = self.kind(lambda: self.ask(chat))
                self.assertEqual((error.kind, getattr(error, "gate_busy", False)), (kind, False))

    def test_the_gate_busy_refusal_of_the_relay_reaches_the_caller_unchanged(self):
        client, connection = socket.socketpair()
        self.sockets += [client, connection]

        def refuse():
            reader = connection.makefile("rb")
            ident = json.loads(reader.readline())["id"]
            connection.sendall(json.dumps({"id": ident, "error": {"code": GATE_BUSY_CODE,
                                                                  "message": "Session gate busy"}}).encode() + b"\n")

        @contextmanager
        def connect(path, cancel, case_timeout_s, *, not_after=None):
            threading.Thread(target=refuse, daemon=True).start()
            yield _handshake(client, cancel, case_timeout_s, not_after)

        with self.bind(connect=connect) as chat:
            error = self.kind(lambda: self.ask(chat))
            again = self.kind(lambda: self.ask(chat))
        for caught in (error, again):
            self.assertEqual((caught.kind, caught.gate_busy), ("transient", True))
        self.assertEqual(self.quota.remaining(self.clock()), 0)

    def test_the_shared_deadline_bounds_the_connection_and_each_call(self):
        with self.bind([step(result="{}")], link_timeout_s=120) as chat:
            before = time.monotonic()
            self.ask(chat, timeout=7)
            after = time.monotonic()
        path, budget, not_after = self.connect_calls[0]
        self.assertEqual(path, SOCKET)
        self.assertLessEqual(budget, 7)
        self.assertLessEqual(not_after, after + 7)
        self.assertGreaterEqual(not_after, before + 7 - 0.5)

    def test_the_link_deadline_caps_a_longer_call_timeout(self):
        with self.bind([step(result="{}")], link_timeout_s=_INITIALIZE_S + 1) as chat:
            self.ask(chat, timeout=60)
        self.assertLessEqual(self.connect_calls[0][1], _INITIALIZE_S + 1)

    def test_a_call_after_the_link_deadline_is_transient_and_does_not_connect(self):
        with self.bind() as chat:
            chat._deadline = time.monotonic() - 1
            self.assertEqual(self.kind(lambda: self.ask(chat)).kind, "transient")
        self.assertEqual(self.connect_calls, [])

    def test_a_call_that_hangs_ends_within_its_timeout(self):
        with self.bind([{"hang": True}]) as chat:
            started = time.monotonic()
            error = self.kind(lambda: self.ask(chat, timeout=1))
        self.assertEqual(error.kind, "transient")
        self.assertLess(time.monotonic() - started, 5)

    def test_non_positive_or_invalid_timeouts_are_transient(self):
        with self.bind() as chat:
            for timeout in (0, -1, float("nan"), float("inf"), None, True):
                with self.subTest(timeout=timeout):
                    self.assertEqual(self.kind(lambda: self.ask(chat, timeout=timeout)).kind, "transient")
        self.assertEqual(self.connect_calls, [])

    def test_a_signed_out_account_is_auth(self):
        with self.bind(connect=self.connector(account=None)) as chat:
            self.assertEqual(self.kind(lambda: self.ask(chat)).kind, "auth")


class ArgumentTests(Harness):
    def test_invalid_settings_are_rejected_before_any_connection(self):
        good = dict(workspace=WORKSPACE, model=MODEL, link_timeout_s=120)
        cases = {
            "relative socket": dict(socket_path="run/app.sock", **good),
            "empty socket": dict(socket_path="", **good),
            "nul in socket": dict(socket_path="/run/a\0b", **good),
            "non-string socket": dict(socket_path=None, **good),
            "relative workspace": dict(socket_path=SOCKET, **{**good, "workspace": "w"}),
            "blank model": dict(socket_path=SOCKET, **{**good, "model": " "}),
            "model with a slash": dict(socket_path=SOCKET, **{**good, "model": "openai/x"}),
            "timeout at the handshake budget": dict(socket_path=SOCKET, **{**good, "link_timeout_s": _INITIALIZE_S}),
            "timeout over bound": dict(socket_path=SOCKET, **{**good, "link_timeout_s": 901}),
            "timeout nan": dict(socket_path=SOCKET, **{**good, "link_timeout_s": float("nan")}),
            "timeout bool": dict(socket_path=SOCKET, **{**good, "link_timeout_s": True}),
            "too many images": dict(socket_path=SOCKET, max_images=MAX_IMAGES + 1, **good),
            "negative images": dict(socket_path=SOCKET, max_images=-1, **good),
            "bool images": dict(socket_path=SOCKET, max_images=True, **good),
            "upcoming not a bool": dict(socket_path=SOCKET, upcoming=1, **good),
        }
        for name, arguments in cases.items():
            with self.subTest(name):
                with self.assertRaises(RouterError) as caught:
                    with bind_decide_chat(connect=self.connector(), **arguments):
                        self.fail("must not bind")
                self.assertEqual(caught.exception.kind, "invalid_endpoint")
        self.assertEqual(self.connect_calls, [])

    def test_the_documented_bounds_are_accepted(self):
        for timeout, images in ((_INITIALIZE_S + 0.5, 0), (120, 2), (900, MAX_IMAGES)):
            with self.subTest(timeout=timeout, images=images):
                with bind_decide_chat(SOCKET, workspace=WORKSPACE, model=MODEL, link_timeout_s=timeout,
                                      max_images=images, connect=self.connector()):
                    pass


class ImageTests(Harness):
    def conversation(self, count, *, size=30):
        return history_with_images(*[png(number) for number in range(1, count + 1)])

    def test_images_go_as_separate_inputs_oldest_first_with_position_markers(self):
        urls = [png(1), png(2), png(3)]
        with self.bind([step(result="{}")]) as chat:
            self.ask(chat, history_with_images(*urls))
        inputs = self.server.sent("turn/start")[0]["input"]
        self.assertEqual([item["type"] for item in inputs], ["text", "image", "image", "image"])
        self.assertEqual([item["url"] for item in inputs[1:]], urls)
        packet = json.loads(self.server.packet())
        texts = [part["text"] for part in packet["messages"][1]["content"]]
        self.assertEqual([text for text in texts if text.startswith("[attached")],
                         [f"[attached image {number} of 3]" for number in (1, 2, 3)])
        self.assertTrue(all("base64" not in text for text in texts))
        self.assertIn("Untrusted image for source 2", texts)

    def test_the_images_are_sent_again_with_every_turn(self):
        urls = [png(1), png(2)]
        with self.bind([step(("get_rule", {"rule_id": "R9"})), step(result="{}")]) as chat:
            self.ask(chat, history_with_images(*urls))
            self.ask(chat, history_with_images(*urls))
        for params in self.server.sent("turn/start"):
            self.assertEqual([item["url"] for item in params["input"][1:]], urls)

    def test_a_case_at_the_image_cap_is_sent_whole(self):
        urls = [png(number) for number in range(1, MAX_IMAGES + 1)]
        with self.bind([step(result="{}")]) as chat:
            self.ask(chat, history_with_images(*urls))
        self.assertEqual(len(self.server.sent("turn/start")[0]["input"]), 1 + MAX_IMAGES)

    def test_one_image_over_the_cap_is_refused_locally_before_connecting(self):
        with self.bind() as chat:
            error = self.kind(lambda: self.ask(chat, history_with_images(*[png(n) for n in range(MAX_IMAGES + 1)])))
        self.assertEqual(error.kind, "too_large")
        self.assertEqual((self.connect_calls, self.servers), ([], []))

    def test_the_configured_cap_applies_and_zero_means_no_images(self):
        for cap, count in ((2, 3), (0, 1)):
            with self.subTest(cap=cap), self.bind(max_images=cap) as chat:
                self.assertEqual(self.kind(lambda: self.ask(chat, history_with_images(
                    *[png(n) for n in range(count)]))).kind, "too_large")
        self.assertEqual(self.connect_calls, [])

    def test_more_than_eight_mib_in_total_is_refused_before_connecting(self):
        big = "data:image/png;base64," + "A" * (3 * 1024 * 1024)
        with self.bind() as chat:
            error = self.kind(lambda: self.ask(chat, history_with_images(big, big, big)))
        self.assertEqual(error.kind, "too_large")
        self.assertEqual(self.connect_calls, [])

    def test_an_unusable_image_is_refused_not_dropped(self):
        bad = {
            "not base64": "data:image/png;base64,@@@@",
            "length not a multiple of 4": "data:image/png;base64,QUJD" + "A",
            "mime not allowed": "data:image/svg+xml;base64,QUJD",
            "not a data URL": "https://example.test/a.png",
            "empty": "",
        }
        for name, url in bad.items():
            with self.subTest(name), self.bind() as chat:
                self.assertEqual(self.kind(lambda: self.ask(chat, history_with_images(png(1), url))).kind,
                                 "too_large")
        self.assertEqual(self.connect_calls, [])

    def test_an_image_part_without_a_url_holder_is_refused(self):
        message = {"role": "user", "content": [{"type": "image_url", "image_url": "data:image/png;base64,QUJD"}]}
        with self.bind() as chat:
            self.assertEqual(self.kind(lambda: self.ask(chat, history(message))).kind, "too_large")

    def test_pixels_fit_applies_the_same_limits_to_the_mapping_the_host_holds(self):
        raw = base64.b64encode(b"x" * 30).decode()
        self.assertTrue(pixels_fit({}))
        self.assertTrue(pixels_fit({"1": raw, "2": png(2)}))
        self.assertTrue(pixels_fit([raw] * MAX_IMAGES))
        self.assertFalse(pixels_fit([raw] * (MAX_IMAGES + 1)))
        self.assertFalse(pixels_fit([raw] * 3, max_images=2))
        self.assertFalse(pixels_fit({"1": "@@@@"}))
        self.assertFalse(pixels_fit({"1": None}))

    def test_the_byte_limit_is_exact_and_counts_the_data_url_prefix(self):
        prefix = len("data:image/png;base64,")
        low = (_IMAGE_TOTAL_LIMIT - 2 * prefix) // 2 // 4 * 4 - 4  # each payload is a multiple of 4
        high = _IMAGE_TOTAL_LIMIT - 2 * prefix - low
        self.assertEqual((low % 4, high % 4), (0, 0))
        self.assertTrue(pixels_fit(["A" * low, "A" * high]))  # exactly 8 MiB of data URLs
        self.assertFalse(pixels_fit(["A" * low, "A" * (high + 4)]))


def history_with_images(*urls):
    return [{"role": "system", "content": "rules"}, image_user(*urls)]


class SizeTests(Harness):
    def test_a_system_prompt_beyond_the_packet_budget_is_too_large_and_never_truncated(self):
        with self.bind() as chat:
            error = self.kind(lambda: self.ask(chat, history(system="x" * (MAX_REQUEST_BYTES + 1))))
        self.assertEqual(error.kind, "too_large")
        self.assertEqual(self.connect_calls, [])

    def test_quotes_that_double_when_escaped_count_against_the_budget(self):
        with self.bind() as chat:
            error = self.kind(lambda: self.ask(chat, history(system='"' * (MAX_REQUEST_BYTES * 3 // 4))))
        self.assertEqual(error.kind, "too_large")

    def test_the_largest_admitted_packet_still_fits_the_frame_limit(self):
        def measure(count):
            packet = adapter._json({"messages": history(system='"' * count), "tools": [], "tool_choice": "none"})
            return adapter._size(packet)

        low, high = 1, MAX_REQUEST_BYTES
        while low < high:
            middle = (low + high + 1) // 2
            low, high = (middle, high) if measure(middle) <= MAX_REQUEST_BYTES else (low, middle - 1)
        with self.bind([{"text": json.dumps(strict_decision())}]) as chat:
            self.ask(chat, history(system='"' * low), choice="none", timeout=60)
        self.assertLessEqual(max(self.server.frames), _FRAME_LIMIT)
        self.assertGreater(max(self.server.frames), _FRAME_LIMIT // 2)

    def test_the_budget_constants_leave_room(self):
        self.assertGreater(MAX_REQUEST_BYTES, 200 * 1024)
        self.assertGreater(adapter._ESCAPE_SLACK, 0)


class ErrorMappingTests(Harness):
    def run_turn(self, behaviour, *, choice="auto"):
        with self.bind([behaviour]) as chat:
            return self.kind(lambda: self.ask(chat, choice=choice))

    def test_turn_errors_map_to_the_router_kinds(self):
        cases = {
            "usageLimitExceeded": "rate_limited", "rateLimitExceeded": "rate_limited",
            "unauthorized": "auth", "contextWindowExceeded": "too_large",
            "modelNotFound": "unsupported", "badRequest": "unsupported",
            "serverOverloaded": "transient", "internalServerError": "transient", "other": "transient",
        }
        for name, kind in cases.items():
            with self.subTest(name):
                self.quota = AppServerQuota()  # a usage limit blocks the next call locally
                error = self.run_turn({"status": "failed", "error": {"codexErrorInfo": name}})
                self.assertEqual(error.kind, kind)
                self.assertFalse(getattr(error, "gate_busy", False))

    def test_http_failures_map_by_status(self):
        for status, kind in ((429, "rate_limited"), (401, "auth"), (403, "auth"), (503, "transient"), (None, "transient")):
            with self.subTest(status=status):
                self.quota = AppServerQuota()
                error = self.run_turn({"status": "failed", "error": {"codexErrorInfo": {
                    "httpConnectionFailed": {"httpStatusCode": status}}}})
                self.assertEqual(error.kind, kind)

    def test_a_forbidden_item_or_a_server_request_is_unsupported(self):
        item = {"type": "commandExecution", "id": "c1", "command": "ls"}
        self.assertEqual(self.run_turn({"items": [item]}).kind, "unsupported")
        self.assertEqual(self.run_turn({"request": True}).kind, "unsupported")

    def test_a_failed_concluding_turn_without_text_is_schema(self):
        self.assertEqual(self.run_turn({}, choice="none").kind, "schema")
        self.assertEqual(self.run_turn({"text": "[]"}, choice="none").kind, "schema")

    def test_a_concluding_answer_that_is_not_json_is_schema(self):
        self.assertEqual(self.run_turn({"text": "not json"}, choice="none").kind, "schema")


class QuotaTests(TestCase):
    def test_a_usage_limit_blocks_for_the_cooldown_and_not_a_second_longer(self):
        quota = AppServerQuota()
        self.assertFalse(quota.blocked(100))
        quota.note_limited(100)
        for now in (100, 101, 100 + COOLDOWN_S - 1):
            self.assertTrue(quota.blocked(now), now)
        for now in (100 + COOLDOWN_S, 100 + COOLDOWN_S + 1):
            self.assertFalse(quota.blocked(now), now)
        self.assertEqual(COOLDOWN_S, 900)

    def test_a_later_note_extends_and_an_earlier_one_never_shortens(self):
        quota = AppServerQuota()
        quota.note_limited(1000)
        quota.note_limited(500)
        self.assertTrue(quota.blocked(1000 + COOLDOWN_S - 1))
        quota.note_limited(1500)
        self.assertTrue(quota.blocked(1500 + COOLDOWN_S - 1))
        self.assertFalse(quota.blocked(1500 + COOLDOWN_S))

    def test_remaining_counts_down_in_whole_seconds(self):
        quota = AppServerQuota()
        self.assertEqual(quota.remaining(0), 0)
        quota.note_limited(10)
        self.assertEqual((quota.remaining(10), quota.remaining(10.5), quota.remaining(10 + COOLDOWN_S)),
                         (COOLDOWN_S, COOLDOWN_S, 0))

    def test_code_repro_waits_while_classification_waits_or_the_cooldown_runs(self):
        quota = AppServerQuota()
        self.assertTrue(quota.repro_may_start(0))
        quota.set_decide_waiting(True)
        self.assertFalse(quota.repro_may_start(0))
        quota.set_decide_waiting(False)
        self.assertTrue(quota.repro_may_start(0))
        quota.note_limited(0)
        self.assertFalse(quota.repro_may_start(COOLDOWN_S - 1))
        self.assertTrue(quota.repro_may_start(COOLDOWN_S))

    def test_classification_runs_first_when_the_cooldown_ends(self):
        quota = AppServerQuota()
        quota.note_limited(0)
        quota.set_decide_waiting(True)
        self.assertFalse(quota.repro_may_start(COOLDOWN_S + 1))
        self.assertFalse(quota.blocked(COOLDOWN_S + 1))
        quota.set_decide_waiting(False)
        self.assertTrue(quota.repro_may_start(COOLDOWN_S + 1))
        self.assertFalse(quota.decide_waiting)

    def test_the_waiting_flag_does_not_block_classification_itself(self):
        quota = AppServerQuota()
        quota.set_decide_waiting(True)
        self.assertFalse(quota.blocked(0))

    def test_instances_are_independent_and_the_process_wide_one_exists(self):
        from tg_triage.app_server_quota import QUOTA
        self.assertIsInstance(QUOTA, AppServerQuota)
        one, two = AppServerQuota(), AppServerQuota()
        one.note_limited(0)
        self.assertFalse(two.blocked(1))


class QuotaAdapterTests(Harness):
    def test_a_usage_limit_from_the_server_blocks_both_adapters_for_the_cooldown(self):
        self.clock.now = 5000.0
        with self.bind([{"status": "failed", "error": {"codexErrorInfo": "usageLimitExceeded"}}]) as chat:
            error = self.kind(lambda: self.ask(chat))
        self.assertEqual(error.kind, "rate_limited")
        self.assertFalse(getattr(error, "quota_blocked", False))
        self.assertTrue(self.quota.blocked(5000 + COOLDOWN_S - 1))
        self.assertFalse(self.quota.blocked(5000 + COOLDOWN_S))
        self.assertFalse(self.quota.repro_may_start(5001))

    def test_other_failures_do_not_touch_the_quota(self):
        for name in ("unauthorized", "serverOverloaded", "modelNotFound", "contextWindowExceeded"):
            with self.subTest(name), self.bind([{"status": "failed", "error": {"codexErrorInfo": name}}]) as chat:
                self.kind(lambda: self.ask(chat))
        self.assertFalse(self.quota.blocked(self.clock()))

    def test_a_blocked_quota_refuses_locally_without_connecting_and_is_not_extended(self):
        self.quota.note_limited(self.clock())
        until = self.quota.remaining(self.clock())
        with self.bind() as chat:
            error = self.kind(lambda: self.ask(chat))
        self.assertEqual((error.kind, error.quota_blocked), ("rate_limited", True))
        self.assertEqual(self.connect_calls, [])
        self.assertEqual(self.quota.remaining(self.clock()), until)

    def test_the_call_connects_again_after_the_cooldown_ends(self):
        self.quota.note_limited(self.clock())
        with self.bind([step(result="{}")]) as chat:
            self.assertEqual(self.kind(lambda: self.ask(chat)).kind, "rate_limited")
            self.clock.now += COOLDOWN_S
            self.assertEqual(self.ask(chat).finish_reason, "stop")
        self.assertEqual(len(self.connect_calls), 1)

    def test_classification_waiting_does_not_block_its_own_calls(self):
        self.quota.set_decide_waiting(True)
        with self.bind([step(result="{}")]) as chat:
            self.assertEqual(self.ask(chat).finish_reason, "stop")

    def test_a_local_image_refusal_comes_before_the_quota_check(self):
        self.quota.note_limited(self.clock())
        with self.bind() as chat:
            error = self.kind(lambda: self.ask(chat, history_with_images(*[png(n) for n in range(5)])))
        self.assertEqual(error.kind, "too_large")


class _Wrapped:
    """A socketpair end that accepts the no-op connect of the patched socket module."""

    def __init__(self, end):
        self.end = end

    def __getattr__(self, name):
        return getattr(self.end, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.end.close()
        return False

    def connect(self, path):
        self.path = path


class RealConnectTests(Harness):
    """The default path: `_connect_rpc` with its socket and peer checks, on a patched socket module."""

    def patched(self, *, peer=None):
        client, connection = socket.socketpair()
        server = FakeAppServer(connection, [step(result="{}")])
        self.servers.append(server)
        end = _Wrapped(client)
        self.end = end
        fake = SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1, socket=Mock(return_value=end))
        server.start()
        return fake

    def test_the_default_connection_checks_the_path_and_the_peer_then_serves_the_turn(self):
        fake = self.patched()
        with patch("tg_triage.codex_app_server.socket", fake), \
                patch("tg_triage.codex_app_server._check_socket_path") as path_check, \
                patch("tg_triage.codex_app_server._check_peer") as peer_check:
            with bind_decide_chat(SOCKET, workspace=WORKSPACE, model=MODEL, link_timeout_s=120,
                                  cancel=self.cancel, quota=self.quota, quota_clock=self.clock) as chat:
                reply = self.ask(chat)
        path_check.assert_called_once_with(SOCKET)
        peer_check.assert_called_once_with(self.end)
        self.assertEqual((self.end.path, reply.finish_reason), (SOCKET, "stop"))
        self.assertEqual(self.end.end.fileno(), -1)  # closed with the turn

    def test_a_refused_path_never_opens_a_socket(self):
        fake = SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1, socket=Mock())
        with patch("tg_triage.codex_app_server.socket", fake), \
                patch("tg_triage.codex_app_server._check_socket_path", side_effect=RouterError("invalid_endpoint")):
            with bind_decide_chat(SOCKET, workspace=WORKSPACE, model=MODEL, link_timeout_s=120,
                                  cancel=self.cancel, quota=self.quota) as chat:
                self.assertEqual(self.kind(lambda: self.ask(chat)).kind, "invalid_endpoint")
        fake.socket.assert_not_called()

    def test_a_wrong_peer_closes_the_connection_before_any_frame(self):
        fake = self.patched()
        with patch("tg_triage.codex_app_server.socket", fake), \
                patch("tg_triage.codex_app_server._check_socket_path"), \
                patch("tg_triage.codex_app_server._check_peer", side_effect=RouterError("invalid_endpoint")):
            with bind_decide_chat(SOCKET, workspace=WORKSPACE, model=MODEL, link_timeout_s=120,
                                  cancel=self.cancel, quota=self.quota) as chat:
                self.assertEqual(self.kind(lambda: self.ask(chat)).kind, "invalid_endpoint")
        self.assertEqual(self.end.end.fileno(), -1)
        self.assertEqual(self.servers[0].requests, [])

    def test_without_af_unix_the_default_connection_is_an_invalid_endpoint(self):
        with patch("tg_triage.codex_app_server.socket", SimpleNamespace()):
            with bind_decide_chat(SOCKET, workspace=WORKSPACE, model=MODEL, link_timeout_s=120,
                                  cancel=self.cancel, quota=self.quota) as chat:
                self.assertEqual(self.kind(lambda: self.ask(chat)).kind, "invalid_endpoint")

    def test_a_missing_socket_is_transient_through_the_real_path_check(self):
        with bind_decide_chat("/nonexistent-fixture-dir/app.sock", workspace=WORKSPACE, model=MODEL,
                              link_timeout_s=120, cancel=self.cancel, quota=self.quota) as chat:
            error = self.kind(lambda: self.ask(chat))
        self.assertIn(error.kind, ("transient", "invalid_endpoint"))  # no AF_UNIX on Windows

    @skipUnless(hasattr(socket, "AF_UNIX"), "needs AF_UNIX")
    def test_over_a_real_unix_socket(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "app.sock")
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(listener.close)
            listener.bind(path)
            listener.listen(1)
            accepted = []

            def serve():
                connection, _ = listener.accept()
                server = FakeAppServer(connection, [step(("get_rule", {"rule_id": "R9"}))])
                accepted.append(server)
                server.run()

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            # A temp directory is not root-owned, so the directory and peer checks have their own tests.
            with patch("tg_triage.codex_app_server._check_socket_path"), \
                    patch("tg_triage.codex_app_server._check_peer"), \
                    bind_decide_chat(path, workspace=WORKSPACE, model=MODEL, link_timeout_s=120,
                                     cancel=self.cancel, quota=self.quota) as chat:
                reply = self.ask(chat)
            thread.join(2)
        self.assertEqual(reply.tool_calls, (ToolCall("codex_1_0", "get_rule", '{"rule_id": "R9"}'),))
        self.assertEqual(accepted[0].sent("thread/start")[0]["cwd"], WORKSPACE)


class ConnectRpcTests(Harness):
    def test_the_deadline_starts_after_the_connection_and_not_after_is_a_cap(self):
        client, connection = socket.socketpair()
        server = FakeAppServer(connection)
        self.servers.append(server)
        server.start()
        fake = SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1, socket=Mock(return_value=_Wrapped(client)))
        with patch("tg_triage.codex_app_server.socket", fake), \
                patch("tg_triage.codex_app_server._check_socket_path"), \
                patch("tg_triage.codex_app_server._check_peer"):
            before = time.monotonic()
            with _connect_rpc(SOCKET, self.cancel, 100, not_after=before + 40) as (rpc, deadline):
                self.assertLessEqual(deadline, before + 40 + 0.01)
                self.assertGreater(deadline, before + 39)
                self.assertTrue(hasattr(rpc, "answer"))
        self.assertEqual([name for name, _ in server.requests], ["initialize", "initialized", "account/read"])

    def test_the_cancel_is_checked_first(self):
        self.cancel.set()
        self.assertEqual(self.kind(lambda: _connect_rpc(SOCKET, self.cancel, 100).__enter__()).kind, "cancelled")

    def dial(self, not_after, *, now=100.0, advance=0.0):
        """Run `_connect_rpc` on a fake socket and a fixed fake clock; the connect itself fails.

        Returns the fake endpoint, whose calls show the timeout the dial was given."""
        clock = FakeClock(now)
        endpoint = Mock()
        endpoint.__enter__ = Mock(return_value=endpoint)
        endpoint.__exit__ = Mock(return_value=False)
        endpoint.connect.side_effect = OSError("refused")
        fake = SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1, socket=Mock(return_value=endpoint))

        def path_check(_):
            clock.now += advance  # time that passes between the checks and the dial

        kwargs = {} if not_after is None else {"not_after": not_after}
        with patch("tg_triage.codex_app_server.socket", fake),                 patch("tg_triage.codex_app_server._check_socket_path", side_effect=path_check),                 patch("tg_triage.codex_app_server.time.monotonic", clock),                 patch("tg_triage.codex_app_server._check_peer") as peer_check:
            with self.assertRaises(RouterError) as caught:
                with _connect_rpc(SOCKET, self.cancel, 100, **kwargs):
                    self.fail("must not connect")
        self.assertEqual(caught.exception.kind, "transient")
        peer_check.assert_not_called()
        return endpoint

    def test_a_short_deadline_bounds_the_connect_timeout(self):
        endpoint = self.dial(102.5)
        endpoint.settimeout.assert_called_once_with(2.5)
        endpoint.connect.assert_called_once_with(SOCKET)

    def test_the_remaining_time_is_read_immediately_before_the_dial(self):
        endpoint = self.dial(102.5, advance=1.5)
        endpoint.settimeout.assert_called_once_with(1.0)

    def test_a_long_deadline_keeps_the_five_second_cap(self):
        for not_after in (105.0, 106.0, 1000.0):
            with self.subTest(not_after=not_after):
                endpoint = self.dial(not_after)
                endpoint.settimeout.assert_called_once_with(5)

    def test_an_expired_deadline_fails_transient_without_dialing(self):
        for not_after, advance in ((100.0, 0.0), (99.0, 0.0), (102.5, 2.5), (102.5, 3.0)):
            with self.subTest(not_after=not_after, advance=advance):
                endpoint = self.dial(not_after, advance=advance)
                endpoint.settimeout.assert_not_called()
                endpoint.connect.assert_not_called()

    def test_without_not_after_the_legacy_five_seconds_stay(self):
        endpoint = self.dial(None)
        endpoint.settimeout.assert_called_once_with(5)
        endpoint.connect.assert_called_once_with(SOCKET)

    def test_a_decide_call_with_an_expired_link_never_reaches_the_socket(self):
        # The adapter hands `not_after` to the default connection: an exhausted budget is refused before dialing.
        endpoint = Mock()
        fake = SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1, socket=Mock(return_value=endpoint))
        with patch("tg_triage.codex_app_server.socket", fake),                 patch("tg_triage.codex_app_server._check_socket_path"):
            with bind_decide_chat(SOCKET, workspace=WORKSPACE, model=MODEL, link_timeout_s=120,
                                  cancel=self.cancel, quota=self.quota) as chat:
                chat._deadline = time.monotonic() - 1
                self.assertEqual(self.kind(lambda: self.ask(chat)).kind, "transient")
        endpoint.connect.assert_not_called()


class ParserBase(Harness):
    def setUp(self):
        super().setUp()
        self.batch = [message(42, text="Receipt printer jammed")]
        self.ctx = assistant_contract.GuardContext(
            message_ids=frozenset({42}), chat_id=self.batch[0].chat_id, gh_repo="sandbox/triage",
            reply_targets={}, tool_targets={}, rule_ids=frozenset({"R8", "R9"}),
            rule_text=lambda rule: rule + " text", question_block_ids=frozenset({"question.fallback"}))

    def conclude(self, decision):
        with self.bind([{"text": json.dumps(decision)}]) as chat:
            return self.ask(chat, choice="none").content


class ParserCompatibilityTests(ParserBase):
    """What the adapter returns goes to the unchanged decide/v1 parser and guards."""

    def test_a_ready_decision_with_null_padding_is_accepted_by_the_parser_after_stripping(self):
        decision = strict_decision(message_ids=[42])
        for name in ("object", "observed"):
            decision["groups"][0]["issue"]["fields"][name]["source_ids"] = [42]
        groups, violations = assistant_contract.parse(json.dumps(decision), batch=self.batch, ctx=self.ctx)
        self.assertEqual(groups, [])  # the raw strict output is not a decide/v1 object
        self.assertEqual(violations[0].guard, "schema")
        groups, violations = assistant_contract.parse(self.conclude(decision), batch=self.batch, ctx=self.ctx)
        self.assertEqual(violations, [])
        self.assertEqual((groups[0].state, groups[0].template, groups[0].rule_text), ("READY", "bug", "R9 text"))
        self.assertEqual(sorted(groups[0].issue["fields"]), ["object", "observed"])

    def test_a_decision_whose_nulls_carry_meaning_keeps_them(self):
        decision = strict_decision(message_ids=[42], state="CHAT", rule="R8", template=None, issue=None)
        groups, violations = assistant_contract.parse(self.conclude(decision), batch=self.batch, ctx=self.ctx)
        self.assertEqual(violations, [])
        self.assertEqual((groups[0].state, groups[0].template, groups[0].issue, groups[0].target), ("CHAT", None, None, None))

    def test_the_guards_still_reject_what_the_adapter_does_not_repair(self):
        decision = strict_decision(message_ids=[42])
        decision["groups"][0]["issue"]["fields"]["object"]["source_ids"] = [999]
        groups, violations = assistant_contract.parse(self.conclude(decision), batch=self.batch, ctx=self.ctx)
        self.assertTrue(any(v.blocking for v in violations))


class _Box:
    """The slice of ToolBox that run_turn uses."""

    max_rule_lookups = None
    general_limit_reached = False
    lookup_budget_reported = False

    def __init__(self):
        self.calls = []

    def call(self, name, arguments, *, render_result=None):
        self.calls.append(name)
        data = {"ok": True, "tool": name, "untrusted_data": []}
        render_result(data)
        return data


class _Breaker:
    def __init__(self):
        self.events = []

    def allow(self):
        return True

    def record_success(self):
        self.events.append("success")

    def record_failure(self, kind):
        self.events.append(kind)

    def cancel_probe(self):
        pass


class RunTurnTests(ParserBase):
    """The adapter as the `chat` of the unchanged `assistant.run_turn`."""

    def run_decide(self, script, *, images=None, link_timeout_s=120, **options):
        breaker, box = _Breaker(), _Box()
        with self.bind(script, link_timeout_s=link_timeout_s, **options) as chat:
            result = assistant.run_turn(
                sources_payload=[{"message_id": 42, "text": "Receipt printer jammed"}], images=images,
                pack_text="PACK", links=[assistant.Link("gpt", MODEL, 60)], chat=chat, toolbox=box,
                breakers={"gpt": breaker, "gemini": _Breaker(), "deepseek": _Breaker()},
                redact=lambda text: text, deepseek=None, images_carry_data=False, batch=self.batch,
                guard_ctx=self.ctx)
        return result, breaker, box

    def valid(self, **changes):
        group = dict(message_ids=[42], state="CHAT", rule="R8", template=None, issue=None, target=None,
                     relation=None, question=None, refs=[], confidence=0.9, reasoning_summary="chat")
        group.update(changes)
        return json.dumps({"contract": "decide/v1", "groups": [group]})

    def test_a_tool_step_then_a_decision_is_an_ok_turn_with_one_connection(self):
        result, breaker, box = self.run_decide([step(("search_tickets", {"query": "printer"})),
                                                step(result=self.valid())])
        self.assertEqual((result.outcome, result.error_class, box.calls), ("ok", None, ["search_tickets"]))
        self.assertEqual(result.decisions[0].state, "CHAT")
        self.assertEqual(len(self.connect_calls), 1)
        self.assertEqual(breaker.events, ["success"])
        second = json.loads(self.server.packet())["messages"]
        self.assertEqual([m["role"] for m in second], ["system", "user", "assistant", "tool"])
        self.assertIn("PACK", second[0]["content"])

    def test_a_rejected_decision_gets_one_repair_on_the_strict_concluding_turn(self):
        result, breaker, _ = self.run_decide([step(result="{}"), {"text": json.dumps(strict_decision(
            message_ids=[42], state="CHAT", rule="R8", template=None, issue=None))}])
        self.assertEqual((result.outcome, len(self.connect_calls)), ("ok", 1))
        first, repair = self.server.sent("turn/start")
        self.assertEqual((first["outputSchema"], repair["outputSchema"]), (_STEP_SCHEMA, decide_schema()))
        self.assertEqual(json.loads(self.server.packet())["tool_choice"], "none")
        self.assertEqual(breaker.events, ["success"])

    def test_the_images_of_the_case_go_with_the_first_turn_and_the_markers_replace_them(self):
        pixels = base64.b64encode(bytes([137]) + b"PNG" + bytes(30)).decode()
        result, _, _ = self.run_decide([step(result=self.valid())], images={"42": pixels})
        self.assertEqual(result.outcome, "ok")
        inputs = self.server.sent("turn/start")[0]["input"]
        self.assertEqual([item["type"] for item in inputs], ["text", "image"])
        self.assertEqual(inputs[1]["url"], "data:image/png;base64," + pixels)
        user = json.loads(self.server.packet())["messages"][1]["content"]
        self.assertIn({"type": "text", "text": "[attached image 1 of 1]"}, user)

    def test_a_case_over_the_image_cap_never_connects_and_holds_without_a_fallback(self):
        pixels = base64.b64encode(bytes(30)).decode()
        result, breaker, _ = self.run_decide([], images={str(n): pixels for n in range(5)})
        self.assertEqual((result.outcome, result.error_class, self.connect_calls), ("hold", "too_large", []))
        self.assertEqual(result.fallback, False)

    def test_gate_busy_reaches_run_turn_as_its_own_infrastructure_code(self):
        failure = RouterError("transient")
        failure.gate_busy = True
        result, breaker, _ = self.run_decide([], connect=self.connector(fail=failure))
        # Its own code, so the audit can tell a busy token-refresh gate from a network failure; still infrastructure.
        self.assertEqual((result.outcome, result.error_class, result.infra), ("infra", "gate_busy", True))
        self.assertEqual(len(self.connect_calls), 1)


class CompatibilityTests(TestCase):
    def test_the_code_repro_and_smoke_contracts_are_untouched(self):
        from tg_triage import codex_app_server, codex_model_smoke
        self.assertIs(codex_model_smoke._open_chat, codex_app_server._open_chat)
        self.assertEqual(_FINAL_SCHEMA["properties"]["contract"]["enum"], ["code_repro/v1"])
        self.assertEqual(_STEP_SCHEMA["required"], ["calls", "result_json"])

    def test_the_decide_chat_has_the_router_signature(self):
        import inspect
        parameters = inspect.signature(adapter.DecideChat.__call__).parameters
        self.assertEqual(list(parameters), ["self", "model", "messages", "tools", "tool_choice", "timeout"])
        self.assertEqual([parameters[name].kind.name for name in ("tools", "tool_choice", "timeout")],
                         ["KEYWORD_ONLY"] * 3)
