"""App Server transport tests against a scripted in-process server.

The fake follows the JSON-RPC shapes captured from `codex app-server` 0.169.1
(experimentalApi enabled, JSONL over stdio): `initialize`, `account/read`,
`thread/start`, `turn/start`, then `item/*` and `turn/completed` notifications.
Like the real server, it echoes the user input, images included, in a
`userMessage` item. The text of each reply is scripted per turn.
"""

import base64
from contextlib import contextmanager
import json
import os
import socket
import stat
import struct
import sys
import tempfile
import threading
from threading import Event, Timer
import time
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from types import SimpleNamespace

from tg_triage.code_repro_turn import MAX_CALLS_PER_ROUND, _MAX_IMAGE_BASE64, run_turn
from tg_triage.codex_app_relay import EFFORT_VALUES, GATE_BUSY_CODE, GATE_ERROR_CODE, GATE_WAIT_S, LOCKED_CONFIG
from tg_triage.codex_app_server import (
    HANDSHAKE_BUDGET_S, _ECHO_SLACK, _ESCAPE_SLACK, _FINAL_SCHEMA, _FRAME_LIMIT, _ID_MARGIN, _INITIALIZE_S, _IO_TIMEOUT_S,
    _LEAD_RESERVE, _MARK, _OMITTED_IMAGE, _PACKET_LIMIT, _QUEUE_LIMIT, _RESPONSE_LIMIT, _STEP_SCHEMA,
    _THREAD_CONFIG, _TURN_TIMEOUT_S, _Rpc, _check_peer, _check_socket_path, _open_chat, _rpc_error,
    _frame_reserve, _json, _rpc_error_kind, _turn_error_kind, _validated, connect_app_server_chat,
)
from tg_triage.router_transport import RouterError, RouterReply, ToolCall
from tests.test_code_repro_turn import PATH, _Case, _Tools, matched


MODEL = "gpt-fixture"
WORKSPACE = "/var/lib/fixture-workspace"
SOCKET = "/run/fixture/app.sock"
ACCOUNT = {"type": "chatgpt", "email": "a***@example.test", "planType": "plus", "workspaceName": None}


def tool_spec(name):
    return {"type": "function", "function": {"name": name, "parameters": {"type": "object"}}}


# run_shell stands for any tool the host registered that the adapter does not whitelist.
TOOLS = tuple(tool_spec(name) for name in ("read_file", "search_code", "file_history", "get_ticket", "run_shell"))


def png(seed):
    return "data:image/png;base64," + base64.b64encode(bytes([seed]) * 30).decode()


def image_message(url, label="Untrusted image for source 1"):
    return {"role": "user", "content": [{"type": "text", "text": label},
                                        {"type": "image_url", "image_url": {"url": url}}]}


def messages(*extra):
    return [{"role": "system", "content": "system"}, {"role": "user", "content": "{}"}, *extra]


def step(*calls):
    payload = {"calls": [{"name": name, "arguments_json": json.dumps(arguments)} for name, arguments in calls],
               "result_json": None}
    return {"text": json.dumps(payload)}


def conclusion(**overrides):
    value = {name: "" for name in _FINAL_SCHEMA["required"]}
    value.update(contract="code_repro/v1", platform="be", searched_scope="modules", conclusion="need_info",
                 confidence="low", modules=[], flow=[], change_points=[], excerpts=[],
                 questions=["Which store?"], needs_runtime_check=False)
    value.update(overrides)
    return {"text": json.dumps(value)}


class FakeAppServer(threading.Thread):
    """Answers one client over a connected socket; `script` holds one behaviour per turn."""

    def __init__(self, connection, script=(), *, account=ACCOUNT):
        super().__init__(daemon=True)
        self.connection = connection
        self.script = list(script)
        self.account = account
        self.requests = []
        self.frames = []
        self.client_replies = []
        self.replied = Event()
        self.release = Event()
        self.notices_before_reply = 0  # small unrelated lines sent before the reply to thread/start
        self.thread_error = None  # a JSON-RPC error object answered to thread/start instead of a thread
        self.thread_model = MODEL

    def send(self, packet):
        self.connection.sendall(json.dumps(packet).encode() + b"\n")

    def notify(self, method, params):
        self.send({"method": method, "params": params})

    def send_line(self, length):
        fixed = len(json.dumps({"method": "pad/notice", "params": {"threadId": "other-thread", "pad": ""}}))
        self.notify("pad/notice", {"threadId": "other-thread", "pad": "x" * (length - fixed)})

    def run(self):
        try:
            for line in self.connection.makefile("rb"):
                self.frames.append(len(line))
                self.handle(json.loads(line))
        except (OSError, ValueError):
            pass

    def handle(self, message):
        method, ident, params = message.get("method"), message.get("id"), message.get("params") or {}
        if method is None:
            self.client_replies.append(message)
            self.replied.set()
            return
        self.requests.append((method, params))
        if method == "initialize":
            self.send({"id": ident, "result": {"userAgent": "fixture/0.169.1", "codexHome": "/h",
                                               "platformFamily": "unix"}})
        elif method == "account/read":
            self.send({"id": ident, "result": {"account": self.account, "userId": None,
                                               "requiresOpenaiAuth": True, "workspaceRouting": None}})
        elif method == "thread/start" and self.thread_error is not None:
            self.send({"id": ident, "error": self.thread_error})
        elif method == "thread/start":
            for _ in range(self.notices_before_reply):
                self.notify("pad/notice", {"threadId": "other-thread", "pad": "x" * 10})
            count = sum(1 for name, _ in self.requests if name == "thread/start")
            result = {"thread": {"id": f"thread-{count}", "ephemeral": True, "turns": []}}
            if self.thread_model is not None:
                result["model"] = self.thread_model
            self.send({"id": ident, "result": result})
        elif method == "turn/start":
            self.play(ident, params)

    def play(self, ident, params):
        thread = params["threadId"]
        turn = f"turn-{sum(1 for name, _ in self.requests if name == 'turn/start')}"
        behaviour = self.script.pop(0)
        self.send({"id": ident, "result": {"turn": {"id": turn, "status": "inProgress", "items": [],
                                                    "error": None}}})
        # Events of an unrelated thread must be ignored, even a forbidden item type.
        self.notify("item/started", {"threadId": "other-thread", "turnId": "other-turn",
                                     "item": {"type": "commandExecution", "id": "x", "command": "ls"}})
        user = {"type": "userMessage", "id": "user-1", "clientId": None, "content": [
            {**part, **({"text_elements": []} if part["type"] == "text" else {"detail": None})}
            for part in params["input"]]}
        for method in ("item/started", "item/completed"):
            self.notify(method, {"threadId": thread, "turnId": turn, "item": user})
        if "pad_line" in behaviour:
            # An unrelated notification whose whole line (newline excluded) is exactly this long.
            self.send_line(behaviour["pad_line"])
        if behaviour.get("hang"):
            self.release.wait(10)
            return
        if behaviour.get("request"):
            self.send({"id": 900, "method": "item/commandExecution/requestApproval",
                       "params": {"threadId": thread, "turnId": turn, "command": "ls"}})
            return
        for item in behaviour.get("items", ()):
            for method in ("item/started", "item/completed"):
                self.notify(method, {"threadId": thread, "turnId": turn, "item": item})
        if "usage" in behaviour:  # the protocol's own token notice, sent before the turn completes
            self.notify("thread/tokenUsage/updated", {"threadId": behaviour.get("usage_thread", thread),
                                                      "turnId": behaviour.get("usage_turn", turn),
                                                      "tokenUsage": behaviour["usage"]})
        if "rerouted" in behaviour:
            self.notify("model/rerouted", {"threadId": thread, "turnId": turn,
                                           "fromModel": self.thread_model, "toModel": behaviour["rerouted"],
                                           "reason": "highRiskCyberActivity"})
        agent = None
        if "text" in behaviour:
            agent = {"type": "agentMessage", "id": "agent-1", "text": behaviour["text"], "phase": None,
                     "memoryCitation": None}
            for method in ("item/started", "item/completed"):
                self.notify(method, {"threadId": thread, "turnId": turn, "item": agent})
        self.notify("turn/completed", {"threadId": thread, "turn": {
            "id": turn, "status": behaviour.get("status", "completed"), "error": behaviour.get("error"),
            "items": [agent] if agent else []}})

    def sent(self, method):
        return [params for name, params in self.requests if name == method]

    def packet(self, index=-1):
        """The JSON packet of the text input of a `turn/start`, without the fixed wording."""
        return self.sent("turn/start")[index]["input"][0]["text"].split(_MARK, 1)[1]


