"""A connected provider answers a turn while Codex has no quota left: the wire, the choice of the link, the check.

`Provider` stands in for systemd and listener/gd2-native/vendor-chat.mjs on a real socket of its own. No CLI, no
account, no network. The classification around it is the real one, on the fixtures of the App Server wiring.
"""
from dataclasses import replace
import json
from pathlib import Path
import re
import socket
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tg_triage import pricing_catalog, vendor_chat, workflow_model_smoke as smoke, workflow_models as models
from tg_triage.app_server_quota import COOLDOWN_S, AppServerQuota
from tg_triage.assistant_app_server import bind_decide_chat
from tg_triage.code_repro_turn import TurnOutcome
from tg_triage.codex_app_server import _STEP_SCHEMA
from tg_triage.config import AssistantAppServerConfig, CodeReproAppServerConfig
from tg_triage.repro_app_server import bind_app_server_turn
from tg_triage.router_transport import RouterError
from tg_triage.secrets_store import SecretPaths
from tests import test_assistant_app_server_wiring as wiring
from tests.test_app_server_smoke_decide import decision
from tests.test_delivery_units import SYSTEMD, settings

linux = unittest.skipUnless(hasattr(socket, "AF_UNIX"), "needs a Unix socket")
NEON = dict(connection="vendor", model="antigravity:gemini-4-neon", effort="medium")
OPUS = dict(connection="vendor", model="claude:claude-opus-5-6", effort="high")
SCHEMA = {"type": "object"}


def said(value, **more):
    """The answer of a CLI that was asked for one JSON object and wraps it in words all the same."""
    return {"text": "Đây là kết quả:\n```json\n" + json.dumps(value, ensure_ascii=False) + "\n```", **more}


class Provider:
    """One connection per answer. A reply is an object, a function of the question, or None: gone without a word."""

    def __init__(self, test, *replies):
        self.replies, self.asked, self.left = list(replies), [], threading.Event()
        folder = tempfile.TemporaryDirectory()
        test.addCleanup(folder.cleanup)
        self.path = folder.name + "/chat.sock"
        self._door = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._door.bind(self.path)
        self._door.listen(8)
        test.addCleanup(self._door.close)
        self._lock = threading.Lock()
        threading.Thread(target=self._serve, daemon=True).start()
        test.enterContext(patch.object(vendor_chat, "SOCKET", self.path))

    def _serve(self):
        while True:
            try:
                connection, _ = self._door.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(connection,), daemon=True).start()

    def _one(self, connection):
        with connection, connection.makefile("rb") as lines:
            ask = json.loads(lines.readline())
            with self._lock:
                self.asked.append(ask)
                reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
            reply = reply(ask) if callable(reply) else reply
            if reply == "wait":
                if lines.readline() == b"":
                    self.left.set()
            elif reply is not None:
                connection.sendall(json.dumps(reply).encode() + b"\n")


