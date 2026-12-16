"""Exercise the smoking subprocess protocol without reaching a live account."""

from contextlib import nullcontext
import io
import json
from pathlib import Path
import shlex
import signal
import socket
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tg_triage import codex_model_smoke as smoke
from tg_triage.router_transport import RouterError
from tests.test_codex_app_server import FakeAppServer

MODEL = "gpt-6.2-astra"
REQUEST = json.dumps({"model": MODEL, "effort": "high"}).encode()
PRIVATE = "do-not-return-SENTINEL"
CONCLUSION = {
    "contract": "code_repro/v1", "platform": "app", "platform_reason": "A mobile Settings screen",
    "modules": [], "searched_scope": "modules", "conclusion": "need_info", "confidence": "low",
    "flow": [], "cause": "", "change_points": [], "impact": "", "excerpts": [],
    "questions": ["Which Settings screen?"], "needs_runtime_check": False,
}


class ModelSmokeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(smoke, "_account_identity", return_value=(1501, 1501)))
        self.drop = self.enterContext(patch.object(smoke, "drop_privileges"))
        self.enterContext(patch.object(smoke, "harden_process"))
        self.enterContext(patch.object(smoke.os, "umask"))
        self.clock = Mock(return_value=20)
        self.chat = Mock(return_value=SimpleNamespace(content=json.dumps(CONCLUSION), tool_calls=()))
        self.open_chat = Mock(return_value=self.chat)
        self.open_relay = Mock(return_value=nullcontext(object()))
        self.alarm = self.enterContext(patch.object(signal, "alarm", create=True))
        self.enterContext(patch.object(signal, "SIGALRM", 14, create=True))

    def child(self, request=REQUEST):
        output = io.BytesIO()
        code = smoke.child_main(io.BytesIO(request), output, timeout=50, connection=self.open_relay,
                                open_chat=self.open_chat, clock=self.clock)
        self.assertEqual(code, 0)
        return output.getvalue()

    def test_one_text_only_turn_with_a_valid_conclusion_and_alarm(self):
        self.assertEqual(self.child(), b'{"ok":true}\n')
        self.drop.assert_called_once_with(1501, 1501)
        self.assertEqual([call.args for call in self.alarm.call_args_list], [(50 + smoke.CHILD_GRACE,), (0,)])
        self.open_relay.assert_called_once_with()
        self.assertEqual(self.open_chat.call_args.kwargs["effort"], "high")
        self.assertEqual(self.open_chat.call_args.kwargs["max_images"], 0)
        self.assertTrue(self.open_chat.call_args.kwargs["require_model_match"])
        self.chat.assert_called_once()
        model, messages = self.chat.call_args.args
        options = self.chat.call_args.kwargs
        self.assertEqual(model, MODEL)
        self.assertEqual([item["role"] for item in messages], ["system", "user"])
        self.assertTrue(all(isinstance(item["content"], str) for item in messages))
        self.assertEqual(json.loads(messages[1]["content"])["kind"], "smoke")
        self.assertEqual((options["tools"], options["tool_choice"], options["timeout"]), ([], "none", 50))

    def test_real_smoke_adapter_refuses_missing_different_or_rerouted_model(self):
        from tg_triage.codex_app_server import _open_chat

        for thread_model, rerouted, expected, sent in (
            (None, None, "model_refused", 0),
            ("other-model", None, "model_refused", 0),
            (MODEL, "other-model", "model_refused", 1),
            (MODEL, None, None, 1),
        ):
            with self.subTest(thread_model=thread_model, rerouted=rerouted):
                behaviour = {"text": json.dumps(CONCLUSION)}
                if rerouted is not None:
                    behaviour["rerouted"] = rerouted
                client, peer = socket.socketpair()
                server = FakeAppServer(peer, [behaviour])
                server.thread_model = thread_model
                server.start()
                try:
                    outcome = smoke._smoke(MODEL, "high", timeout=5,
                                           connection=lambda: nullcontext(client),
                                           open_chat=_open_chat, clock=time.monotonic)
                    self.assertEqual(outcome, expected)
                    self.assertEqual(len(server.sent("turn/start")), sent)
                finally:
                    client.close()
                    peer.close()
                    server.join(2)
                    self.assertFalse(server.is_alive())

    def test_conclusion_must_validate_without_tools_or_external_evidence(self):
        for candidate in (None, {}, {**CONCLUSION, "questions": []}, {**CONCLUSION, "conclusion": "matched"},
                          {**CONCLUSION, "confidence": PRIVATE}):
            with self.subTest(candidate=candidate):
                self.chat.return_value = SimpleNamespace(content=json.dumps(candidate), tool_calls=())
                self.assertEqual(self.child(), b'{"ok":false,"check":"invalid_reply"}\n')
        self.chat.return_value = SimpleNamespace(content=json.dumps(CONCLUSION), tool_calls=(object(),))
        self.assertEqual(self.child(), b'{"ok":false,"check":"invalid_reply"}\n')

    def test_error_mapping_uses_structured_kinds_and_fixed_output(self):
        for kind, actual in (("auth", "auth"), ("transient", "network"), ("unsupported", "model_refused"),
                             ("rate_limited", "rate_limited"), ("schema", "invalid_reply")):
            with self.subTest(kind=kind):
                error = RouterError(kind)
                error.args = (PRIVATE,)
                self.chat.side_effect = error
                self.assertEqual(self.child(), f'{{"ok":false,"check":"{actual}"}}\n'.encode())
        self.open_relay.side_effect = OSError(PRIVATE)
        self.assertEqual(self.child(), b'{"ok":false,"check":"network"}\n')

    def test_deadline_survives_client_transient_and_rejects_a_late_success(self):
        def expired(*_args, **_kwargs):
            self.clock.return_value = 70
            raise RouterError("transient")

        self.chat.side_effect = expired
        self.assertEqual(self.child(), b'{"ok":false,"check":"timeout"}\n')
        self.clock.return_value = 20

        def late(*_args, **_kwargs):
            self.clock.return_value = 70
            return self.chat.return_value

        self.chat.side_effect = late
        self.assertEqual(self.child(), b'{"ok":false,"check":"timeout"}\n')
        self.clock.return_value = 20
        self.open_chat.side_effect = TimeoutError(PRIVATE)
        self.assertEqual(self.child(), b'{"ok":false,"check":"timeout"}\n')

    def test_a_gate_busy_reply_ends_with_the_network_check_and_is_not_a_timeout(self):
        busy = RouterError("transient")
        busy.gate_busy = True
        self.open_chat.side_effect = busy
        self.assertEqual(self.child(), b'{"ok":false,"check":"network"}\n')
        self.chat.assert_not_called()

    def test_the_handshake_stage_uses_the_shared_initialize_budget(self):
        from tg_triage.codex_app_server import _INITIALIZE_S
        self.assertIs(smoke._INITIALIZE_S, _INITIALIZE_S)

        def slow(*_args, **_kwargs):
            self.clock.return_value = 20 + _INITIALIZE_S - 1
            raise RouterError("transient")

        self.open_chat.side_effect = slow
        self.assertEqual(self.child(), b'{"ok":false,"check":"network"}\n')
        self.clock.return_value = 20

        def late(*_args, **_kwargs):
            self.clock.return_value = 20 + _INITIALIZE_S
            raise RouterError("transient")

        self.open_chat.side_effect = late
        self.assertEqual(self.child(), b'{"ok":false,"check":"timeout"}\n')

    def test_invalid_requests_do_not_start_a_relay(self):
        for raw in (b'{"model":"id"}', b'{"model":"bad/path","effort":null}',
                    b'{"model":"id","model":"second","effort":null}', b'{"model":"id","effort":"ultra"}',
                    b'{"model":"id","effort":[]}', b'{"model":"id","effort":false}',
                    b'{"model":"id","effort":null,"extra":1}', b" " * 1025):
            with self.subTest(raw=raw):
                self.assertEqual(self.child(raw), b'{"ok":false,"check":"invalid_reply"}\n')
        self.drop.assert_not_called()
        self.open_relay.assert_not_called()

    def test_null_effort_passes_through(self):
        self.assertEqual(self.child(b'{"model":"id","effort":null}'), b'{"ok":true}\n')
        self.assertIsNone(self.open_chat.call_args.kwargs["effort"])

    def test_relay_runs_the_same_argv_as_the_service_unit_with_a_minimal_env(self):
        unit_file = Path(__file__).resolve().parents[2] / "systemd" / "tg-triage-codex-app@.service"
        exec_start = [line for line in unit_file.read_text(encoding="utf-8").splitlines()
                      if line.startswith("ExecStart=")]
        self.assertEqual(len(exec_start), 1)
        unit_argv = shlex.split(exec_start[0].removeprefix("ExecStart="))
        pair = socket.socketpair()
        self.addCleanup(lambda: [end.close() for end in pair])
        process = Mock()
        with patch.object(smoke.socket, "socketpair", return_value=pair), \
                patch.object(smoke.subprocess, "Popen", return_value=process) as popen:
            with smoke._relay() as client:
                self.assertIs(client, pair[0])
        command = popen.call_args.args[0]
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(command[1:], unit_argv[1:], "relay argv drifted from the systemd ExecStart")
        self.assertEqual(command[1:], ["-I", "-B", "-m", "tg_triage.codex_app_relay",
                                        "--codex", "/opt/codex-app/node_modules/.bin/codex",
                                        "--workspace", "/var/lib/tg-triage-codex-workspace"])
        options = popen.call_args.kwargs
        self.assertIs(options["stdin"], pair[1])
        self.assertIs(options["stdout"], pair[1])
        home = str(Path("/var/lib/tg-triage-codex"))  # str(Path) differs by host OS separator
        self.assertEqual(options["env"], {"CODEX_HOME": home, "HOME": home, "PATH": smoke._PATH,
                                          "LANG": "C.UTF-8"})
        self.assertEqual(options["cwd"], "/var/lib/tg-triage-codex-workspace")
        self.assertIs(options["stderr"], smoke.subprocess.DEVNULL)
        process.wait.assert_called_once_with(timeout=smoke.RELAY_STOP_WAIT)

    def test_the_relay_gets_its_whole_exclusive_grace_before_it_is_killed_and_the_budgets_sit_above(self):
        from tg_triage.codex_app_relay import EXCLUSIVE_GRACE_S, GRACE_S
        self.assertGreaterEqual(smoke.RELAY_STOP_WAIT, EXCLUSIVE_GRACE_S + GRACE_S + 1)
        self.assertGreater(smoke.CHILD_GRACE, smoke.RELAY_STOP_WAIT)
        self.assertGreater(smoke._CHILD_WAIT, smoke.VERIFY_TIMEOUT + smoke.CHILD_GRACE)
        self.assertGreater(smoke._CHILD_WAIT, smoke.VERIFY_TIMEOUT + smoke.RELAY_STOP_WAIT)
        events = []
        pair = socket.socketpair()
        self.addCleanup(lambda: [end.close() for end in pair])
        process = Mock(pid=4321)

        def wait(timeout):
            events.append(("wait", timeout))
            if len([e for e in events if e[0] == "wait"]) == 1:
                raise smoke.subprocess.TimeoutExpired("relay", timeout)

        process.wait.side_effect = wait
        with patch.object(smoke.socket, "socketpair", return_value=pair),                 patch.object(smoke.subprocess, "Popen", return_value=process),                 patch.object(smoke.os, "killpg", lambda pid, sig: events.append(("kill", pid)), create=True),                 patch.object(signal, "SIGKILL", 9, create=True):
            with smoke._relay():
                pass
        self.assertEqual(events[0], ("wait", smoke.RELAY_STOP_WAIT))
        self.assertGreaterEqual(events[0][1], EXCLUSIVE_GRACE_S + GRACE_S)
        self.assertEqual(events[1], ("kill", 4321))

    def test_parent_accepts_only_the_fixed_answer_shapes(self):
        runner = Mock(return_value=b'{"ok":true}')
        self.assertIsNone(smoke.verify_model(MODEL, None, runner))
        self.assertEqual(json.loads(runner.call_args.args[0]), {"model": MODEL, "effort": None})
        self.assertIsNone(smoke.verify_model(MODEL, "medium", runner))
        self.assertEqual(json.loads(runner.call_args.args[0]), {"model": MODEL, "effort": "medium"})
        for check in ("auth", "network", "timeout", "model_refused", "rate_limited", "invalid_reply"):
            runner.return_value = json.dumps({"ok": False, "check": check}).encode()
            self.assertEqual(smoke.verify_model(MODEL, "medium", runner), check)
        for raw in (b"", b'{"ok":1}', b'{"ok":true,"check":null}', b'{"ok":true,"ok":true}',
                    b'{"ok":false,"check":[]}', json.dumps({"ok": False, "check": PRIVATE}).encode()):
            runner.return_value = raw
            self.assertEqual(smoke.verify_model(MODEL, None, runner), "invalid_reply")
        runner.side_effect = TimeoutError(PRIVATE)
        self.assertEqual(smoke.verify_model(MODEL, None, runner), "timeout")
        runner.side_effect = OSError(PRIVATE)
        self.assertEqual(smoke.verify_model(MODEL, None, runner), "network")
