"""Portable checks of the actual LaunchAgent generator and release transitions."""
from argparse import Namespace
import importlib.util
import json
from pathlib import Path
import plistlib
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "deploy/agent-team"
ENTRY = FILES / "install-agent-team-macos.sh"
SPEC = importlib.util.spec_from_file_location("installer", FILES / "macos_install.py")
mac = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mac)


class MacInstallerTests(unittest.TestCase):
    def test_package_and_command_contract(self):
        for path in (ENTRY, FILES / "macos_install.py", FILES / "macos_admin.py",
                     ROOT / ".github/scripts/test_agent_team_macos_install.py"):
            raw = path.read_bytes()
            self.assertNotIn(b"\r", raw)
            self.assertTrue(raw.endswith(b"\n"))
            self.assertNotRegex(raw.decode(), r"systemctl|/opt/agentfleet|/etc/agent-team|/proc/|"
                                r"gh[opusr]_\w{10,}|github_pat_\w+|sk-[\w-]{20,}|--password")
        self.assertIn("umask 077", ENTRY.read_text(encoding="utf-8"))
        code = Path(mac.__file__).read_text(encoding="utf-8")
        for word in ("install", "enable", "disable", "status", "rollback", "remove", "bootstrap",
                     "bootout", "kickstart", "pmset", "flock", "--dia-chi", "--cong-admin", "--cong-may"):
            self.assertIn(word, code)
        admin = (FILES / "macos_admin.py").read_text(encoding="utf-8")
        for word in ("isatty()", "write_password_hash", "0o600", "only_agent_team"):
            self.assertIn(word, admin)

    def test_launch_agents(self):
        rel = Path("Application Support/A&B/releases/release-1")
        tools = ["/opt/homebrew/bin/node", "/usr/bin/git", "/usr/local/bin/gh"]
        for label in mac.LABELS:
            raw = mac.plist(rel, label, tools)
            self.assertNotIn(b"\r", raw)
            self.assertNotIn(b"admin-password", raw)
            job = plistlib.loads(raw)
            self.assertEqual(job["Label"], label)
            self.assertEqual(job["Umask"], 0o077)
            self.assertTrue(job["RunAtLoad"])
            self.assertEqual(job["KeepAlive"], {"SuccessfulExit": False})
            env = job["EnvironmentVariables"]
            self.assertEqual(env["HOME"], str(mac.DATA / ".home"))
            if label == mac.BOT:
                self.assertEqual(job["ProgramArguments"], [tools[0], str(rel / "agent-team/bots/run.mjs"),
                                                           str(mac.SETTINGS), "tat-ca"])
                self.assertEqual(env["AGENT_TEAM_PYTHON"], str(rel / ".venv/bin/python"))
            else:
                self.assertEqual(job["ProgramArguments"], [str(rel / ".venv/bin/python"),
                                                           str(rel / "macos_admin.py"), "serve", str(mac.ADMIN)])
                self.assertEqual(env["AGENT_TEAM_ONLY"], "1")
                self.assertEqual(env["AGENT_TEAM_FILE"], str(mac.DATA / "team.sqlite"))
                self.assertEqual(env["AGENT_TEAM_NODE"], tools[0])

    def test_bind_and_ports(self):
        self.assertFalse(mac.validate("127.0.0.1", 8788, 8790))
        self.assertTrue(mac.validate("100.64.0.1", 1024, 65535))
        for host in ("0.0.0.0", "::", "192.0.2.1", "100.128.0.1", "localhost"):
            with self.assertRaises(ValueError):
                mac.validate(host, 8788, 8790)
        for port in (0, 1023, 8788, 65536, "8790"):
            with self.assertRaises(ValueError):
                mac.validate("127.0.0.1", 8788, port)

    def test_existing_configuration(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "admin.toml"
            settings = Path(tmp) / "settings.json"
            config.write_text('[admin]\nbind="100.64.0.1:9876"\nonly_agent_team=true\n')
            cfg = {"home": str(mac.DATA), "cong_may": {"dia_chi": "100.64.0.1", "cong": 9877}}
            with patch.multiple(mac, ADMIN=config, SETTINGS=settings):
                settings.write_text(json.dumps(cfg))
                self.assertEqual(mac.configuration(Namespace()), ("100.64.0.1", 9876, 9877))
                cfg["cong_may"]["dia_chi"] = "0.0.0.0"
                settings.write_text(json.dumps(cfg))
                with self.assertRaises(ValueError):
                    mac.configuration(Namespace())

    def test_failed_upgrade_restores_previous_and_running_release(self):
        links = dict(current="good", previous="older", staged="bad")
        with patch.multiple(mac, release=links.get, point=links.__setitem__, AGENTS=Mock(),
                            pid=lambda _: 42, stop=lambda: None, backup=lambda: None,
                            check_admin=lambda *_: None), patch.object(mac, "start", side_effect=[
                                RuntimeError("bad release"), None]) as start:
            with self.assertRaisesRegex(RuntimeError, "bad release"):
                mac.activate("enable", None)
            self.assertEqual(links, dict(current="good", previous="older", staged=None))
            self.assertEqual([c.args[0] for c in start.call_args_list], ["bad", "good"])

    def test_interrupted_switch_keeps_way_back(self):
        links = dict(current="bad", previous="good", staged="bad")
        with patch.multiple(mac, release=links.get, point=links.__setitem__, AGENTS=Mock(),
                            pid=lambda _: 42, stop=lambda: None, backup=lambda: None,
                            check_admin=lambda *_: None), patch.object(mac, "start", side_effect=[
                                RuntimeError("bad release"), None]) as start:
            with self.assertRaisesRegex(RuntimeError, "bad release"):
                mac.activate("enable", None)
            self.assertEqual(links, dict(current="good", previous=None, staged=None))
            self.assertEqual([c.args[0] for c in start.call_args_list], ["bad", "good"])

    def test_sqlite_retention(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(mac, "DATA", Path(tmp)), \
                patch.object(mac, "private_dir", lambda p: p.mkdir(exist_ok=True)):
            db = sqlite3.connect(mac.DATA / "team.sqlite")
            try:
                db.execute("CREATE TABLE sample (id INTEGER)")
                for _ in range(6):
                    mac.backup()
            finally:
                db.close()
            backups = list((mac.DATA / "backups").glob("*.sqlite"))
            self.assertEqual(len(backups), 5)
            copy = sqlite3.connect(backups[0])
            try:
                self.assertEqual(copy.execute("SELECT * FROM sample").fetchall(), [])
            finally:
                copy.close()

    def test_admin_without_private_listener(self):
        subprocess.run([sys.executable, "-I", "-B", "-S", "-c",
                        "import sys; sys.path.insert(0, sys.argv[1]); import tg_triage.admin; "
                        "assert 'agentfleet_common' not in sys.modules; "
                        "from tg_triage import classification_log as log; "
                        "import unittest; unittest.TestCase().assertRaises(ModuleNotFoundError, "
                        "log.capture_text, 'must require redaction')",
                        str(ROOT / "listener/src")], check=True)