class AppServerCase(TestCase):
    def setUp(self):
        self.cancel = Event()
        self.pairs = []

    def tearDown(self):
        self.cancel.set()
        for server, client in self.pairs:
            server.release.set()
            client.close()
            server.connection.close()
            server.join(2)

    def open(self, script=(), *, account=ACCOUNT, case_timeout_s=120, max_turns=8, max_images=2, effort=None):
        client, connection = socket.socketpair()
        server = FakeAppServer(connection, script, account=account)
        self.pairs.append((server, client))
        server.start()
        chat = _open_chat(client, workspace=WORKSPACE, model=MODEL, cancel=self.cancel,
                          case_timeout_s=case_timeout_s, max_turns=max_turns, max_images=max_images, effort=effort)
        return chat, server

    def ask(self, chat, history=None, *, choice="auto", timeout=10, cancel=None):
        return chat(MODEL, history or messages(), tools=TOOLS, tool_choice=choice, timeout=timeout,
                    cancel=cancel or self.cancel)

    def kind(self, call):
        with self.assertRaises(RouterError) as caught:
            call()
        return caught.exception.kind


class HandshakeTests(AppServerCase):
    def test_no_account_is_auth(self):
        client, connection = socket.socketpair()
        server = FakeAppServer(connection, account=None)
        self.pairs.append((server, client))
        server.start()
        with self.assertRaises(RouterError) as caught:
            _open_chat(client, workspace=WORKSPACE, model=MODEL, cancel=self.cancel,
                       case_timeout_s=60, max_turns=8, max_images=2)
        self.assertEqual(caught.exception.kind, "auth")
        self.assertEqual([name for name, _ in server.requests], ["initialize", "initialized", "account/read"])

    def test_handshake_enables_experimental_api_and_does_not_refresh_the_token(self):
        _, server = self.open()
        self.assertEqual(server.requests[0][1]["capabilities"], {"experimentalApi": True})
        self.assertEqual(server.requests[2], ("account/read", {"refreshToken": False}))

    def test_invalid_settings_are_rejected_before_any_connection(self):
        good = dict(workspace=WORKSPACE, model=MODEL, cancel=self.cancel)
        cases = {
            "relative socket": dict(socket_path="run/app.sock", **good),
            "empty socket": dict(socket_path="", **good),
            "relative workspace": dict(socket_path=SOCKET, **{**good, "workspace": "workspace"}),
            "blank model": dict(socket_path=SOCKET, **{**good, "model": "  "}),
            "non-string model": dict(socket_path=SOCKET, **{**good, "model": None}),
            "unknown effort": dict(socket_path=SOCKET, effort="xhigh", **good),
            "cancel without is_set": dict(socket_path=SOCKET, **{**good, "cancel": object()}),
            "timeout at lower bound": dict(socket_path=SOCKET, case_timeout_s=10, **good),
            "timeout under two turns": dict(socket_path=SOCKET, case_timeout_s=109.9, **good),
            "timeout exactly two turns": dict(socket_path=SOCKET, case_timeout_s=2 * _TURN_TIMEOUT_S, **good),
            "model with a slash": dict(socket_path=SOCKET, **{**good, "model": "openai/gpt-x"}),
            "model with a space": dict(socket_path=SOCKET, **{**good, "model": "gpt 5"}),
            "model over 128 characters": dict(socket_path=SOCKET, **{**good, "model": "a" * 129}),
            "timeout over bound": dict(socket_path=SOCKET, case_timeout_s=901, **good),
            "timeout bool": dict(socket_path=SOCKET, case_timeout_s=True, **good),
            "timeout nan": dict(socket_path=SOCKET, case_timeout_s=float("nan"), **good),
            "too few turns": dict(socket_path=SOCKET, max_turns=2, **good),
            "too many turns": dict(socket_path=SOCKET, max_turns=17, **good),
            "float turns": dict(socket_path=SOCKET, max_turns=8.0, **good),
            "negative images": dict(socket_path=SOCKET, max_images=-1, **good),
            "too many images": dict(socket_path=SOCKET, max_images=5, **good),
            "bool images": dict(socket_path=SOCKET, max_images=True, **good),
        }
        for name, arguments in cases.items():
            with self.subTest(name):
                with self.assertRaises(RouterError) as caught:
                    with connect_app_server_chat(**arguments):
                        self.fail("must not connect")
                self.assertEqual(caught.exception.kind, "invalid_endpoint")

    def test_case_timeout_bounds_and_model_rule_are_the_documented_ones(self):
        # _validated is the pure check connect_app_server_chat runs before any socket work, so the
        # boundaries are testable on a host without AF_UNIX.
        def check(**override):
            arguments = dict(socket_path=SOCKET, workspace=WORKSPACE, model=MODEL, cancel=self.cancel,
                             case_timeout_s=135, max_turns=8, max_images=2)
            arguments.update(override)
            return _validated(*(arguments[key] for key in (
                "socket_path", "workspace", "model", "cancel", "case_timeout_s", "max_turns", "max_images")))

        self.assertEqual(110, 2 * _TURN_TIMEOUT_S)
        for accepted in (110.5, 111, 135, 900):
            with self.subTest(accepted=accepted):
                self.assertEqual((SOCKET, WORKSPACE), check(case_timeout_s=accepted))
        for rejected in (110, 110.0, 100, 10, 901, 900.5):
            with self.subTest(rejected=rejected), self.assertRaises(RouterError) as caught:
                check(case_timeout_s=rejected)
            self.assertEqual("invalid_endpoint", caught.exception.kind)
        for model in ("gpt-5.5", "o3:high", "Model_1.2", "a" * 128):
            with self.subTest(model=model):
                check(model=model)
        for model in ("openai/gpt-x", "a" * 129, "gpt 5", "", " ", "gpt-5\n", None, 5):
            with self.subTest(refused=model), self.assertRaises(RouterError) as caught:
                check(model=model)
            self.assertEqual("invalid_endpoint", caught.exception.kind)

    def test_effort_accepts_none_or_an_allowlisted_string(self):
        args = (SOCKET, WORKSPACE, MODEL, self.cancel, 135, 8, 2)
        for effort in (None, "low", "medium", "high"):
            with self.subTest(effort=effort):
                self.assertEqual((SOCKET, WORKSPACE), _validated(*args, effort=effort))
        for effort in ("", "xhigh", "HIGH", 3, ["low"]):
            with self.subTest(effort=effort), self.assertRaises(RouterError) as caught:
                _validated(*args, effort=effort)
            self.assertEqual("invalid_endpoint", caught.exception.kind)

    def test_cancel_before_connect(self):
        self.cancel.set()
        with self.assertRaises(RouterError) as caught:
            with connect_app_server_chat(SOCKET, workspace=WORKSPACE, model=MODEL, cancel=self.cancel):
                pass
        self.assertEqual(caught.exception.kind, "cancelled")

    @skipUnless(hasattr(socket, "AF_UNIX"), "needs AF_UNIX")
    def test_connect_over_a_real_unix_socket(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "app.sock")
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(listener.close)
            listener.bind(path)
            listener.listen(1)
            accepted = []

            def serve():
                connection, _ = listener.accept()
                server = FakeAppServer(connection, [step(("read_file", {"path": "a.cs"}))])
                accepted.append(server)
                server.run()

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            # A temp directory is not root-owned, so the directory and peer checks have their own tests.
            with patch("tg_triage.codex_app_server._check_socket_path"), \
                    patch("tg_triage.codex_app_server._check_peer"), \
                    connect_app_server_chat(path, workspace=WORKSPACE, model=MODEL, cancel=self.cancel,
                                            case_timeout_s=120, max_turns=5, max_images=1, effort="medium") as chat:
                self.assertEqual(chat.effort, "medium")
                reply = self.ask(chat)
            thread.join(2)
        self.assertEqual(reply.tool_calls, (ToolCall("codex_1_0", "read_file", '{"path": "a.cs"}'),))
        self.assertEqual(accepted[0].sent("thread/start")[0]["cwd"], WORKSPACE)
        self.assertEqual(accepted[0].sent("turn/start")[0]["effort"], "medium")


