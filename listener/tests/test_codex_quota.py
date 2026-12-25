"""The limits of the Codex accounts: read with a login that cannot be renewed, published without a name or token."""
import base64
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tg_triage import codex_accounts, codex_quota as quota

ROOT = Path(__file__).resolve().parents[2]
KEYS = ("a" * 32, "b" * 32)
NOW = 1_798_000_000
WEEK, HOURS = [10080, 64, NOW + 9000], [300, 7, NOW + 600]

# What `codex app-server` 0.169.1 answers (GetAccountRateLimitsResponse.json). The access token names the case.
FAKE_CLI = r'''
import json, os, sys
with open(os.path.join(os.environ["CODEX_HOME"], "auth.json"), encoding="utf-8") as stream:
    login = json.load(stream)
assert login["tokens"]["refresh_token"] == "" and login["OPENAI_API_KEY"] is None
mode = login["tokens"]["access_token"].split(".")[2]
for line in sys.stdin:
    message = json.loads(line)
    if "id" not in message:
        continue
    reply = {"id": message["id"], "result": {}}
    if message["method"] != "initialize":
        assert message["method"] == "account/rateLimits/read", message
        window = lambda minutes, used, resets: {"windowDurationMins": minutes, "usedPercent": used, "resetsAt": resets}
        limits = {"primary": window(300, 7, 1798000600), "secondary": window(10080, 64, 1798009000), "planType": "plus"}
        if mode == "one":
            limits = {"primary": window(43200, 130, None), "secondary": None}
        reply["result"] = {"rateLimits": {"primary": {}} if mode == "odd" else limits}
        errors = {"refused": "failed to fetch codex rate limits: 401 Unauthorized SECRET", "offline": "error sending request SECRET"}
        if mode in errors:
            reply = {"id": message["id"], "error": {"code": -32603, "message": errors[mode]}}
    print(json.dumps(reply), flush=True)
'''


def login(mode, expires=NOW + 86400):
    part = base64.urlsafe_b64encode(json.dumps(dict(exp=expires)).encode()).decode().rstrip("=")
    return json.dumps(dict(auth_mode="chatgpt", OPENAI_API_KEY="sk-SECRET", last_refresh="2026-12-25T00:00:00Z", later="LATER",
                           tokens=dict(id_token="e30.e30.c2ln", access_token=f"e30.{part}.{mode}", refresh_token="REFRESH", account_id="acc")))


class QuotaTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = folder / "home"
        self.home.mkdir()
        (folder / "cli.py").write_text(FAKE_CLI, encoding="utf-8")
        self.command = [sys.executable, str(folder / "cli.py")]
        self.enterContext(patch.object(quota, "QUOTA", folder / "quota.json"))
        if os.name == "posix":
            self.enterContext(patch("pwd.getpwnam", return_value=type("User", (), {"pw_uid": os.getuid()})))

    def accounts(self, *modes, **options):
        rows = {}
        for key, mode in zip(KEYS, modes):
            path = self.home / ("account-" + key)
            path.mkdir(mode=0o700, exist_ok=True)
            (path / "auth.json").write_text(login(mode, **options), encoding="utf-8")
            rows[key] = dict(alias="acc-" + key[0], account=key[0] + "***@example.com", plan="plus", verified_at="2026-12-25T00:00:00Z", check="verified")
        (self.home / "listener-accounts.json").write_text(json.dumps(dict(v=1, active=KEYS[0], profiles=rows, ref="c" * 64)), encoding="utf-8")

    def collect(self, before=None, now=NOW):
        return list(quota.collect(self.home, self.command, before or {}, now=lambda: now).values())

    def shown(self, now=NOW):
        _, public = codex_accounts._load(self.home, {})
        return [row.get("quota") for row in quota.attach(public, now=lambda: now)["accounts"]]

    def test_every_account_is_read_and_nothing_of_its_login_changes(self):
        self.accounts("ok", "one")
        before = {path: path.read_bytes() for path in self.home.rglob("*") if path.is_file()}
        self.assertEqual(self.collect(), [dict(state="ok", windows=[WEEK, HOURS], at=NOW), dict(state="ok", windows=[[43200, 100, None]], at=NOW)])
        self.assertEqual({path: path.read_bytes() for path in self.home.rglob("*") if path.is_file()}, before)

    def test_the_copy_cannot_be_renewed_and_an_old_one_is_not_tried(self):
        copy = quota._copy(login("ok").encode(), NOW).decode()
        for secret in ("REFRESH", "sk-", "LATER"):
            self.assertNotIn(secret, copy)
        self.accounts("ok", expires=NOW + 300)
        with patch.object(quota, "ask") as ask:
            self.assertEqual(self.collect(), [dict(state="login", windows=[], at=NOW)])
        ask.assert_not_called()

    def test_problems_have_fixed_words_and_do_not_stop_the_others(self):
        for mode, state in (("refused", "login"), ("offline", "failed"), ("odd", "failed")):
            with self.subTest(mode):
                self.accounts(mode, "ok")
                first, second = self.collect()
                self.assertEqual((first, second["state"]), (dict(state=state, windows=[], at=NOW), "ok"))
        (self.home / ("account-" + KEYS[0]) / "auth.json").unlink()
        self.assertEqual([item["state"] for item in self.collect()], ["login", "ok"])

    def test_one_lost_answer_keeps_the_last_numbers_with_their_time(self):
        self.accounts("ok")
        good = quota.collect(self.home, self.command, {}, now=lambda: NOW)
        self.accounts("offline")
        self.assertEqual(self.collect(good, NOW + 300), list(good.values()))

    def test_admin_gets_numbers_for_the_same_account_while_they_are_fresh(self):
        self.accounts("ok", "ok")
        self.assertEqual(self.shown(), [None, None])  # nothing was read yet
        with patch.multiple(quota.auth, CODEX_HOME=self.home), patch.object(quota, "ask", return_value=("ok", [WEEK])), \
                patch.object(quota.time, "time", return_value=NOW), patch("builtins.print") as said:
            self.assertEqual(quota.main(), 0)
        said.assert_called_once_with("codex quota", "ok=2")
        text = quota.QUOTA.read_text()
        for private in ("example.com", "acc-", "REFRESH", KEYS[0]):
            self.assertNotIn(private, text)
        row = dict(state="ok", windows=[dict(minutes=10080, used=64, resets=NOW + 9000)])
        self.assertEqual(self.shown(), [row, row])
        self.assertEqual(self.shown(NOW + quota.FRESH_S + 1), [dict(state="failed", windows=[])] * 2)
        registry = self.home / "listener-accounts.json"  # the same name now belongs to somebody else
        registry.write_text(registry.read_text().replace("a***@", "z***@"))
        self.assertEqual(self.shown(), [None, row])
        quota.QUOTA.write_text("broken")
        self.assertEqual(self.shown(), [None, None])

    def test_an_installation_without_a_registry_has_one_account(self):
        (self.home / "auth.json").write_text(login("ok"), encoding="utf-8")
        found = quota.collect(self.home, self.command, {}, now=lambda: NOW)
        self.assertEqual(found, {quota._key("default", None): dict(state="ok", windows=[WEEK, HOURS], at=NOW)})


class UnitTests(unittest.TestCase):
    def test_it_runs_as_the_codex_user_and_cannot_write_a_login(self):
        read = lambda kind: (ROOT / f"systemd/tg-codex-quota.{kind}").read_text(encoding="utf-8")
        unit = read("service")
        for line in ("User=codexapp", "NoNewPrivileges=yes", "CapabilityBoundingSet=\n", "ProtectSystem=strict", "RuntimeDirectory=tg-codex-quota\n"):
            self.assertIn(line, unit)
        self.assertNotIn("ReadWritePaths", unit)
        self.assertIn("PathChanged=/var/lib/tg-triage-codex/listener-accounts.json", read("path"))
        self.assertIn("OnUnitInactiveSec=5min", read("timer"))


if __name__ == "__main__":
    unittest.main()