@linux
class ToolProbeTests(unittest.TestCase):
    """What a provider shows before it may stand in for Codex in Code Repro and in the GĐ2 of Nexora."""

    def probe(self, *replies, model=OPUS["model"]):
        self.enterContext(patch.object(smoke, "catalog", return_value=({OPUS["model"]: ["high"]}, "a" * 64)))
        self.provider = Provider(self, *replies)
        return smoke.vendor_tool_probe(model, "high")

    @staticmethod
    def concludes(ask):
        question = re.search(r"Can you verify the fictitious case [0-9a-f]{16}\?", ask["prompt"])[0]
        return said({"contract": "code_repro/v1", "platform": "app", "platform_reason": "", "modules": [], "searched_scope": "modules",
                     "conclusion": "need_info", "confidence": "low", "flow": [], "cause": "", "change_points": [], "impact": "",
                     "excerpts": [], "questions": [question], "needs_runtime_check": False})

    def test_one_tool_round_and_a_conclusion_are_asked_for(self):
        step = said({"calls": [{"name": "get_messages", "arguments": {"ids": [1]}}], "result_json": None})
        verdict = self.probe(step, self.concludes)
        self.assertEqual((verdict, len(self.provider.asked)), (None, 2), self.provider.asked[-1]["prompt"][-3000:])
        self.assertEqual({(ask["model"], ask["effort"]) for ask in self.provider.asked}, {(OPUS["model"], "high")})

    def test_a_provider_that_cannot_do_it_is_refused(self):
        self.assertEqual(self.probe(said({"calls": [], "result_json": {"a": 1}})), "tool_round_failed")
        self.assertEqual(self.probe({"error": "rate_limited"}), "rate_limited")
        self.assertEqual(self.probe({"error": "auth"}), "auth")
        self.assertEqual(self.probe({"text": ""}, model="claude:gone"), "model_refused")
        self.assertEqual(self.provider.asked, [])


    def test_a_case_of_code_repro_is_answered_while_codex_has_no_quota(self):
        app = CodeReproAppServerConfig(model="gpt-fixture", models=("gpt-fixture",), max_images=2)
        config = SimpleNamespace(code_repro=SimpleNamespace(app_server=app), source_path=None, secrets=SecretPaths(Path("."), Path("audit")))
        quota, seen = AppServerQuota(), []
        quota.note_limited(0.0)
        self.enterContext(patch("tg_triage.repro_app_server.SecretsStore.read", return_value="gpt-fixture | " + OPUS["model"] + " high"))
        self.provider = Provider(self, said({"calls": [{"name": "get_messages", "arguments": {"ids": [1]}}]},
                                            auth="key", usage={"tokens_in": 123, "cache_hit_tokens": 5, "tokens_out": 10}))

        def run_turn(case, tools, *, models, chat, cancel, **_):
            reply = chat(models[0], [{"role": "user", "content": "Ca thử"}], tools=[smoke._TOOL], tool_choice="auto", timeout=120, cancel=cancel)
            self.assertEqual((reply.prompt_tokens, reply.cached_tokens, reply.completion_tokens, reply.auth_kind),
                             (123, 5, 10, "key"))
            seen.append((models, reply.tool_calls[0].name, chat.measure(models[0], [], [], "auto") > 0))
            return TurnOutcome("ok")

        def connect(*_, **__):
            self.fail("Codex has no quota left")

        store = Mock()
        turn = bind_app_server_turn(config, store, connect=connect, run_turn=run_turn, quota=quota, clock=lambda: 1.0)
        turn(None, None, knowledge=None, models=(), timeout_s=120, stall_rounds=6, cancel=threading.Event())
        self.assertEqual(seen, [((OPUS["model"],), "get_messages", True)])
        self.assertGreater(self.provider.asked[0]["seconds"], 100)  # not the 55 seconds of a Codex turn
        self.assertEqual(store.record_model_usage.call_args.args[1:5], ("claude", OPUS["model"], "repro", "ok"))
        usage = store.record_model_usage.call_args.kwargs
        self.assertEqual((usage["prompt_tokens"], usage["cache_hit_tokens"], usage["completion_tokens"]),
                         (123, 5, 10))


