"""GĐ2 follows the Codex account chosen in Admin and never receives its refresh token."""
import base64
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("codex_auth_sync", ROOT / "listener/gd2-native/codex_auth_sync.py")
auth_sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auth_sync)
KEY = "a" * 32


def login(name):
    return dict(OPENAI_API_KEY="sk-" + name, last_refresh="2026-12-21T09:53:00Z", auth_mode="chatgpt",
                tokens=dict(id_token="id-" + name, access_token="access-" + name, account_id="acc-" + name,
                            refresh_token="REFRESH-" + name, later_field="LATER-" + name))


class Accounts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        (self.home / ("account-" + KEY)).mkdir(mode=0o700, parents=True)
        self.target = Path(tmp.name) / "auth.json"
        self.write(self.home, login("default"))
        self.write(self.home / ("account-" + KEY), login("vlink"))

    @staticmethod
    def write(folder, data):
        (folder / "auth.json").write_text(json.dumps(data), encoding="utf-8")

    def choose(self, key):
        (self.home / "listener-accounts.json").write_text(
            json.dumps(dict(v=1, active=key, profiles={"default": {}, KEY: {}})), encoding="utf-8")

    def sync(self):
        return auth_sync.sync(self.home, self.target)

    def token(self):
        return json.loads(self.target.read_text())["tokens"]["access_token"]

    def test_uses_the_account_chosen_in_admin(self):
        self.choose(KEY)
        self.assertEqual(self.sync(), "updated")
        self.assertEqual(self.token(), "access-vlink")

    def test_follows_a_switch_and_a_refresh(self):
        self.choose(KEY)
        self.sync()
        self.assertIsNone(self.sync())
        self.choose("default")
        self.assertEqual(self.sync(), "updated")
        self.assertEqual(self.token(), "access-default")
        self.write(self.home, login("renewed"))
        self.assertEqual(self.sync(), "updated")
        self.assertEqual(self.token(), "access-renewed")

    def test_never_publishes_the_refresh_token_or_a_key(self):
        self.choose(KEY)
        self.sync()
        text = self.target.read_text()
        for secret in ("REFRESH", "sk-", "LATER"):
            self.assertNotIn(secret, text)
        self.assertEqual(json.loads(text)["tokens"]["refresh_token"], "")

    def test_no_usable_account_removes_the_old_login(self):
        for broken in ("logout", "missing", "registry", "tokens"):
            with self.subTest(broken):
                self.setUp()
                self.choose(KEY)
                self.sync()
                account = self.home / ("account-" + KEY)
                if broken == "logout":
                    self.choose(None)
                elif broken == "missing":
                    (account / "auth.json").unlink()
                elif broken == "registry":
                    (self.home / "listener-accounts.json").write_text("{")
                else:
                    self.write(account, dict(tokens=dict(id_token="", access_token="x")))
                self.assertEqual(self.sync(), "removed")
                self.assertFalse(self.target.exists())
                self.assertIsNone(self.sync())

    def test_a_token_about_to_expire_is_withheld_until_the_app_server_renews_it(self):
        def dated(exp):
            data = login("vlink")
            body = base64.urlsafe_b64encode(json.dumps(dict(exp=exp)).encode()).decode().rstrip("=")
            data["tokens"]["access_token"] = f"e30.{body}.sig"
            self.write(self.home, data)
        dated(100_000)
        self.assertEqual(auth_sync.sync(self.home, self.target, now=lambda: 90_000), "updated")
        self.assertEqual(auth_sync.sync(self.home, self.target, now=lambda: 99_000), "removed")
        dated(900_000)
        self.assertEqual(auth_sync.sync(self.home, self.target, now=lambda: 99_000), "updated")

    def test_old_installation_without_a_registry_uses_the_only_login(self):
        self.assertEqual(self.sync(), "updated")
        self.assertEqual(self.token(), "access-default")

    @unittest.skipUnless(os.name == "posix", "file modes")
    def test_only_owner_and_group_can_read(self):
        self.choose(KEY)
        self.sync()
        self.assertFalse(self.target.stat().st_mode & 0o007)


class Units(unittest.TestCase):
    def test_native_no_longer_copies_the_default_login(self):
        conf = (ROOT / "systemd/tg-gd2-native.service.d/50-codex-exec.conf").read_text(encoding="utf-8")
        self.assertIn("\nExecStartPre=\n", conf)
        self.assertNotIn("/var/lib/tg-triage-codex/auth.json", conf)
        self.assertIn("ln -sfn /run/tg-gd2-codex/auth.json /var/lib/tg-gd2/codex-home/auth.json", conf)

    def test_sync_runs_without_root_or_network(self):
        unit = (ROOT / "systemd/tg-gd2-codex-auth.service").read_text(encoding="utf-8")
        for line in ("User=codexapp", "PrivateNetwork=yes", "CapabilityBoundingSet=\n", "NoNewPrivileges=yes"):
            self.assertIn(line, unit)


if __name__ == "__main__":
    unittest.main()