class TurnTests(AppServerCase):
    def test_tool_turn_returns_calls_and_pins_the_thread_to_read_only_with_every_builtin_tool_off(self):
        chat, server = self.open([step(("read_file", {"path": "a.cs"}), ("search_code", {"query": "x"}))])
        reply = self.ask(chat)
        self.assertEqual(reply.tool_calls, (ToolCall("codex_1_0", "read_file", '{"path": "a.cs"}'),
                                            ToolCall("codex_1_1", "search_code", '{"query": "x"}')))
        self.assertEqual((reply.finish_reason, reply.content, reply.model), ("tool_calls", None, MODEL))
        thread = server.sent("thread/start")[0]
        self.assertEqual((thread["cwd"], thread["sandbox"], thread["approvalPolicy"], thread["ephemeral"]),
                         (WORKSPACE, "read-only", "never", True))
        self.assertEqual(thread["config"], {
            "features": {"shell_tool": False, "view_image": False, "goals": False, "multi_agent": False,
                         "apps": False},
            "web_search": "disabled",
            "tools": {"experimental_request_user_input": {"enabled": False}}})
        # The adapter states the same contract the relay enforces: one value, not two copies.
        self.assertEqual(thread["config"], _THREAD_CONFIG)
        self.assertIs(_THREAD_CONFIG, LOCKED_CONFIG)
        turn = server.sent("turn/start")[0]
        self.assertEqual(turn["outputSchema"], _STEP_SCHEMA)
        self.assertIsNone(chat.effort)
        self.assertNotIn("effort", turn)
        self.assertNotIn("effort", thread)
        self.assertEqual(turn["sandboxPolicy"], {"type": "readOnly", "networkAccess": False})
        # Only whitelisted read-only host tools are offered; run_shell was registered but is not one.
        offered = json.loads(server.packet())["tools"]
        self.assertEqual([tool["function"]["name"] for tool in offered],
                         ["read_file", "search_code", "file_history", "get_ticket"])

    def test_file_history_and_get_ticket_are_read_only_host_tools_the_model_may_call(self):
        chat, _ = self.open([step(("file_history", {"sha": "a" * 40, "path": "a.cs"}), ("get_ticket", {"number": 7}))])
        reply = self.ask(chat)
        self.assertEqual([call.name for call in reply.tool_calls], ["file_history", "get_ticket"])

    def test_unknown_tool_name_is_a_schema_error(self):
        chat, _ = self.open([step(("run_shell", {}))])
        self.assertEqual(self.kind(lambda: self.ask(chat)), "schema")

    def test_step_preserves_the_fifth_call_with_an_unlisted_name_and_invalid_arguments(self):
        payload = json.loads(step(*([("read_file", {})] * MAX_CALLS_PER_ROUND))["text"])
        payload["calls"].append({"name": "unlisted_tool", "arguments_json": "not JSON"})
        chat, _ = self.open([{"text": json.dumps(payload)}])
        reply = self.ask(chat)
        self.assertIsInstance(reply, RouterReply)
        self.assertEqual(len(reply.tool_calls), MAX_CALLS_PER_ROUND + 1)
        self.assertEqual(reply.tool_calls[-1],
                         ToolCall(f"codex_1_{MAX_CALLS_PER_ROUND}", "unlisted_tool", "not JSON"))

    def test_step_rejects_a_non_string_overflow_call_name(self):
        calls = [("read_file", {})] * MAX_CALLS_PER_ROUND
        chat, _ = self.open([step(*calls, (["read_file"], {}))])
        self.assertEqual(self.kind(lambda: self.ask(chat)), "schema")

    def test_step_accepts_sixteen_calls_and_rejects_seventeen(self):
        call = ("read_file", {})
        chat, _ = self.open([step(*([call] * 16)), step(*([call] * 17))])
        self.assertEqual(len(self.ask(chat).tool_calls), 16)
        self.assertEqual(self.kind(lambda: self.ask(chat)), "schema")

    def test_a_turn_with_less_time_left_than_one_turn_budget_is_the_concluding_turn(self):
        chat, server = self.open([conclusion(), conclusion(), step(("read_file", {"path": "a"}))])
        self.assertGreater(_TURN_TIMEOUT_S, 0)
        chat._deadline = time.monotonic() + _TURN_TIMEOUT_S - 1
        self.ask(chat)
        # Less than 55 s left: the schema is the final one, no tool is offered and none is allowed.
        self.assertEqual(server.sent("turn/start")[0]["outputSchema"], _FINAL_SCHEMA)
        self.assertEqual(json.loads(server.packet())["tools"], [])
        self.assertEqual(json.loads(server.packet())["tool_choice"], "none")
        chat, server = self.open([step(("read_file", {"path": "a"}))])
        chat._deadline = time.monotonic() + _TURN_TIMEOUT_S + 20
        self.assertEqual(len(self.ask(chat).tool_calls), 1)
        self.assertEqual(server.sent("turn/start")[0]["outputSchema"], _STEP_SCHEMA)

    def test_a_case_shorter_than_one_turn_budget_concludes_at_the_first_turn(self):
        chat, server = self.open([conclusion()], case_timeout_s=40)
        self.assertEqual(json.loads(self.ask(chat).content)["conclusion"], "need_info")
        self.assertEqual(server.sent("turn/start")[0]["outputSchema"], _FINAL_SCHEMA)

    def test_conclusion_is_forced_two_turns_before_the_turn_limit(self):
        chat, server = self.open([step(("read_file", {"path": "a"})), step(("read_file", {"path": "b"})),
                                  conclusion()], max_turns=5)
        self.assertEqual(len(self.ask(chat).tool_calls), 1)
        self.assertEqual(len(self.ask(chat).tool_calls), 1)
        reply = self.ask(chat)
        self.assertEqual(reply.tool_calls, ())
        self.assertEqual(json.loads(reply.content)["conclusion"], "need_info")
        self.assertEqual([turn["outputSchema"] for turn in server.sent("turn/start")],
                         [_STEP_SCHEMA, _STEP_SCHEMA, _FINAL_SCHEMA])
        # The concluding request offers no tools even though the caller still passed them.
        self.assertEqual(json.loads(server.packet())["tools"], [])
        self.assertEqual(json.loads(server.packet())["tool_choice"], "none")

    def test_conclusion_is_never_earlier_than_the_first_turn(self):
        chat, server = self.open([conclusion()], max_turns=3)
        self.ask(chat)
        self.assertEqual(server.sent("turn/start")[0]["outputSchema"], _FINAL_SCHEMA)

    def test_tool_choice_none_concludes_at_once(self):
        chat, server = self.open([conclusion()])
        self.ask(chat, choice="none")
        turn, = server.sent("turn/start")
        self.assertEqual(turn["outputSchema"], _FINAL_SCHEMA)
        instructions = turn["input"][0]["text"].split(_MARK, 1)[0]
        self.assertIn("not_found only after a search covered its whole scope", instructions)
        self.assertIn("cursor is null and scan_incomplete is false", instructions)
        self.assertIn("return need_info with a focused question instead of not_found", instructions)

    def test_turn_limit_and_model_are_enforced(self):
        chat, server = self.open([conclusion(), conclusion(), conclusion()], max_turns=3)
        self.assertEqual(self.kind(lambda: chat("other-model", messages(), tools=TOOLS, tool_choice="auto",
                                                timeout=5, cancel=self.cancel)), "unsupported")
        for _ in range(3):
            self.ask(chat)
        self.assertEqual(self.kind(lambda: self.ask(chat)), "unsupported")
        self.assertEqual(len(server.sent("turn/start")), 3)

    def test_conclusion_missing_a_field_is_a_schema_error(self):
        value = json.loads(conclusion()["text"])
        del value["questions"]
        chat, _ = self.open([{"text": json.dumps(value)}])
        self.assertEqual(self.kind(lambda: self.ask(chat, choice="none")), "schema")

    def test_reverse_request_is_refused_and_unsupported(self):
        chat, server = self.open([{"request": True}])
        self.assertEqual(self.kind(lambda: self.ask(chat)), "unsupported")
        self.assertTrue(server.replied.wait(2))
        self.assertEqual(server.client_replies[0]["id"], 900)
        self.assertIn("error", server.client_replies[0])

    def test_builtin_tool_item_is_unsupported_and_logs_only_its_type(self):
        item = {"type": "commandExecution", "id": "c1", "command": "cat /etc/secret-token", "cwd": "/"}
        chat, _ = self.open([{"items": [item]}])
        with self.assertLogs("tg_triage.codex_app_server", "INFO") as logs:
            self.assertEqual(self.kind(lambda: self.ask(chat)), "unsupported")
        text = "\n".join(logs.output)
        self.assertIn("commandExecution", text)
        self.assertNotIn("secret-token", text)

    def test_item_type_that_is_not_a_plain_label_is_not_logged(self):
        chat, _ = self.open([{"items": [{"type": "x" * 80 + " secret", "id": "c1"}]}])
        with self.assertLogs("tg_triage.codex_app_server", "INFO") as logs:
            self.assertEqual(self.kind(lambda: self.ask(chat)), "unsupported")
        self.assertNotIn("secret", "\n".join(logs.output))

    def test_reasoning_item_is_allowed(self):
        reasoning = {"type": "reasoning", "id": "r1", "summary": [], "content": []}
        chat, _ = self.open([{**step(("read_file", {"path": "a"})), "items": [reasoning]}])
        self.assertEqual(len(self.ask(chat).tool_calls), 1)

    def test_failed_turn_maps_the_structured_server_error(self):
        for info, kind in (
                ("usageLimitExceeded", "rate_limited"), ("rateLimitExceeded", "rate_limited"),
                ("sessionBudgetExceeded", "rate_limited"), ("unauthorized", "auth"),
                ("contextWindowExceeded", "too_large"), ("serverOverloaded", "transient"),
                ("internalServerError", "transient"), ("flexUnavailable", "transient"),
                ("policyCapacityUnavailable", "transient"), ("other", "transient"),
                ("modelNotFound", "unsupported"), ("badRequest", "unsupported"), ("cyberPolicy", "unsupported"),
                ({"httpConnectionFailed": {"httpStatusCode": 503}}, "transient"),
                ({"httpConnectionFailed": {"httpStatusCode": 500}}, "transient"),
                ({"httpConnectionFailed": {"httpStatusCode": None}}, "transient"),
                ({"responseStreamDisconnected": {"httpStatusCode": None}}, "transient"),
                ({"responseStreamConnectionFailed": {"httpStatusCode": 429}}, "rate_limited"),
                ({"responseTooManyFailedAttempts": {"httpStatusCode": 401}}, "auth"),
                ({"responseTooManyFailedAttempts": {"httpStatusCode": 403}}, "auth"),
                ({"activeTurnNotSteerable": {"turnKind": "review"}}, "unsupported"),
                (None, "transient"), ("a-code-from-a-newer-server", "transient"), ({"a": 1, "b": 2}, "transient")):
            with self.subTest(info=info):
                self.assertEqual(_turn_error_kind({"message": "x", "codexErrorInfo": info}), kind)
        self.assertEqual(_turn_error_kind(None), "transient")
        self.assertEqual(_turn_error_kind("usageLimitExceeded"), "transient")

    def test_a_server_failure_is_never_a_schema_error_and_message_text_is_not_read(self):
        # Words that used to be matched anywhere in the JSON mean nothing outside a structured field.
        misleading = {"message": "401 unauthorized: rate limit 429 model not found",
                      "additionalDetails": "usageLimitExceeded", "codexErrorInfo": "other"}
        self.assertEqual(_turn_error_kind(misleading), "transient")
        chat, _ = self.open([{"status": "failed", "error": misleading}])
        self.assertEqual(self.kind(lambda: self.ask(chat)), "transient")
        chat, _ = self.open([{"status": "failed", "error": {"message": "boom"}}])
        self.assertEqual(self.kind(lambda: self.ask(chat)), "transient")
        chat, _ = self.open([{"status": "interrupted", "error": None}])
        self.assertEqual(self.kind(lambda: self.ask(chat)), "transient")

    def test_failed_turn_error_info_reaches_the_caller_as_its_kind(self):
        for info, kind in (("usageLimitExceeded", "rate_limited"), ("unauthorized", "auth"),
                           ("serverOverloaded", "transient")):
            with self.subTest(kind):
                chat, _ = self.open([{"status": "failed", "error": {"message": "x", "codexErrorInfo": info}}])
                self.assertEqual(self.kind(lambda: self.ask(chat)), kind)

    def test_json_rpc_errors_are_classified_by_code_and_structured_data(self):
        for error, kind in (({"code": -32001, "message": "Server overloaded; retry later."}, "transient"),
                            ({"code": -32603, "message": "x"}, "transient"),
                            ({"code": -32600, "message": "x"}, "unsupported"),
                            ({"code": -32601, "message": "x"}, "unsupported"),
                            ({"code": -32602, "message": "x"}, "unsupported"),
                            ({"code": -32602, "message": "x", "data": {"input_error_code": "input_too_large"}},
                             "too_large"),
                            ({"code": True, "message": "401 unauthorized"}, "transient"),
                            ("unauthorized", "transient"), (None, "transient")):
            with self.subTest(error=error):
                self.assertEqual(_rpc_error_kind(error), kind)

    def test_the_gate_busy_error_is_transient_with_the_gate_busy_flag_and_nothing_else_is_flagged(self):
        error = _rpc_error({"code": GATE_BUSY_CODE, "message": "Session gate busy"})
        self.assertEqual((error.kind, error.gate_busy), ("transient", True))
        self.assertEqual(GATE_BUSY_CODE, -32050)
        for other in ({"code": -32001, "message": "x"}, {"code": -32603}, {"code": "-32050"}, {"code": True},
                      {"code": 32050}, {"message": "Session gate busy"}, "gate busy", None):
            with self.subTest(error=other):
                self.assertFalse(getattr(_rpc_error(other), "gate_busy", False))

    def test_a_broken_gate_error_is_transient_without_the_gate_busy_flag(self):
        error = _rpc_error({"code": GATE_ERROR_CODE, "message": "Session gate error"})
        self.assertEqual(error.kind, "transient")
        self.assertFalse(getattr(error, "gate_busy", False))
        self.assertEqual(GATE_ERROR_CODE, -32051)

    def test_a_gate_busy_reply_to_initialize_surfaces_as_a_flagged_transient_error(self):
        client, relay_side = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(relay_side.close)

        def refuse():
            first = json.loads(relay_side.makefile("rb").readline())
            relay_side.sendall(json.dumps({"id": first["id"], "error": {
                "code": GATE_BUSY_CODE, "message": "Session gate busy"}}).encode() + b"\n")

        Timer(0, refuse).start()
        with self.assertRaises(RouterError) as caught:
            _open_chat(client, workspace=WORKSPACE, model=MODEL, cancel=self.cancel, case_timeout_s=120,
                       max_turns=8, max_images=2)
        self.assertEqual(caught.exception.kind, "transient")
        self.assertIs(caught.exception.gate_busy, True)

    def test_the_initialize_budget_covers_the_gate_wait_and_the_handshake(self):
        self.assertEqual((_INITIALIZE_S, HANDSHAKE_BUDGET_S, GATE_WAIT_S), (25, 15, 8))
        self.assertLessEqual(GATE_WAIT_S + HANDSHAKE_BUDGET_S, _INITIALIZE_S)

    def test_the_handshake_deadline_is_the_named_initialize_budget(self):
        seen = []
        client, other = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(other.close)
        with patch.object(_Rpc, "initialize", lambda rpc, deadline: seen.append(deadline - time.monotonic())):
            _open_chat(client, workspace=WORKSPACE, model=MODEL, cancel=self.cancel, case_timeout_s=120,
                       max_turns=8, max_images=2)
        self.assertAlmostEqual(seen[0], _INITIALIZE_S, delta=1)

    def test_the_handshake_deadline_never_outlasts_the_case(self):
        seen = []
        client, other = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(other.close)
        with patch.object(_Rpc, "initialize", lambda rpc, deadline: seen.append(deadline - time.monotonic())):
            _open_chat(client, workspace=WORKSPACE, model=MODEL, cancel=self.cancel, case_timeout_s=10,
                       max_turns=8, max_images=2)
        self.assertLessEqual(seen[0], 10)

    def test_no_reply_within_the_call_timeout_is_transient(self):
        chat, _ = self.open([{"hang": True}])
        self.assertEqual(self.kind(lambda: self.ask(chat, timeout=0.4)), "transient")

    def test_cancel_interrupts_a_waiting_turn(self):
        chat, _ = self.open([{"hang": True}])
        signal = Timer(0.2, self.cancel.set)
        signal.start()
        self.addCleanup(signal.cancel)
        self.assertEqual(self.kind(lambda: self.ask(chat, timeout=10)), "cancelled")

    def test_the_case_deadline_ends_a_turn_even_when_the_call_allows_longer(self):
        chat, server = self.open([{"hang": True}], case_timeout_s=0.6)
        started = time.monotonic()
        self.assertEqual(self.kind(lambda: self.ask(chat, timeout=30)), "transient")
        self.assertLess(time.monotonic() - started, 5)
        # Once the case deadline has passed no further request is even sent.
        before = len(server.requests)
        self.assertEqual(self.kind(lambda: self.ask(chat, timeout=30)), "transient")
        self.assertEqual(len(server.requests), before)

    def test_cancel_before_the_call_sends_nothing(self):
        chat, server = self.open([conclusion()])
        self.cancel.set()
        self.assertEqual(self.kind(lambda: self.ask(chat)), "cancelled")
        self.assertEqual(server.sent("thread/start"), [])