@linux
class WireTests(unittest.TestCase):
    def ask(self, *replies, seconds=5, schema=SCHEMA, cancel=None, **options):
        self.provider = Provider(self, *replies)
        with vendor_chat.connect(self.provider.path, cancel or threading.Event(), None) as (client, not_after):
            self.assertIsNone(not_after)
            self.client = client
            return client.answer("Phân loại", schema, model=OPUS["model"], effort="high",
                                 deadline=time.monotonic() + seconds, **options)

    def fails(self, kind, *replies, **options):
        with self.assertRaises(RouterError) as caught:
            self.ask(*replies, **options)
        self.assertEqual(caught.exception.kind, kind)

    def test_question_schema_and_pictures_go_out_and_one_object_comes_back(self):
        usage, sent = {}, []
        reply = said({"a": "é"}, thinking="Nghĩ", usage={"tokens_in": 12, "cache_hit_tokens": 3, "tokens_out": 4, "la": 1})
        value = self.ask(reply, images=("data:image/png;base64,AA==",), usage=usage, on_turn_sent=lambda: sent.append(1))
        self.assertEqual((value, self.client.last_reasoning_text, sent), ({"a": "é"}, "Nghĩ", [1]))
        self.assertEqual(usage, {"prompt_tokens": 12, "cached_tokens": 3, "completion_tokens": 4})
        ask, = self.provider.asked
        self.assertEqual((ask["model"], ask["effort"], ask["images"]), (OPUS["model"], "high", ["data:image/png;base64,AA=="]))
        self.assertTrue(ask["prompt"].startswith("Phân loại\n") and ask["prompt"].endswith(json.dumps(SCHEMA)))
        self.assertLessEqual(ask["seconds"], 5 - vendor_chat._LEAVE_S)  # it stops before the host does

    def test_a_tool_step_is_read_with_or_without_its_strings(self):
        call = {"name": "get_topic", "arguments": {"id": 7}}
        for said_step, step in (
                ({"calls": [call], "result_json": None}, {"calls": [{"name": "get_topic", "arguments_json": '{"id": 7}'}], "result_json": None}),
                ({"calls": [{"name": "get_topic", "arguments_json": '{"id":7}'}]}, {"calls": [{"name": "get_topic", "arguments_json": '{"id":7}'}], "result_json": None}),
                ({"calls": [], "result_json": {"groups": []}}, {"calls": [], "result_json": '{"groups": []}'}),
                ({"groups": []}, {"calls": [], "result_json": '{"groups": []}'})):
            with self.subTest(said=said_step):
                self.assertEqual(self.ask(said(said_step), schema=_STEP_SCHEMA), step)

    def test_what_went_wrong_is_told_in_the_words_of_the_transport(self):
        for told in ("rate_limited", "auth", "unsupported"):
            self.fails(told, {"error": told})
        self.fails("transient", {"error": "una cosa"})
        self.fails("transient", None)  # the process died
        with self.assertRaises(ValueError):  # not one object: the parsers of the turn treat it as a bad answer
            self.ask({"text": "Tôi không biết"})

    def test_no_socket_means_the_connection_is_not_there(self):
        with vendor_chat.connect("/nonexistent/chat.sock", threading.Event(), None) as (client, _), \
                self.assertRaises(RouterError) as caught:
            client.answer("x", SCHEMA, model=OPUS["model"], effort="high", deadline=time.monotonic() + 5)
        self.assertEqual(caught.exception.kind, "invalid_endpoint")

    def test_leaving_or_running_out_of_time_hangs_up(self):
        cancel = threading.Event()
        threading.Timer(0.2, cancel.set).start()
        started = time.monotonic()
        self.fails("cancelled", "wait", cancel=cancel, seconds=30)
        self.assertTrue(self.provider.left.wait(2))
        self.fails("transient", "wait", seconds=0.4)
        self.assertTrue(self.provider.left.wait(2))
        self.assertLess(time.monotonic() - started, 5)


