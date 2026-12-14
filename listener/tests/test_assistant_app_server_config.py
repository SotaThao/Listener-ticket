"""`[assistant.app_server]`, the retired router keys of classification, and the router key's new scope.

Only synthetic TOML and fake credentials are used; nothing reads a real host path or calls a service.
"""

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tg_triage import config as config_module
from tg_triage import secret_verify
from tg_triage import secrets_store as secrets
from tg_triage.codex_app_server import _INITIALIZE_S
from tg_triage.config import (
    APP_SERVER_MAX_LINK_S, APP_SERVER_MIN_LINK_S, AssistantAppServerConfig, AssistantConfig, ConfigError,
    load_config,
)
from tests.helpers import EXAMPLE, FAKE_ROUTER_KEY, FAKE_TG_SECRETS, write_test_config

LIVE = 'enabled = true\nmode = "live"\nauthority = "decide"\n'


def decide(model="gpt-test", extra=""):
    return LIVE + f'\n[assistant.app_server]\nmodel = "{model}"\n{extra}'


class Loader(unittest.TestCase):
    def load(self, text, *, credentials=None, repro=""):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            write_test_config(path, EXAMPLE.read_text(encoding="utf-8") + "\n" + text + repro,
                              credentials=credentials or {**FAKE_TG_SECRETS, "router-key": FAKE_ROUTER_KEY})
            return load_config(path, {})


class AppServerTableTests(Loader):
    def test_defaults_when_the_table_is_absent(self):
        settings = self.load("")
        self.assertEqual(settings.assistant.app_server, AssistantAppServerConfig())
        self.assertEqual((settings.assistant.app_server.model, settings.assistant.app_server.link_timeout_s,
                          settings.assistant.app_server.max_images, settings.assistant.app_server.daily_cap),
                         ("", 120, 4, 0))

    def test_every_key_is_read_and_reaches_the_check_config_dump(self):
        settings = self.load(decide("gpt-x", 'link_timeout_s = 90\nmax_images = 2\ndaily_cap = 50\n'))
        self.assertEqual(settings.assistant.app_server,
                         AssistantAppServerConfig(model="gpt-x", link_timeout_s=90.0, max_images=2, daily_cap=50))
        self.assertEqual(settings.redacted()["assistant"]["app_server"],
                         dict(model="gpt-x", link_timeout_s=90.0, max_images=2, daily_cap=50))

    def test_the_model_is_required_only_for_a_decide_deployment(self):
        self.assertEqual(self.load('enabled = true\nmode = "live"\n').assistant.app_server.model, "")
        with self.assertRaisesRegex(ConfigError, r"assistant\.app_server\.model: required"):
            self.load(LIVE)
        with self.assertRaisesRegex(ConfigError, r"assistant\.app_server\.model: required"):
            self.load(LIVE + '\n[assistant.app_server]\nmax_images = 1\n')

    def test_the_model_uses_the_pattern_the_relay_applies(self):
        for model in ('"bad model"', '"x/y"', '""', '"' + "a" * 129 + '"', "7"):
            with self.subTest(model=model), self.assertRaises(ConfigError):
                self.load(LIVE + f"\n[assistant.app_server]\nmodel = {model}\n")
        self.assertEqual(self.load(decide("A-z0.9_:-1")).assistant.app_server.model, "A-z0.9_:-1")

    def test_the_link_budget_must_outlast_the_handshake_and_fit_the_turn_deadline(self):
        for value in ("25", "24.9", "0", "-1", "181", "nan", "true", '"120"'):
            with self.subTest(value=value), self.assertRaisesRegex(ConfigError, r"assistant\.app_server\.link_timeout_s"):
                self.load(decide(extra=f"link_timeout_s = {value}\n"))
        for value in ("25.5", "120", "180"):
            with self.subTest(value=value):
                self.assertEqual(self.load(decide(extra=f"link_timeout_s = {value}\n"))
                                 .assistant.app_server.link_timeout_s, float(value))

    def test_the_image_cap_is_at_most_four_and_the_daily_cap_is_not_negative(self):
        for key, value in (("max_images", "5"), ("max_images", "-1"), ("max_images", "true"),
                           ("max_images", "1.5"), ("daily_cap", "-1"), ("daily_cap", "1.5"), ("daily_cap", '"9"')):
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ConfigError, f"assistant.app_server.{key}"):
                self.load(decide(extra=f"{key} = {value}\n"))
        for value in (0, 4):
            self.assertEqual(self.load(decide(extra=f"max_images = {value}\n")).assistant.app_server.max_images, value)
        self.assertEqual(self.load(decide(extra="daily_cap = 0\n")).assistant.app_server.daily_cap, 0)

    def test_an_unknown_key_is_rejected(self):
        with self.assertRaisesRegex(ConfigError, r"assistant\.app_server: unknown configuration key"):
            self.load(decide(extra='effort = "high"\n'))  # no effort is sent for classification

    def test_the_table_must_be_a_table(self):
        with self.assertRaisesRegex(ConfigError, "app_server: expected TOML table"):
            self.load('app_server = "x"\n')

    def test_the_link_budget_bounds_match_the_adapter(self):
        self.assertEqual(APP_SERVER_MIN_LINK_S, _INITIALIZE_S)
        self.assertEqual(APP_SERVER_MAX_LINK_S, AssistantConfig.turn_deadline_s)

    def test_the_example_documents_the_table(self):
        text = EXAMPLE.read_text(encoding="utf-8")
        for key in ("[assistant.app_server]", "link_timeout_s", "max_images", "daily_cap"):
            self.assertIn(key, text)


