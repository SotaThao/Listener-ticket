import unittest
from unittest.mock import Mock

from tg_triage.codex_model import CODEX_MODEL_NAME, EffectiveModel, effective_model
from tg_triage.config import CodeReproAppServerConfig
from tg_triage.secrets_store import SecretError


class EffectiveModelTests(unittest.TestCase):
    app = CodeReproAppServerConfig(model="default", models=("default", "other"))

    def resolve(self, value=None, *, error=None):
        store = Mock()
        store.read.return_value = value
        store.read.side_effect = error
        result = effective_model(self.app, store)
        store.read.assert_called_once_with(CODEX_MODEL_NAME, required=False)
        return result

    def test_missing_or_unregistered_setting_uses_the_default_without_warning_state(self):
        expected = EffectiveModel("default", "config", "none", None)
        self.assertEqual(expected, self.resolve())
        self.assertEqual(expected, self.resolve(error=ValueError("unknown secret")))

    def test_allowed_choice_uses_admin_source(self):
        for value in ("other\n", "other"):
            with self.subTest(value=value):
                self.assertEqual(EffectiveModel("other", "admin", "ok", "other"), self.resolve(value))
        self.assertEqual(EffectiveModel("default", "admin", "ok", "default"), self.resolve("default\n"))

    def test_removed_choice_uses_default(self):
        self.assertEqual(EffectiveModel("default", "config", "not_allowed", "removed"),
                         self.resolve("removed\n"))

    def test_bad_format_uses_default(self):
        expected = EffectiveModel("default", "config", "bad_format", None)
        for value in ("", "other\n\n", "other\r\n", "other ", " other\n", "private/id\n", b"other\n"):
            with self.subTest(value=value):
                self.assertEqual(expected, self.resolve(value))
        self.assertEqual(expected, self.resolve(error=SecretError(CODEX_MODEL_NAME, "bad_format")))

    def test_bad_mode_and_unreadable_setting_use_default(self):
        expected = EffectiveModel("default", "config", "unreadable", None)
        for error in (SecretError(CODEX_MODEL_NAME, "bad_mode"),
                      SecretError(CODEX_MODEL_NAME, "unreadable"), PermissionError(),
                      ValueError("other store error")):
            with self.subTest(error=error):
                self.assertEqual(expected, self.resolve(error=error))