@linux
class FallbackTests(wiring.Base):
    """Codex is out of quota. The provider chosen for this kind of message answers, and nobody else."""

    def use(self, *replies, codex=(), text=NEON, pictures=NEON, **options):
        self.provider = Provider(self, *replies)
        self.codex = wiring.Binder(*codex)

        def bind(path, **settings):
            return (bind_decide_chat if path == vendor_chat.SOCKET else self.codex)(path, **settings)

        runtime = self.runtime(bind, hosted=True, flash_vision=True, **options)
        runtime.config = replace(runtime.config, model=replace(runtime.config.model, name=models.FLASH))
        self.chosen = dict(primary=text, fallback=pictures)
        self.enterContext(patch("tg_triage.workflow_models.active_limits", side_effect=lambda *_: self.chosen))
        self.enterContext(patch("tg_triage.assistant_extractor.read_key", return_value="synthetic"))
        self.deepseek = self.enterContext(patch("tg_triage.router_transport.deepseek_chat", return_value=wiring.reply()))
        return runtime

    @staticmethod
    def answer(mid=42, **more):
        return said(json.loads(wiring.reply(mid).content), usage={"tokens_in": 100, "tokens_out": 9}, **more)

    def limited(self):
        self.quota.note_limited(self.clock())

    def test_text_goes_to_the_chosen_provider_when_codex_says_it_has_no_quota(self):
        runtime = self.use(self.answer(thinking="Lời chào", auth="login"), codex=[RouterError("rate_limited")])
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        ask, = self.provider.asked
        self.assertEqual((ask["model"], ask["effort"], ask["images"]), (NEON["model"], "medium", []))
        self.assertIn("Batch 42", ask["prompt"])
        row = self.rows()[0]
        self.assertEqual((row["provider"], row["model"], row["effort"], row["tokens_in"]), ("antigravity", NEON["model"], "medium", 100))
        self.assertEqual(row["auth_kind"], "login")
        self.assertEqual(self.rows("classification_model_calls")[-1]["auth_kind"], "login")
        self.deepseek.assert_not_called()

    def test_pictures_go_to_the_provider_chosen_for_pictures(self):
        self.limited()
        runtime = self.use(self.answer(), text=None, pictures=OPUS)
        self.assertEqual(self.decide(runtime, self.job(image=True))[2], "done")
        ask, = self.provider.asked
        self.assertEqual((ask["model"], len(ask["images"])), (OPUS["model"], 1))
        self.assertTrue(ask["images"][0].startswith("data:image/png;base64,"))
        self.assertEqual((self.codex.calls, self.quota.decide_waiting), ([], False))
        self.assertEqual(self.decide(runtime, self.job(43))[2], "infra")  # text was told to wait
        self.assertEqual(len(self.provider.asked), 1)
        self.deepseek.assert_not_called()

    def test_a_provider_that_cannot_answer_means_waiting_and_never_another_provider(self):
        for told in ("rate_limited", "auth", "unsupported", "transient"):
            with self.subTest(told=told):
                self.setUp()
                self.limited()
                runtime, job = self.use({"error": told}), self.job()
                self.assertEqual(self.decide(runtime, job)[2], "infra")
                self.assertEqual((len(self.provider.asked), self.attempt_failures(runtime, job)), (1, 0))
                self.deepseek.assert_not_called()
                self.assertEqual(self.quota.remaining(self.clock()), COOLDOWN_S)  # the quota of Codex is its own

    def test_a_new_choice_does_not_wait_for_the_one_that_ran_out(self):
        self.limited()
        runtime = self.use({"error": "rate_limited"}, self.answer(), self.answer(43))
        self.assertEqual(self.decide(runtime, self.job())[2], "infra")
        self.assertEqual(self.decide(runtime, self.job(43))[2], "infra")
        self.assertEqual(len(self.provider.asked), 1, "a provider without quota is left alone for a while")
        self.chosen = dict(primary=OPUS, fallback=None)
        for mid in (42, 43):  # messages that wait go on in their order
            self.clock.advance(60)
            self.assertEqual(self.decide(runtime, self.job(mid))[2], "done")
        self.assertEqual([ask["model"] for ask in self.provider.asked], [NEON["model"], OPUS["model"], OPUS["model"]])

    def test_only_a_missing_quota_opens_this_way(self):
        for kind in ("transient", "auth", "unsupported"):
            with self.subTest(kind=kind):
                self.setUp()
                runtime = self.use(self.answer(), codex=[RouterError(kind)])
                self.assertEqual(self.decide(runtime, self.job())[2], "infra")
                self.assertEqual(self.provider.asked, [])
        self.setUp()
        runtime = self.use(self.answer(), codex=[wiring.reply()], app=AssistantAppServerConfig(model="app-model", daily_cap=1))
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(self.decide(runtime, self.job(43))[2], "infra")  # the cap of this host is not a quota of Codex
        self.assertEqual(self.provider.asked, [])

    def test_nothing_leaves_without_consent(self):
        self.limited()
        runtime = self.use(self.answer(), consent=False)
        self.assertEqual(self.decide(runtime, self.job())[2], "infra")
        runtime.config = replace(runtime.config, model=replace(runtime.config.model, cloud_consent=True, cloud_image_consent=False))
        self.assertEqual(self.decide(runtime, self.job(43, image=True))[2], "infra")
        self.assertEqual(self.provider.asked, [])


