"""What the providers beside Codex have left: each key goes to one address, and Admin sees numbers, never a login."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from tg_triage import vendor_quota as quota

ROOT = Path(__file__).resolve().parents[2]
NOW = 1_798_000_000
# The answer of `antigravity usage --json` 1.6.4 on gw-01 on 2026-12-25, with other numbers. The last three limits are only in its types.
USAGE = dict(conversation_id="", status="SUCCESS", response="text", duration_seconds=0, num_turns=0, usage=dict(total_tokens=0), command=dict(name="usage", data=dict(description="d", groups=[
    dict(name="Gemini Models", description="d", buckets=[
        dict(id="gemini-weekly", name="Weekly Limit Remaining", description="d", window="weekly", remaining_fraction=0.8651105189323425, reset_time="2026-12-27T03:00:00Z"),
        dict(id="gemini-5h", name="Five Hour Limit Remaining", window="5h", remaining_fraction=1)]),
    dict(name="Claude and GPT models", description="d", buckets=[
        dict(id="3p-weekly", name="Weekly Limit Remaining", window="weekly", remaining_fraction=0, reset_time="later"), dict(name="Requests", remaining_amount="120"),
        dict(name="Off", disabled=True, remaining_fraction=0.5), dict(name="Unknown")])])))


def shown(windows):
    return [(row["group"], row["minutes"], row["used"], row["resets"], row["left"]) for row in windows]


class AnswerTests(unittest.TestCase):
    def test_antigravity_groups(self):
        windows, money = quota._antigravity(USAGE)
        self.assertIsNone(money)
        self.assertEqual(shown(windows), [("Gemini", 10080, 14, 1798340400, None), ("Gemini", 300, 0, None, None),
                                          ("Claude and GPT", 10080, 100, None, None), ("Claude and GPT", None, None, None, "120")])

    def test_names_of_a_limit(self):
        for text, minutes in (("WEEKLY", 10080), ("5h", 300), ("5-hour limit", 300), ("five hour", 300), ("daily", 1440), ("monthly", 43200), ("credits", None), ("0h", None)):
            with self.subTest(text):
                self.assertEqual(quota._minutes(text), minutes)

    def test_money(self):
        row = lambda currency, total: dict(currency=currency, total_balance=total, granted_balance="0", topped_up_balance=total)
        self.assertEqual(quota._deepseek(dict(is_available=True, balance_infos=[row("CNY", "0.00"), row("USD", "110.005")])), ([], dict(kind="balance", amount="110.00", currency="USD")))
        self.assertEqual(quota._moonshot(dict(code=0, data=dict(available_balance=-1.5))), ([], dict(kind="balance", amount="-1.50", currency="USD")))
        windows, money = quota._openrouter(dict(data=dict(limit=20, limit_remaining=5, limit_reset="monthly", usage_monthly=3)))
        self.assertEqual((shown(windows), money), ([(None, 43200, 75, None, None)], None))
        self.assertEqual(quota._openrouter(dict(data=dict(limit=None, limit_remaining=None, usage_monthly=3.2))), ([], dict(kind="spent", amount="3.20", currency="USD")))


class Service(BaseHTTPRequestHandler):
    seen, status, body = [], 200, b"{}"

    def do_GET(self):
        self.seen.append((self.path, self.headers["Authorization"], self.headers["User-Agent"]))
        self.send_response(self.status)
        if self.status == 302:
            self.send_header("Location", "/elsewhere")
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *_):
        pass


class QuotaTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.vendors, self.code = folder / "vendors", folder / "code"
        (self.code / "vendors").mkdir(parents=True)
        self.enterContext(patch.object(quota, "VENDORS", self.vendors))
        self.enterContext(patch.object(quota, "LOADER", self.code / "add-vendor.sh"))
        self.enterContext(patch.object(quota, "QUOTA", folder / "quota.json"))
        self.enterContext(patch("tg_triage.vendor_connect.VENDORS", self.vendors))
        self.enterContext(patch("tg_triage.vendor_connect.LOADER", self.code / "add-vendor.sh"))
        (self.code / "add-vendor.sh").touch()

    def connect(self, name, env="", **about):
        login = self.vendors / name / "login"
        login.mkdir(parents=True)
        (login / "env").write_text(env)
        (self.vendors / name / "vendor.json").write_text(json.dumps(dict(about, models={"m": []})))

    def serve(self, status, body):
        server = HTTPServer(("127.0.0.1", 0), type("Case", (Service,), dict(seen=[], status=status, body=json.dumps(body).encode())))
        thread = threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), thread.join(), server.server_close()))
        name, _, answer = quota.ADDRESSES["deepseek"]
        self.enterContext(patch.dict(quota.ADDRESSES, deepseek=(name, f"http://127.0.0.1:{server.server_port}/balance", answer)))
        return server.RequestHandlerClass.seen

    def test_a_key_goes_to_its_one_address(self):
        self.connect("deepseek", "OTHER=x\nDEEPSEEK_API_KEY=khoa=1\n")
        for status, state in ((200, "ok"), (401, "login"), (403, "login"), (500, "failed"), (302, "failed")):
            with self.subTest(status):
                seen = self.serve(status, dict(balance_infos=[dict(currency="USD", total_balance="5")]))
                self.assertEqual(quota.ask("deepseek")[0], state)
                self.assertEqual(seen, [("/balance", "Bearer khoa=1", "quota-reader/1.0")])

    def test_the_real_addresses_are_the_providers_own(self):
        hosts = {"deepseek": "api.deepseek.com", "moonshotai": "api.moonshot.ai", "openrouter": "openrouter.ai"}
        providers = json.loads((ROOT / "listener/gd2-native/providers.json").read_text(encoding="utf-8"))["providers"]
        self.assertEqual({name: url.split("/")[2] for name, (_, url, _) in quota.ADDRESSES.items()}, hosts)
        self.assertTrue(all(url.startswith("https://") and providers[name][1] == variable for name, (variable, url, _) in quota.ADDRESSES.items()))

    def test_unexpected_answers_and_providers_without_a_way(self):
        self.connect("deepseek", "DEEPSEEK_API_KEY=k")
        for body in ([], {}, dict(balance_infos=[]), dict(balance_infos=[dict(currency="USD", total_balance="nhiều")]), dict(balance_infos=[dict(currency="<b>", total_balance="1")])):
            with self.subTest(body), patch.object(quota, "_get", return_value=json.dumps(body).encode()):
                self.assertEqual(quota.ask("deepseek"), ("failed", [], None))
        self.connect("claude", "CLAUDE_CODE_OAUTH_TOKEN=x", usage=["{program}/claude", "usage"])
        self.assertEqual(quota.ask("claude"), ("unknown", [], None))

    @unittest.skipUnless(os.name == "posix", "runs a script")
    def test_the_cli_runs_in_the_sandbox_with_its_own_work_folder(self):
        about = json.loads((ROOT / "listener/gd2-native/vendors/antigravity.json").read_text(encoding="utf-8"))
        self.connect("antigravity", usage=about["usage"])
        script = self.code / "microbig-sandbox.sh"
        for tail, state in (("echo '" + json.dumps(USAGE) + "'", "ok"), ("echo Please sign in >&2; exit 1", "login"), ("exit 1", "failed"), ("echo no", "failed")):
            with self.subTest(tail[:20]):
                script.write_text(f'#!/bin/bash\n[[ $GD2_TICKET_DIR == "$MICROBIG_DATA"/work/?* && -d $GD2_TICKET_DIR ]] || exit 9\nprintf "%s " "$@" > "{self.code}/called"\n{tail}\n')
                script.chmod(0o755)
                self.assertEqual(quota.ask("antigravity")[0], state)
        called = (self.code / "called").read_text()
        self.assertTrue(called.startswith("--vendor antigravity -- env ") and called.endswith(f"{self.vendors}/antigravity/program/antigravity usage --json "), called)

    def test_admin_sees_the_numbers_of_this_connection_while_they_are_fresh(self):
        self.assertEqual(quota.view(), {})
        self.connect("deepseek", "DEEPSEEK_API_KEY=SECRET")
        self.connect("Not-A-Name")
        good = ("ok", [], dict(kind="balance", amount="5.00", currency="USD"))
        with patch.object(quota, "ask", return_value=good), patch.object(quota, "_settled", return_value=True), patch("builtins.print") as said:
            quota.main()
        said.assert_called_once_with("vendor quota", "deepseek=ok")
        self.assertNotIn("SECRET", quota.QUOTA.read_text())
        self.assertEqual(quota.view(), {"deepseek": dict(state="ok", windows=[], money=good[2])})
        self.assertEqual(quota.view(lambda: quota.time.time() + quota.FRESH_S + 9), {"deepseek": dict(state="failed", windows=[], money=None)})
        kept = json.loads(quota.QUOTA.read_text())["providers"]
        with patch.object(quota, "ask", return_value=("failed", [], None)):
            self.assertEqual(quota.collect(kept), kept)  # one lost answer
            with patch.object(quota, "_connection", return_value=-1):  # connected again, perhaps with another account
                self.assertEqual(quota.collect(kept)["deepseek"]["state"], "failed")
                self.assertEqual(quota.view(), {})

    def test_admin_can_ask_for_a_reading(self):
        folder = quota.QUOTA.parent
        with patch.object(quota, "ASKED", folder / "admin/quota-asked"), patch.object(quota.codex_quota, "QUOTA", folder / "codex.json"):
            quota.QUOTA.touch()
            self.assertIsNone(quota.reading())  # the drop-in of Admin is not installed
            self.assertRaises(OSError, quota.read_again)
            (folder / "admin").mkdir()
            self.assertEqual(quota.reading(), dict(vendors=quota.QUOTA.stat().st_mtime))
            asked = quota.read_again()
            self.assertEqual(quota.read_again(), asked)  # pressed twice
            self.assertGreaterEqual(quota.read_again(lambda: asked + quota.AGAIN_S), asked)
            os.utime(quota.ASKED, (1, 1))
            self.assertGreater(quota.read_again(), 1)
            quota.QUOTA.unlink()
            self.assertIsNone(quota.reading())

    @unittest.skipUnless(os.name == "posix", "flock")
    def test_it_waits_for_a_connection_that_is_being_made(self):
        import fcntl
        with quota.LOADER.open("rb") as held, patch.object(quota, "CONNECTING_S", 0), patch.object(quota, "collect") as collect, patch("builtins.print"):
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(quota.main(), 0)
            collect.assert_not_called()
            fcntl.flock(held, fcntl.LOCK_UN)
            self.assertTrue(quota._settled())


class UnitTests(unittest.TestCase):
    def test_it_runs_without_root_and_changes_no_login(self):
        read = lambda kind: (ROOT / f"systemd/tg-vendor-quota.{kind}").read_text(encoding="utf-8")
        for line in ("User=tglistener", "NoNewPrivileges=yes", "CapabilityBoundingSet=\n", "ProtectSystem=strict", "RuntimeDirectoryMode=0700", "-/etc/tg-triage "):
            self.assertIn(line, read("service"))
        self.assertNotIn("ReadWritePaths", read("service"))
        self.assertIn("PathChanged=/data/agent-vendors\n", read("path"))
        self.assertIn("OnUnitInactiveSec=5min", read("timer"))

    def test_the_button_starts_both_readers(self):
        for name in ("codex", "vendor"):
            self.assertIn(f"PathChanged={quota.ASKED.as_posix()}\n", (ROOT / f"systemd/tg-{name}-quota.path").read_text(encoding="utf-8"))
            self.assertIn("StartLimitIntervalSec=0\n", (ROOT / f"systemd/tg-{name}-quota.service").read_text(encoding="utf-8"))
        self.assertIn(f"RuntimeDirectory={quota.ASKED.parent.name}\n", (ROOT / "systemd/tg-triage-admin.service.d/quota.conf").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