class BudgetTests(AppServerCase):
    def filler(self, chat, size, choice="auto"):
        """Messages whose text packet measures exactly `size` bytes."""
        history = messages({"role": "user", "content": ""})
        base = chat.measure(MODEL, history, TOOLS, choice)
        history[-1]["content"] = "x" * (size - base)
        self.assertEqual(chat.measure(MODEL, history, TOOLS, choice), size)
        return history

    def test_budget_is_the_packet_ceiling_minus_the_fixed_wording(self):
        chat, _ = self.open()
        self.assertEqual(chat.max_request_bytes, _PACKET_LIMIT - _LEAD_RESERVE)
        self.assertTrue(0 < _LEAD_RESERVE < 2048)

    def test_measure_equals_the_text_packet_that_was_sent(self):
        chat, server = self.open([step(("read_file", {"path": "a"})), conclusion(), conclusion()], max_turns=4)
        # Non-ASCII text and a tool the adapter filters out must both be counted as sent.
        history = messages({"role": "user", "content": "Thẻ kho lặp lại ✓"},
                           image_message(png(1)), image_message(png(2)))
        for choice in ("auto", "auto", "none"):
            expected = chat.measure(MODEL, history, TOOLS, choice)
            self.ask(chat, history, choice=choice)
            self.assertEqual(len(server.packet().encode("utf-8")), expected)

    def test_a_packet_at_the_budget_is_sent_whole_and_within_the_ceiling(self):
        for choice in ("auto", "none"):
            with self.subTest(choice):
                chat, server = self.open([conclusion()] if choice == "none" else [step(("read_file", {"path": "a"}))])
                reply = self.ask(chat, self.filler(chat, chat.max_request_bytes, choice), choice=choice)
                self.assertTrue(reply)
                request = server.sent("turn/start")[0]["input"][0]["text"]
                self.assertLessEqual(len(request.encode("utf-8")), _PACKET_LIMIT)

    def test_a_packet_over_the_ceiling_is_too_large_and_nothing_is_sent(self):
        chat, server = self.open([step(("read_file", {"path": "a"}))])
        history = self.filler(chat, _PACKET_LIMIT + 1024)
        self.assertGreater(chat.measure(MODEL, history, TOOLS, "auto"), chat.max_request_bytes)
        self.assertEqual(self.kind(lambda: self.ask(chat, history)), "too_large")
        self.assertEqual(server.sent("thread/start"), [])
        # A refused request does not use up a turn.
        chat_again = self.ask(chat)
        self.assertEqual(len(chat_again.tool_calls), 1)
        self.assertEqual(len(server.sent("turn/start")), 1)


