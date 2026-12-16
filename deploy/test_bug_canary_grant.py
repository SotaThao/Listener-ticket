"""deploy/bug_canary/grant.py output must pass editor_live.validate() and use bug_actor's digest."""
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import time
import tempfile
import unittest
from unittest import mock

if sys.platform == "win32":  # editor_live imports pwd at module level; validate() never calls it
    sys.modules.setdefault("pwd", mock.MagicMock())

from tg_triage import bug_actor, editor_live
from tg_triage.config import load_config

# Loaded by path: deploy/bug_canary/ is not a regular import path for the scripts.
_spec = importlib.util.spec_from_file_location("bug_canary_grant", Path(__file__).with_name("bug_canary") / "grant.py")
grant = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(grant)

EXAMPLE = Path(__file__).resolve().parents[1] / "config" / "bug-canary.example.toml"
CHAT, OPS, SENDER, NOW = -1002000000001, -1002000000002, 424242, 1_800_000_000
APPROVAL = "ab" * 16
PINS = {"issue": "b" * 64, "append": "c" * 64}
ACTIONS = [dict(action="select_tab", target_ref="t1", subject_ref="s1", control_ref="c1", path="src/dashboard/services.tsx")]
POLICY = dict(approval=APPROVAL, start=NOW - 100, end=NOW + 90000, views=[])


def build(**changes):
    args = dict(chat=CHAT, ops=OPS, sender=SENDER, actor="Writer-Login", pins=PINS, actions=ACTIONS,
                documents=[], hours=2, now=NOW)
    args.update(changes)
    return grant.build(POLICY, **args)


class GrantTests(unittest.TestCase):
    def config(self):
        text = EXAMPLE.read_text(encoding="utf-8").replace("__CHAT_ID__", str(CHAT)).replace("__OPS_CHAT_ID__", str(OPS))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bug-listener.toml"
            path.write_text(text, encoding="utf-8")
            config = load_config(path, validate_only=True)
        return replace(config, gh_repo=grant.REPO)

    def test_output_passes_validate(self):
        g = build()
        with mock.patch.object(editor_live.time, "time", return_value=NOW + 5):
            self.assertIs(editor_live.validate(g, self.config()), g)

    def test_fields(self):
        g = build()
        self.assertEqual(g["id"], APPROVAL)
        self.assertEqual(g["actor"], "writer-login")
        self.assertEqual((g["start"], g["end"]), (NOW, NOW + 7200))
        self.assertEqual(g["policy_sha"], bug_actor.digest(POLICY))
        self.assertEqual((g["repo"], g["repo_id"]), ("PersonalProjectJob/telegram-agent", 1411467012))

    def test_rejects_bad_input(self):
        for changes in (dict(hours=0), dict(hours=25), dict(hours=True), dict(actor="bad_actor"), dict(actor="a" * 40),
                        dict(actor=""), dict(pins={"issue": "b" * 64}), dict(pins={"issue": "B" * 64, "append": "c" * 64}),
                        dict(pins={"issue": "b" * 63, "append": "c" * 64}), dict(chat=5), dict(ops=CHAT),
                        dict(sender=-1), dict(actions=[]), dict(actions=[dict(ACTIONS[0], action="click")]),
                        dict(actions=[dict(ACTIONS[0], target_ref="a b")]), dict(documents=[0] * 33),
                        *(dict(actions=[dict(ACTIONS[0], path=p)]) for p in (
                            "/dashboard/services", "a//b", "a/./b", "a/../b", "a\\b", "C:x", "a\nb", "", "x" * 513))):
            with self.subTest(changes=changes), self.assertRaises(grant.GrantError):
                build(**changes)

    def test_policy_must_cover_window_and_have_approval(self):
        with self.assertRaises(grant.GrantError):
            grant.build(dict(POLICY, end=NOW + 3600), chat=CHAT, ops=OPS, sender=SENDER, actor="x", pins=PINS,
                        actions=ACTIONS, documents=[], hours=2, now=NOW)
        with self.assertRaises(grant.GrantError):
            grant.build(dict(POLICY, approval="nothex"), chat=CHAT, ops=OPS, sender=SENDER, actor="x", pins=PINS,
                        actions=ACTIONS, documents=[], hours=2, now=NOW)

    def test_cli_writes_grant_atomically(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            now = time.time()
            policy = dict(approval=APPROVAL, start=int(now) - 10, end=int(now) + 90000, views=[])
            (folder / "policy.json").write_text(json.dumps(policy))
            (folder / "actions.json").write_text(json.dumps(ACTIONS))
            out = folder / "bug-grant.json"
            argv = ["--policy", str(folder / "policy.json"), "--chat", str(CHAT), "--ops", str(OPS),
                    "--sender", str(SENDER), "--actor", "Writer-Login", "--pins-issue", "b" * 64,
                    "--pins-append", "c" * 64, "--actions", str(folder / "actions.json"), "--hours", "3",
                    "--out", str(out)]
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                self.assertEqual(grant.main(argv), 0)
            self.assertEqual(stdout.getvalue().strip(), APPROVAL)
            written = json.loads(out.read_text())
            self.assertEqual(written["policy_sha"], bug_actor.digest(policy))
            if os.name == "posix":
                self.assertEqual(out.stat().st_mode & 0o777, 0o644)
            self.assertEqual(sorted(p.name for p in folder.iterdir()),
                             ["actions.json", "bug-grant.json", "policy.json"])
            with redirect_stderr(io.StringIO()):
                self.assertEqual(grant.main(argv[:-4] + ["--hours", "25", "--out", str(out)]), 2)


if __name__ == "__main__":
    unittest.main()