class DeprecatedRouterKeyTests(Loader):
    OLD = 'router_base_url = "http://127.0.0.1:20128/v1"\nmodels = ["ag/gemini-3.8-flash-medium", "cx/gpt-6.1-sol"]\n'
    REPRO_APP = '\n[code_repro]\nenabled = true\ntransport = "app_server"\n[code_repro.app_server]\nmodel = "m"\n'
    REPRO_ROUTER = '\n[code_repro]\nenabled = true\ntransport = "router"\n'

    def test_the_old_keys_still_parse_and_stay_available_to_code_repro(self):
        settings = self.load(self.OLD + 'gemini_timeout_s = 70\ngpt_timeout_s = 60\n', repro=self.REPRO_ROUTER)
        self.assertEqual(settings.assistant.router_base_url, "http://127.0.0.1:20128/v1")
        self.assertEqual(settings.assistant.models, ("ag/gemini-3.8-flash-medium", "cx/gpt-6.1-sol"))
        self.assertEqual((settings.assistant.gemini_timeout_s, settings.assistant.gpt_timeout_s), (70.0, 60.0))
        self.assertEqual(settings.assistant.router_key, FAKE_ROUTER_KEY)

    def test_an_invalid_old_key_is_still_an_error(self):
        for text in ('router_base_url = "https://evil.invalid/v1"', 'models = ["oc/test", "cx/test"]'):
            with self.subTest(text=text), self.assertRaises(ConfigError):
                self.load(text, repro=self.REPRO_APP)

    def test_a_deployment_that_left_the_router_is_warned_once_per_load_with_a_fixed_text(self):
        with self.assertLogs("tg_triage.config", "WARNING") as logs:
            self.load(self.OLD, repro=self.REPRO_APP)
        self.assertEqual(len(logs.records), 1)
        message = logs.records[0].getMessage()
        self.assertIn("deprecated", message)
        self.assertNotIn("20128", message)  # the values are never printed
        self.assertNotIn("gpt-6.1", message)

    def test_no_warning_while_code_repro_still_uses_the_router(self):
        for repro in (self.REPRO_ROUTER, ""):
            with self.subTest(repro=repro), self.assertNoLogs("tg_triage.config", "WARNING"):
                self.load(self.OLD, repro=repro)

    def test_no_warning_without_the_old_keys(self):
        with self.assertNoLogs("tg_triage.config", "WARNING"):
            self.load("", repro=self.REPRO_APP)

    def test_classification_never_reads_the_old_keys(self):
        settings = self.load(decide() + "\n", credentials=FAKE_TG_SECRETS)
        self.assertEqual(settings.assistant.app_server.model, "gpt-test")
        self.assertIsNone(settings.assistant.router_key)