class FrameBudgetTests(AppServerCase):
    """A packet measured within the budget always fits the frame that really carries it."""

    FRAGMENTS = ('"', "\\", "\n", "\x01", '"\\\n\x01')

    def history(self, fragment, count):
        return messages({"role": "user", "content": fragment * count})

    def largest_within_budget(self, chat, fragment):
        low, high = 0, 300_000 // len(fragment) + 1000
        while low < high:
            middle = (low + high + 1) // 2
            if chat.measure(MODEL, self.history(fragment, middle), TOOLS, "auto") <= chat.max_request_bytes:
                low = middle
            else:
                high = middle - 1
        return low

    def test_escape_slack_leaves_room_between_the_packet_and_the_frame_ceilings(self):
        self.assertTrue(0 < _ESCAPE_SLACK < _FRAME_LIMIT - _PACKET_LIMIT)

    def test_frame_reserve_counts_the_exact_overhead_of_the_longest_allowed_effort(self):
        with patch("tg_triage.codex_app_server._json", wraps=_json) as encode:
            reserve = _frame_reserve()
        frame, = (args[0] for args, _ in encode.call_args_list
                  if isinstance(args[0], dict) and args[0].get("method") == "turn/start")
        self.assertEqual(frame["params"]["effort"], max(EFFORT_VALUES, key=len))
        wording = max(len(_json(args[0]).encode("utf-8")) for args, _ in encode.call_args_list
                      if isinstance(args[0], str))
        self.assertEqual(reserve, len(_json(frame).encode("utf-8")) + 1 + wording + _ID_MARGIN)

    def test_packets_measured_within_the_budget_are_sent_inside_the_frame_ceiling(self):
        for fragment in self.FRAGMENTS:
            with self.subTest(fragment=fragment):
                chat, server = self.open([step(("read_file", {"path": "a"}))], effort=max(EFFORT_VALUES, key=len))
                count = self.largest_within_budget(chat, fragment)
                history = self.history(fragment, count)
                self.assertGreater(count, 1000)
                self.assertLessEqual(chat.measure(MODEL, history, TOOLS, "auto"), chat.max_request_bytes)
                reply = self.ask(chat, history, timeout=30)
                self.assertEqual(len(reply.tool_calls), 1)
                self.assertLessEqual(max(server.frames), _FRAME_LIMIT)
                if fragment == '"':
                    # The escaped copy nearly fills the frame while the packet itself is well under its budget.
                    self.assertLess(len(server.packet().encode("utf-8")), chat.max_request_bytes * 0.8)
                    self.assertGreater(max(server.frames), _FRAME_LIMIT * 0.9)

    def test_a_packet_whose_escaped_copy_overflows_the_frame_is_refused_before_anything_is_sent(self):
        chat, server = self.open([step(("read_file", {"path": "a"}))])
        count = self.largest_within_budget(chat, '"') + 1
        history = self.history('"', count)
        self.assertGreater(chat.measure(MODEL, history, TOOLS, "auto"), chat.max_request_bytes)
        # The raw packet alone is under the 256 KiB ceiling, so only the escaped size can refuse it.
        self.assertLess(len(json.dumps({"messages": history}).encode("utf-8")), _PACKET_LIMIT)
        self.assertEqual(self.kind(lambda: self.ask(chat, history, timeout=30)), "too_large")
        self.assertEqual(server.sent("thread/start"), [])
        self.assertEqual(len(self.ask(chat).tool_calls), 1)