@linux
class FirstTests(FallbackTests):
    """The Owner made a connected provider the first model of the Assistant."""
    CODEX = dict(connection="app_server", model="gpt-6.3-astra", effort="high")

    def use(self, *replies, first=NEON, **options):
        runtime = super().use(*replies, **options)
        runtime.secrets_store = SimpleNamespace(active_assistant_choice=lambda: first)
        return runtime

    def test_it_answers_text_and_pictures_and_codex_is_left_alone(self):
        self.limited()  # Codex has nothing left, and that does not matter here
        runtime = self.use(self.answer(), self.answer(43), text=None, pictures=None)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual(self.decide(runtime, self.job(43, image=True))[2], "done")
        self.assertEqual([(ask["model"], ask["effort"], len(ask["images"])) for ask in self.provider.asked],
                         [(NEON["model"], "medium", 0), (NEON["model"], "medium", 1)])
        self.assertEqual((self.codex.calls, self.quota.decide_waiting), ([], False))
        row = self.rows()[0]
        self.assertEqual((row["provider"], row["model"], row["effort"], row["fallback"]), ("antigravity", NEON["model"], "medium", 0))

    def test_codex_answers_while_it_has_no_quota(self):
        runtime = self.use({"error": "rate_limited"}, self.answer(44), text=self.CODEX, codex=[wiring.reply(), wiring.reply(43)])
        for mid in (42, 43):
            self.assertEqual(self.decide(runtime, self.job(mid))[2], "done")
        self.assertEqual((len(self.provider.asked), [call[0] for call in self.codex.calls]), (1, [self.CODEX["model"]] * 2))
        self.assertEqual(self.codex.binds[0][1]["effort"], "high")
        row = self.rows()[0]
        self.assertEqual((row["provider"], row["model"], row["effort"], row["fallback"]), ("app_server", self.CODEX["model"], "high", 1))
        self.clock.advance(COOLDOWN_S + 1)
        self.assertEqual(self.decide(runtime, self.job(44))[2], "done")
        self.assertEqual(len(self.provider.asked), 2, "it is asked again after its own cooldown")

    def test_another_provider_answers_while_it_has_no_quota(self):
        runtime = self.use({"error": "rate_limited"}, self.answer(), text=OPUS)
        self.assertEqual(self.decide(runtime, self.job())[2], "done")
        self.assertEqual([ask["model"] for ask in self.provider.asked], [NEON["model"], OPUS["model"]])
        self.assertEqual((self.rows()[0]["provider"], self.rows()[0]["effort"]), ("claude", "high"))

    def test_waiting_for_it_never_holds_code_repro_back(self):
        for told in ("rate_limited", "auth", "transient"):
            with self.subTest(told=told):
                self.setUp()
                runtime = self.use({"error": told}, text=None if told == "rate_limited" else OPUS)
                self.assertEqual(self.decide(runtime, self.job())[2], "infra")
                self.assertEqual((len(self.provider.asked), self.quota.decide_waiting, self.quota.blocked(self.clock())), (1, False, False))

    def test_codex_never_helps_codex(self):
        runtime = self.use(self.answer(), first=self.CODEX, text=dict(self.CODEX, model="gpt-6-luna"), codex=[RouterError("rate_limited")])
        self.assertEqual(self.decide(runtime, self.job())[2], "infra")
        self.assertEqual((len(self.codex.calls), self.provider.asked), (1, []))


# What the first model does is told above; these are about Codex being it.
for _name in [name for name in dir(FallbackTests) if name.startswith("test_") and name not in vars(FirstTests)]:
    setattr(FirstTests, _name, None)


@linux
class CheckTests(wiring.Base):
    """"Kiểm tra khả dụng": made-up text and pictures through the same socket and the same adapter."""

    def check(self, *replies, pictures=False, choice=OPUS):
        provider = self.provider = Provider(self, *replies)
        config = replace(self.settings, model=replace(self.settings.model, cloud_consent=True, cloud_image_consent=True))
        with patch.object(smoke, "catalog", return_value=({OPUS["model"]: ["low", "high"]}, "v")):
            return smoke.vendor_probe(choice, config, pictures=pictures), provider.asked

    @staticmethod
    def good(ask, colors=None):
        if "Which colour" in ask["prompt"]:
            return said(dict(zip(("first", "second"), colors or map(CheckTests.color, ask["images"]))))
        if "source_ids [1]" in ask["prompt"]:
            return said({"groups": [{"message_ids": [1], "facts": {"intent": {"value": "chat", "source_ids": [1]}}}]})
        return said(decision())

    @staticmethod
    def color(url):
        return next(name for name in smoke._COLORS if smoke._picture(name) == url)

    def test_a_provider_that_answers_like_a_turn_passes(self):
        self.assertEqual(self.check(self.good)[0], None)
        self.assertFalse(any(ask["images"] for ask in self.provider.asked))
        failure, asked = self.check(self.good, pictures=True)
        self.assertEqual((failure, [len(ask["images"]) for ask in asked if ask["images"]]), (None, [2]))
        self.assertTrue(all((ask["model"], ask["effort"]) == (OPUS["model"], "high") for ask in asked))

    def test_a_model_that_guesses_the_pictures_does_not_pass(self):
        blind = lambda ask: self.good(ask, list(map(self.color, ask["images"]))[::-1])  # noqa: E731
        self.assertEqual(self.check(blind, pictures=True)[0], "picture_not_seen")

    def test_failures_keep_their_reason(self):
        for told, failure in (("rate_limited", "rate_limited"), ("auth", "auth"), ("unsupported", "model_refused"), ("transient", "network")):
            self.assertEqual(self.check({"error": told})[0], failure)
        self.assertEqual(self.check(said({"groups": "không"}))[0], "contract_mismatch")

    def test_what_is_not_offered_is_not_asked(self):
        for choice in (dict(OPUS, effort="medium"), dict(OPUS, model="claude:khac"), NEON):
            self.assertEqual(self.check(self.good, choice=choice), ("model_refused", []))


