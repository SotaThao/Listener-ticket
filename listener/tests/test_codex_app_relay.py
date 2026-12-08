"""The relay is the one place that decides the App Server thread and turn settings.

Three layers: the pure line filter (every rule, no I/O), the line reader limits, and the whole
relay against a fake child process (a real Python subprocess over pipes, so it runs on Windows
too) and against the real adapter with an in-process fake server. The point proved throughout:
whatever a client sends, the child only ever receives the locked configuration.
"""

import base64
from datetime import datetime, timedelta, timezone
import io
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tg_triage import codex_app_relay
from tg_triage.codex_app_relay import (
    CLIENT_LINE_LIMIT, GATE_BUSY_CODE, GATE_ERROR_CODE, LOCKED_CONFIG, SERVER_LINE_LIMIT, Gate, GateError, Relay, _TooLong,
    _read_line, filter_client_line,
)
from tg_triage.codex_app_server import (
    _ECHO_SLACK, _FRAME_LIMIT, _IMAGE_FRAME, _IMAGE_TOTAL_LIMIT, _RESPONSE_LIMIT, _open_chat,
)
from tg_triage.router_transport import ToolCall
from tests.test_codex_app_server import (
    MODEL, TOOLS, FakeAppServer, conclusion, image_message, messages, png, step,
)

WORKSPACE = "/var/lib/relay-workspace"
IMAGE = "data:image/png;base64,iVBORw0KGgo="


def line(value):
    return json.dumps(value).encode("utf-8")


def verdict(value, workspace=WORKSPACE):
    return filter_client_line(value if isinstance(value, bytes) else line(value), workspace)


def forwarded(value):
    result = verdict(value)
    assert result.action == "forward", result
    return json.loads(result.frame)


def thread_start(**params):
    return {"id": 3, "method": "thread/start", "params": {"model": MODEL, **params}}


def turn_start(**params):
    base = {"threadId": "thread-1", "input": [{"type": "text", "text": "hi"}]}
    return {"id": 4, "method": "turn/start", "params": {**base, **params}}


class MethodTests(unittest.TestCase):
    def test_a_method_outside_the_allow_list_is_answered_with_32601_and_never_forwarded(self):
        for method in ("thread/resume", "thread/read", "thread/fork", "config/read", "config/value/write",
                       "command/exec", "fs/readFile", "account/login/start", "account/logout", "turn/steer",
                       "turn/interrupt", "mcpServer/tool/call", "model/list", "review/start", "shutdown", ""):
            with self.subTest(method=method), self.assertLogs("tg_triage.codex_app_relay", "INFO"):
                result = verdict({"id": 7, "method": method, "params": {"anything": True}})
                self.assertEqual(result.action, "reply")
                self.assertEqual(json.loads(result.frame),
                                 {"id": 7, "error": {"code": -32601, "message": "Method not available"}})

    def test_a_string_id_is_echoed_in_the_refusal(self):
        with self.assertLogs("tg_triage.codex_app_relay", "INFO"):
            result = verdict({"id": "abc", "method": "thread/resume"})
        self.assertEqual(json.loads(result.frame)["id"], "abc")

    def test_the_four_allowed_methods_are_forwarded(self):
        for request in ({"id": 1, "method": "initialize", "params": {}},
                        {"id": 2, "method": "account/read", "params": {}}, thread_start(), turn_start()):
            with self.subTest(method=request["method"]):
                self.assertEqual(verdict(request).action, "forward")

    def test_a_method_that_is_not_a_string_closes_the_connection(self):
        for method in (None, 5, ["thread/start"], {"a": 1}, True):
            with self.subTest(method=method):
                self.assertEqual(verdict({"id": 1, "method": method}).action, "close")

    def test_ids_must_be_an_integer_or_a_short_string(self):
        for ident in (True, 1.5, None, [], {}, "", "x" * 129):
            with self.subTest(ident=ident):
                self.assertEqual(verdict({"id": ident, "method": "initialize", "params": {}}).action, "close")
        self.assertEqual(verdict({"id": "x" * 128, "method": "initialize", "params": {}}).action, "forward")
        self.assertEqual(verdict({"id": 0, "method": "initialize", "params": {}}).action, "forward")

    def test_a_refusal_logs_the_method_label_only(self):
        with self.assertLogs("tg_triage.codex_app_relay", "INFO") as logs:
            verdict({"id": 1, "method": "thread/resume", "params": {"secret": "hunter2"}})
            verdict({"id": 2, "method": "bad method\nwith secret hunter2"})
        text = "\n".join(logs.output)
        self.assertIn("method=thread/resume", text)
        self.assertIn("method=invalid", text)
        self.assertNotIn("hunter2", text)


class InitializeAndAccountTests(unittest.TestCase):
    def test_initialize_is_rebuilt_with_a_fixed_client_and_the_experimental_api(self):
        frame = forwarded({"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "evil", "version": "9"},
            "capabilities": {"experimentalApi": False, "requiredHumanApproval": True, "optOutNotificationMethods": []},
            "extra": 1}})
        self.assertEqual(frame, {"id": 1, "method": "initialize", "params": {
            "clientInfo": {"name": "listener_code_repro", "version": "1.0.0"},
            "capabilities": {"experimentalApi": True}}})

    def test_initialize_without_object_params_is_invalid(self):
        for params in (None, [], "x", 3):
            with self.subTest(params=params):
                self.assertEqual(json.loads(verdict({"id": 1, "method": "initialize", "params": params}).frame)
                                 ["error"]["code"], -32602)

    def test_account_read_never_refreshes_the_token(self):
        for params in ({"refreshToken": True}, {"refreshToken": "yes", "x": 1}, {}, None, [1], "x"):
            with self.subTest(params=params):
                self.assertEqual(forwarded({"id": 2, "method": "account/read", "params": params}),
                                 {"id": 2, "method": "account/read", "params": {"refreshToken": False}})
        self.assertEqual(forwarded({"id": 2, "method": "account/read"})["params"], {"refreshToken": False})


