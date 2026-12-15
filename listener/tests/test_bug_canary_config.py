"""config/bug-canary.example.toml must satisfy editor_live.validate() with a matching grant."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
import sys
from unittest import mock

if sys.platform == "win32":  # editor_live imports pwd at module level; validate() never calls it
    sys.modules.setdefault("pwd", mock.MagicMock())

from tg_triage import editor_live
from tg_triage.config import load_config

EXAMPLE = Path(__file__).resolve().parents[2] / "config" / "bug-canary.example.toml"
CHAT, OPS, SENDER, NOW = -1002000000001, -1002000000002, 424242, 1_800_000_000
REPO = "PersonalProjectJob/telegram-agent"


def grant(**changes):
    result = dict(id="a" * 32, start=NOW - 10, end=NOW + 3600, chat=CHAT, ops=OPS, sender=SENDER,
                  repo=REPO, repo_id=1411467012, actor="writer-login",
                  pins={"issue": "b" * 64, "append": "c" * 64},
                  actions=[dict(action="select_tab", target_ref="t1", subject_ref="s1", control_ref="c1", path="/dashboard/services")],
                  documents=[], policy_sha="d" * 64)
    result.update(changes)
    return result


@unittest.skipUnless(EXAMPLE.is_file(), "config/bug-canary.example.toml is not in this tree")
class BugCanaryConfigTests(unittest.TestCase):
    def load(self, text_edit=None):
        text = EXAMPLE.read_text(encoding="utf-8")
        text = text.replace("__CHAT_ID__", str(CHAT)).replace("__OPS_CHAT_ID__", str(OPS))
        if text_edit:
            text = text_edit(text)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bug-listener.toml"
            path.write_text(text, encoding="utf-8")
            config = load_config(path, validate_only=True)
        # validate_only ignores the environment; the service reads GH_REPO from bug.env.
        return replace(config, gh_repo=REPO)

    def check(self, config, g):
        with mock.patch.object(editor_live.time, "time", return_value=NOW):
            return editor_live.validate(g, config)

    def test_example_passes_validate(self):
        g = grant()
        self.assertIs(self.check(self.load(), g), g)

    def test_secrets_dir_is_the_canary_one(self):
        self.assertEqual(self.load().secrets.dir, Path("/etc/tg-bug/secrets"))

    def test_two_chats_fail(self):
        config = self.load(lambda t: t.replace(f"chat_ids = [{CHAT}]", f"chat_ids = [{CHAT}, -1002000000003]", 1))
        with self.assertRaises(ValueError):
            self.check(config, grant())

    def test_main_paths_fail(self):
        config = self.load(lambda t: t.replace("/var/lib/tg-bug/triage.sqlite3", "/var/lib/agentfleet/tg/triage.sqlite3"))
        with self.assertRaises(ValueError):
            self.check(config, grant())

    def test_board_on_or_listen_all_fail(self):
        config = self.load(lambda t: t.replace("[code_repro.board]\nenabled = false", "[code_repro.board]\nenabled = true"))
        with self.assertRaises(ValueError):
            self.check(config, grant())

    def test_grant_for_another_chat_fails(self):
        with self.assertRaises(ValueError):
            self.check(self.load(), grant(chat=-1002000000009))


if __name__ == "__main__":
    unittest.main()