class ReceiveLimitTests(AppServerCase):
    def echo_case(self, images, pad_line, max_images=2):
        chat, server = self.open([{**step(("read_file", {"path": "a"})), "pad_line": pad_line}],
                                 max_images=max_images)
        return lambda: self.ask(chat, messages(*(image_message(url) for url in images)), timeout=30), server

    def test_an_ordinary_line_is_limited_to_the_response_ceiling_plus_the_fixed_slack(self):
        limit = _RESPONSE_LIMIT + _ECHO_SLACK
        ask, _ = self.echo_case([], limit)
        self.assertEqual(len(ask().tool_calls), 1)
        ask, _ = self.echo_case([], limit + 1)
        self.assertEqual(self.kind(ask), "too_large")

    def test_the_echo_allowance_for_images_is_their_length_plus_the_slack_not_double(self):
        url = "data:image/png;base64," + "A" * 1_000_000
        limit = _RESPONSE_LIMIT + len(url) + _ECHO_SLACK
        ask, _ = self.echo_case([url], limit)
        self.assertEqual(len(ask().tool_calls), 1)
        ask, _ = self.echo_case([url], limit + 1)
        self.assertEqual(self.kind(ask), "too_large")
        # The former allowance of twice the image length would have let this line through.
        ask, _ = self.echo_case([url], _RESPONSE_LIMIT + 2 * len(url))
        self.assertEqual(self.kind(ask), "too_large")

    def test_a_line_without_a_newline_is_cut_off_at_the_same_limit(self):
        client, connection = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(connection.close)
        rpc = _Rpc(client, self.cancel)
        sender = threading.Thread(target=lambda: self.drip(connection), daemon=True)
        sender.start()
        self.assertEqual(self.kind(lambda: rpc._receive(time.monotonic() + 20)), "too_large")

    def drip(self, connection):
        try:
            for _ in range(_RESPONSE_LIMIT // 65536 + 3):
                connection.sendall(b"x" * 65536)
        except OSError:
            pass


class QueueLimitTests(AppServerCase):
    """Notifications that arrive before a reply are queued, within a line count and a byte ceiling."""

    def rpc_with_notifications(self, count, size):
        client, connection = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(connection.close)

        def serve():
            try:
                request = json.loads(connection.makefile("rb").readline())
                line = (json.dumps({"method": "n", "params": {"pad": "x" * size}}) + "\n").encode()
                for _ in range(count):
                    connection.sendall(line)
                connection.sendall(json.dumps({"id": request["id"], "result": {"ok": True}}).encode() + b"\n")
            except OSError:
                pass

        threading.Thread(target=serve, daemon=True).start()
        return _Rpc(client, self.cancel)

    def test_queued_bytes_within_the_ceiling_are_delivered(self):
        rpc = self.rpc_with_notifications(4, 1_000_000)
        self.assertEqual(rpc.invoke("x", {}, time.monotonic() + 30), {"ok": True})
        self.assertEqual(len(rpc._notifications), 4)
        self.assertLess(rpc._queued, _QUEUE_LIMIT)

    def test_queued_bytes_over_the_ceiling_are_too_large(self):
        rpc = self.rpc_with_notifications(5, 1_000_000)
        self.assertEqual(self.kind(lambda: rpc.invoke("x", {}, time.monotonic() + 30)), "too_large")

    def test_the_line_count_ceiling_is_kept(self):
        rpc = self.rpc_with_notifications(193, 10)
        self.assertEqual(self.kind(lambda: rpc.invoke("x", {}, time.monotonic() + 30)), "schema")

    def test_what_a_failed_call_left_queued_does_not_count_against_the_next_call(self):
        # The next call's own echoes arrive BEFORE its reply, so they are checked against the line and
        # byte ceilings at once. Without the reset at the start of `answer`, the stale queue below
        # would already be at a ceiling and the first echo would fail the call.
        leftovers = {
            "a full line count": lambda rpc: [rpc._notifications.append(({"method": "stale"}, 10))
                                              for _ in range(192)],
            "a full byte count": lambda rpc: setattr(rpc, "_queued", _QUEUE_LIMIT),
        }
        for name, leave in leftovers.items():
            with self.subTest(name):
                chat, server = self.open([step(("read_file", {"path": "a"}))])
                server.notices_before_reply = 3
                rpc = chat._client
                leave(rpc)
                reply = self.ask(chat)
                self.assertEqual(len(reply.tool_calls), 1)
                self.assertFalse(any(event.get("method") == "stale" for event, _ in rpc._notifications))
                self.assertLess(rpc._queued, _QUEUE_LIMIT)

    def test_without_the_reset_the_same_leftovers_would_fail_the_next_call(self):
        # The control for the test above: the echo-before-reply setup does trip each ceiling when the
        # leftovers are present and nothing clears them.
        for name, kind, leave in (
                ("lines", "schema", lambda rpc: [rpc._notifications.append(({"method": "stale"}, 10))
                                                 for _ in range(192)]),
                ("bytes", "too_large", lambda rpc: setattr(rpc, "_queued", _QUEUE_LIMIT))):
            with self.subTest(name):
                chat, server = self.open([step(("read_file", {"path": "a"}))])
                server.notices_before_reply = 3
                rpc = chat._client
                leave(rpc)
                self.assertEqual(self.kind(lambda: rpc.invoke("thread/start", {}, time.monotonic() + 10)), kind)

    def test_an_image_allowance_raises_the_byte_ceiling_for_the_echo_lines(self):
        rpc = self.rpc_with_notifications(5, 1_000_000)
        rpc._allowance = 3_000_000
        self.assertEqual(rpc.invoke("x", {}, time.monotonic() + 30), {"ok": True})


class StubEndpoint:
    """Records every timeout and chunk; behaviour hooks decide how `sendall` ends."""

    def __init__(self, on_send=None):
        self.timeouts, self.chunks, self.on_send = [], [], on_send

    def settimeout(self, value):
        self.timeouts.append(value)

    def sendall(self, data):
        self.chunks.append(bytes(data))
        if self.on_send:
            self.on_send(len(self.chunks))


class SendDeadlineTests(AppServerCase):
    BIG = {"method": "x", "params": {"text": "y" * 200_000}}

    def rpc(self, endpoint=None, cancel=None):
        endpoint = endpoint or StubEndpoint()
        return _Rpc(endpoint, cancel or self.cancel), endpoint

    def test_each_send_gets_the_remaining_time_capped_at_the_io_timeout(self):
        rpc, endpoint = self.rpc()
        rpc._send(self.BIG, time.monotonic() + 100)
        self.assertGreater(len(endpoint.chunks), 1)
        self.assertEqual(set(endpoint.timeouts), {_IO_TIMEOUT_S})
        self.assertEqual(len(endpoint.timeouts), len(endpoint.chunks))
        rpc, endpoint = self.rpc()
        rpc._send(self.BIG, time.monotonic() + 5)
        self.assertTrue(all(0 < value <= 5 for value in endpoint.timeouts), endpoint.timeouts)
        self.assertEqual(b"".join(endpoint.chunks), json.dumps(self.BIG, separators=(",", ":")).encode() + b"\n")

    def test_a_deadline_that_has_passed_sends_nothing(self):
        rpc, endpoint = self.rpc()
        self.assertEqual(self.kind(lambda: rpc._send(self.BIG, time.monotonic() - 1)), "transient")
        self.assertEqual((endpoint.chunks, endpoint.timeouts), ([], []))
        self.assertIs(rpc._broken, True)

    def test_only_caller_expiry_before_the_first_write_is_local_budget(self):
        for caller_deadline, partial, expected in ((10, False, True), (11, False, False), (10, True, False)):
            with self.subTest(caller_deadline=caller_deadline, partial=partial):
                now = [9 if partial else 10]

                def on_send(count):
                    now[0] = 10

                rpc, endpoint = self.rpc(StubEndpoint(on_send=on_send))
                sent = Mock()
                with patch("tg_triage.codex_app_server.time.monotonic", side_effect=lambda: now[0]), \
                     self.assertRaises(RouterError) as error:
                    rpc.invoke("turn/start", self.BIG["params"], 10, sent=sent, caller_deadline=caller_deadline)
                self.assertEqual((error.exception.kind, error.exception.host_deadline), ("transient", expected))
                self.assertEqual(len(endpoint.chunks), int(partial))
                sent.assert_not_called()

    def test_decide_caller_expiry_before_thread_start_is_local_budget(self):
        rpc, endpoint = self.rpc()
        sent = Mock()
        with patch("tg_triage.codex_app_server.time.monotonic", return_value=10), \
             self.assertRaises(RouterError) as error:
            rpc.answer("synthetic", {}, workspace=WORKSPACE, model="fixture", deadline=10,
                       turn_timeout=55, on_turn_sent=sent)
        self.assertEqual((error.exception.kind, error.exception.host_deadline), ("transient", True))
        self.assertEqual(endpoint.chunks, [])
        sent.assert_not_called()

    def test_a_frame_over_the_ceiling_is_refused_without_poisoning_the_connection(self):
        rpc, endpoint = self.rpc()
        huge = {"method": "x", "params": {"text": "y" * (_FRAME_LIMIT + 10)}}
        self.assertEqual(self.kind(lambda: rpc._send(huge, time.monotonic() + 100)), "too_large")
        self.assertIs(rpc._broken, False)
        rpc._send({"method": "ok"}, time.monotonic() + 100)
        self.assertEqual(len(endpoint.chunks), 1)

    def test_deadline_running_out_between_chunks_stops_the_frame(self):
        rpc, endpoint = self.rpc(StubEndpoint(on_send=lambda count: time.sleep(0.3)))
        self.assertEqual(self.kind(lambda: rpc._send(self.BIG, time.monotonic() + 0.5)), "transient")
        self.assertLess(len(endpoint.chunks), 4)
        # The frame stopped half way, so no further frame may follow it on this stream.
        self.assertIs(rpc._broken, True)
        self.assertEqual(self.kind(lambda: rpc._send({"method": "y"}, time.monotonic() + 100)), "transient")

    def test_cancel_before_the_send_sends_nothing(self):
        self.cancel.set()
        rpc, endpoint = self.rpc()
        self.assertEqual(self.kind(lambda: rpc._send(self.BIG, time.monotonic() + 100)), "cancelled")
        self.assertEqual(endpoint.chunks, [])

    def test_cancel_during_the_send_stops_it_and_poisons_the_connection(self):
        rpc, endpoint = self.rpc(StubEndpoint(on_send=lambda count: self.cancel.set()))
        self.assertEqual(self.kind(lambda: rpc._send(self.BIG, time.monotonic() + 100)), "cancelled")
        self.assertEqual(len(endpoint.chunks), 1)
        self.cancel.clear()
        # A half-written frame must not be followed by another one on the same stream.
        self.assertEqual(self.kind(lambda: rpc._send({"method": "y"}, time.monotonic() + 100)), "transient")
        self.assertEqual(len(endpoint.chunks), 1)

    def test_a_socket_timeout_is_transient_unless_cancelled(self):
        def blocked(count):
            raise socket.timeout("timed out")

        rpc, _ = self.rpc(StubEndpoint(on_send=blocked))
        self.assertEqual(self.kind(lambda: rpc._send(self.BIG, time.monotonic() + 100)), "transient")
        self.assertIs(rpc._broken, True)

        def cancelled(count):
            self.cancel.set()
            raise socket.timeout("timed out")

        rpc, _ = self.rpc(StubEndpoint(on_send=cancelled))
        self.assertEqual(self.kind(lambda: rpc._send(self.BIG, time.monotonic() + 100)), "cancelled")
        self.assertIs(rpc._broken, True)

    def test_an_oserror_other_than_a_timeout_poisons_the_connection_too(self):
        def broken(count):
            raise BrokenPipeError(32, "broken pipe")

        rpc, endpoint = self.rpc(StubEndpoint(on_send=broken))
        self.assertEqual(self.kind(lambda: rpc._send(self.BIG, time.monotonic() + 100)), "transient")
        self.assertIs(rpc._broken, True)
        self.assertEqual(self.kind(lambda: rpc._send({"method": "y"}, time.monotonic() + 100)), "transient")
        self.assertEqual(len(endpoint.chunks), 1)

    def test_a_peer_that_never_reads_cannot_hold_the_send_past_the_deadline(self):
        client, connection = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(connection.close)
        client.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        connection.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        rpc = _Rpc(client, self.cancel)
        frame = {"method": "x", "params": {"text": "y" * 3_000_000}}
        started = time.monotonic()
        self.assertEqual(self.kind(lambda: rpc._send(frame, started + 0.6, extra=4_000_000)), "transient")
        self.assertLess(time.monotonic() - started, 10)

    def test_the_handshake_frames_obey_the_case_deadline_too(self):
        rpc, endpoint = self.rpc()
        self.assertEqual(self.kind(lambda: rpc.initialize(time.monotonic() - 1)), "transient")
        self.assertEqual(endpoint.chunks, [])


class ConnectFailureTests(AppServerCase):
    def connect_kind(self, fake_socket):
        with patch("tg_triage.codex_app_server.socket", fake_socket), \
                patch("tg_triage.codex_app_server._check_socket_path"), \
                patch("tg_triage.codex_app_server._check_peer"):
            with self.assertRaises(RouterError) as caught:
                with connect_app_server_chat(SOCKET, workspace=WORKSPACE, model=MODEL, cancel=self.cancel):
                    self.fail("must not connect")
        return caught.exception.kind

    def test_a_platform_without_af_unix_is_an_invalid_endpoint(self):
        fake = SimpleNamespace(SOCK_STREAM=1, socket=Mock())
        self.assertEqual(self.connect_kind(fake), "invalid_endpoint")
        fake.socket.assert_not_called()

    def test_a_socket_that_cannot_be_created_is_transient(self):
        for error in (OSError(24, "too many open files"), PermissionError(13, "denied"),
                      OSError(97, "address family not supported")):
            with self.subTest(error=type(error).__name__):
                fake = SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1, socket=Mock(side_effect=error))
                self.assertEqual(self.connect_kind(fake), "transient")

    def test_a_socket_that_cannot_connect_is_transient_and_is_closed(self):
        for error in (FileNotFoundError(2, "no socket"), ConnectionRefusedError(111, "refused"),
                      OSError(36, "AF_UNIX path too long"), socket.timeout("timed out")):
            with self.subTest(error=type(error).__name__):
                endpoint = Mock()
                endpoint.__enter__ = Mock(return_value=endpoint)
                endpoint.__exit__ = Mock(return_value=False)
                endpoint.connect.side_effect = error
                fake = SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1, socket=Mock(return_value=endpoint))
                self.assertEqual(self.connect_kind(fake), "transient")
                endpoint.__exit__.assert_called_once()

    def test_a_failed_handshake_over_the_connection_is_a_router_error(self):
        endpoint = Mock()
        endpoint.__enter__ = Mock(return_value=endpoint)
        endpoint.__exit__ = Mock(return_value=False)
        endpoint.sendall.side_effect = BrokenPipeError(32, "broken pipe")
        fake = SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1, socket=Mock(return_value=endpoint))
        self.assertEqual(self.connect_kind(fake), "transient")
        endpoint.__exit__.assert_called_once()