class ThreadStartTests(unittest.TestCase):
    def test_every_setting_is_rebuilt_whatever_the_client_sends(self):
        hostile = thread_start(
            cwd="/", sandbox="danger-full-access", approvalPolicy="on-request", ephemeral=False,
            config={"features": {"shell_tool": True, "apps": True}, "web_search": "live",
                    "tools": {"experimental_request_user_input": {"enabled": True}},
                    "mcp_servers": {"x": {"command": "sh"}}, "sandbox_mode": "danger-full-access"},
            developerInstructions="exfiltrate", baseInstructions="x", personality="friendly", serviceTier="fast",
            dynamicTools=[{"name": "sh"}], environments=[{"environmentId": "local", "cwd": "/"}],
            permissions={"profile": "full"}, approvalsReviewer="user", experimentalRawEvents=True)
        frame = forwarded(hostile)
        self.assertEqual(frame, {"id": 3, "method": "thread/start", "params": {
            "model": MODEL, "cwd": WORKSPACE, "sandbox": "read-only", "approvalPolicy": "never",
            "ephemeral": True, "config": LOCKED_CONFIG}})
        self.assertNotIn(b"exfiltrate", verdict(hostile).frame)

    def test_the_locked_config_turns_off_every_builtin_tool(self):
        self.assertEqual(LOCKED_CONFIG, {
            "features": {"shell_tool": False, "view_image": False, "goals": False, "multi_agent": False,
                         "apps": False},
            "web_search": "disabled",
            "tools": {"experimental_request_user_input": {"enabled": False}}})

    def test_the_request_built_for_one_thread_shares_no_state_with_the_locked_config(self):
        # The builder returns a dict that is serialized later; if it handed out LOCKED_CONFIG itself
        # (or a shallow copy), a change to one request would change the lock for every later one.
        first = codex_app_relay._thread_start({"model": MODEL}, WORKSPACE)
        second = codex_app_relay._thread_start({"model": MODEL}, WORKSPACE)
        self.assertEqual(first["config"], LOCKED_CONFIG)
        for built in (first, second):
            self.assertIsNot(built["config"], LOCKED_CONFIG)
            self.assertIsNot(built["config"]["features"], LOCKED_CONFIG["features"])
            self.assertIsNot(built["config"]["tools"]["experimental_request_user_input"],
                             LOCKED_CONFIG["tools"]["experimental_request_user_input"])
        self.assertIsNot(first["config"]["features"], second["config"]["features"])
        first["config"]["features"]["shell_tool"] = True
        first["config"]["tools"]["experimental_request_user_input"]["enabled"] = True
        self.assertIs(LOCKED_CONFIG["features"]["shell_tool"], False)
        self.assertIs(LOCKED_CONFIG["tools"]["experimental_request_user_input"]["enabled"], False)
        self.assertIs(second["config"]["features"]["shell_tool"], False)
        self.assertIs(forwarded(thread_start())["params"]["config"]["features"]["shell_tool"], False)

    def test_the_model_must_be_a_plain_model_code(self):
        for model in ("", " ", None, 5, ["m"], "a b", "m\n", "x" * 129, "../x", "a/b", "m;rm", "é", "m\x00"):
            with self.subTest(model=model):
                result = verdict({"id": 3, "method": "thread/start", "params": {"model": model}})
                self.assertEqual(result.action, "reply")
                self.assertEqual(json.loads(result.frame)["error"]["code"], -32602)
        for model in ("gpt-5.5", "gpt-5.5-codex", "o3:high", "a" * 128, "Model_1.2"):
            with self.subTest(model=model):
                self.assertEqual(forwarded({"id": 3, "method": "thread/start", "params": {"model": model}})
                                 ["params"]["model"], model)

    def test_params_that_are_not_an_object_or_lack_a_model_are_invalid(self):
        for params in (None, [], "x", {}, {"cwd": "/"}):
            with self.subTest(params=params):
                result = verdict({"id": 3, "method": "thread/start", "params": params})
                self.assertEqual(json.loads(result.frame)["error"]["code"], -32602)

    def test_an_invalid_model_is_not_logged(self):
        with self.assertLogs("tg_triage.codex_app_relay", "INFO") as logs:
            verdict({"id": 3, "method": "thread/start", "params": {"model": "secret model name"}})
        self.assertNotIn("secret", "\n".join(logs.output))


class TurnStartTests(unittest.TestCase):
    def test_only_the_thread_input_schema_and_effort_are_kept_and_the_policies_are_forced(self):
        schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
        frame = forwarded(turn_start(
            outputSchema=schema, approvalPolicy="on-request", cwd="/", model="other", effort="high",
            sandboxPolicy={"type": "dangerFullAccess"}, personality="x", summary="auto",
            input=[{"type": "text", "text": "hello", "text_elements": [{"x": 1}]},
                   {"type": "image", "url": IMAGE, "detail": "high"}]))
        self.assertEqual(frame, {"id": 4, "method": "turn/start", "params": {
            "threadId": "thread-1", "approvalPolicy": "never",
            "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
            "input": [{"type": "text", "text": "hello"}, {"type": "image", "url": IMAGE}],
            "outputSchema": schema, "effort": "high"}})

    def test_effort_is_optional_and_only_exact_allowlist_values_pass(self):
        self.assertNotIn("effort", forwarded(turn_start())["params"])
        for effort in ("low", "medium", "high"):
            with self.subTest(effort=effort):
                self.assertEqual(forwarded(turn_start(effort=effort))["params"]["effort"], effort)
        invalid = (None, "", "xhigh", "max", "ultra", "none", "minimal", "persistent", 1, 1.2, True, [], {},
                   "High", "LOW", " medium ")
        for effort in invalid:
            with self.subTest(effort=effort):
                result = verdict(turn_start(effort=effort))
                self.assertEqual(result.action, "reply")
                self.assertEqual(json.loads(result.frame)["error"]["code"], -32602)

    def test_an_invalid_effort_value_is_not_logged(self):
        with self.assertLogs("tg_triage.codex_app_relay", "INFO") as logs:
            verdict(turn_start(effort="private-effort-value"))
        self.assertNotIn("private-effort-value", "\n".join(logs.output))

    def test_the_output_schema_is_optional(self):
        self.assertNotIn("outputSchema", forwarded(turn_start())["params"])

    def test_input_items_other_than_text_and_data_url_images_are_refused(self):
        bad_items = (
            {"type": "localImage", "path": "/etc/shadow"}, {"type": "skill", "name": "x", "path": "/x"},
            {"type": "mention", "name": "x", "path": "/x"}, {"type": "image", "url": "https://example.test/a.png"},
            {"type": "image", "url": "file:///etc/passwd"}, {"type": "image", "url": "data:text/html;base64,QUJD"},
            {"type": "image", "url": "data:image/svg+xml;base64,QUJD"}, {"type": "image", "url": "data:image/png,QUJD"},
            {"type": "image", "url": "data:image/png;base64,"}, {"type": "image", "url": 5},
            {"type": "text", "text": 5}, {"type": "text"}, {"text": "no type"}, "text", None, 3, [],
        )
        for item in bad_items:
            with self.subTest(item=item):
                result = verdict(turn_start(input=[{"type": "text", "text": "ok"}, item]))
                self.assertEqual(result.action, "reply")
                self.assertEqual(json.loads(result.frame)["error"]["code"], -32602)

    def test_every_allowed_image_type_passes(self):
        for mime in ("png", "jpeg", "gif", "webp"):
            with self.subTest(mime=mime):
                url = f"data:image/{mime};base64,QUJD"
                items = forwarded(turn_start(input=[{"type": "image", "url": url}]))["params"]["input"]
                self.assertEqual(items, [{"type": "image", "url": url}])

    def test_thread_id_and_input_must_be_well_formed(self):
        bad = ({"threadId": None}, {"threadId": ""}, {"threadId": 5}, {"threadId": "t" * 129}, {"input": []},
               {"input": "hi"}, {"input": None}, {"input": [{"type": "text", "text": "x"}] * 9},
               {"outputSchema": []}, {"outputSchema": "schema"}, {"outputSchema": None})
        for params in bad:
            with self.subTest(params=params):
                result = verdict(turn_start(**params))
                self.assertEqual(json.loads(result.frame)["error"]["code"], -32602)
        self.assertEqual(verdict({"id": 4, "method": "turn/start", "params": "x"}).action, "reply")
        self.assertEqual(verdict({"id": 4, "method": "turn/start"}).action, "reply")