class UnitTests(unittest.TestCase):
    def test_only_the_bot_and_secretd_may_ask_and_the_answer_reads_no_state(self):
        door, room = settings("tg-vendor-chat.socket"), settings("tg-vendor-chat@.service")
        self.assertEqual(door["ListenStream"], vendor_chat.SOCKET)
        self.assertEqual((door["SocketUser"], door["SocketGroup"], door["SocketMode"], door["Accept"]), ("root", "tgcodex", "0660", "yes"))
        self.assertIn("tgcodex", settings("tg-triage.service.d/codex-app.conf")["SupplementaryGroups"].split())
        self.assertEqual((room["User"], room["StandardInput"], room["ProtectSystem"]), ("tglistener", "socket", "strict"))
        self.assertEqual(room["ReadWritePaths"], room["Environment"].split("MICROBIG_DATA=")[1])
        for hidden in ("/etc/tg-triage", "/etc/agentfleet", "/var/lib/agentfleet", "/var/lib/tg-triage-codex", "/var/lib/microbig-delivery"):
            self.assertIn("-" + hidden, room["InaccessiblePaths"].split())
        self.assertGreater(int(room["RuntimeMaxSec"]), vendor_chat.LINK_S)
        self.assertGreaterEqual(int(door["MaxConnections"]), 3 + 1)  # a check asks three questions while the bot asks one

    def test_what_a_crash_leaves_is_taken_away(self):
        lines = (SYSTEMD / "microbig-tmpfiles.conf").read_text(encoding="utf-8").splitlines()
        folder = settings("tg-vendor-chat@.service")["ReadWritePaths"]
        self.assertIn(f"d {folder} 0700 tglistener tglistener -", lines)
        self.assertTrue(any(line.startswith(f"e {folder}/work/* ") for line in lines))

    def test_both_units_are_in_the_package_and_installed_together(self):
        root = Path(__file__).resolve().parents[2]
        build_wheel = root / "deploy/build_wheel.py"
        if build_wheel.is_file():
            package = build_wheel.read_text(encoding="utf-8")
            for name in ("tg-vendor-chat.socket", "tg-vendor-chat@.service"):
                self.assertIn(f"systemd/{name}", package)
        else:
            # Inside a built deploy stage, deploy/build_wheel.py is not staged; verify both units are present.
            for name in ("tg-vendor-chat.socket", "tg-vendor-chat@.service"):
                self.assertTrue((root / f"systemd/{name}").is_file(), name)
        installer = (root / "listener/gd2-native/install-microbig.sh").read_text(encoding="utf-8")
        self.assertIn("tg-vendor-chat{.socket,@.service}", installer)
        self.assertEqual(sum("systemctl" in line and "tg-vendor-chat.socket" in line for line in installer.splitlines()), 2)

    def test_the_cost_page_never_calls_a_provider_free_because_of_a_name(self):
        for provider, model, mode in (("openrouter", "openrouter:qwen/qwen3-coder", "unclassified"),
                                      ("groq", "groq:llama-4", "unclassified"),
                                      ("antigravity", "antigravity:gemini-4-neon", "oauth_equivalent"),
                                      ("ollama", "qwen3:8b", "local"), (None, "qwen3:8b", "local")):
            estimate = pricing_catalog.estimate_cost(provider, model, 1000, 100)
            self.assertEqual(estimate["billing_mode"], mode, model)
            self.assertEqual(estimate["cost_usd"], 0 if mode == "local" else None, model)


if __name__ == "__main__":
    unittest.main()
