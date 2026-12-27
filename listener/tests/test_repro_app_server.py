import re
import socket
import sqlite3
import tempfile
import threading
import unittest
from contextlib import contextmanager
from dataclasses import replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, create_autospec, patch

from tg_triage import code_repro_turn, telegram_io
from tg_triage.app_server_quota import COOLDOWN_S, AppServerQuota
from tg_triage.code_repro_turn import TurnOutcome
from tg_triage.codex_app_relay import GATE_ERROR_CODE, GATE_WAIT_S
from tg_triage.codex_app_server import _INITIALIZE_S, _handshake, _rpc_error, connect_app_server_chat
from tg_triage.codex_model import CODEX_MODEL_NAME
from tg_triage.config import CodeReproAppServerConfig, CodeReproConfig, load_config
from tg_triage.repro_app_server import RouteReader, bind_app_server_turn
from tg_triage.router_transport import RouterError, RouterReply
from tg_triage.secrets_store import DEFAULT_DIR, SecretPaths
from tg_triage.store import Store
from tg_triage.telegram_io import _repro_admit_gate, _repro_start_gate
from tests.helpers import EXAMPLE, config
from tests.test_codex_app_server import FakeAppServer as Server, conclusion

MODEL = "fixture-app-model"
OTHER_MODEL = "fixture-app-model-2"
VENDOR_MODEL = "antigravity:gemini-4-neon"
ROUTER_MODELS = ("cx/gpt-6.1-sol", "ag/gemini-3.8-flash-medium")
COUNTER_KEYS = {"model_calls", "tool_calls", "compactions", "files_read", "lines_read"}
APP = CodeReproAppServerConfig(socket="/run/fixture/app.sock", workspace="/var/lib/fixture-workspace",
                               model=MODEL, case_timeout_s=120, max_turns=7, max_images=3,
                               models=(MODEL, OTHER_MODEL), efforts=("low", "medium", "high"))


def reply(text="done"):
    return RouterReply(text, (), "stop", 0, 0, None, 0, MODEL, 1)


class FakeChat:
    max_request_bytes = 262144 - 1234

    def __init__(self, result=None, error=None):
        self.calls, self.result, self.error = [], result or reply(), error

    def measure(self, model, messages, schemas, choice):
        return 7

    def __call__(self, model, messages, **options):
        self.calls.append((model, messages, options))
        if self.error is not None:
            raise self.error
        return self.result


class FakeConnect:
    """Stands in for `connect_app_server_chat` and records its whole lifetime."""

    def __init__(self, chat=None, enter_error=None):
        self.chat = chat if chat is not None else FakeChat()
        self.enter_error, self.calls, self.events = enter_error, [], []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self._open()

    @contextmanager
    def _open(self):
        if self.enter_error is not None:
            self.events.append("failed")
            raise self.enter_error
        self.events.append("open")
        try:
            yield self.chat
        finally:
            self.events.append("closed")


def gate_busy():
    error = RouterError("transient")
    error.gate_busy = True
    return error


class ScriptedConnect:
    """One entry per attempt: an error to raise on entering, or None for a connection that opens."""

    def __init__(self, *attempts):
        self.attempts, self.calls = list(attempts), 0

    def __call__(self, *args, **kwargs):
        self.calls += 1
        error = self.attempts.pop(0)
        return FakeConnect(enter_error=error)._open()


class WaitingCancel(threading.Event):
    """A cancel event whose waits return at once and are recorded, so no test sleeps for 20 s."""

    def __init__(self, interrupt_on=None):
        super().__init__()
        self.waits, self.interrupt_on = [], interrupt_on

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if self.interrupt_on == len(self.waits):
            self.set()
        return self.is_set()


class AppServerTurnTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        # An empty private directory: the stored model choice is read from here, never from the host's
        # real secrets directory (unreadable for a non-root user, which logs one more warning).
        secrets_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = replace(config(), secrets=SecretPaths(secrets_dir, secrets_dir / "audit.log"),
                                code_repro=CodeReproConfig(enabled=True, transport="app_server", app_server=APP))
        self.cancel = threading.Event()
        self.tools = SimpleNamespace(calls=3, files_read=2, lines_read=40)
        self.case = object()
        self.knowledge = object()
        # The process-wide quota is never touched by a test: each one gets its own and a fake clock.
        self.quota = AppServerQuota()
        self.now = 100.0

    def turn(self, connect, run_turn):
        return bind_app_server_turn(self.settings, self.store, connect=connect, run_turn=run_turn,
                                    quota=self.quota, clock=lambda: self.now)

    def call(self, turn):
        return turn(self.case, self.tools, knowledge=self.knowledge, models=ROUTER_MODELS, timeout_s=120,
                    stall_rounds=6, cancel=self.cancel)

    def usage(self):
        with self.store._lock:
            return [tuple(row) for row in self.store.connection.execute(
                "SELECT provider, model, role, outcome, latency_ms, effort FROM model_usage ORDER BY id")]

    def test_connection_and_run_turn_receive_the_configured_arguments(self):
        connect, seen, outcome = FakeConnect(), {}, TurnOutcome("ok", None, "sha", {"model_calls": 1})

        def run_turn(case, tools, **kwargs):
            seen.update(case=case, tools=tools, **kwargs)
            return outcome

        self.assertIs(outcome, self.call(self.turn(connect, run_turn)))
        self.assertEqual([(("/run/fixture/app.sock",),
                           dict(workspace="/var/lib/fixture-workspace", model=MODEL, cancel=self.cancel,
                                case_timeout_s=120, max_turns=7, max_images=3, effort=None))], connect.calls)
        self.assertIs(self.case, seen["case"])
        self.assertIs(self.tools, seen["tools"])
        self.assertIs(self.knowledge, seen["knowledge"])
        self.assertIs(self.cancel, seen["cancel"])
        # The worker's router models never reach the App Server transport.
        self.assertEqual((MODEL,), seen["models"])
        self.assertEqual((120, 6), (seen["timeout_s"], seen["stall_rounds"]))
        self.assertEqual({"case", "tools", "knowledge", "models", "timeout_s", "stall_rounds", "cancel", "chat"},
                         set(seen))

    def test_only_explicit_model_unavailability_tries_backup_on_the_same_relay(self):
        self.enterContext(patch("tg_triage.repro_app_server.SecretsStore.read",
                                return_value=f"{MODEL} high | {OTHER_MODEL} low"))

        class MirrorModel(Server):
            def handle(self, message):
                if message.get("method") == "thread/start":
                    self.thread_model = message["params"]["model"]
                super().handle(message)

        variants = ("modelNotFound", "cyberPolicy", "unauthorized", "badRequest")
        for variant in variants:
            with self.subTest(variant=variant):
                retry = variant == "modelNotFound"
                failure = {"status": "failed", "error": {"codexErrorInfo": variant}}
                client, peer = socket.socketpair()
                with client, peer:
                    counts = dict(inputTokens=111, cachedInputTokens=13, outputTokens=23, reasoningOutputTokens=7)
                    answer = dict(conclusion(), usage={"total": counts})
                    stub = MirrorModel(peer, [failure, answer] if retry else [failure])
                    stub.start()

                    @contextmanager
                    def connect_rpc(path, cancel, timeout):
                        yield _handshake(client, cancel, timeout)

                    def run_turn(case, tools, *, models, chat, **kwargs):
                        conversation = SimpleNamespace(counters={"model_calls": 0}, request=lambda *a: [])
                        disabled = set()
                        try:
                            result, chosen, _ = code_repro_turn._request(
                                conversation, models, disabled, 0, (), "none", None, 5, self.cancel, chat,
                            )
                        except code_repro_turn._Stop as error:
                            self.assertFalse(retry)
                            self.assertEqual(str(error), "router_failure")
                        else:
                            self.assertTrue(retry)
                            self.assertEqual((result.model, models[chosen]), (OTHER_MODEL, OTHER_MODEL))
                            self.assertEqual((result.prompt_tokens, result.cached_tokens, result.completion_tokens,
                                              result.reasoning_tokens, result.auth_kind), (111, 13, 23, 7, "login"))
                            self.assertEqual(disabled, {MODEL})

                    try:
                        with patch("tg_triage.codex_app_server._connect_rpc", connect_rpc):
                            self.call(self.turn(connect_app_server_chat, run_turn))
                    finally:
                        client.close()
                        stub.release.set()
                        stub.join(2)

                self.assertEqual(len(stub.sent("initialize")), 1)
                expected_models = [MODEL, OTHER_MODEL] if retry else [MODEL]
                self.assertEqual([req["model"] for req in stub.sent("thread/start")], expected_models)
                self.assertEqual([req["effort"] for req in stub.sent("turn/start")], ["high", "low"] if retry else ["high"])
        rows = self.store.connection.execute(
            "SELECT prompt_tokens,cache_hit_tokens,completion_tokens FROM model_usage ORDER BY id")
        self.assertEqual([tuple(row) for row in rows], [(0, 0, 0), (111, 13, 23)] + [(0, 0, 0)] * 3)
        self.assertEqual([(row[1], row[-1]) for row in self.usage()],
                         [(MODEL, "high"), (OTHER_MODEL, "low"), (MODEL, "high"), (MODEL, "high"), (MODEL, "high")])

    def with_vendor(self, connect, provider, *, calls=1, route=f"{MODEL} high | {VENDOR_MODEL} low", quota=None):
        """One case with a model of a connected provider, through the real request loop."""
        quota = quota or AppServerQuota()
        self.enterContext(patch("tg_triage.repro_app_server._VENDOR_QUOTAS", {VENDOR_MODEL: quota}))
        self.enterContext(patch("tg_triage.repro_app_server.SecretsStore.read", return_value=route))
        opened = self.enterContext(patch("tg_triage.repro_app_server._vendor_chat", return_value=provider))
        answers, disabled = [], set()

        def run_turn(case, tools, *, models, chat, **kwargs):
            conversation = SimpleNamespace(counters={"model_calls": 0}, request=lambda *a: [])
            preferred = 0
            try:
                for _ in range(calls):
                    result, preferred, attempt = code_repro_turn._request(
                        conversation, models, disabled, preferred, (), "none", None, 5, self.cancel, chat)
                    answers.append((models[preferred], attempt["provider"], attempt["effort"]))
            except code_repro_turn._Stop as error:
                return TurnOutcome(str(error))
            return TurnOutcome("ok")

        return self.call(self.turn(connect, run_turn)).outcome, answers, opened, quota

    def test_a_connected_provider_takes_over_when_codex_has_no_quota_or_login(self):
        unavailable = RouterError("unsupported")
        unavailable.model_unavailable = True
        taken = (VENDOR_MODEL, "antigravity", "low")
        for error in (RouterError("rate_limited"), RouterError("auth"), unavailable):
            for during in ("handshake", "turn"):
                if error is unavailable and during == "handshake":
                    continue
                with self.subTest(kind=error.kind, during=during):
                    self.quota, before = AppServerQuota(), len(self.usage())
                    connect = FakeConnect(enter_error=error) if during == "handshake" else FakeConnect(FakeChat(error=error))
                    provider = FakeChat()
                    outcome, answers, opened, _ = self.with_vendor(connect, provider, calls=2)
                    self.assertEqual(("ok", [taken, taken]), (outcome, answers))
                    opened.assert_called_once()
                    self.assertNotIn("backup", connect.calls[0][1])  # the App Server never hears of it
                    self.assertEqual([("app_server", MODEL, "repro", error.kind), *[("antigravity", VENDOR_MODEL, "repro", "ok")] * 2],
                                     [row[:4] for row in self.usage()[before:]])
                    self.assertEqual(error.kind == "rate_limited", self.quota.blocked(self.now))

    def test_a_connected_provider_is_not_used_for_other_failures(self):
        for connect in (FakeConnect(FakeChat(error=RouterError("unsupported"))), FakeConnect(FakeChat(error=RouterError("invalid_endpoint"))),
                        FakeConnect(enter_error=RouterError("schema"))):
            with self.subTest(error=connect.enter_error or connect.chat.error):
                outcome, answers, opened, _ = self.with_vendor(connect, FakeChat())
                self.assertEqual(("router_failure", []), (outcome, answers))
                opened.assert_not_called()

    def test_without_quota_the_case_goes_straight_to_the_connected_provider(self):
        self.quota.note_limited(self.now)
        connect = FakeConnect()
        outcome, answers, _, own = self.with_vendor(connect, FakeChat())
        self.assertEqual(("ok", 1, [], False), (outcome, len(answers), connect.calls, own.blocked(self.now)))
        failed, answers, _, own = self.with_vendor(connect, FakeChat(error=RouterError("auth")))
        self.assertEqual(("router_failure", [], True), (failed, answers, own.blocked(self.now)))

    def test_a_connected_provider_comes_first_and_codex_takes_over(self):
        first, both = f"{VENDOR_MODEL} low", f"{VENDOR_MODEL} low | {OTHER_MODEL} high"
        self.quota.note_limited(self.now)  # Codex is not needed
        connect = FakeConnect()
        self.assertEqual(("ok", [(VENDOR_MODEL, "antigravity", "low")]), self.with_vendor(connect, FakeChat(), route=first)[:2])
        self.assertEqual([], connect.calls)
        for kind in ("rate_limited", "auth", "invalid_endpoint", "unsupported"):
            with self.subTest(kind=kind):
                self.quota, connect = AppServerQuota(), FakeConnect()
                outcome, answers, opened, own = self.with_vendor(connect, FakeChat(error=RouterError(kind)), route=both, calls=2)
                self.assertEqual(("ok", [(OTHER_MODEL, "codex_app_server", "high")] * 2), (outcome, answers))
                self.assertEqual([(OTHER_MODEL, "high")], [(options["model"], options["effort"]) for _, options in connect.calls])
                self.assertEqual((True, False), (own.blocked(self.now), self.quota.blocked(self.now)))
                # The next case does not ask the provider again.
                self.assertEqual("ok", self.with_vendor(connect, FakeChat(error=AssertionError()), route=both, quota=own)[0])
        connect = FakeConnect()
        self.assertEqual("router_failure", self.with_vendor(connect, FakeChat(error=RouterError("transient")), route=both)[0])
        self.assertEqual([], connect.calls)  # another failure stays with the first model

    def test_the_gates_know_who_would_answer_when_a_provider_comes_first(self):
        own = AppServerQuota()
        self.enterContext(patch("tg_triage.repro_app_server._VENDOR_QUOTAS", {VENDOR_MODEL: own}))
        read = self.enterContext(patch("tg_triage.repro_app_server.SecretsStore.read", return_value=f"{VENDOR_MODEL} low"))
        routes, clock = RouteReader(self.settings), lambda: self.now
        start = _repro_start_gate(None, self.quota, clock, routes=routes)
        admit = _repro_admit_gate(None, self.quota, clock, routes=routes)
        self.quota.set_decide_waiting(True)
        self.assertEqual((True, True), (start(), admit()))  # it takes nothing from classification
        own.note_limited(self.now)
        self.assertFalse(start())
        read.return_value = f"{VENDOR_MODEL} low | {MODEL}"
        self.assertEqual((False, False), (start(), admit()))  # Codex would answer, and classification waits for it
        self.quota.set_decide_waiting(False)
        self.assertEqual((True, True), (start(), admit()))
        self.quota.note_limited(self.now)
        self.assertEqual((False, False), (start(), admit()))

    def test_the_gates_let_a_case_start_in_the_cooldown_only_for_a_connected_provider(self):
        own = AppServerQuota()
        self.enterContext(patch("tg_triage.repro_app_server._VENDOR_QUOTAS", {VENDOR_MODEL: own}))
        read = self.enterContext(patch("tg_triage.repro_app_server.SecretsStore.read", return_value=f"{MODEL} | {VENDOR_MODEL} low"))
        routes, clock = RouteReader(self.settings), lambda: self.now
        start = _repro_start_gate(None, self.quota, clock, routes=routes)
        admit = _repro_admit_gate(None, self.quota, clock, routes=routes)
        self.assertEqual((True, True), (start(), admit()))
        self.quota.set_decide_waiting(True)
        self.assertEqual((False, False), (start(), admit()))  # classification still goes first
        self.quota.set_decide_waiting(False)
        self.quota.note_limited(self.now)
        self.assertEqual((True, True), (start(), admit()))
        own.note_limited(self.now)  # the provider has nothing left either
        self.assertEqual((False, False), (start(), admit()))
        self.now += 901
        self.quota.note_limited(self.now)
        self.assertTrue(start())
        read.return_value = f"{MODEL} | {OTHER_MODEL} low"
        self.assertEqual((False, False), (start(), admit()))

    def test_each_case_reads_the_current_choice_and_records_the_resolved_pair(self):
        connect, seen = FakeConnect(), []

        def run_turn(case, tools, *, models, chat, **kwargs):
            seen.append((models, chat.trace_effort))
            chat(models[0], [])
            return TurnOutcome("ok")

        values = [MODEL + "\n", OTHER_MODEL + " high\n"]
        with patch("tg_triage.repro_app_server.SecretsStore.read", side_effect=values) as read:
            turn = self.turn(connect, run_turn)
            read.assert_not_called()
            self.call(turn)
            self.call(turn)
        self.assertEqual([call(CODEX_MODEL_NAME, required=False)] * 2, read.call_args_list)
        pairs = [(MODEL, None), (OTHER_MODEL, "high")]
        self.assertEqual(pairs, [(kwargs["model"], kwargs["effort"]) for _, kwargs in connect.calls])
        self.assertEqual([((model,), effort) for model, effort in pairs], seen)
        self.assertEqual(pairs, [(row[1], row[5]) for row in self.usage()])

    def test_the_fixture_never_reads_the_host_secrets_directory(self):
        self.assertNotEqual(self.settings.secrets.dir, DEFAULT_DIR)
        self.assertTrue(self.settings.secrets.dir.is_dir())
        self.assertEqual(list(self.settings.secrets.dir.iterdir()), [])

    def retrying(self, *attempts, cancel=None):
        self.cancel = WaitingCancel() if cancel is None else cancel
        connect, run_turn = ScriptedConnect(*attempts), Mock(return_value=TurnOutcome("ok"))
        return connect, run_turn, self.call(self.turn(connect, run_turn))

    def test_a_busy_gate_is_retried_twice_with_a_cancel_aware_wait_and_then_succeeds(self):
        with patch("tg_triage.repro_app_server.SecretsStore.read", return_value=MODEL + " high\n"):
            connect, run_turn, outcome = self.retrying(gate_busy(), gate_busy(), None)
        self.assertEqual("ok", outcome.outcome)
        self.assertEqual((3, 1), (connect.calls, run_turn.call_count))
        self.assertEqual([20, 20], self.cancel.waits)
        self.assertEqual([("app_server", MODEL, "repro", "transient")] * 2, [row[:4] for row in self.usage()])
        self.assertEqual(["high", "high"], [row[5] for row in self.usage()])
        self.assertEqual("high", run_turn.call_args.kwargs["chat"].trace_effort)

    def test_a_gate_that_stays_busy_ends_as_a_router_failure_after_three_attempts(self):
        connect, run_turn, outcome = self.retrying(gate_busy(), gate_busy(), gate_busy())
        self.assertEqual(("router_failure", None, None), (outcome.outcome, outcome.result, outcome.prompt_sha))
        self.assertEqual(COUNTER_KEYS, set(outcome.counters))
        self.assertEqual((3, 0), (connect.calls, run_turn.call_count))
        self.assertEqual([20, 20], self.cancel.waits)
        self.assertEqual(3, len(self.usage()))

    def test_every_other_failure_kind_is_not_retried(self):
        for kind in ("auth", "transient", "rate_limited", "unsupported", "schema", "too_large", "invalid_endpoint"):
            with self.subTest(kind=kind):
                connect, run_turn, outcome = self.retrying(RouterError(kind))
                self.assertEqual((1, "router_failure", []), (connect.calls, outcome.outcome, self.cancel.waits))
                run_turn.assert_not_called()

    def test_a_cancel_during_the_wait_returns_cancelled_without_another_attempt(self):
        connect, run_turn, outcome = self.retrying(gate_busy(), None, cancel=WaitingCancel(interrupt_on=1))
        self.assertEqual("cancelled", outcome.outcome)
        self.assertEqual((1, [20]), (connect.calls, self.cancel.waits))
        run_turn.assert_not_called()

    def test_a_broken_gate_error_is_not_retried(self):
        connect, run_turn, outcome = self.retrying(_rpc_error({"code": GATE_ERROR_CODE, "message": "x"}), None)
        self.assertEqual((1, "router_failure", []), (connect.calls, outcome.outcome, self.cancel.waits))
        run_turn.assert_not_called()
        self.assertEqual([("app_server", MODEL, "repro", "transient")], [row[:4] for row in self.usage()])

    def test_a_case_cancelled_before_the_retry_does_not_wait_at_all(self):
        cancel = WaitingCancel()
        cancel.set()
        connect, run_turn, outcome = self.retrying(gate_busy(), None, cancel=cancel)
        self.assertEqual(("cancelled", 1, []), (outcome.outcome, connect.calls, cancel.waits))

    def test_each_attempt_resets_the_clock_and_records_its_own_latency(self):
        ticks = iter([100.0, 100.5, 200.0, 200.25, 300.0])
        with patch("tg_triage.repro_app_server.time", SimpleNamespace(monotonic=lambda: next(ticks))):
            self.retrying(gate_busy(), gate_busy(), None)
        self.assertEqual([500, 250], [row[4] for row in self.usage()])

    def test_the_worst_case_before_the_case_timer_is_about_139_seconds(self):
        from tg_triage import repro_app_server as module
        worst = ((1 + module._GATE_RETRIES) * (GATE_WAIT_S + _INITIALIZE_S)
                 + module._GATE_RETRIES * module._GATE_RETRY_WAIT_S)
        self.assertEqual((2, 20, 139), (module._GATE_RETRIES, module._GATE_RETRY_WAIT_S, worst))

    def test_connect_failure_records_the_resolved_pair(self):
        with patch("tg_triage.repro_app_server.SecretsStore.read", return_value=OTHER_MODEL + " medium\n"):
            self.call(self.turn(FakeConnect(enter_error=RouterError("auth")), Mock()))
        self.assertEqual(("app_server", OTHER_MODEL, "repro", "auth"), self.usage()[0][:4])
        self.assertEqual("medium", self.usage()[0][5])

    def model_config_file(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "listener.toml"
        path.write_text(EXAMPLE.read_text(encoding="utf-8") + f"""
[code_repro]
transport = "app_server"
[code_repro.app_server]
model = "{MODEL}"
socket = "{APP.socket}"
""", encoding="utf-8")
        self.settings = replace(load_config(path, validate_only=True), secrets=self.settings.secrets)
        return path

    def test_toml_choice_edits_take_effect_between_cases_and_an_invalid_pair_falls_back(self):
        path = self.model_config_file()
        connect = FakeConnect()
        third_model = "replacement-default"
        with patch("tg_triage.repro_app_server.SecretsStore.read", return_value=OTHER_MODEL + " high"):
            turn = self.turn(connect, Mock(return_value=TurnOutcome("ok")))
            with self.assertLogs("tg_triage.repro_app_server"):
                self.call(turn)
            path.write_text(f"""
[code_repro]
transport = "router"
[code_repro.app_server]
model = "{MODEL}"
models = ["{MODEL}", "{OTHER_MODEL}"]
effort = "medium"
efforts = ["medium", "high"]
socket = "ignored socket setting"
max_images = "ignored image setting"
""", encoding="utf-8")
            self.call(turn)
            path.write_text(f"""
[code_repro.app_server]
model = "{third_model}"
models = ["{third_model}", "{OTHER_MODEL}"]
effort = "low"
efforts = ["low", "medium"]
""", encoding="utf-8")
            with self.assertLogs("tg_triage.repro_app_server") as logs:
                self.call(turn)
        self.assertEqual([(MODEL, None), (OTHER_MODEL, "high"), (third_model, "low")],
                         [(kwargs["model"], kwargs["effort"]) for _, kwargs in connect.calls])
        self.assertIn("state=effort_not_allowed", logs.output[0])
        self.assertTrue(all(args == (APP.socket,) for args, _ in connect.calls))
        self.assertTrue(all(kwargs["max_images"] == self.settings.code_repro.app_server.max_images
                            for _, kwargs in connect.calls))

    def test_broken_model_config_reverts_to_startup_and_warns_once_until_valid(self):
        path = self.model_config_file()
        connect = FakeConnect()
        with patch("tg_triage.repro_app_server.SecretsStore.read", return_value=None), \
                self.assertLogs("tg_triage.repro_app_server") as logs:
            turn = self.turn(connect, Mock(return_value=TurnOutcome("ok")))
            for content in (
                f'[code_repro.app_server]\nmodel = "{OTHER_MODEL}"\n',
                '[broken',
                None,  # Unreadable path after a malformed TOML is the same reload failure state.
                f'[code_repro.app_server]\nmodel = "{OTHER_MODEL}"\n',
                f'[code_repro.app_server]\nmodel = "{OTHER_MODEL}"\nmodels = ["{MODEL}"]\n',
            ):
                if content is None:
                    path.unlink()
                else:
                    path.write_text(content, encoding="utf-8")
                self.call(turn)
        self.assertEqual([OTHER_MODEL, MODEL, MODEL, OTHER_MODEL, MODEL],
                         [kwargs["model"] for _, kwargs in connect.calls])
        self.assertEqual(["code_repro_app_server_model_config_reload_failed"] * 2,
                         [record.getMessage() for record in logs.records])

    def test_bad_choices_warn_once_per_state_change_and_use_the_default(self):
        connect = FakeConnect()
        values = ["private/id\n", "different invalid id\n", "unlisted\n", None, "private/id\n"]
        with patch("tg_triage.repro_app_server.SecretsStore.read", side_effect=values), \
                self.assertLogs("tg_triage.repro_app_server", level="WARNING") as logs:
            turn = self.turn(connect, Mock(return_value=TurnOutcome("ok")))
            for _ in values:
                self.call(turn)
        self.assertEqual([MODEL] * len(values), [kwargs["model"] for _, kwargs in connect.calls])
        self.assertEqual(
            [f"code repro app_server model override ignored state={state}"
             for state in ("bad_format", "not_allowed", "bad_format")],
            [record.getMessage() for record in logs.records],
        )

    def test_connection_is_open_during_the_case_and_always_closed(self):
        connect = FakeConnect()
        states = []
        self.call(self.turn(connect, lambda *a, **k: states.append(list(connect.events)) or TurnOutcome("ok")))
        self.assertEqual([["open"]], states)
        self.assertEqual(["open", "closed"], connect.events)

        connect = FakeConnect()

        def fails(*args, **kwargs):
            raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            self.call(self.turn(connect, fails))
        self.assertEqual(["open", "closed"], connect.events)

        connect = FakeConnect()
        self.call(self.turn(connect, lambda *a, **k: TurnOutcome("technical_error")))
        self.call(self.turn(connect, lambda *a, **k: TurnOutcome("ok")))
        self.assertEqual(["open", "closed"] * 2, connect.events)
        self.assertEqual(2, len(connect.calls))

    def test_wrapper_forwards_transport_budget_and_measure_and_passes_call_arguments(self):
        chat, captured = FakeChat(), {}
        chat.trace_effort = "unforwarded"
        connect = FakeConnect(chat)

        def run_turn(case, tools, *, chat, **kwargs):
            captured["max_request_bytes"] = getattr(chat, "max_request_bytes", "missing")
            captured["measure"] = getattr(chat, "measure", "missing")
            captured["effort"] = chat.trace_effort
            with self.assertRaises(AttributeError):
                chat.__getattr__("trace_effort")
            captured["reply"] = chat(MODEL, [{"role": "user", "content": "x"}], tools=["t"], tool_choice="auto",
                                     timeout=12, cancel=self.cancel)
            return TurnOutcome("ok")

        self.call(self.turn(connect, run_turn))
        self.assertEqual(FakeChat.max_request_bytes, captured["max_request_bytes"])
        self.assertEqual(7, captured["measure"](MODEL, [], {}, "auto"))
        self.assertEqual(chat.measure, captured["measure"])
        self.assertIsNone(captured["effort"])
        self.assertIs(chat.result, captured["reply"])
        self.assertEqual([(MODEL, [{"role": "user", "content": "x"}],
                           dict(tools=["t"], tool_choice="auto", timeout=12, cancel=self.cancel))], chat.calls)

    def test_wrapper_does_not_invent_budget_or_measure_for_a_chat_without_them(self):
        plain, seen = Mock(spec=["__call__"], return_value=reply()), {}

        def run_turn(case, tools, *, chat, **kwargs):
            seen["budget"] = getattr(chat, "max_request_bytes", "default")
            seen["measure"] = getattr(chat, "measure", "default")
            return TurnOutcome("ok")

        self.call(self.turn(FakeConnect(plain), run_turn))
        self.assertEqual(("default", "default"), (seen["budget"], seen["measure"]))

    def test_each_model_call_records_one_usage_row(self):
        inner = FakeChat()
        failures = [RouterError(kind) for kind in ("rate_limited", "transient", "cancelled", "schema")]

        def run_turn(case, tools, *, chat, **kwargs):
            def ask():
                return chat(MODEL, [], tools=[], tool_choice="auto", timeout=1, cancel=self.cancel)

            ask()
            for error in failures:
                inner.error = error
                with self.assertRaises(RouterError):
                    ask()
            inner.error = ValueError("unexpected")
            with self.assertRaises(ValueError):
                ask()
            return TurnOutcome("ok")

        clock = SimpleNamespace(monotonic=Mock(side_effect=[5.0, 10.0, 10.25] + [20.0, 20.0] * 5))
        with patch("tg_triage.repro_app_server.time", clock):
            self.call(self.turn(FakeConnect(inner), run_turn))
        rows = self.usage()
        self.assertEqual([("app_server", MODEL, "repro", outcome) for outcome in
                          ("ok", "rate_limited", "transient", "cancelled", "schema", "error")],
                         [row[:4] for row in rows])
        self.assertEqual(250, rows[0][4])
        self.assertTrue(all(type(row[4]) is int and row[4] >= 0 for row in rows))

    def test_a_rate_limit_from_the_server_blocks_the_shared_quota_for_both_adapters(self):
        inner = FakeChat(error=RouterError("rate_limited"))

        def run_turn(case, tools, *, chat, **kwargs):
            with self.assertRaises(RouterError):
                chat(MODEL, [], tools=[], tool_choice="auto", timeout=1, cancel=self.cancel)
            return TurnOutcome("ok")

        self.assertFalse(self.quota.blocked(self.now))
        self.call(self.turn(FakeConnect(inner), run_turn))
        self.assertTrue(self.quota.blocked(self.now))
        self.assertEqual(self.quota.remaining(self.now), COOLDOWN_S)
        self.assertFalse(self.quota.repro_may_start(self.now))
        self.assertTrue(self.quota.repro_may_start(self.now + COOLDOWN_S))

    def test_a_rate_limit_while_connecting_also_blocks_the_shared_quota(self):
        connect = FakeConnect(enter_error=RouterError("rate_limited"))
        self.call(self.turn(connect, Mock()))
        self.assertTrue(self.quota.blocked(self.now))

    def test_other_failures_never_touch_the_shared_quota(self):
        for kind in ("transient", "auth", "unsupported", "schema", "too_large", "cancelled"):
            with self.subTest(kind=kind):
                def run_turn(case, tools, *, chat, **kwargs):
                    with self.assertRaises(RouterError):
                        chat(MODEL, [], tools=[], tool_choice="auto", timeout=1, cancel=self.cancel)
                    return TurnOutcome("ok")

                self.call(self.turn(FakeConnect(FakeChat(error=RouterError(kind))), run_turn))
                self.call(self.turn(FakeConnect(enter_error=RouterError(kind)), Mock()))
                self.assertFalse(self.quota.blocked(self.now))
        self.call(self.turn(FakeConnect(enter_error=gate_busy()), Mock()))
        self.assertFalse(self.quota.blocked(self.now))  # a busy gate is not a usage limit

    def test_a_later_rate_limit_never_shortens_the_block(self):
        self.quota.note_limited(self.now + 500)
        self.call(self.turn(FakeConnect(enter_error=RouterError("rate_limited")), Mock()))
        self.assertEqual(self.quota.remaining(self.now), 500 + COOLDOWN_S)

    def test_every_app_server_call_logs_one_info_line_with_outcome_and_time_and_no_content(self):
        inner = FakeChat()

        def run_turn(case, tools, *, chat, **kwargs):
            secret = [{"role": "user", "content": "SECRET-SOURCE-CODE"}]
            chat(MODEL, secret, tools=[], tool_choice="auto", timeout=1, cancel=self.cancel)
            inner.error = RouterError("rate_limited")
            with self.assertRaises(RouterError):
                chat(MODEL, secret, tools=[], tool_choice="auto", timeout=1, cancel=self.cancel)
            return TurnOutcome("ok")

        with self.assertLogs("tg_triage.repro_app_server", "INFO") as logs:
            with patch("tg_triage.repro_app_server.SecretsStore.read", return_value=MODEL + " high\n"):
                self.call(self.turn(FakeConnect(inner), run_turn))
            # A failed connection is a turn too: it is logged and recorded the same way.
            self.call(self.turn(FakeConnect(enter_error=RouterError("auth")), Mock()))
        messages = [record.getMessage() for record in logs.records]
        self.assertEqual(3, len(messages))
        pattern = re.compile(r"app_server role=repro outcome=(\w+) elapsed_ms=\d+ effort=(\w+)")
        self.assertEqual([("ok", "high"), ("rate_limited", "high"), ("auth", "default")],
                         [pattern.fullmatch(message).groups() for message in messages])
        self.assertEqual({"INFO"}, {record.levelname for record in logs.records})
        self.assertNotIn("SECRET", " ".join(messages))
        self.assertEqual(3, len(self.usage()))

    def test_a_usage_write_failure_only_logs_a_warning(self):
        self.store.record_model_usage = Mock(side_effect=sqlite3.OperationalError("locked"))
        chat = FakeChat()
        seen = []

        def run_turn(case, tools, *, chat, **kwargs):
            seen.append(chat(MODEL, [], tools=[], tool_choice="auto", timeout=1, cancel=self.cancel))
            return TurnOutcome("ok")

        with self.assertLogs("tg_triage.repro_app_server", "WARNING") as logs:
            outcome = self.call(self.turn(FakeConnect(chat), run_turn))
        self.assertEqual("ok", outcome.outcome)
        self.assertIs(chat.result, seen[0])
        self.assertEqual(1, len(logs.records))
        self.assertNotIn("locked", logs.output[0])

    def test_connect_failure_returns_router_failure_with_one_usage_row(self):
        for kind in ("auth", "transient", "invalid_endpoint", "schema", "unsupported", "rate_limited"):
            with self.subTest(kind=kind):
                connect, run_turn = FakeConnect(enter_error=RouterError(kind)), Mock()
                outcome = self.call(self.turn(connect, run_turn))
                self.assertEqual(("router_failure", None, None), (outcome.outcome, outcome.result, outcome.prompt_sha))
                self.assertEqual(COUNTER_KEYS, set(outcome.counters))
                self.assertEqual((0, 3, 0, 2, 40), tuple(outcome.counters[key] for key in (
                    "model_calls", "tool_calls", "compactions", "files_read", "lines_read")))
                run_turn.assert_not_called()
                self.assertEqual(("app_server", MODEL, "repro", kind), self.usage()[-1][:4])
        self.assertEqual(6, len(self.usage()))

    def test_connect_failure_during_a_stop_is_cancelled(self):
        outcome = self.call(self.turn(FakeConnect(enter_error=RouterError("cancelled")), Mock()))
        self.assertEqual("cancelled", outcome.outcome)
        self.assertEqual(("app_server", MODEL, "repro", "cancelled"), self.usage()[-1][:4])
        self.cancel.set()
        outcome = self.call(self.turn(FakeConnect(enter_error=RouterError("transient")), Mock()))
        self.assertEqual("cancelled", outcome.outcome)
        self.assertEqual(("app_server", MODEL, "repro", "transient"), self.usage()[-1][:4])
        self.assertEqual(COUNTER_KEYS, set(outcome.counters))

    def test_connect_failure_with_tools_lacking_counters_uses_zero(self):
        outcome = bind_app_server_turn(self.settings, self.store, run_turn=Mock(),
                                       connect=FakeConnect(enter_error=RouterError("auth")))(
            self.case, object(), knowledge=self.knowledge, models=ROUTER_MODELS, timeout_s=1, stall_rounds=1,
            cancel=self.cancel)
        self.assertEqual({key: 0 for key in COUNTER_KEYS}, outcome.counters)

    def test_the_call_matches_the_real_connect_signature(self):
        connect = create_autospec(connect_app_server_chat, side_effect=lambda *a, **k: FakeConnect()._open())
        self.assertEqual("ok", self.call(self.turn(connect, lambda *a, **k: TurnOutcome("ok"))).outcome)
        connect.assert_called_once_with(
            APP.socket, workspace=APP.workspace, model=MODEL, cancel=self.cancel,
            case_timeout_s=APP.case_timeout_s, max_turns=APP.max_turns, max_images=APP.max_images, effort=None)
        # The autospec enforces the signature of the merged function, so a drifting call is caught here.
        with self.assertRaises(TypeError):
            connect(APP.socket, workspace=APP.workspace, model=MODEL, cancel=self.cancel, max_turn=3)
        with self.assertRaises(TypeError):
            connect(APP.socket, APP.workspace, model=MODEL)

    def test_real_connect_failures_before_the_handshake_become_router_failures(self):
        cases = {
            "no AF_UNIX": (SimpleNamespace(SOCK_STREAM=1, socket=Mock()), "invalid_endpoint"),
            "socket creation fails": (SimpleNamespace(AF_UNIX=1, SOCK_STREAM=1,
                                                      socket=Mock(side_effect=OSError(24, "too many open files"))),
                                      "transient"),
        }
        for name, (fake, kind) in cases.items():
            with self.subTest(name):
                run_turn = Mock()
                with patch("tg_triage.codex_app_server.socket", fake),                         patch("tg_triage.codex_app_server._check_socket_path"):
                    outcome = self.call(self.turn(connect_app_server_chat, run_turn))
                self.assertEqual(("router_failure", None, None), (outcome.outcome, outcome.result, outcome.prompt_sha))
                self.assertEqual(COUNTER_KEYS, set(outcome.counters))
                run_turn.assert_not_called()
                self.assertEqual(("app_server", MODEL, "repro", kind), self.usage()[-1][:4])
        self.assertEqual(2, len(self.usage()))

    def test_defaults_resolve_the_real_transport_and_loop(self):
        with patch("tg_triage.codex_app_server.connect_app_server_chat") as connect, \
                patch("tg_triage.code_repro_turn.run_turn", return_value=TurnOutcome("ok")) as run_turn:
            connect.return_value = FakeConnect()._open()
            outcome = self.call(bind_app_server_turn(self.settings, self.store))
        self.assertEqual("ok", outcome.outcome)
        connect.assert_called_once()
        self.assertEqual((MODEL,), run_turn.call_args.kwargs["models"])


class MakeReproWorkerTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)

    def make(self, transport):
        settings = replace(config(), code_repro=CodeReproConfig(
            enabled=True, transport=transport, app_server=APP if transport == "app_server" else CodeReproAppServerConfig()))
        pipeline = SimpleNamespace(store=self.store, github=None)
        arbiter = object()
        return settings, pipeline, arbiter

    def worker(self, settings, pipeline, arbiter):
        worker = telegram_io._make_repro_worker(settings, pipeline, Mock(), Mock(), Mock(), arbiter, Path("."))
        self.addCleanup(worker.close, 1)
        return worker

    def test_app_server_transport_binds_the_app_server_turn_and_not_the_router_chat(self):
        settings, pipeline, arbiter = self.make("app_server")
        turn = Mock()
        with patch("tg_triage.repro_app_server.bind_app_server_turn", return_value=turn) as bind, \
                patch("tg_triage.repro_rpc.bind_repro_chat") as router:
            worker = self.worker(settings, pipeline, arbiter)
        bind.assert_called_once_with(settings, self.store)
        router.assert_not_called()
        self.assertIs(turn, worker._run_turn)

    def test_router_transport_keeps_the_router_chat_binding(self):
        settings, pipeline, arbiter = self.make("router")
        chat = Mock()
        with patch("tg_triage.repro_app_server.bind_app_server_turn") as bind, \
                patch("tg_triage.repro_rpc.bind_repro_chat", return_value=chat) as router:
            worker = self.worker(settings, pipeline, arbiter)
        bind.assert_not_called()
        router.assert_called_once_with(settings, arbiter, self.store)
        self.assertIsInstance(worker._run_turn, partial)
        self.assertIs(code_repro_turn.run_turn, worker._run_turn.func)
        self.assertEqual({"chat": chat}, worker._run_turn.keywords)

    def test_default_transport_is_router(self):
        settings = replace(config(), code_repro=CodeReproConfig(enabled=True))
        with patch("tg_triage.repro_rpc.bind_repro_chat", return_value=Mock()) as router:
            worker = self.worker(settings, SimpleNamespace(store=self.store, github=None), object())
        router.assert_called_once()
        self.assertIsInstance(worker._run_turn, partial)


if __name__ == "__main__":
    unittest.main()