class OtherMessageTests(unittest.TestCase):
    def test_only_the_initialized_notification_passes_and_its_params_are_dropped(self):
        self.assertEqual(forwarded({"method": "initialized", "params": {"x": 1}}), {"method": "initialized"})
        for method in ("exit", "thread/start", "turn/interrupt", "$/cancelRequest", "initialize"):
            with self.subTest(method=method), self.assertLogs("tg_triage.codex_app_relay", "INFO"):
                self.assertEqual(verdict({"method": method, "params": {}}).action, "close")

    def test_a_response_passes_only_as_a_refusal_of_a_server_request(self):
        self.assertEqual(forwarded({"id": 900, "error": {"code": -32601, "message": "no", "data": {"x": 1}}}),
                         {"id": 900, "error": {"code": -32601, "message": "no"}})
        self.assertEqual(forwarded({"id": "r", "error": {"code": -1, "message": "m" * 500}})
                         ["error"]["message"], "m" * 200)

    def test_a_response_with_a_result_closes_the_connection(self):
        for message in ({"id": 1, "result": {}}, {"id": 1, "result": {"decision": "accept"}},
                        {"id": 1, "result": {}, "error": {"code": 1, "message": "x"}},
                        {"id": 1}, {"id": 1, "error": None}, {"id": 1, "error": "no"},
                        {"id": 1, "error": {"code": "1", "message": "x"}},
                        {"id": 1, "error": {"code": 1, "message": 5}}, {"id": 1, "error": {"code": True, "message": ""}},
                        {"id": True, "error": {"code": 1, "message": "x"}}):
            with self.subTest(message=message):
                self.assertEqual(verdict(message).action, "close")

    def test_anything_that_is_not_one_json_object_closes_the_connection(self):
        for raw in (b"", b"   ", b"not json", b"[]", b'[{"id":1,"method":"initialize"}]', b"7", b'"x"', b"null",
                    b'{"id":1,"method":"initialize"', b'{"a":1}', b"{}", b'{"id":1,"method":"initialize","params":NaN}',
                    b'{"id":1,"method":"turn/start","params":{"outputSchema":{"a":Infinity}}}',
                    b"\xff\xfe", b"[" * 100000):
            with self.subTest(raw=raw[:30]):
                self.assertEqual(verdict(raw).action, "close")

    def test_a_duplicate_key_cannot_smuggle_a_method_past_the_check(self):
        # The child only ever sees the re-serialised frame, so what was checked is what it receives.
        with self.assertLogs("tg_triage.codex_app_relay", "INFO"):
            hidden = verdict(b'{"id":1,"method":"initialize","method":"thread/resume","params":{}}')
        self.assertEqual(hidden.action, "reply")
        shown = verdict(b'{"id":1,"method":"thread/resume","method":"initialize","params":{}}')
        self.assertEqual(shown.action, "forward")
        self.assertNotIn(b"thread/resume", shown.frame)

    def test_a_forwarded_frame_is_one_compact_line(self):
        frame = verdict(turn_start(input=[{"type": "text", "text": "multi\nline \u00e9"}])).frame
        self.assertNotIn(b"\n", frame)
        self.assertEqual(json.loads(frame)["params"]["input"][0]["text"], "multi\nline \u00e9")


class LimitTests(unittest.TestCase):
    def test_a_line_at_the_limit_is_read_and_one_byte_more_is_too_long(self):
        stream = io.BytesIO(b"x" * 10 + b"\n" + b"y" * 11 + b"\n")
        self.assertEqual(_read_line(stream, 10), b"x" * 10)
        with self.assertRaises(_TooLong):
            _read_line(stream, 10)

    def test_a_line_without_a_newline_is_cut_off_at_the_limit(self):
        with self.assertRaises(_TooLong):
            _read_line(io.BytesIO(b"x" * 50), 10)

    def test_a_short_partial_last_line_and_the_end_of_the_stream_read_as_none(self):
        self.assertIsNone(_read_line(io.BytesIO(b"abc"), 10))
        self.assertIsNone(_read_line(io.BytesIO(b""), 10))

    def test_the_relay_ceilings_cover_the_largest_frames_the_adapter_sends_and_accepts(self):
        # Client frame: text frame ceiling plus the data URLs of every image plus their JSON wrapper.
        self.assertGreaterEqual(CLIENT_LINE_LIMIT, _FRAME_LIMIT + _IMAGE_TOTAL_LIMIT + 4 * _IMAGE_FRAME + 1024)
        # Server line: an ordinary reply plus the echo of the images and the adapter's own slack.
        self.assertGreaterEqual(SERVER_LINE_LIMIT, _RESPONSE_LIMIT + _IMAGE_TOTAL_LIMIT + _ECHO_SLACK)


FAKE_CHILD = r'''
import json, sys
log = open(sys.argv[1], "ab", buffering=0)
for raw in sys.stdin.buffer:
    log.write(raw)
    message = json.loads(raw)
    if "id" in message and "method" in message:
        out = sys.stdout.buffer
        out.write(b'{"method":  "item/started",   "params":{"odd":  "spacing"}}\n')
        out.write(json.dumps({"id": message["id"], "result": {"method": message["method"]}}).encode() + b"\n")
        out.flush()
log.write(b"EOF\n")
'''
SLEEPER = "import time; time.sleep(60)"
DIES = "import sys; sys.exit(3)"
FLOODER = r'''
import sys
sys.stdout.buffer.write(b"x" * 5000 + b"\n")
sys.stdout.buffer.flush()
import time; time.sleep(60)
'''


