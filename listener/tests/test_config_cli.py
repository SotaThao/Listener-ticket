import contextlib
import io
import json
import os
import tempfile
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from tg_triage.__main__ import main
from tg_triage import secrets_store
from tg_triage.code_sync_status import DEFAULT_STATUS
from tg_triage.code_tools import ALLOWED_REFS, GITHUB_REPOS, TARGETS
from tg_triage import codex_app_relay, codex_app_server
from tg_triage.codex_model import CODEX_MODEL_NAME
from tg_triage import config as config_module
from tg_triage.config import ConfigError, load_config
from tg_triage.models import Decision
from tg_triage.rules_pending_store import RulesPendingStore
from tg_triage.store import Store
from tests.helpers import (EXAMPLE, FAKE_HASH, FAKE_ROUTER_KEY, FAKE_SECRET_TOKEN, FAKE_TG_SECRETS,
                           FAKE_TOKEN, classification, config, load_with_test_secrets,
                           message, write_test_config)
from tests.test_rules_creation_store import finish_intent_fixture, park_fixture, posting_fixture


class ConfigTests(unittest.TestCase):
    def load_text(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = write_test_config(Path(directory) / "config.toml", text)
            return load_config(path, {})

    def test_example_defaults_load_without_github_credentials(self):
        value = load_with_test_secrets(EXAMPLE)
        self.assertEqual(value.mode, "dry-run")
        self.assertEqual(value.gh_token, "")
        self.assertEqual(value.telegram.chat_ids, (-1001234567890,))
        self.assertEqual(value.ollama.model, "qwen3.5:9b")

    def test_missing_and_invalid_required_environment(self):
        for values, field in (({}, "tg-api-id"), ({"tg-api-id": "123"}, "tg-api-hash"),
                              ({**FAKE_TG_SECRETS, "tg-api-id": "0"}, "tg-api-id"),
                              ({**FAKE_TG_SECRETS, "tg-api-id": "no"}, "tg-api-id"),
                              ({**FAKE_TG_SECRETS, "tg-api-hash": "fake"}, "tg-api-hash")):
            with self.subTest(field=field), self.assertRaisesRegex(ConfigError, field):
                load_with_test_secrets(EXAMPLE, credentials=values)

    def test_live_requires_token_and_repository(self):
        for values, field in ((FAKE_TG_SECRETS, "gh-token"),
                              ({**FAKE_TG_SECRETS, "gh-token": FAKE_SECRET_TOKEN}, "GH_REPO")):
            with self.assertRaisesRegex(ConfigError, field):
                load_with_test_secrets(EXAMPLE, {"TG_TRIAGE_MODE": "live"}, credentials=values)

    def test_bad_repository_formats_are_rejected_without_echo(self):
        for repo in ("owner", "owner/repo/extra", "https://github.com/owner/repo", "owner/repo?token=ghp_TEST", "owner/repo\n"):
            with self.assertRaises(ConfigError) as error:
                load_with_test_secrets(EXAMPLE, {"TG_TRIAGE_MODE": "live", "GH_REPO": repo},
                                       credentials={**FAKE_TG_SECRETS, "gh-token": FAKE_SECRET_TOKEN})
            self.assertEqual(str(error.exception), "GH_REPO: expected owner/repo")

    def test_mode_override_and_invalid_override(self):
        env = {"TG_TRIAGE_MODE": "live", "GH_REPO": "sandbox/triage"}
        values = {**FAKE_TG_SECRETS, "gh-token": FAKE_SECRET_TOKEN}
        self.assertEqual(load_with_test_secrets(EXAMPLE, env, credentials=values).mode, "live")
        with self.assertRaisesRegex(ConfigError, "mode"):
            load_with_test_secrets(EXAMPLE, {"TG_TRIAGE_MODE": "other"})

    def test_empty_chats_and_invalid_numeric_settings(self):
        source = EXAMPLE.read_text(encoding="utf-8")
        changes = (("[-1001234567890]", "[]"), ("[-1001234567890]", "[true]"),
                   ("[-1001234567890]", "[123]"), ("timeout_seconds = 600", "timeout_seconds = 0"),
                   ("confidence_threshold = 0.7", "confidence_threshold = 1.1"),
                   ("confidence_threshold = 0.7", "confidence_threshold = nan"),
                   ("max_issues_per_hour = 20", "max_issues_per_hour = true"),
                   ("port = 443", "port = 70000"), ("min_text_length = 8", "min_text_length = -1"))
        for original, changed in changes:
            with self.subTest(changed=changed):
                with self.assertRaises(ConfigError):
                    self.load_text(source.replace(original, changed))

    def test_bad_toml_and_missing_tables_do_not_echo_input(self):
        for text in ('mode = "ghp_TEST"\ninvalid = [', 'mode = "dry-run"'):
            with self.assertRaises(ConfigError) as error:
                self.load_text(text)
            self.assertNotIn(FAKE_TOKEN, str(error.exception))

    def test_url_rejects_credentials_and_fragments(self):
        source = EXAMPLE.read_text(encoding="utf-8")
        for url in ("file:///tmp/data", "http://user:ghp_TEST@localhost", "http://localhost/#ghp_TEST"):
            with self.assertRaisesRegex(ConfigError, "ollama.url"):
                self.load_text(source.replace("http://127.0.0.1:11434", url))

    def test_credentials_hidden_in_repr_and_redacted_dictionary(self):
        value = load_with_test_secrets(EXAMPLE, credentials={**FAKE_TG_SECRETS, "gh-token": FAKE_SECRET_TOKEN})
        output = repr(value) + json.dumps(value.redacted())
        self.assertNotIn(FAKE_HASH, output)
        self.assertNotIn(FAKE_SECRET_TOKEN, output)
        self.assertEqual(value.redacted()["api_hash"], {"length": 32})

    def test_code_repro_defaults_and_o12_keys(self):
        c=load_with_test_secrets(EXAMPLE).code_repro
        self.assertFalse(c.enabled)
        self.assertFalse(c.board.enabled)
        self.assertEqual((DEFAULT_STATUS,16,2,16384),(c.sync_status,c.sync_stale_after_h,c.max_crash_attempts,c.evidence_max_bytes))
        self.assertEqual(TARGETS,tuple(repo.name for repo in c.repos))
        self.assertEqual(GITHUB_REPOS,{repo.name:repo.github for repo in c.repos})
        self.assertEqual(ALLOWED_REFS,{repo.name:repo.ref for repo in c.repos})
        with self.assertRaises(FrozenInstanceError):
            c.board.enabled=True
        value=self.load_text(EXAMPLE.read_text(encoding='utf8') + """
[code_repro]
enabled = true
sync_status = "/var/lib/fixture/status.json"
sync_stale_after_h = 8
catalog_path = "/var/lib/fixture/catalog.json"
catalog_sha256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
models = ["cx/gpt-6.1-sol", "ag/gemini-3.8-flash-medium"]
model_call_timeout_s = 100
tool_call_timeout_s = 10
stall_rounds = 3
evidence_max_bytes = 8192
[code_repro.repos.be]
path = "/var/lib/fixture/be"
[code_repro.board]
enabled = true
owner = "vlink-group"
owner_type = "organization"
number = 51
field = "State"
todo = "Todo"
define = "Define"
""")
        c=value.code_repro
        self.assertTrue(c.enabled)
        self.assertEqual(("/var/lib/fixture/status.json",8,100,10,3,8192),
                         (c.sync_status,c.sync_stale_after_h,c.model_call_timeout_s,c.tool_call_timeout_s,c.stall_rounds,c.evidence_max_bytes))
        self.assertEqual("cx/gpt-6.1-sol",c.models[0])
        self.assertEqual("propose",value.assistant.authority)
        self.assertEqual(("organization",51,"State"),(c.board.owner_type,c.board.number,c.board.field))
        self.assertEqual("/var/lib/fixture/be",value.redacted()["code_repro"]["repos"]["be"]["path"])

    def test_code_repro_rejects_unknown_or_invalid_config(self):
        source=EXAMPLE.read_text(encoding='utf8')
        bad=[
            ('code_repro','enabled = 1'), ('code_repro','sync_stale_after_h = 0'),
            ('code_repro','sync_socket = "/tmp/old.socket"'), ('code_repro','sync_timeout_s = 30'),
            ('code_repro','max_crash_attempts = 3'), ('code_repro','max_crash_attempts = true'),
            ('code_repro','catalog_sha256 = "private-not-a-digest"'), ('code_repro','models = ["wrong"]'),
            ('code_repro','model_call_timeout_s = inf'), ('code_repro','tool_call_timeout_s = 0'),
            ('code_repro','evidence_max_bytes = 16385'), ('code_repro','stall_rounds = 0'),
            ('code_repro','sync_status = "relative"'), ('code_repro','repos = 5'),
            ('code_repro.repos.private','path = "/path"'), ('code_repro.repos.be','path = "relative"'),
            ('code_repro.repos.be','github = "unlisted/example"'),
            ('code_repro.repos.fe_app','ref = "refs/remotes/origin/master"'),
            ('code_repro.repos.fe_webapp','unknown = "private"'), ('code_repro.board','owner_type = "team"'),
            ('code_repro.board','number = 0'), ('code_repro.board','field = " "'),
            ('code_repro.board','todo = ""'), ('code_repro.board','define = ""'),
            ('code_repro.board','unknown = "private"'),
        ]
        for section,change in bad:
            with self.subTest(section=section,change=change), self.assertRaises(ConfigError) as caught:
                self.load_text(source+f'\n[{section}]\n{change}\n')
            self.assertNotIn("private",str(caught.exception))

    def test_code_repro_transport_defaults_to_router_with_contract_app_server_defaults(self):
        for c in (load_with_test_secrets(EXAMPLE).code_repro,
                  self.load_text(EXAMPLE.read_text(encoding='utf8') + '\n[code_repro]\nenabled = true\n').code_repro):
            self.assertEqual("router", c.transport)
            self.assertEqual(("/run/tg-triage-codex-app/app.sock", "/var/lib/tg-triage-codex-workspace", "", 135, 8, 2),
                             (c.app_server.socket, c.app_server.workspace, c.app_server.model,
                              c.app_server.case_timeout_s, c.app_server.max_turns, c.app_server.max_images))
        self.assertEqual(("cx/gpt-6.1-sol", "ag/gemini-3.8-flash-medium"),
                         load_with_test_secrets(EXAMPLE).code_repro.models)

    def test_code_repro_app_server_accepts_valid_keys_and_shows_them_without_secrets(self):
        value = self.load_text(EXAMPLE.read_text(encoding='utf8') + """
[code_repro]
enabled = true
transport = "app_server"
[code_repro.app_server]
socket = "/run/fixture/app.sock"
workspace = "/var/lib/fixture-workspace"
model = "fixture-model-1"
case_timeout_s = 110.5
max_turns = 12
max_images = 0
""")
        c = value.code_repro
        self.assertEqual(("app_server", "/run/fixture/app.sock", "/var/lib/fixture-workspace", "fixture-model-1",
                          110.5, 12, 0),
                         (c.transport, c.app_server.socket, c.app_server.workspace, c.app_server.model,
                          c.app_server.case_timeout_s, c.app_server.max_turns, c.app_server.max_images))
        shown = value.redacted()["code_repro"]
        self.assertEqual("app_server", shown["transport"])
        self.assertEqual({"socket": "/run/fixture/app.sock", "workspace": "/var/lib/fixture-workspace",
                          "model": "fixture-model-1", "models": ("fixture-model-1",),
                          "effort": None, "efforts": (),
                          "case_timeout_s": 110.5, "max_turns": 12, "max_images": 0},
                         shown["app_server"])
        # The model of the router path keeps its own two-model validator.
        self.assertEqual(("cx/gpt-6.1-sol", "ag/gemini-3.8-flash-medium"), c.models)
        edge = self.load_text(EXAMPLE.read_text(encoding='utf8') + """
[code_repro]
transport = "app_server"
[code_repro.app_server]
model = "fixture-model-1"
case_timeout_s = 900
max_turns = 3
max_images = 4
""").code_repro.app_server
        self.assertEqual((900, 3, 4), (edge.case_timeout_s, edge.max_turns, edge.max_images))

    def test_code_repro_app_server_rejects_invalid_values_without_echo(self):
        source = EXAMPLE.read_text(encoding='utf8')
        ok_model = 'model = "fixture-model-1"\n'
        bad = [
            ('transport = "private"', "", "code_repro.transport"),
            ('transport = "App_Server"', "", "code_repro.transport"),
            ('transport = ""', "", "code_repro.transport"),
            ('transport = 1', "", "code_repro.transport"),
            ('transport = "app_server"', "", "code_repro.app_server.model"),
            ('transport = "app_server"', 'model = ""\n', "code_repro.app_server.model"),
            ('transport = "app_server"', 'model = "   "\n', "code_repro.app_server.model"),
            ('transport = "router"', 'model = "private model"\n', "code_repro.app_server.model"),
            ('transport = "app_server"', 'model = "private\\tmodel"\n', "code_repro.app_server"),
            ('transport = "app_server"', 'model = 5\n', "code_repro.app_server.model"),
            ('transport = "app_server"', 'model = "openai/gpt-x"\n', "code_repro.app_server.model"),
            ('transport = "router"', 'model = "openai/gpt-x"\n', "code_repro.app_server.model"),
            ('transport = "app_server"', 'model = "' + "a" * 129 + '"\n', "code_repro.app_server.model"),
            ('transport = "app_server"', 'model = "gpt 5"\n', "code_repro.app_server.model"),
            ('transport = "app_server"', 'model = " gpt-5"\n', "code_repro.app_server.model"),
            ('transport = "app_server"', 'model = "gpt-5 "\n', "code_repro.app_server.model"),
            ('transport = "app_server"', 'model = "gpt-5\\u00e9"\n', "code_repro.app_server.model"),
            ('transport = "app_server"', ok_model + 'socket = "relative/app.sock"\n', "code_repro.app_server.socket"),
            ('transport = "app_server"', ok_model + 'socket = ""\n', "code_repro.app_server.socket"),
            ('transport = "app_server"', ok_model + 'socket = "C:\\\\private\\\\app.sock"\n', "code_repro.app_server.socket"),
            ('transport = "app_server"', ok_model + 'workspace = "private/workspace"\n', "code_repro.app_server.workspace"),
            ('transport = "app_server"', ok_model + 'workspace = 7\n', "code_repro.app_server.workspace"),
            ('transport = "app_server"', ok_model + 'case_timeout_s = 10\n', "code_repro.app_server.case_timeout_s"),
            ('transport = "app_server"', ok_model + 'case_timeout_s = 90\n', "code_repro.app_server.case_timeout_s"),
            ('transport = "app_server"', ok_model + 'case_timeout_s = 110\n', "code_repro.app_server.case_timeout_s"),
            ('transport = "app_server"', ok_model + 'case_timeout_s = 109.9\n', "code_repro.app_server.case_timeout_s"),
            ('transport = "app_server"', ok_model + 'case_timeout_s = 900.5\n', "code_repro.app_server.case_timeout_s"),
            ('transport = "app_server"', ok_model + 'case_timeout_s = 901\n', "code_repro.app_server.case_timeout_s"),
            ('transport = "app_server"', ok_model + 'case_timeout_s = inf\n', "code_repro.app_server.case_timeout_s"),
            ('transport = "app_server"', ok_model + 'case_timeout_s = true\n', "code_repro.app_server.case_timeout_s"),
            ('transport = "app_server"', ok_model + 'case_timeout_s = "135"\n', "code_repro.app_server.case_timeout_s"),
            ('transport = "app_server"', ok_model + 'max_turns = 2\n', "code_repro.app_server.max_turns"),
            ('transport = "app_server"', ok_model + 'max_turns = 17\n', "code_repro.app_server.max_turns"),
            ('transport = "app_server"', ok_model + 'max_turns = 8.0\n', "code_repro.app_server.max_turns"),
            ('transport = "app_server"', ok_model + 'max_turns = true\n', "code_repro.app_server.max_turns"),
            ('transport = "app_server"', ok_model + 'max_images = -1\n', "code_repro.app_server.max_images"),
            ('transport = "app_server"', ok_model + 'max_images = 5\n', "code_repro.app_server.max_images"),
            ('transport = "app_server"', ok_model + 'max_images = false\n', "code_repro.app_server.max_images"),
            ('transport = "app_server"', ok_model + 'private_key = "private"\n', "code_repro.app_server"),
            ('transport = "app_server"', ok_model + 'transport = "private"\n', "code_repro.app_server"),
        ]
        for transport, body, field in bad:
            with self.subTest(transport=transport, body=body):
                with self.assertRaises(ConfigError) as caught:
                    self.load_text(source + f'\n[code_repro]\n{transport}\n[code_repro.app_server]\n{body}')
                self.assertTrue(str(caught.exception).startswith(field), str(caught.exception))
                self.assertNotIn("private", str(caught.exception))
        with self.assertRaises(ConfigError) as caught:
            self.load_text(source + '\n[code_repro]\napp_server = 5\n')
        self.assertIn("app_server: expected TOML table", str(caught.exception))

    def app_server_with(self, body, transport="app_server"):
        text = EXAMPLE.read_text(encoding='utf8') + f'\n[code_repro]\ntransport = "{transport}"\n[code_repro.app_server]\n{body}'
        return self.load_text(text).code_repro.app_server

    def test_app_server_models_default_to_the_configured_model(self):
        app = self.app_server_with('model = "fixture-model-1"\n')
        self.assertEqual(("fixture-model-1",), app.models)

    def test_app_server_models_accept_eight_distinct_ids_in_order(self):
        models = tuple(f"fixture-model-{index}" for index in range(8))
        app = self.app_server_with(f'model = "fixture-model-1"\nmodels = {json.dumps(models)}\n')
        self.assertEqual(models, app.models)

    def test_app_server_models_reject_invalid_lists_without_echo(self):
        for value in (
            '"private-id"', "[]", '["default", "default"]', '["default", "private/id"]',
            '["default", 5]', '["private-id"]',
            json.dumps(["default", *(f"private-{index}" for index in range(8))]),
        ):
            with self.subTest(value=value), self.assertRaises(ConfigError) as caught:
                self.app_server_with(f'model = "default"\nmodels = {value}\n')
            self.assertTrue(str(caught.exception).startswith("code_repro.app_server.models:"))
            self.assertNotIn("private", str(caught.exception))

    def test_app_server_effort_defaults_and_allowed_order(self):
        for body, expected in (
            ("", (None, ())),
            ('effort = "medium"\n', ("medium", ("medium",))),
            ('efforts = ["high", "low", "medium"]\n', (None, ("high", "low", "medium"))),
            ('effort = "high"\nefforts = ["low", "high"]\n', ("high", ("low", "high"))),
        ):
            with self.subTest(body=body):
                app = self.app_server_with('model = "fixture-model-1"\n' + body)
                self.assertEqual(expected, (app.effort, app.efforts))

    def test_app_server_effort_rejects_invalid_config_without_echo(self):
        for body, field in (
            ('effort = "private-effort"\n', "effort"),
            ('effort = ""\n', "effort"),
            ('effort = "HIGH"\n', "effort"),
            ('effort = 5\n', "effort"),
            ('efforts = []\n', "efforts"),
            ('efforts = "low"\n', "efforts"),
            ('efforts = ["low", "low"]\n', "efforts"),
            ('efforts = ["low", 5]\n', "efforts"),
            ('efforts = ["private-effort"]\n', "efforts"),
            ('efforts = ["low", "medium", "high", "low"]\n', "efforts"),
            ('effort = "medium"\nefforts = ["high"]\n', "efforts"),
        ):
            with self.subTest(body=body):
                with self.assertRaises(ConfigError) as caught:
                    self.app_server_with('model = "fixture-model-1"\n' + body)
                self.assertTrue(str(caught.exception).startswith(f"code_repro.app_server.{field}:"))
                self.assertNotIn("private-effort", str(caught.exception))

    def test_reload_returns_choice_config_and_keeps_model_wrapper(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "listener.toml"
            path.write_text('[code_repro.app_server]\nmodel = "fixture-model-1"\neffort = "high"\n',
                            encoding="utf-8")
            models = ("fixture-model-1", ("fixture-model-1",))
            self.assertEqual((*models, "high", ("high",)), config_module.load_repro_app_server_choice_config(path))
            self.assertEqual(models, config_module.load_repro_app_server_models(path))

    def test_case_timeout_must_outlast_two_turns_and_stay_within_the_ceiling(self):
        ok_model = 'model = "fixture-model-1"\n'
        self.assertEqual(110, 2 * codex_app_server._TURN_TIMEOUT_S)
        self.assertEqual(codex_app_server._TURN_TIMEOUT_S, config_module.APP_SERVER_TURN_BUDGET_S)
        self.assertEqual((110, 900), (config_module.MIN_CASE_TIMEOUT_S, config_module.MAX_CASE_TIMEOUT_S))
        for value in ("110", "110.0", "109.999", "100", "10", "0", "-5", "901", "900.5"):
            with self.subTest(rejected=value), self.assertRaises(ConfigError) as caught:
                self.app_server_with(ok_model + f"case_timeout_s = {value}\n")
            self.assertTrue(str(caught.exception).startswith("code_repro.app_server.case_timeout_s"))
        for value, expected in (("110.5", 110.5), ("111", 111), ("135", 135), ("900", 900)):
            with self.subTest(accepted=value):
                self.assertEqual(expected, self.app_server_with(ok_model + f"case_timeout_s = {value}\n").case_timeout_s)
        self.assertGreater(config_module.CodeReproAppServerConfig().case_timeout_s, config_module.MIN_CASE_TIMEOUT_S)

    def test_config_and_adapter_share_the_relays_model_rule(self):
        self.assertIs(config_module.MODEL_RE, codex_app_relay.MODEL_RE)
        self.assertIs(codex_app_server.MODEL_RE, codex_app_relay.MODEL_RE)
        self.assertEqual(r"[A-Za-z0-9._:-]{1,128}", codex_app_relay.MODEL_PATTERN)
        refused = ("openai/gpt-x", "a" * 129, "gpt 5", "gpt-5 ", " gpt-5", "gpt-5\u00e9", "a;b", "../x")
        accepted = ("gpt-5.5", "gpt-5.5-codex", "o3:high", "Model_1.2", "a" * 128, "x")
        for model in refused:
            with self.subTest(refused=model):
                self.assertIsNone(codex_app_relay.MODEL_RE.fullmatch(model))
                with self.assertRaises(ConfigError) as caught:
                    self.app_server_with(f'model = "{model}"\n')
                self.assertTrue(str(caught.exception).startswith("code_repro.app_server.model"))
                self.assertNotIn(model, str(caught.exception))
        for model in accepted:
            with self.subTest(accepted=model):
                self.assertEqual(model, self.app_server_with(f'model = "{model}"\n').model)
                # Whatever config accepts, the relay's own check accepts too.
                self.assertIsNotNone(codex_app_relay.MODEL_RE.fullmatch(model))

    def test_router_transport_keeps_an_empty_app_server_model(self):
        for body in ("", 'model = ""\n'):
            with self.subTest(body=body):
                app = self.app_server_with(body, transport="router")
                self.assertEqual(("", ("",)), (app.model, app.models))
        app = self.app_server_with('models = ["fixture-model-1"]\n', transport="router")
        self.assertEqual(("", ("fixture-model-1",)), (app.model, app.models))

    def test_app_server_transport_does_not_need_router_key_when_assistant_is_off(self):
        value = self.load_text(EXAMPLE.read_text(encoding='utf8') + """
[code_repro]
enabled = true
transport = "app_server"
[code_repro.app_server]
model = "fixture-model-1"
""")
        self.assertNotIn("router-key", value.required_secrets)
        self.assertIsNone(value.assistant.router_key)

    def test_codex_auth_is_required_only_for_the_app_server_transport(self):
        source = EXAMPLE.read_text(encoding="utf8")
        app_server = self.load_text(source + """
[code_repro]
enabled = true
transport = "app_server"
[code_repro.app_server]
model = "fixture-model-1"
""")
        router = self.load_text(source + '\n[code_repro]\nenabled = true\ntransport = "router"\n')
        self.assertIn("codex-auth", app_server.required_secrets)
        self.assertNotIn("codex-auth", router.required_secrets)
        self.assertNotIn("codex-auth", self.load_text(source).required_secrets)

    def test_optional_router_key_only_read_for_enabled_repro_and_safe_fallback(self):
        source=EXAMPLE.read_text(encoding='utf8')
        for enabled,key in ((False,FAKE_ROUTER_KEY),(True,FAKE_ROUTER_KEY),(True,None),(True,b'\x00bad')):
            with self.subTest(enabled=enabled,key_ok=key==FAKE_ROUTER_KEY), tempfile.TemporaryDirectory() as directory:
                credentials=dict(FAKE_TG_SECRETS)
                if key is not None:
                    credentials["router-key"]=key
                path=write_test_config(Path(directory)/"fixture.toml",
                    source+f'\n[code_repro]\nenabled = {str(enabled).lower()}\n',credentials=credentials)
                with patch.object(secrets_store.SecretsStore,"read",autospec=True,side_effect=secrets_store.SecretsStore.read) as read:
                    value=load_config(path,{})
                self.assertEqual(enabled,any(call.args[1]=="router-key" for call in read.call_args_list))
                self.assertEqual(FAKE_ROUTER_KEY if enabled and key==FAKE_ROUTER_KEY else None,value.assistant.router_key)
                self.assertNotIn(FAKE_ROUTER_KEY,repr(value)+json.dumps(value.redacted()))


class CLITests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("tg_triage.__main__.validate_data_directories"))
        self.enterContext(patch("tg_triage.__main__.ProcessLock", return_value=contextlib.nullcontext()))

    def test_check_config_never_prints_credentials(self):
        output, errors = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            path = write_test_config(Path(directory) / "config.toml", EXAMPLE.read_text(encoding="utf-8"),
                                     credentials={**FAKE_TG_SECRETS, "gh-token": FAKE_SECRET_TOKEN})
            with patch.dict(os.environ, {}, clear=True), contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                code = main(["check-config", "--config", str(path)])
        self.assertEqual(code, 0)
        self.assertNotIn(FAKE_HASH, output.getvalue() + errors.getvalue())
        self.assertNotIn(FAKE_SECRET_TOKEN, output.getvalue() + errors.getvalue())
        self.assertEqual(json.loads(output.getvalue())["api_hash"], {"length": 32})
        self.assertNotIn("key_file", json.loads(output.getvalue())["model"])

    SOCKET = "/run/fixture/app.sock"

    def run_check_config(self, extra, *, af_unix=True, create_socket=True, stored_model=None):
        output, errors = io.StringIO(), io.StringIO()
        real_exists = os.path.exists
        real_read = secrets_store.SecretsStore.read

        def exists(path):
            return create_socket if path == self.SOCKET else real_exists(path)

        def read(store, name, *args, **kwargs):
            if name == CODEX_MODEL_NAME and stored_model is not None:
                return stored_model
            return real_read(store, name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as directory:
            text = EXAMPLE.read_text(encoding="utf-8") + extra
            path = write_test_config(Path(directory) / "config.toml", text,
                                     credentials={**FAKE_TG_SECRETS, "router-key": FAKE_ROUTER_KEY})
            fake_socket = SimpleNamespace(AF_UNIX=1) if af_unix else SimpleNamespace()
            with patch.dict(os.environ, {}, clear=True), patch("tg_triage.__main__.socket", fake_socket), \
                    patch("os.path.exists", side_effect=exists), \
                    patch.object(secrets_store.SecretsStore, "read", read), \
                    contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                code = main(["check-config", "--config", str(path)])
        return code, output.getvalue(), errors.getvalue()

    APP_SERVER = """
[code_repro]
enabled = {enabled}
transport = "app_server"
[code_repro.app_server]
socket = "/run/fixture/app.sock"
model = "fixture-model-1"
"""

    def test_check_config_reports_app_server_transport_and_socket(self):
        code, out, err = self.run_check_config(self.APP_SERVER.format(enabled="true"))
        self.assertEqual((0, ""), (code, err))
        shown = json.loads(out)["code_repro"]
        self.assertEqual("app_server", shown["transport"])
        self.assertEqual((self.SOCKET, True, True), (shown["app_server"]["socket"], shown["app_server"]["socket_exists"],
                                              shown["app_server"]["af_unix"]))
        app = shown["app_server"]
        self.assertEqual((["fixture-model-1"], "fixture-model-1", "config", "none"),
                         (app["models"], app["effective_model"], app["model_source"], app["model_override_state"]))
        self.assertEqual((None, "model_default"), (app["effective_effort"], app["effort_source"]))
        self.assertNotIn(FAKE_ROUTER_KEY, out + err)
        self.assertNotIn(FAKE_HASH, out + err)

    def test_check_config_reports_a_valid_choice_and_warns_on_an_invalid_choice(self):
        models = ["fixture-model-1", "fixture-model-2"]
        extra = self.APP_SERVER.format(enabled="true") + f"models = {json.dumps(models)}\n"
        for stored, effective, source, state, warning in (
            ("fixture-model-2\n", "fixture-model-2", "admin", "ok", ""),
            ("private/id\n", "fixture-model-1", "config", "bad_format",
             "WARNING: code_repro.app_server model override bad_format; using default\n"),
        ):
            with self.subTest(state=state):
                code, out, err = self.run_check_config(extra, stored_model=stored)
                self.assertEqual((0, warning), (code, err))
                app = json.loads(out)["code_repro"]["app_server"]
                self.assertEqual((models, effective, source, state),
                                 (app["models"], app["effective_model"], app["model_source"],
                                  app["model_override_state"]))
                self.assertNotIn("private/id", out + err)

    def test_check_config_reports_effort_and_warns_when_it_is_removed(self):
        extra = self.APP_SERVER.format(enabled="true") + (
            'models = ["fixture-model-1", "fixture-model-2"]\n'
            'effort = "low"\nefforts = ["low", "medium"]\n'
        )
        for stored, expected in (
            ("fixture-model-2\n", ("fixture-model-2", "low", "config", "ok")),
            ("fixture-model-2 medium\n", ("fixture-model-2", "medium", "admin", "ok")),
            ("fixture-model-2 high\n", ("fixture-model-1", "low", "config", "effort_not_allowed")),
        ):
            with self.subTest(stored=stored):
                code, out, err = self.run_check_config(extra, stored_model=stored)
                warning = ("WARNING: code_repro.app_server model override effort_not_allowed; using default\n"
                           if expected[-1] == "effort_not_allowed" else "")
                self.assertEqual((0, warning), (code, err))
                app = json.loads(out)["code_repro"]["app_server"]
                self.assertEqual(expected, (app["effective_model"], app["effective_effort"],
                                            app["effort_source"], app["model_override_state"]))

    def test_check_config_fails_when_enabled_app_server_has_no_socket(self):
        code, out, err = self.run_check_config(self.APP_SERVER.format(enabled="true"), create_socket=False)
        self.assertEqual(2, code)
        self.assertIn("code_repro.app_server.socket", err)
        self.assertIn(self.SOCKET, err)
        self.assertFalse(json.loads(out)["code_repro"]["app_server"]["socket_exists"])
        self.assertNotIn(FAKE_ROUTER_KEY, out + err)

    def test_check_config_fails_when_enabled_app_server_lacks_af_unix(self):
        code, out, err = self.run_check_config(self.APP_SERVER.format(enabled="true"), af_unix=False)
        self.assertEqual(2, code)
        self.assertIn("AF_UNIX", err)
        self.assertFalse(json.loads(out)["code_repro"]["app_server"]["af_unix"])

    def test_check_config_does_not_fail_disabled_repro_or_router_transport_for_missing_socket(self):
        code, out, err = self.run_check_config(self.APP_SERVER.format(enabled="false"),
                                                  af_unix=False, create_socket=False)
        self.assertEqual((0, ""), (code, err))
        self.assertEqual((False, False), (json.loads(out)["code_repro"]["app_server"]["socket_exists"],
                                          json.loads(out)["code_repro"]["app_server"]["af_unix"]))
        code, out, err = self.run_check_config(
            "\n[code_repro]\nenabled = true\n", af_unix=False, create_socket=False)
        shown = json.loads(out)["code_repro"]
        self.assertEqual((0, "", "router"), (code, err, shown["transport"]))
        self.assertNotIn("socket_exists", shown["app_server"])
        self.assertNotIn("af_unix", shown["app_server"])

    def test_check_config_invalid_returns_nonzero_and_safe_field_message(self):
        errors = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            path = write_test_config(Path(directory) / "config.toml", EXAMPLE.read_text(encoding="utf-8"),
                                     credentials={})
            with patch.dict(os.environ, {}, clear=True), contextlib.redirect_stderr(errors):
                code = main(["check-config", "--config", str(path)])
        self.assertEqual(code, 2)
        self.assertIn("tg-api-id: missing", errors.getvalue())

    def test_export_command_writes_owner_csv(self):
        with tempfile.TemporaryDirectory() as directory:
            path, out = Path(directory) / "db.sqlite3", Path(directory) / "review.csv"
            store = Store(path)
            store.claim(message())
            store.finish(message(), Decision("dry_run_issue", "model", classification()))
            store.close()
            self.assertEqual(main(["export-csv", "--db", str(path), "--out", str(out)]), 0)
            self.assertTrue(out.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertIn("owner_label", out.read_text(encoding="utf-8-sig"))

    def test_dry_run_cli_does_not_construct_github(self):
        with patch("tg_triage.__main__.load_config", return_value=config()), \
                patch("tg_triage.__main__.GitHubIssues") as github, \
                patch("tg_triage.telegram_io.run", new_callable=AsyncMock) as transport:
            self.assertEqual(main(["run"]), 0)
            github.assert_not_called()
            transport.assert_awaited_once()

    def test_m9_non_rules_startup_refuses_existing_active_intent_even_when_repro_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            db=Path(directory)/'parked.sqlite3'
            store=Store(db)
            try:
                park_fixture(store,RulesPendingStore(store))
            finally:
                store.close()
            before=db.read_bytes()
            output=io.StringIO()
            with patch("tg_triage.__main__.load_config",return_value=replace(config(),db_path=str(db))), \
                    patch("tg_triage.__main__.Store") as open_store, contextlib.redirect_stderr(output):
                self.assertEqual(2,main(["run"]))
            open_store.assert_not_called()
            self.assertIn("active code-repro creation intents require rules mode",output.getvalue())
            self.assertIn("Owner",output.getvalue())
            self.assertEqual(before,db.read_bytes())

    def test_m9_non_rules_startup_allows_terminal_only_intents(self):
        for state in ('done','escalated'):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as directory:
                db=Path(directory)/f'{state}.sqlite3'
                store=Store(db)
                try:
                    pending=RulesPendingStore(store)
                    owner=park_fixture(store,pending)
                    posting_fixture(store,pending,owner,kind='create' if state=='done' else 'escalation')
                    finish_intent_fixture(store,pending,owner,state)
                    self.assertEqual(state,store.connection.execute('SELECT state FROM rules_creation_intents').fetchone()[0])
                finally:
                    store.close()
                output=io.StringIO()
                with patch("tg_triage.__main__.load_config",return_value=replace(config(),db_path=str(db))), \
                        patch("tg_triage.telegram_io.run",new_callable=AsyncMock) as transport, \
                        contextlib.redirect_stderr(output):
                    self.assertEqual(0,main(["run"]))
                transport.assert_awaited_once()
                self.assertNotIn("require rules mode",output.getvalue())

    def test_export_command_does_not_recover_an_inflight_message(self):
        with tempfile.TemporaryDirectory() as directory:
            path, out = Path(directory) / "db.sqlite3", Path(directory) / "review.csv"
            store = Store(path)
            try:
                store.claim(message())
                store.start_classifying(message())
                store.reserve_github_call(message(), 20)
                self.assertEqual(main(["export-csv", "--db", str(path), "--out", str(out)]), 0)
                self.assertEqual(store.get(-1001234567890, 1)["decision"], "pending")
            finally:
                store.close()

    def test_terminal_transport_failure_returns_nonzero_without_raw_exception(self):
        with patch("tg_triage.__main__.load_config", return_value=config()), \
                patch("tg_triage.telegram_io.run", new_callable=AsyncMock, side_effect=RuntimeError("ghp_TEST")), \
                self.assertLogs("tg_triage.__main__", level="ERROR") as logs:
            self.assertEqual(main(["run"]), 1)
        self.assertNotIn(FAKE_TOKEN, "\n".join(logs.output))