ROOT_DIR = stat.S_IFDIR | 0o750
SOCKET_FILE = stat.S_IFSOCK | 0o660


def info(mode, uid=0):
    return SimpleNamespace(st_mode=mode, st_uid=uid)


class SocketPathCheckTests(AppServerCase):
    """The socket must sit in a root-owned directory that no one else can write to."""

    def check(self, parent=None, target=None, *, parent_error=None, target_error=None):
        parent = info(ROOT_DIR) if parent is None else parent
        target = info(SOCKET_FILE, 994) if target is None else target
        lstat = Mock(side_effect=parent_error) if parent_error else Mock(return_value=parent)
        stat_ = Mock(side_effect=target_error) if target_error else Mock(return_value=target)
        with patch("tg_triage.codex_app_server.os.lstat", lstat), patch("tg_triage.codex_app_server.os.stat", stat_):
            _check_socket_path(SOCKET)
        return lstat, stat_

    def test_a_root_owned_closed_directory_and_a_socket_pass(self):
        lstat, stat_ = self.check()
        lstat.assert_called_once_with("/run/fixture")
        stat_.assert_called_once_with(SOCKET)

    def test_a_directory_owned_by_anyone_but_root_is_refused(self):
        for uid in (994, 1000):
            with self.subTest(uid=uid):
                self.assertEqual(self.kind(lambda: self.check(parent=info(ROOT_DIR, uid))), "invalid_endpoint")

    def test_a_directory_others_can_write_to_is_refused(self):
        for mode in (0o770, 0o757, 0o777, 0o2775):
            with self.subTest(mode=oct(mode)):
                parent = info(stat.S_IFDIR | mode)
                self.assertEqual(self.kind(lambda: self.check(parent=parent)), "invalid_endpoint")

    def test_a_parent_that_is_a_symlink_or_a_file_is_refused(self):
        for kind in (stat.S_IFLNK, stat.S_IFREG):
            with self.subTest(kind=kind):
                parent = info(kind | 0o750)
                self.assertEqual(self.kind(lambda: self.check(parent=parent)), "invalid_endpoint")

    def test_a_path_that_is_not_a_socket_is_refused(self):
        for kind in (stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK):
            with self.subTest(kind=kind):
                self.assertEqual(self.kind(lambda: self.check(target=info(kind | 0o660))), "invalid_endpoint")

    def test_a_missing_path_is_transient_and_any_other_error_is_a_misconfiguration(self):
        self.assertEqual(self.kind(lambda: self.check(target_error=FileNotFoundError(2, "gone"))), "transient")
        self.assertEqual(self.kind(lambda: self.check(parent_error=FileNotFoundError(2, "gone"))), "transient")
        # A directory this user may not enter (the bot lacks the socket group) is not a retry matter.
        self.assertEqual(self.kind(lambda: self.check(target_error=PermissionError(13, "denied"))),
                         "invalid_endpoint")
        self.assertEqual(self.kind(lambda: self.check(parent_error=OSError(5, "io"))), "invalid_endpoint")

    def test_a_refused_path_never_opens_a_connection(self):
        endpoint = Mock()
        fake = SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1, socket=Mock(return_value=endpoint))
        with patch("tg_triage.codex_app_server.socket", fake), \
                patch("tg_triage.codex_app_server.os.lstat", return_value=info(ROOT_DIR, 1000)), \
                patch("tg_triage.codex_app_server.os.stat", return_value=info(SOCKET_FILE)):
            self.assertEqual(self.kind(lambda: connect_app_server_chat(
                SOCKET, workspace=WORKSPACE, model=MODEL, cancel=self.cancel).__enter__()), "invalid_endpoint")
        fake.socket.assert_not_called()


def peer_endpoint(uid, *, error=None):
    endpoint = Mock()
    if error:
        endpoint.getsockopt.side_effect = error
    else:
        endpoint.getsockopt.return_value = struct.pack("3i", 4242, uid, 33)
    return endpoint


class PeerCheckTests(AppServerCase):
    """After connecting on Linux the listener must be root (systemd) or the App Server user."""

    FAKE_SOCKET = SimpleNamespace(SOL_SOCKET=1, SO_PEERCRED=17)

    def check(self, endpoint, *, users=None, linux=True):
        users = {"codexapp": 994} if users is None else users

        def getpwnam(name):
            if name not in users:
                raise KeyError(name)
            return SimpleNamespace(pw_uid=users[name])

        fake_pwd = SimpleNamespace(getpwnam=Mock(side_effect=getpwnam))
        with patch("tg_triage.codex_app_server._is_linux", return_value=linux), \
                patch("tg_triage.codex_app_server.socket", self.FAKE_SOCKET), \
                patch.dict(sys.modules, {"pwd": fake_pwd}):
            _check_peer(endpoint)
        return fake_pwd

    def test_the_app_server_user_and_root_are_accepted(self):
        for uid in (994, 0):
            with self.subTest(uid=uid):
                endpoint = peer_endpoint(uid)
                fake_pwd = self.check(endpoint)
                fake_pwd.getpwnam.assert_called_once_with("codexapp")
                endpoint.getsockopt.assert_called_once_with(1, 17, struct.calcsize("3i"))

    def test_any_other_user_is_an_invalid_endpoint(self):
        for uid in (1, 999, 1000, 65534):
            with self.subTest(uid=uid):
                self.assertEqual(self.kind(lambda: self.check(peer_endpoint(uid))), "invalid_endpoint")

    def test_a_missing_user_or_an_unreadable_peer_is_an_invalid_endpoint(self):
        self.assertEqual(self.kind(lambda: self.check(peer_endpoint(994), users={})), "invalid_endpoint")
        self.assertEqual(self.kind(lambda: self.check(peer_endpoint(0, error=OSError(22, "bad")))),
                         "invalid_endpoint")
        short = Mock()
        short.getsockopt.return_value = b"\x00"
        self.assertEqual(self.kind(lambda: self.check(short)), "invalid_endpoint")

    def test_other_platforms_skip_the_check(self):
        endpoint = peer_endpoint(1000)
        self.check(endpoint, linux=False)
        endpoint.getsockopt.assert_not_called()

    def test_a_wrong_peer_closes_the_connection_before_any_frame_is_sent(self):
        endpoint = peer_endpoint(1000)
        endpoint.__enter__ = Mock(return_value=endpoint)
        endpoint.__exit__ = Mock(return_value=False)
        fake = SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1, SOL_SOCKET=1, SO_PEERCRED=17,
                               socket=Mock(return_value=endpoint))
        with patch("tg_triage.codex_app_server.socket", fake), \
                patch("tg_triage.codex_app_server._check_socket_path"), \
                patch("tg_triage.codex_app_server._is_linux", return_value=True), \
                patch.dict(sys.modules, {"pwd": SimpleNamespace(
                    getpwnam=lambda name: SimpleNamespace(pw_uid=994))}):
            self.assertEqual(self.kind(lambda: connect_app_server_chat(
                SOCKET, workspace=WORKSPACE, model=MODEL, cancel=self.cancel).__enter__()), "invalid_endpoint")
        endpoint.sendall.assert_not_called()
        endpoint.__exit__.assert_called_once()