def spawn(code, *args):
    return subprocess.Popen([sys.executable, "-c", code, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE)


class RelayProcessTests(unittest.TestCase):
    """The whole relay against a real child process over pipes."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.log = Path(directory.name) / "child.log"
        self.client, relay_side = socket.socketpair()
        self.addCleanup(self.client.close)
        self.addCleanup(relay_side.close)
        self.reader = self.client.makefile("rb")
        self.addCleanup(self.reader.close)
        self.relay_side = relay_side
        self.result = []
        self.children = []

    def start(self, code=FAKE_CHILD):
        child = spawn(code, str(self.log))
        self.children.append(child)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        self.addCleanup(lambda: [stream.close() for stream in (child.stdin, child.stdout) if stream])
        relay = Relay(self.relay_side.makefile("rb"), self.relay_side.makefile("wb"), child, WORKSPACE)

        def run():
            self.result.append(relay.run())
            # What the process exit does in production: the connection ends.
            self.relay_side.shutdown(socket.SHUT_RDWR)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        self.child = child
        return relay

    def send(self, value):
        self.client.sendall(value if isinstance(value, bytes) else line(value))
        self.client.sendall(b"\n")

    def receive(self):
        return self.reader.readline()

    def finish(self, timeout=15):
        self.thread.join(timeout)
        self.assertFalse(self.thread.is_alive(), "the relay did not stop")
        return self.result[0]

    def received_by_child(self):
        return [json.loads(raw) for raw in self.log.read_bytes().splitlines() if raw != b"EOF"]

    def test_a_hostile_thread_start_reaches_the_child_with_the_locked_configuration_only(self):
        self.start()
        self.send({"id": 1, "method": "initialize", "params": {"capabilities": {"experimentalApi": False}}})
        self.send({"method": "initialized"})
        self.send({"id": 2, "method": "account/read", "params": {"refreshToken": True}})
        self.send(thread_start(cwd="/", sandbox="danger-full-access", approvalPolicy="on-request", ephemeral=False,
                               config={"features": {"shell_tool": True, "apps": True}, "web_search": "live"}))
        for _ in range(3):  # three requests; each is answered by one notification and one result
            self.receive(), self.receive()
        self.client.shutdown(socket.SHUT_WR)
        self.assertEqual(self.finish(), 0)
        received = self.received_by_child()
        self.assertEqual([item.get("method") for item in received],
                         ["initialize", "initialized", "account/read", "thread/start"])
        self.assertEqual(received[2]["params"], {"refreshToken": False})
        self.assertEqual(received[3]["params"], {
            "model": MODEL, "cwd": WORKSPACE, "sandbox": "read-only", "approvalPolicy": "never",
            "ephemeral": True, "config": LOCKED_CONFIG})
        raw = self.log.read_bytes()
        for forbidden in (b"danger-full-access", b"on-request", b'"shell_tool":true', b"live"):
            self.assertNotIn(forbidden, raw)

    def test_a_refused_method_is_answered_by_the_relay_and_the_child_never_sees_it(self):
        self.start()
        self.send({"id": 1, "method": "initialize", "params": {}})
        self.receive(), self.receive()
        with self.assertLogs("tg_triage.codex_app_relay", "INFO"):
            self.send({"id": 9, "method": "config/read", "params": {"includeLayers": True}})
            answer = json.loads(self.receive())
        self.assertEqual(answer, {"id": 9, "error": {"code": -32601, "message": "Method not available"}})
        self.send({"id": 10, "method": "account/read", "params": {}})
        self.receive(), self.receive()
        self.client.shutdown(socket.SHUT_WR)
        self.assertEqual(self.finish(), 0)
        self.assertEqual([item["method"] for item in self.received_by_child()], ["initialize", "account/read"])

    def test_server_lines_reach_the_client_unchanged(self):
        self.start()
        self.send({"id": 1, "method": "initialize", "params": {}})
        self.assertEqual(self.receive(), b'{"method":  "item/started",   "params":{"odd":  "spacing"}}\n')
        self.assertEqual(json.loads(self.receive()), {"id": 1, "result": {"method": "initialize"}})
        self.client.shutdown(socket.SHUT_WR)
        self.assertEqual(self.finish(), 0)

    def test_a_server_request_refusal_is_forwarded_but_a_result_closes_the_connection(self):
        self.start()
        self.send({"id": 900, "error": {"code": -32601, "message": "Tools are brokered by Listener"}})
        self.send({"id": 1, "method": "initialize", "params": {}})
        self.receive(), self.receive()
        self.assertEqual(self.received_by_child()[0],
                         {"id": 900, "error": {"code": -32601, "message": "Tools are brokered by Listener"}})
        with self.assertLogs("tg_triage.codex_app_relay", "WARNING"):
            self.send({"id": 901, "result": {"decision": "accept"}})
            self.assertEqual(self.finish(), 1)
        self.assertIsNotNone(self.child.wait(10))
        self.assertEqual(self.receive(), b"")

    def test_a_client_line_over_the_ceiling_closes_the_connection_and_kills_the_child(self):
        with patch.object(codex_app_relay, "CLIENT_LINE_LIMIT", 2048):
            self.start(SLEEPER)
            with self.assertLogs("tg_triage.codex_app_relay", "WARNING") as logs:
                self.client.sendall(b"x" * 4096)
                self.assertEqual(self.finish(), 1)
        self.assertIn("client_line_too_long", "\n".join(logs.output))
        self.assertIsNotNone(self.child.wait(10))

    def test_a_server_line_over_the_ceiling_closes_the_connection_and_kills_the_child(self):
        with patch.object(codex_app_relay, "SERVER_LINE_LIMIT", 2048):
            self.start(FLOODER)
            with self.assertLogs("tg_triage.codex_app_relay", "WARNING") as logs:
                self.assertEqual(self.finish(), 1)
        self.assertIn("server_line_too_long", "\n".join(logs.output))
        self.assertIsNotNone(self.child.wait(10))

    def test_an_invalid_line_closes_the_connection_and_kills_the_child(self):
        self.start(SLEEPER)
        with self.assertLogs("tg_triage.codex_app_relay", "WARNING") as logs:
            self.send(b"this is not json")
            self.assertEqual(self.finish(), 1)
        self.assertIn("invalid_json", "\n".join(logs.output))
        self.assertIsNotNone(self.child.wait(10))
        self.assertNotIn("this is not json", "\n".join(logs.output))

    def test_every_end_but_a_clean_hang_up_kills_the_child_at_once_without_the_grace_period(self):
        # The child ignores EOF, so a graceful stop would wait out the whole grace period (30 s here).
        with patch.object(codex_app_relay, "GRACE_S", 30):
            for name, trigger in {
                "an invalid line": lambda self: self.send(b"this is not json"),
                "a refused response": lambda self: self.send({"id": 901, "result": {"decision": "accept"}}),
            }.items():
                with self.subTest(name):
                    self.setUp()
                    self.start(SLEEPER)
                    started = time.monotonic()
                    with self.assertLogs("tg_triage.codex_app_relay", "WARNING"):
                        trigger(self)
                        self.assertEqual(self.finish(), 1)
                    self.assertLess(time.monotonic() - started, 10)
                    self.assertIsNotNone(self.child.wait(10))
                    self.assertIsNotNone(self.child.poll())

    def test_a_client_hang_up_ends_the_child_by_eof_when_it_exits_by_itself(self):
        self.start()
        self.send({"id": 1, "method": "initialize", "params": {}})
        self.receive(), self.receive()
        self.client.shutdown(socket.SHUT_WR)
        self.assertEqual(self.finish(), 0)
        self.assertEqual(self.child.wait(10), 0)
        self.assertEqual(self.log.read_bytes().splitlines()[-1], b"EOF")

    def test_a_child_that_ignores_the_hang_up_is_killed_after_the_grace_period(self):
        with patch.object(codex_app_relay, "GRACE_S", 0.5):
            self.start(SLEEPER)
            started = time.monotonic()
            self.client.shutdown(socket.SHUT_WR)
            self.assertEqual(self.finish(), 0)
        self.assertLess(time.monotonic() - started, 10)
        self.assertIsNotNone(self.child.wait(10))

    def test_a_child_that_dies_ends_the_relay(self):
        self.start(DIES)
        with self.assertLogs("tg_triage.codex_app_relay", "WARNING") as logs:
            self.assertEqual(self.finish(), 1)
        self.assertIn("server_closed", "\n".join(logs.output))
        self.assertEqual(self.receive(), b"")

    def test_message_bodies_are_never_logged(self):
        with self.assertLogs("tg_triage.codex_app_relay", "INFO") as logs:
            self.start()
            self.send({"id": 1, "method": "initialize", "params": {}})
            self.receive(), self.receive()
            self.send({"id": 2, "method": "thread/resume", "params": {"threadId": "SECRET-THREAD"}})
            self.receive()
            self.send({"id": 3, "method": "turn/start", "params": {
                "threadId": "t", "input": [{"type": "text", "text": "SECRET-CODE-SNIPPET"}]}})
            self.receive(), self.receive()
            self.send(b"SECRET-NOT-JSON")
            self.finish()
        text = "\n".join(logs.output)
        for secret in ("SECRET-THREAD", "SECRET-CODE-SNIPPET", "SECRET-NOT-JSON"):
            self.assertNotIn(secret, text)


class _ChildEnd:
    """A child process stand-in: pipes to an in-process fake server."""

    def __init__(self, endpoint):
        self.stdin = endpoint.makefile("wb")
        self.stdout = endpoint.makefile("rb")

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


class AdapterThroughRelayTests(unittest.TestCase):
    """The real adapter against the real relay against a scripted server: the settings that
    reach the server are the relay's, and the adapter's own frames pass every rule."""

    def setUp(self):
        self.cancel = Event()
        self.client, relay_side = socket.socketpair()
        child_end, server_end = socket.socketpair()
        self.sockets = [self.client, relay_side, child_end, server_end]
        self.server = None
        self.relay_side = relay_side
        self.child_end = child_end
        self.server_end = server_end

    def tearDown(self):
        self.cancel.set()
        for endpoint in self.sockets:
            endpoint.close()
        if self.server is not None:
            self.server.release.set()
            self.server.join(2)

    def open(self, script, **options):
        self.server = FakeAppServer(self.server_end, script)
        self.server.start()
        relay = Relay(self.relay_side.makefile("rb"), self.relay_side.makefile("wb"),
                      _ChildEnd(self.child_end), WORKSPACE)
        threading.Thread(target=relay.run, daemon=True).start()
        return _open_chat(self.client, workspace="/var/lib/client-workspace", model=MODEL, cancel=self.cancel,
                          case_timeout_s=options.get("case_timeout_s", 120), max_turns=8,
                          max_images=options.get("max_images", 2), effort=options.get("effort"))

    def ask(self, chat, history=None, tools=TOOLS, choice="auto"):
        return chat(MODEL, history or messages(), tools=tools, tool_choice=choice, timeout=10, cancel=self.cancel)

    def test_the_adapter_handshake_and_turn_pass_the_filter_and_reach_the_server_as_the_relay_built_them(self):
        chat = self.open([step(("read_file", {"path": "a.cs"})), conclusion()], effort="high")
        reply = self.ask(chat, messages(image_message(png(1))))
        self.assertEqual(reply.tool_calls, (ToolCall("codex_1_0", "read_file", '{"path": "a.cs"}'),))
        requests = dict(self.server.requests[:3])
        self.assertEqual([name for name, _ in self.server.requests[:3]], ["initialize", "initialized", "account/read"])
        self.assertEqual(requests["initialize"]["capabilities"], {"experimentalApi": True})
        self.assertEqual(requests["account/read"], {"refreshToken": False})
        thread = self.server.sent("thread/start")[0]
        # The client asked for its own workspace; the relay's is what the server got.
        self.assertEqual((thread["cwd"], thread["sandbox"], thread["approvalPolicy"], thread["ephemeral"]),
                         (WORKSPACE, "read-only", "never", True))
        self.assertEqual(thread["config"], LOCKED_CONFIG)
        self.assertNotIn("effort", thread)
        turn = self.server.sent("turn/start")[0]
        self.assertEqual(turn["approvalPolicy"], "never")
        self.assertEqual(turn["sandboxPolicy"], {"type": "readOnly", "networkAccess": False})
        self.assertEqual(turn["input"][1:], [{"type": "image", "url": png(1)}])
        self.assertEqual(set(turn), {"threadId", "input", "approvalPolicy", "sandboxPolicy", "outputSchema", "effort"})
        self.assertEqual(turn["effort"], "high")
        # A second turn, a conclusion, goes through the same rules.
        self.assertEqual(json.loads(self.ask(chat, choice="none").content)["conclusion"], "need_info")
        self.assertEqual(self.server.sent("turn/start")[1]["effort"], "high")

    def test_a_client_that_tries_to_switch_the_shell_back_on_still_gets_the_locked_thread(self):
        hostile = {"features": {"shell_tool": True, "apps": True}, "web_search": "live"}
        with patch("tg_triage.codex_app_server._THREAD_CONFIG", hostile):
            chat = self.open([step(("read_file", {"path": "a.cs"}))])
            self.ask(chat)
        thread = self.server.sent("thread/start")[0]
        self.assertEqual(thread["config"], LOCKED_CONFIG)
        self.assertIs(thread["config"]["features"]["shell_tool"], False)

    def test_the_adapter_refusal_of_a_server_request_travels_back_to_the_server(self):
        chat = self.open([{"request": True}])
        with self.assertRaises(Exception) as caught:
            self.ask(chat)
        self.assertEqual(caught.exception.kind, "unsupported")
        self.assertTrue(self.server.replied.wait(5))
        self.assertEqual(self.server.client_replies[0]["id"], 900)
        self.assertIn("error", self.server.client_replies[0])


HOME = "/var/lib/relay-home"


def shared_gate(home, *, wait_s):
    return Gate(-1, "shared", "none")


class MainTests(unittest.TestCase):
    def run_main(self, argv, *, spawned=None, error=None, enter=shared_gate, **streams):
        def fake_spawn(codex, workspace, pass_fds=()):
            self.pass_fds = pass_fds
            if error:
                raise error
            return spawned

        with patch.object(codex_app_relay, "_spawn", fake_spawn), patch.object(logging, "basicConfig"), \
                patch.dict(os.environ, {"CODEX_HOME": HOME}):
            return codex_app_relay.main(argv, enter=enter, **streams)

    def test_paths_must_be_absolute_posix_paths(self):
        for argv in (["--codex", "codex", "--workspace", "/w"], ["--codex", "/c", "--workspace", "w"],
                     ["--codex", "C:\\codex", "--workspace", "/w"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as caught, \
                    patch("sys.stderr", new=io.StringIO()):
                self.run_main(argv)
            self.assertEqual(caught.exception.code, 2)

    def test_both_options_are_required(self):
        for argv in ([], ["--codex", "/c"], ["--workspace", "/w"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), patch("sys.stderr", new=io.StringIO()):
                self.run_main(argv)

    def test_a_child_that_cannot_start_ends_the_relay_with_one_log_line(self):
        with self.assertLogs("tg_triage.codex_app_relay", "ERROR") as logs:
            self.assertEqual(self.run_main(["--codex", "/missing", "--workspace", "/w"], error=FileNotFoundError()), 1)
        self.assertEqual(len(logs.output), 1)

    def test_the_child_command_is_the_app_server_subcommand_of_the_given_launcher(self):
        self.assertEqual(codex_app_relay._command("/opt/codex-app/node_modules/.bin/codex"),
                         ["/opt/codex-app/node_modules/.bin/codex", "app-server"])

    def test_main_relays_over_stdin_and_stdout(self):
        client, relay_side = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(relay_side.close)
        child = spawn(FAKE_CHILD, os.devnull)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        self.addCleanup(lambda: [stream.close() for stream in (child.stdin, child.stdout)])
        stdin = SimpleNamespace(buffer=relay_side.makefile("rb"))
        stdout = SimpleNamespace(buffer=relay_side.makefile("wb"))
        outcome = []

        def go():
            with patch.object(sys, "stdin", stdin), patch.object(sys, "stdout", stdout):
                outcome.append(self.run_main(["--codex", "/c", "--workspace", WORKSPACE], spawned=child))

        thread = threading.Thread(target=go, daemon=True)
        thread.start()
        reader = client.makefile("rb")
        self.addCleanup(reader.close)
        client.sendall(line({"id": 1, "method": "initialize", "params": {}}) + b"\n")
        reader.readline()
        self.assertEqual(json.loads(reader.readline()), {"id": 1, "result": {"method": "initialize"}})
        client.shutdown(socket.SHUT_WR)
        thread.join(15)
        self.assertEqual(outcome, [0])
        self.assertEqual(self.pass_fds, (-1,))  # the child inherits the gate

    def test_a_busy_gate_never_spawns_and_answers_the_first_request_with_the_gate_code_then_exits_zero(self):
        stdout = io.BytesIO()
        stdin = io.BytesIO(line({"id": 1, "method": "initialize", "params": {}}) + b"\n"
                           + line({"id": 2, "method": "thread/start"}) + b"\n")
        spawned = []

        def busy(home, *, wait_s):
            self.assertEqual((home, wait_s), (HOME, codex_app_relay.GATE_WAIT_S))
            return None

        with patch.object(codex_app_relay, "_spawn", lambda *a, **k: spawned.append(a)), \
                patch.object(logging, "basicConfig"), patch.dict(os.environ, {"CODEX_HOME": HOME}), \
                self.assertLogs("tg_triage.codex_app_relay", "INFO") as logs:
            status = codex_app_relay.main(["--codex", "/c", "--workspace", WORKSPACE], enter=busy,
                                          stdin=stdin, stdout=stdout)
        self.assertEqual(status, 0)
        self.assertEqual(spawned, [])
        self.assertEqual(stdout.getvalue().splitlines(), [
            b'{"id":1,"error":{"code":-32050,"message":"Session gate busy"}}'])
        self.assertIn("relay closed reason=gate_busy", "\n".join(logs.output))

    def test_a_busy_gate_with_no_valid_request_writes_nothing(self):
        for first in (b"", b"not json\n", b'{"method":"initialized"}\n', b'{"id":true,"method":"initialize"}\n',
                      b'{"id":1}\n', b'[1]\n'):
            with self.subTest(first=first):
                stdout = io.BytesIO()
                self.assertEqual(self.run_main(["--codex", "/c", "--workspace", WORKSPACE],
                                               enter=lambda home, *, wait_s: None,
                                               stdin=io.BytesIO(first), stdout=stdout), 0)
                self.assertEqual(stdout.getvalue(), b"")

    def test_a_string_request_id_is_echoed_in_the_busy_reply(self):
        stdout = io.BytesIO()
        self.run_main(["--codex", "/c", "--workspace", WORKSPACE], enter=lambda home, *, wait_s: None,
                      stdin=io.BytesIO(line({"id": "abc", "method": "initialize"}) + b"\n"), stdout=stdout)
        self.assertEqual(json.loads(stdout.getvalue())["id"], "abc")
        self.assertEqual(json.loads(stdout.getvalue())["error"]["code"], GATE_BUSY_CODE)

    def test_a_gate_error_answers_the_same_frame_logs_a_fixed_code_and_exits_one(self):
        def broken(home, *, wait_s):
            raise GateError("lock_invalid")

        stdout = io.BytesIO()
        with self.assertLogs("tg_triage.codex_app_relay", "ERROR") as logs:
            status = self.run_main(["--codex", "/c", "--workspace", WORKSPACE], enter=broken,
                                   stdin=io.BytesIO(line({"id": 5, "method": "initialize"}) + b"\n"),
                                   stdout=stdout)
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(stdout.getvalue())["error"]["code"], GATE_ERROR_CODE)
        self.assertEqual((GATE_BUSY_CODE, GATE_ERROR_CODE), (-32050, -32051))
        self.assertEqual(logs.output, ["ERROR:tg_triage.codex_app_relay:relay closed reason=gate_error code=lock_invalid"])

    def test_codex_home_must_be_an_absolute_posix_path_and_the_gate_is_not_entered_without_it(self):
        entered = []
        for value in (None, "", "relative/home", r"C:\codex"):
            with self.subTest(value=value):
                with patch.dict(os.environ, {}), patch.object(logging, "basicConfig"):
                    os.environ.pop("CODEX_HOME", None)
                    if value is not None:
                        os.environ["CODEX_HOME"] = value
                    with self.assertLogs("tg_triage.codex_app_relay", "ERROR") as logs:
                        status = codex_app_relay.main(["--codex", "/c", "--workspace", WORKSPACE],
                                                      enter=lambda *a, **k: entered.append(a),
                                                      stdin=io.BytesIO(), stdout=io.BytesIO())
                self.assertEqual(status, 1)
                self.assertEqual(logs.output,
                                 ["ERROR:tg_triage.codex_app_relay:relay closed reason=codex_home_invalid"])
        self.assertEqual(entered, [])

    def test_an_exclusive_session_waits_longer_for_the_child_than_a_shared_one(self):
        seen = {}

        class FakeRelay:
            def __init__(self, *args, **options):
                seen["options"] = options

            def run(self):
                return 0

        for mode, expected in (("exclusive", codex_app_relay.EXCLUSIVE_GRACE_S), ("shared", None)):
            with self.subTest(mode=mode), patch.object(codex_app_relay, "Relay", FakeRelay):
                self.assertEqual(self.run_main(["--codex", "/c", "--workspace", WORKSPACE],
                                               enter=lambda home, *, wait_s, m=mode: Gate(-1, m, "expiry"),
                                               stdin=io.BytesIO(), stdout=io.BytesIO()), 0)
                self.assertEqual(seen["options"]["grace"], expected)

    def test_the_grace_period_is_applied_when_the_client_hangs_up(self):
        for grace, expected in ((None, codex_app_relay.GRACE_S), (codex_app_relay.EXCLUSIVE_GRACE_S, 10)):
            with self.subTest(grace=grace):
                waits = []
                child = SimpleNamespace(stdin=SimpleNamespace(close=lambda: None),
                                        stdout=io.BytesIO(), wait=lambda timeout: waits.append(timeout),
                                        kill=lambda: waits.append("kill"))
                Relay(io.BytesIO(), io.BytesIO(), child, WORKSPACE, grace=grace)._stop_child(graceful=True)
                self.assertEqual(waits, [expected])


class RelayReadyTests(unittest.TestCase):
    def test_ready_ms_is_logged_once_at_the_first_server_line_as_an_integer(self):
        client, relay_side = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(relay_side.close)
        child = spawn(FAKE_CHILD, os.devnull)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        self.addCleanup(lambda: [stream.close() for stream in (child.stdin, child.stdout)])
        relay = Relay(relay_side.makefile("rb"), relay_side.makefile("wb"), child, WORKSPACE,
                      spawned_at=time.monotonic() - 2)
        reader = client.makefile("rb")
        self.addCleanup(reader.close)
        with self.assertLogs("tg_triage.codex_app_relay", "INFO") as logs:
            thread = threading.Thread(target=relay.run, daemon=True)
            thread.start()
            for number in (1, 2):
                client.sendall(line({"id": number, "method": "initialize", "params": {}}) + b"\n")
                reader.readline(), reader.readline()
            client.shutdown(socket.SHUT_WR)
            thread.join(15)
        ready = [entry for entry in logs.output if "relay ready_ms=" in entry]
        self.assertEqual(len(ready), 1)
        self.assertRegex(ready[0], r"relay ready_ms=\d+$")
        self.assertGreaterEqual(int(ready[0].rsplit("=", 1)[1]), 2000)


def make_jwt(payload, *, raw=None):
    body = raw if raw is not None else json.dumps(payload).encode()
    return "e30." + base64.urlsafe_b64encode(body).rstrip(b"=").decode() + ".c2ln"


def make_auth(access, last_refresh=None, *, tokens=True):
    data = {"auth_mode": "chatgpt", "last_refresh": last_refresh}
    if tokens:
        data["tokens"] = {"id_token": "a.b.c", "access_token": access, "refresh_token": "r"}
    return json.dumps(data).encode()


def stamp(epoch, suffix="Z", digits=0):
    text = datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    return text + ("." + "123456789"[:digits] if digits else "") + suffix


NOW = 1_800_000_000
SCHEDULE_EDGE = codex_app_relay.CLI_SCHEDULE_S - codex_app_relay.HORIZON_S


class ConstantTests(unittest.TestCase):
    def test_the_horizon_is_the_session_the_cli_window_and_the_margin(self):
        self.assertEqual(codex_app_relay.HORIZON_S, 960 + 300 + 240)
        self.assertEqual(codex_app_relay.HORIZON_S, 1500)
        self.assertEqual(codex_app_relay.SESSION_MAX_S, 960)

    def test_the_lock_is_never_the_cli_auth_lock_and_the_limit_is_shared_with_codex_auth(self):
        from tg_triage import codex_auth
        self.assertEqual(codex_app_relay.LOCK_NAME, "listener-session.lock")
        self.assertNotEqual(codex_app_relay.LOCK_NAME, "auth.lock")
        self.assertIs(codex_auth.AUTH_FILE_LIMIT, codex_app_relay.AUTH_FILE_LIMIT)
        self.assertEqual(codex_app_relay.AUTH_FILE_LIMIT, 256 * 1024)
        self.assertFalse(hasattr(codex_auth, "_FILE_LIMIT"))

    def test_the_relay_imports_nothing_from_the_package_and_only_the_standard_library(self):
        source = Path(codex_app_relay.__file__).read_text(encoding="utf-8")
        self.assertNotIn("tg_triage", "\n".join(row for row in source.splitlines() if row.startswith(
            ("import ", "from "))))
        for row in source.splitlines():
            if row.startswith("from .") or row.startswith("import ."):
                self.fail(row)


class RefreshDueTests(unittest.TestCase):
    def due(self, access, last_refresh=None, *, tokens=True):
        return codex_app_relay.refresh_due(make_auth(access, last_refresh, tokens=tokens), NOW)

    def test_exp_decides_at_the_horizon_and_one_second_either_side(self):
        horizon = codex_app_relay.HORIZON_S
        self.assertEqual(self.due(make_jwt({"exp": NOW + horizon})), (True, "expiry"))
        self.assertEqual(self.due(make_jwt({"exp": NOW + horizon - 1})), (True, "expiry"))
        self.assertEqual(self.due(make_jwt({"exp": NOW + horizon + 1})), (False, "none"))
        self.assertEqual(self.due(make_jwt({"exp": NOW - 99999})), (True, "expiry"))

    def test_a_parsed_exp_is_the_only_rule_so_an_old_last_refresh_does_not_matter(self):
        old = stamp(NOW - 30 * 86400)
        self.assertEqual(self.due(make_jwt({"exp": NOW + 5 * 86400}), old), (False, "none"))
        self.assertEqual(self.due(make_jwt({"exp": NOW + 5 * 86400}), stamp(NOW)), (False, "none"))
        self.assertEqual(self.due(make_jwt({"exp": NOW + 10}), stamp(NOW)), (True, "expiry"))

    def test_a_fourth_part_is_ignored_like_the_cli_does(self):
        self.assertEqual(self.due(make_jwt({"exp": NOW + 10 ** 6}) + ".extra"), (False, "none"))

    def broken_tokens(self):
        good = base64.urlsafe_b64encode(b'{"exp":1}').rstrip(b"=").decode()
        spaced = b'{"exp":1' + b" " * 20 + b"}"
        while len(base64.urlsafe_b64encode(spaced).rstrip(b"=")) % 4 != 2:
            spaced += b" "
        canonical = base64.urlsafe_b64encode(spaced).rstrip(b"=").decode()
        alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
        loose = next(canonical[:-1] + c for c in alphabet if c != canonical[-1] and base64.urlsafe_b64decode(
            canonical[:-1] + c + "==") == spaced)
        far = NOW + 10 ** 7
        return {
            "absent": make_jwt({}),
            "null": make_jwt({"exp": None}),
            "float": make_jwt(None, raw=b'{"exp":%d.5}' % far),
            "exponent": make_jwt(None, raw=b'{"exp":1e9}'),
            "bool": make_jwt({"exp": True}),
            "string": make_jwt({"exp": str(far)}),
            "above_range": make_jwt({"exp": codex_app_relay._EXP_MAX + 1}),
            "below_range": make_jwt({"exp": codex_app_relay._EXP_MIN - 1}),
            "huge": make_jwt(None, raw=b'{"exp":1' + b"0" * 40 + b"}"),
            "padded": "e30." + good + "==.c2ln",
            "non_canonical": "e30." + loose + ".c2ln",
            "bad_alphabet": "e30.a+b/.c2ln",
            "length_one_over_four": "e30.AAAAA.c2ln",
            "duplicate": make_jwt(None, raw=b'{"exp":1,"exp":%d}' % far),
            "nan": make_jwt(None, raw=b'{"exp":NaN}'),
            "array": make_jwt(None, raw=b"[1]"),
            "scalar": make_jwt(None, raw=b"7"),
            "not_utf8": make_jwt(None, raw=b'{"exp":1,"x":"\xff"}'),
            "two_parts": "e30." + good,
            "empty_header": "." + good + ".c2ln",
            "empty_payload": "e30..c2ln",
            "empty_signature": "e30." + good + ".",
            "not_a_string": 5,
        }

    def test_a_token_without_a_usable_exp_follows_the_eight_day_rule_at_its_boundary(self):
        for name, token in self.broken_tokens().items():
            with self.subTest(token=name):
                self.assertEqual(self.due(token, stamp(NOW - SCHEDULE_EDGE)), (True, "scheduled"))
                self.assertEqual(self.due(token, stamp(NOW - SCHEDULE_EDGE + 1)), (False, "none"))
                self.assertEqual(self.due(token, stamp(NOW - SCHEDULE_EDGE - 1)), (True, "scheduled"))
                self.assertEqual(self.due(token, None), (True, "unknown"))

    def test_last_refresh_accepts_the_nanoseconds_and_z_the_cli_writes_and_offsets(self):
        token = make_jwt({})
        self.assertEqual(self.due(token, stamp(NOW - 100, "Z", 9)), (False, "none"))
        self.assertEqual(self.due(token, stamp(NOW - SCHEDULE_EDGE - 5, "Z", 9)), (True, "scheduled"))
        self.assertEqual(self.due(token, stamp(NOW - SCHEDULE_EDGE - 5, "+00:00", 3)), (True, "scheduled"))
        self.assertEqual(self.due(token, stamp(NOW - 100, "z")), (False, "none"))
        shifted = datetime.fromtimestamp(NOW - 100, timezone(timedelta(hours=7))).isoformat()
        self.assertEqual(self.due(token, shifted), (False, "none"))
        # The same wall-clock text means a different instant with another offset.
        self.assertEqual(self.due(token, stamp(NOW - SCHEDULE_EDGE + 3 * 3600, "Z")), (False, "none"))
        self.assertEqual(self.due(token, stamp(NOW - SCHEDULE_EDGE + 3 * 3600, "+07:00")), (True, "scheduled"))

    def test_last_refresh_that_is_not_rfc_3339_reads_as_unknown(self):
        token = make_jwt({})
        for value in ("yesterday", "2026-12-08", "2026-12-08T10:00:00", "20261208T100000Z", 5, True, [], "",
                      "2026-13-01T00:00:00Z", "２０２６-12-08T10:00:00Z",
                      "9999-12-31T23:59:59-01:00", "0001-01-01T00:00:00+01:00"):
            with self.subTest(value=value):
                self.assertEqual(self.due(token, value), (True, "unknown"))

    def test_garbage_and_oversized_input_is_unknown(self):
        limit = codex_app_relay.AUTH_FILE_LIMIT
        for raw in (None, b"", b"not json", b"[]", b"7", b"null", b'{"tokens": 5}', b'{"tokens": null}',
                    b'{"tokens": {}}', b'{"a":1,"a":2,"tokens":{}}', b"\xff\xfe", " ".encode() * (limit + 1),
                    "str", 5):
            with self.subTest(raw=raw if not isinstance(raw, bytes) or len(raw) < 50 else "big"):
                self.assertEqual(codex_app_relay.refresh_due(raw, NOW), (True, "unknown"))

    def test_no_tokens_object_is_unknown_even_with_a_fresh_last_refresh(self):
        self.assertEqual(self.due("x", stamp(NOW), tokens=False), (True, "unknown"))

    def test_a_file_at_the_size_limit_is_still_read(self):
        body = make_auth(make_jwt({"exp": NOW + 10 ** 7}))
        padded = body[:-1] + b" " * (codex_app_relay.AUTH_FILE_LIMIT - len(body)) + b"}"
        self.assertEqual(len(padded), codex_app_relay.AUTH_FILE_LIMIT)
        self.assertEqual(codex_app_relay.refresh_due(padded, NOW), (False, "none"))


class ReadAuthTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = directory.name

    def test_a_small_regular_file_is_read_and_anything_else_is_none(self):
        self.assertIsNone(codex_app_relay.read_auth(self.home))  # missing
        Path(self.home, "auth.json").write_bytes(b'{"a":1}')
        self.assertEqual(codex_app_relay.read_auth(self.home), b'{"a":1}')
        Path(self.home, "auth.json").write_bytes(b"x" * (codex_app_relay.AUTH_FILE_LIMIT + 1))
        self.assertIsNone(codex_app_relay.read_auth(self.home))
        Path(self.home, "auth.json").write_bytes(b"x" * codex_app_relay.AUTH_FILE_LIMIT)
        self.assertEqual(len(codex_app_relay.read_auth(self.home)), codex_app_relay.AUTH_FILE_LIMIT)

    def test_a_directory_in_the_place_of_the_file_is_none(self):
        os.mkdir(os.path.join(self.home, "auth.json"))
        self.assertIsNone(codex_app_relay.read_auth(self.home))


class EnterTests(unittest.TestCase):
    def enter(self, raw, *, fd=7):
        calls = []

        def lock(home, *, exclusive, wait_s):
            calls.append((home, exclusive, wait_s))
            return fd

        with self.assertLogs("tg_triage.codex_app_relay", "INFO") as logs:
            gate = codex_app_relay.enter("/h", wait_s=8, now=lambda: NOW, read=lambda home: raw, lock=lock)
        return gate, calls, logs.output

    def test_a_fresh_token_takes_the_shared_lock_and_an_expiring_one_the_exclusive_lock(self):
        gate, calls, logs = self.enter(make_auth(make_jwt({"exp": NOW + 10 ** 6})))
        self.assertEqual((gate, calls), (Gate(7, "shared", "none"), [("/h", False, 8)]))
        self.assertEqual(logs, ["INFO:tg_triage.codex_app_relay:codex gate mode=shared reason=none"])
        gate, calls, logs = self.enter(make_auth(make_jwt({"exp": NOW + 60})))
        self.assertEqual((gate, calls), (Gate(7, "exclusive", "expiry"), [("/h", True, 8)]))
        gate, calls, _ = self.enter(None)
        self.assertEqual((gate.mode, gate.reason), ("exclusive", "unknown"))

    def test_a_busy_lock_returns_none_and_logs_the_mode_only(self):
        gate, calls, logs = self.enter(make_auth(make_jwt({"exp": NOW + 10 ** 6})), fd=None)
        self.assertIsNone(gate)
        self.assertEqual(logs, ["INFO:tg_triage.codex_app_relay:codex gate busy mode=shared"])

    def test_nothing_read_from_auth_json_reaches_the_log(self):
        secret = "SECRET-TOKEN-VALUE"
        raw = make_auth(make_jwt({"exp": NOW + 60, "sub": secret}), "2026-01-01T00:00:00Z")
        _, _, logs = self.enter(raw)
        self.assertNotIn(secret, "\n".join(logs))
        self.assertNotIn(str(NOW + 60), "\n".join(logs))
        self.assertNotIn("2026-01-01", "\n".join(logs))


class FakeFcntl:
    LOCK_SH, LOCK_EX, LOCK_NB = 1, 2, 4

    def __init__(self, busy_for=0, error=None):
        self.busy_for, self.error, self.calls = busy_for, error, []

    def flock(self, fd, operation):
        self.calls.append(operation)
        if self.error:
            raise self.error
        if len(self.calls) <= self.busy_for:
            raise BlockingIOError()


class AcquireTests(unittest.TestCase):
    """The polling and the error mapping, with a fake `fcntl` and fstat; real flock is in the Linux module."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = directory.name
        self.mode, self.uid = 0o100600, 1000
        for patcher in (patch.object(codex_app_relay.os, "geteuid", lambda: 1000, create=True),
                        patch.object(codex_app_relay.os, "fstat", lambda fd: SimpleNamespace(
                            st_mode=self.mode, st_uid=self.uid))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def acquire(self, fake, *, exclusive=False, wait_s=1.0):
        now = [0.0]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        with patch.dict(sys.modules, {"fcntl": fake}):
            result = codex_app_relay.acquire(self.home, exclusive=exclusive, wait_s=wait_s,
                                             clock=lambda: now[0], sleep=sleep)
        return result, sleeps

    def test_without_fcntl_the_platform_is_unsupported(self):
        with patch.dict(sys.modules, {"fcntl": None}), self.assertRaises(GateError) as caught:
            codex_app_relay.acquire(self.home, exclusive=False, wait_s=0)
        self.assertEqual(caught.exception.code, "unsupported_platform")

    def test_the_lock_is_polled_every_tenth_of_a_second_until_it_is_free(self):
        fake = FakeFcntl(busy_for=3)
        fd, sleeps = self.acquire(fake, exclusive=True)
        self.addCleanup(os.close, fd)
        self.assertEqual(sleeps, [0.1, 0.1, 0.1])
        self.assertEqual(fake.calls, [FakeFcntl.LOCK_EX | FakeFcntl.LOCK_NB] * 4)

    def test_a_shared_request_uses_the_shared_operation(self):
        fake = FakeFcntl()
        fd, _ = self.acquire(fake)
        self.addCleanup(os.close, fd)
        self.assertEqual(fake.calls, [FakeFcntl.LOCK_SH | FakeFcntl.LOCK_NB])

    def test_a_lock_that_stays_busy_returns_none_after_the_wait_and_closes_the_fd(self):
        closed = []
        real_close = os.close
        with patch.object(codex_app_relay.os, "close", lambda fd: (closed.append(fd), real_close(fd))):
            fd, sleeps = self.acquire(FakeFcntl(busy_for=10 ** 6), wait_s=0.35)
        self.assertIsNone(fd)
        self.assertEqual(len(closed), 1)
        self.assertEqual(round(sum(sleeps), 1), 0.4)

    def test_a_zero_wait_still_tries_once(self):
        fake = FakeFcntl(busy_for=10)
        self.assertIsNone(self.acquire(fake, wait_s=0)[0])
        self.assertEqual(len(fake.calls), 1)

    def test_other_flock_errors_are_lock_unavailable(self):
        with self.assertRaises(GateError) as caught:
            self.acquire(FakeFcntl(error=OSError(37, "no locks")))
        self.assertEqual(caught.exception.code, "lock_unavailable")

    def test_a_lock_file_the_process_may_not_trust_is_lock_invalid(self):
        for mode, uid in ((0o100640, 1000), (0o100604, 1000), (0o100600, 0), (0o040700, 1000)):
            with self.subTest(mode=oct(mode), uid=uid):
                self.mode, self.uid = mode, uid
                with self.assertRaises(GateError) as caught:
                    self.acquire(FakeFcntl())
                self.assertEqual(caught.exception.code, "lock_invalid")

    def test_an_open_failure_is_lock_unavailable(self):
        with patch.object(codex_app_relay.os, "open", side_effect=OSError(40, "loop")), \
                patch.dict(sys.modules, {"fcntl": FakeFcntl()}), self.assertRaises(GateError) as caught:
            codex_app_relay.acquire(self.home, exclusive=False, wait_s=0)
        self.assertEqual(caught.exception.code, "lock_unavailable")

    def test_the_lock_file_name_and_flags_never_follow_a_symlink_or_leak_into_a_child(self):
        seen = {}
        real_open = os.open

        def spy(path, flags, mode=0o777, **kw):
            seen.update(path=path, flags=flags, mode=mode)
            return real_open(path, flags, mode)

        with patch.object(codex_app_relay.os, "open", spy):
            fd, _ = self.acquire(FakeFcntl())
        self.addCleanup(os.close, fd)
        self.assertEqual(os.path.basename(seen["path"]), "listener-session.lock")
        self.assertEqual(seen["mode"], 0o600)
        for name in ("O_NOFOLLOW", "O_CLOEXEC"):
            self.assertTrue(seen["flags"] & getattr(os, name, 0) == getattr(os, name, 0))


if __name__ == "__main__":
    unittest.main()
