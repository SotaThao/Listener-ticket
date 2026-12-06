"""The relay is the one place that decides the App Server thread and turn settings.

Three layers: the pure line filter (every rule, no I/O), the line reader limits, and the whole
relay against a fake child process (a real Python subprocess over pipes, so it runs on Windows
too) and against the real adapter with an in-process fake server. The point proved throughout:
whatever a client sends, the child only ever receives the locked configuration.
"""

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
    CLIENT_LINE_LIMIT, LOCKED_CONFIG, SERVER_LINE_LIMIT, Relay, _TooLong, _read_line, filter_client_line,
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
    def test_only_the_thread_the_input_and_the_schema_are_kept_and_the_policies_are_forced(self):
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
            "outputSchema": schema}})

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
                          max_images=options.get("max_images", 2))

    def ask(self, chat, history=None, tools=TOOLS, choice="auto"):
        return chat(MODEL, history or messages(), tools=tools, tool_choice=choice, timeout=10, cancel=self.cancel)

    def test_the_adapter_handshake_and_turn_pass_the_filter_and_reach_the_server_as_the_relay_built_them(self):
        chat = self.open([step(("read_file", {"path": "a.cs"})), conclusion()])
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
        turn = self.server.sent("turn/start")[0]
        self.assertEqual(turn["approvalPolicy"], "never")
        self.assertEqual(turn["sandboxPolicy"], {"type": "readOnly", "networkAccess": False})
        self.assertEqual(turn["input"][1:], [{"type": "image", "url": png(1)}])
        self.assertEqual(set(turn), {"threadId", "input", "approvalPolicy", "sandboxPolicy", "outputSchema"})
        # A second turn, a conclusion, goes through the same rules.
        self.assertEqual(json.loads(self.ask(chat, choice="none").content)["conclusion"], "need_info")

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


class MainTests(unittest.TestCase):
    def run_main(self, argv, *, spawned=None, error=None):
        def fake_spawn(codex, workspace):
            if error:
                raise error
            return spawned

        with patch.object(codex_app_relay, "_spawn", fake_spawn), patch.object(logging, "basicConfig"):
            return codex_app_relay.main(argv)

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


if __name__ == "__main__":
    unittest.main()