class RouterKeyScopeTests(Loader):
    ASSISTANT_LIVE = 'enabled = true\nmode = "live"\n'

    def names(self, *, assistant_live, repro_enabled, transport):
        data = {"assistant": {"enabled": assistant_live, "mode": "live" if assistant_live else "shadow"},
                "code_repro": {"enabled": repro_enabled, "transport": transport}}
        return config_module._required_secrets(data, "dry-run", include_admin=False)

    def test_required_only_for_a_live_assistant_with_code_repro_on_the_router(self):
        self.assertIn("router-key", self.names(assistant_live=True, repro_enabled=True, transport="router"))
        for live, enabled, transport in ((True, True, "app_server"), (True, False, "router"),
                                         (False, True, "router"), (False, False, "router")):
            with self.subTest(live=live, enabled=enabled, transport=transport):
                self.assertNotIn("router-key", self.names(assistant_live=live, repro_enabled=enabled,
                                                          transport=transport))

    def test_the_loader_reads_the_key_only_for_code_repro_on_the_router(self):
        with patch.object(config_module.secrets.SecretsStore, "read", autospec=True,
                          side_effect=lambda self, name, *a, **k: (_ for _ in ()).throw(
                              AssertionError("router key read")) if name == "router-key" else
                          {"tg-api-id": "123", "tg-api-hash": "f" * 32}.get(name)):
            settings = self.load(self.ASSISTANT_LIVE + 'authority = "decide"\n'
                                 + '\n[assistant.app_server]\nmodel = "m"\n',
                                 repro='\n[code_repro]\nenabled = true\ntransport = "app_server"\n'
                                       '[code_repro.app_server]\nmodel = "m"\n')
        self.assertIsNone(settings.assistant.router_key)

    def test_a_live_assistant_with_code_repro_on_the_router_still_needs_the_key(self):
        with self.assertRaisesRegex(ConfigError, "^router-key: missing"):
            self.load(self.ASSISTANT_LIVE, credentials=FAKE_TG_SECRETS,
                      repro='\n[code_repro]\nenabled = true\ntransport = "router"\n')

    def test_code_repro_alone_keeps_the_key_optional(self):
        settings = self.load("", credentials=FAKE_TG_SECRETS,
                             repro='\n[code_repro]\nenabled = true\ntransport = "router"\n')
        self.assertIsNone(settings.assistant.router_key)


class VerifyScopeTests(unittest.TestCase):
    def config(self, transport):
        return SimpleNamespace(
            code_repro=SimpleNamespace(transport=transport),
            assistant=SimpleNamespace(router_base_url="http://127.0.0.1:20128/v1", models=("cx/m", "ag/m")),
            model=SimpleNamespace(provider="ollama", cloud_consent=False), gh_repo="o/r")

    @staticmethod
    def host_accounts():
        """A host with the probe account, whatever the real one has: positive uid/gid, one shared group.

        `isolated_verify` imports `pwd` and `grp` itself, so patching `sys.modules` also covers Windows (no
        such modules) and a host that really has the account (gw-01). Nothing real is looked up or started."""
        passwd = SimpleNamespace(getpwnam=lambda name: SimpleNamespace(pw_uid=4321, pw_gid=8765))
        group = SimpleNamespace(getgrnam=lambda name: SimpleNamespace(gr_gid=8765))
        return patch.dict(sys.modules, {"pwd": passwd, "grp": group})

    def test_the_router_key_is_checked_only_while_code_repro_uses_the_router(self):
        with self.host_accounts():
            # Code Repro on the App Server: the router is not used, so there is nothing to verify and no probe.
            invoke = Mock(side_effect=AssertionError("the probe child must not start"))
            self.assertEqual(secret_verify.isolated_verify("router-key", "k", self.config("app_server"),
                                                           invoke=invoke), "format_only")
            invoke.assert_not_called()
            self.assertEqual(secret_verify.verify_value("router-key", "k", self.config("app_server")),
                             "format_only")
            # Code Repro on the router: the key is verified, through the (mocked) unprivileged probe, once.
            invoke = Mock(return_value=SimpleNamespace(returncode=0, stdout=b"verified"))
            self.assertEqual(secret_verify.isolated_verify("router-key", "k", self.config("router"),
                                                           invoke=invoke), "verified")
            invoke.assert_called_once()
            self.assertEqual((invoke.call_args.kwargs["user"], invoke.call_args.kwargs["group"]), (4321, 8765))

    def test_the_unprivileged_probe_child_has_no_code_repro_and_still_verifies(self):
        child = SimpleNamespace(assistant=SimpleNamespace(router_base_url="http://127.0.0.1:1/v1", models=("m",)))
        self.assertTrue(secret_verify._router_in_use(child))

    def test_the_payload_still_carries_the_router_settings_for_the_probe(self):
        payload = secret_verify._payload("router-key", "k", self.config("router"))
        self.assertEqual(payload["settings"], {"url": "http://127.0.0.1:20128/v1", "model": "cx/m"})


if __name__ == "__main__":
    unittest.main()