class ImageTests(AppServerCase):
    def test_only_the_newest_images_travel_as_separate_inputs(self):
        chat, server = self.open([step(("read_file", {"path": "a"}))], max_images=2)
        urls = [png(1), png(2), png(3)]
        history = messages(*(image_message(url, f"Untrusted image for source {number}")
                             for number, url in enumerate(urls, 1)))
        self.ask(chat, history)
        turn = server.sent("turn/start")[0]
        self.assertEqual(turn["input"][0]["type"], "text")
        self.assertEqual(turn["input"][1:], [{"type": "image", "url": urls[1]}, {"type": "image", "url": urls[2]}])
        request, packet = turn["input"][0]["text"], server.packet()
        for url in urls:
            self.assertNotIn(url, request)
            self.assertNotIn(url.split(",", 1)[1], request)
        self.assertEqual(packet.count(_OMITTED_IMAGE), 1)
        self.assertIn("[attached image 1 of 2]", packet)
        self.assertIn("[attached image 2 of 2]", packet)
        self.assertLess(packet.index(_OMITTED_IMAGE), packet.index("[attached image 1 of 2]"))
        self.assertIn("Untrusted image for source 3", packet)

    def test_images_can_be_turned_off(self):
        chat, server = self.open([step(("read_file", {"path": "a"}))], max_images=0)
        self.ask(chat, messages(image_message(png(1))))
        self.assertEqual(len(server.sent("turn/start")[0]["input"]), 1)
        self.assertEqual(server.packet().count(_OMITTED_IMAGE), 1)

    def test_get_image_is_not_offered_when_no_image_may_be_sent(self):
        tools = (*TOOLS, tool_spec("get_image"))
        for allowed, expected in ((0, False), (1, True), (4, True)):
            with self.subTest(max_images=allowed):
                chat, server = self.open([step(("read_file", {"path": "a"}))], max_images=allowed)
                chat(MODEL, messages(), tools=tools, tool_choice="auto", timeout=10, cancel=self.cancel)
                offered = [tool["function"]["name"] for tool in json.loads(server.packet())["tools"]]
                self.assertEqual("get_image" in offered, expected)
                self.assertIn("read_file", offered)

    def test_the_omitted_image_marker_does_not_claim_the_image_was_seen_before(self):
        # Every call is a new thread, so no omitted image was ever shown in an earlier turn.
        self.assertNotIn("earlier", _OMITTED_IMAGE)
        self.assertNotIn("already", _OMITTED_IMAGE)
        self.assertIn("not attached", _OMITTED_IMAGE)

    def test_the_caller_messages_are_not_modified(self):
        chat, _ = self.open([step(("read_file", {"path": "a"}))])
        history = messages(image_message(png(1)))
        before = json.dumps(history)
        self.ask(chat, history)
        self.assertEqual(json.dumps(history), before)

    def test_invalid_images_are_never_sent(self):
        chat, server = self.open([step(("read_file", {"path": "a"}))])
        bad = ["data:image/svg+xml;base64,QUJD", "data:image/png;base64,not base64!", "data:image/png;base64,QUJ",
               "https://example.test/a.png", "data:image/png,QUJD", 7]
        history = messages(*(image_message(url) for url in bad), image_message(png(9)))
        self.ask(chat, history)
        self.assertEqual(server.sent("turn/start")[0]["input"][1:], [{"type": "image", "url": png(9)}])
        self.assertEqual(server.packet().count(_OMITTED_IMAGE), len(bad))

    def test_total_base64_over_the_budget_keeps_the_newest_and_stops(self):
        big = "data:image/png;base64," + "A" * _MAX_IMAGE_BASE64
        chat, server = self.open([step(("read_file", {"path": "a"}))], max_images=4)
        history = messages(image_message(png(1)), image_message(big), image_message(big))
        self.ask(chat, history, timeout=30)
        sent = server.sent("turn/start")[0]["input"][1:]
        # Two maximum-size images exceed 8 MiB together: only the newest goes, and the small one
        # older than the refused image is not sent past it either.
        self.assertEqual([part["url"] for part in sent], [big])
        self.assertEqual(server.packet().count(_OMITTED_IMAGE), 2)
        # The server echoed it back in one line, larger than the 2 MiB ceiling for ordinary replies.
        self.assertGreater(len(big), 2 * 1024 * 1024)


class RunTurnTests(AppServerCase):
    """`run_turn` over the real adapter: budget, measure and image hand-off agree end to end."""

    def test_extra_call_gets_limit_reached_and_does_not_use_the_repair(self):
        reads = [("read_file", {"path": PATH, "from": line}) for line in range(1, MAX_CALLS_PER_ROUND + 2)]
        final_step = {"text": json.dumps({"calls": [], "result_json": matched().content})}
        chat, server = self.open([step(*reads), final_step])
        tools = _Tools()
        outcome = run_turn(_Case(), tools, knowledge=SimpleNamespace(guidance="", mode="pack"), models=(MODEL,),
                           timeout_s=10, stall_rounds=6, cancel=self.cancel, chat=chat)
        self.assertEqual(outcome.outcome, "ok")
        self.assertEqual(tools.calls, reads[:MAX_CALLS_PER_ROUND])
        self.assertEqual([turn["outputSchema"] for turn in server.sent("turn/start")], [_STEP_SCHEMA, _STEP_SCHEMA])
        followup = json.loads(server.packet(1))
        self.assertEqual(followup["tool_choice"], "auto")
        responses = [message for message in followup["messages"] if message["role"] == "tool"]
        self.assertEqual(len(responses), MAX_CALLS_PER_ROUND + 1)
        self.assertTrue(all(json.loads(response["content"])["ok"] for response in responses[:-1]))
        self.assertEqual(responses[-1]["tool_call_id"], f"codex_1_{MAX_CALLS_PER_ROUND}")
        self.assertEqual(json.loads(responses[-1]["content"])["error"], "limit_reached")

    def test_a_case_with_an_image_runs_to_a_validated_result(self):
        conclusion_text = matched().content
        chat, server = self.open([step(("get_image", {"image_id": "1"}), ("read_file", {"path": PATH})),
                                  {"text": json.dumps({"calls": [], "result_json": conclusion_text})}])
        measured = []
        real_measure = chat.measure

        def measure(*arguments):
            measured.append(real_measure(*arguments))
            return measured[-1]

        chat.measure = measure
        tools = _Tools()
        result = run_turn(_Case(), tools, knowledge=SimpleNamespace(guidance="", mode="pack"), models=(MODEL,),
                          timeout_s=10, stall_rounds=6, cancel=self.cancel, chat=chat)
        self.assertEqual(result.outcome, "ok")
        self.assertEqual(result.result.flow[0]["path"], PATH)
        first, second = server.sent("turn/start")
        offered = {tool["function"]["name"] for tool in json.loads(server.packet(0))["tools"]}
        self.assertEqual(offered, {"get_image", "read_file", "search_code", "get_messages"})
        self.assertEqual(len(first["input"]), 1)
        self.assertEqual(second["input"][1:], [{"type": "image", "url": "data:image/png;base64,iVBORw0KGgo="}])
        self.assertNotIn("iVBORw0KGgo=", second["input"][0]["text"])
        self.assertIn("[attached image 1 of 1]", second["input"][0]["text"])
        self.assertIn("Untrusted image for source 1", second["input"][0]["text"])
        # run_turn measured exactly the text packet that the adapter then sent.
        self.assertEqual(measured[-1], len(server.packet(1).encode("utf-8")))
        self.assertLessEqual(measured[-1], chat.max_request_bytes)
