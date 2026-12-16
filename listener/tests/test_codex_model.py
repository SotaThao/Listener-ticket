import unittest
from dataclasses import replace
from unittest.mock import Mock

from tg_triage.codex_model import CODEX_MODEL_NAME, EffectiveModel, effective_model, format_choice, parse_choice
from tg_triage.config import CodeReproAppServerConfig
from tg_triage.secrets_store import SecretError


class EffectiveModelTests(unittest.TestCase):
    app = CodeReproAppServerConfig(model="default", models=("default", "other"))

    def resolve(self, value=None, *, error=None, app=None):
        store = Mock()
        store.read.return_value = value
        store.read.side_effect = error
        result = effective_model(self.app if app is None else app, store)
        store.read.assert_called_once_with(CODEX_MODEL_NAME, required=False)
        return result

    def test_missing_or_unregistered_setting_uses_the_default_without_warning_state(self):
        expected = EffectiveModel("default", "config", "none", None, None, "model_default", None)
        self.assertEqual(expected, self.resolve())
        self.assertEqual(expected, self.resolve(error=ValueError("unknown secret")))

    def test_allowed_choice_uses_admin_source(self):
        for value in ("other\n", "other"):
            with self.subTest(value=value):
                self.assertEqual(EffectiveModel("other", "admin", "ok", "other", None, "model_default", None),
                                 self.resolve(value))
        self.assertEqual(EffectiveModel("default", "admin", "ok", "default", None, "model_default", None),
                         self.resolve("default\n"))

    def test_removed_choice_uses_default(self):
        self.assertEqual(EffectiveModel("default", "config", "not_allowed", "removed",
                                        None, "model_default", None),
                         self.resolve("removed\n"))

    def test_effort_comes_from_the_stored_choice_or_config(self):
        app = replace(self.app, effort="low", efforts=("low", "high"))
        self.assertEqual(EffectiveModel("default", "config", "none", None, "low", "config", None),
                         self.resolve(app=app))
        self.assertEqual(EffectiveModel("other", "admin", "ok", "other", "low", "config", None),
                         self.resolve("other", app=app))
        self.assertEqual(EffectiveModel("other", "admin", "ok", "other", "high", "admin", "high"),
                         self.resolve("other high", app=app))

    def test_removed_effort_discards_the_entire_pair(self):
        app = replace(self.app, effort="low")
        self.assertEqual(EffectiveModel("default", "config", "effort_not_allowed", "other",
                                        "low", "config", "high"),
                         self.resolve("other high\n", app=app))
        self.assertEqual(EffectiveModel("default", "config", "effort_not_allowed", "other",
                                        None, "model_default", "high"),
                         self.resolve("other high\n"))
        self.assertEqual(EffectiveModel("default", "config", "not_allowed", "removed",
                                        "low", "config", "low"),
                         self.resolve("removed low", app=app))

    def test_bad_format_uses_default(self):
        expected = EffectiveModel("default", "config", "bad_format", None, None, "model_default", None)
        for value in ("", "other\n\n", "other\r\n", "other ", " other\n", "private/id\n",
                      "other xhigh", "other HIGH", b"other\n"):
            with self.subTest(value=value):
                self.assertEqual(expected, self.resolve(value))
        self.assertEqual(expected, self.resolve(error=SecretError(CODEX_MODEL_NAME, "bad_format")))

    def test_bad_mode_and_unreadable_setting_use_default(self):
        expected = EffectiveModel("default", "config", "unreadable", None, None, "model_default", None)
        for error in (SecretError(CODEX_MODEL_NAME, "bad_mode"),
                      SecretError(CODEX_MODEL_NAME, "unreadable"), PermissionError(),
                      ValueError("other store error")):
            with self.subTest(error=error):
                self.assertEqual(expected, self.resolve(error=error))


class ChoiceFormatTests(unittest.TestCase):
    def test_legacy_and_pair_choices_round_trip(self):
        for effort, formatted in ((None, "gpt-6.2-astra"), ("medium", "gpt-6.2-astra medium")):
            with self.subTest(effort=effort):
                choice = ("gpt-6.2-astra", effort)
                self.assertEqual(formatted, format_choice(*choice))
                self.assertEqual(choice, parse_choice(formatted))
                self.assertEqual(choice, parse_choice(formatted + "\n"))
