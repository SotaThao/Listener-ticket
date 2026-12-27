"""Static checks for the agent-team Linux installer, systemd units, and tmpfiles config.

Runs on Windows and Linux without touching the host system.
"""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy" / "agent-team" / "install-agent-team.sh"
BOT_UNIT = ROOT / "systemd" / "agent-team.service"
ADMIN_UNIT = ROOT / "systemd" / "agent-team-admin.service"
TMPFILES = ROOT / "systemd" / "agent-team-tmpfiles.conf"


def parse_systemd_unit(path: Path) -> dict[str, dict[str, list[str]]]:
    """Parse a systemd unit preserving repeated keys (e.g. multiple Environment= lines)."""
    sections: dict[str, dict[str, list[str]]] = {}
    current = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1], {})
            continue
        assert current is not None and "=" in line, f"invalid unit line: {raw!r}"
        key, value = line.split("=", 1)
        current.setdefault(key.strip(), []).append(value.strip())
    return sections


def unit_values(unit: dict[str, dict[str, list[str]]], section: str, key: str) -> list[str]:
    return unit.get(section, {}).get(key, [])


def unit_single(unit: dict[str, dict[str, list[str]]], section: str, key: str) -> str:
    vals = unit_values(unit, section, key)
    assert len(vals) == 1, f"expected single {section}.{key}, got {vals!r}"
    return vals[0]


def unit_env(unit: dict[str, dict[str, list[str]]]) -> dict[str, str]:
    out = {}
    for item in unit_values(unit, "Service", "Environment"):
        key, value = item.split("=", 1)
        out[key] = value
    return out


class AgentTeamPackageStaticTests(unittest.TestCase):
    def test_package_files_exist_with_lf_line_endings(self):
        for path in (SCRIPT, BOT_UNIT, ADMIN_UNIT, TMPFILES):
            self.assertTrue(path.is_file(), f"missing {path}")
            raw = path.read_bytes()
            self.assertNotIn(b"\r\n", raw, f"{path.name} must use LF line endings for Linux")
            self.assertTrue(raw.endswith(b"\n"), f"{path.name} must end with newline")

    def test_bot_service_isolation_and_home_for_gh(self):
        unit = parse_systemd_unit(BOT_UNIT)
        self.assertEqual(unit_single(unit, "Service", "User"), "tglistener")
        self.assertEqual(unit_single(unit, "Service", "Group"), "tglistener")
        self.assertEqual(unit_single(unit, "Service", "SupplementaryGroups"), "codexapp")
        self.assertEqual(unit_single(unit, "Service", "UMask"), "0077")
        self.assertEqual(
            unit_single(unit, "Service", "ExecStart"),
            "/opt/microbig-tools/bin/node /opt/agent-team/current/agent-team/bots/run.mjs /etc/agent-team/settings.json tat-ca",
        )
        self.assertEqual(unit_single(unit, "Service", "ReadWritePaths"), "/data/agent-team")
        for key, expected in (
            ("NoNewPrivileges", "yes"),
            ("CapabilityBoundingSet", ""),
            ("PrivateTmp", "yes"),
            ("ProtectSystem", "strict"),
            ("ProtectHome", "yes"),
            ("RestrictSUIDSGID", "yes"),
            ("LockPersonality", "yes"),
            ("LimitCORE", "0"),
        ):
            self.assertEqual(unit_single(unit, "Service", key), expected, key)

        # Sandbox needs user namespaces and fresh /proc; keep these directives out and explained.
        for forbidden in ("RestrictNamespaces", "ProtectKernelTunables", "ProtectKernelLogs", "ProtectControlGroups"):
            self.assertEqual(unit_values(unit, "Service", forbidden), [], forbidden)
        raw_text = BOT_UNIT.read_text(encoding="utf-8")
        self.assertIn("RestrictNamespaces", raw_text, "comment must explain omitted namespace directives")

        # Writable HOME and XDG paths under /data/agent-team for `gh` when ProtectHome=yes.
        env = unit_env(unit)
        self.assertTrue(env.get("HOME", "").startswith("/data/agent-team/"))
        self.assertTrue(env.get("XDG_CONFIG_HOME", "").startswith("/data/agent-team/"))
        self.assertEqual(env.get("GH_NO_UPDATE_NOTIFIER"), "1")

        # Legacy secrets, sessions, routes, delivery, and ticket dirs must be hidden.
        hidden = set(" ".join(unit_values(unit, "Service", "InaccessiblePaths")).split())
        for must_hide in (
            "-/var/lib/agentfleet",
            "-/etc/tg-triage",
            "-/etc/agentfleet",
            "-/etc/agent-team/secrets",
            "-/var/lib/microbig-delivery",
            "-/run/tg-triage-secretd",
            "-/run/tg-gd2",
            "-/var/lib/tg-triage-secretd",
            "-/var/lib/tg-triage-audit",
            "-/var/lib/tg-triage-codex",
            "-/var/lib/tg-gd2",
            "-/data/agentfleet",
        ):
            self.assertIn(must_hide, hidden, f"missing InaccessiblePaths entry {must_hide}")

        # Shared read-only inputs the five-bot runner genuinely reads must remain visible.
        for must_see in (
            "/var/lib/microbig-review/decisions/microbig-models.json",
            "/run/tg-codex-quota/quota.json",
            "/run/tg-vendor-quota/quota.json",
            "/run/tg-gd2-codex/auth.json",
            "/data/agent-vendors",
        ):
            for entry in hidden:
                clean = entry.lstrip("-")
                self.assertFalse(
                    must_see == clean or must_see.startswith(clean.rstrip("/") + "/"),
                    f"{must_see} is accidentally hidden by {entry}",
                )

    def test_admin_service_isolation_and_runtime(self):
        unit = parse_systemd_unit(ADMIN_UNIT)
        self.assertEqual(unit_single(unit, "Service", "User"), "tglistener")
        self.assertEqual(unit_single(unit, "Service", "Group"), "tglistener")
        self.assertEqual(
            unit_single(unit, "Service", "ExecStart"),
            "/usr/bin/python3 -m tg_triage admin --config /etc/agent-team/admin.toml",
        )
        self.assertEqual(unit_single(unit, "Service", "ReadWritePaths"), "/data/agent-team")
        self.assertEqual(unit_single(unit, "Service", "MemoryMax"), "512M")
        for key, expected in (
            ("UMask", "0077"),
            ("NoNewPrivileges", "yes"),
            ("IPAddressDeny", "any"),
            ("IPAddressAllow", "127.0.0.0/8 100.64.0.0/10"),
            ("RestrictAddressFamilies", "AF_INET AF_UNIX"),
            ("CapabilityBoundingSet", ""),
            ("PrivateDevices", "yes"),
            ("PrivateTmp", "yes"),
            ("ProtectSystem", "strict"),
            ("ProtectHome", "yes"),
            ("ProtectKernelTunables", "yes"),
            ("ProtectKernelModules", "yes"),
            ("ProtectControlGroups", "yes"),
            ("Delegate", "no"),
            ("LimitCORE", "0"),
        ):
            self.assertEqual(unit_single(unit, "Service", key), expected, key)

        env = unit_env(unit)
        self.assertEqual(env.get("PYTHONPATH"), "/opt/agent-team/current/listener/src:/opt/agent-team/current/lib")
        self.assertEqual(env.get("AGENT_TEAM_FILE"), "/data/agent-team/team.sqlite")
        self.assertEqual(env.get("AGENT_TEAM_PROGRAM"), "/opt/agent-team/current/agent-team/core/owner.mjs")
        self.assertEqual(env.get("AGENT_TEAM_NODE"), "/opt/microbig-tools/bin/node")
        self.assertNotIn("EnvironmentFile", unit.get("Service", {}))

        hidden = set(" ".join(unit_values(unit, "Service", "InaccessiblePaths")).split())
        for must_hide in ("-/var/lib/agentfleet", "-/etc/tg-triage", "-/etc/agentfleet", "-/var/lib/microbig-delivery", "-/data/agentfleet"):
            self.assertIn(must_hide, hidden)
        self.assertNotIn("-/etc/agent-team/secrets", hidden)

    def test_tmpfiles_only_touches_data_agent_team(self):
        lines = [line.strip() for line in TMPFILES.read_text(encoding="utf-8").splitlines() if line.strip() and not line.strip().startswith("#")]
        self.assertGreaterEqual(len(lines), 2)
        for line in lines:
            parts = line.split()
            self.assertTrue(parts[1].startswith("/data/agent-team"), f"tmpfiles path outside /data/agent-team: {line}")

    def test_installer_script_contract_and_safety(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#!/bin/bash\n"))
        self.assertIn("set -euo pipefail", text)
        self.assertIn("flock -n", text)
        self.assertIn("systemd-analyze verify", text)
        self.assertIn("admin-passwd --out", text)
        self.assertIn("src.backup(dst)", text)
        self.assertIn("only_agent_team = true", text)

        for subcmd in ("install)", "enable)", "rollback)", "disable)", "status)", "remove)"):
            self.assertIn(subcmd, text)

        # Must never pass insecure password or skip-check flags.
        for bad_flag in ("--password", "--skip-", "--no-check", "--force", "ADMIN_PASSWORD"):
            self.assertNotIn(bad_flag, text, f"forbidden option or env in installer: {bad_flag}")

        # Must never touch legacy systemd services via systemctl.
        for line in text.splitlines():
            if "systemctl " in line and not line.lstrip().startswith("#"):
                for legacy in ("tg-triage", "microbig-", "tg-gd2"):
                    self.assertNotIn(legacy, line, f"installer must never touch legacy unit: {line}")

        # `remove` must never delete /data/agent-team or /etc/agent-team.
        remove_match = re.search(r"cmd_remove\(\)\s*\{(.*?)\n\}", text, re.S)
        self.assertIsNotNone(remove_match)
        remove_body = remove_match.group(1)
        self.assertNotIn('rm -rf "$DATA_DIR"', remove_body)
        self.assertNotIn('rm -rf "$ETC_DIR"', remove_body)
        self.assertNotIn("/data/agent-team", remove_body)
        self.assertNotIn("/etc/agent-team", remove_body)

        # No hardcoded secrets or tokens in script or units.
        secret_re = re.compile(r"\b(?:gh[opusr]_[A-Za-z0-9_]{10,}|github_pat_[A-Za-z0-9_]{10,}|sk-[A-Za-z0-9_-]{20,})\b")
        for path in (SCRIPT, BOT_UNIT, ADMIN_UNIT, TMPFILES):
            self.assertIsNone(secret_re.search(path.read_text(encoding="utf-8")), f"secret-like literal in {path.name}")

    @unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "needs bash on Linux or macOS")
    def test_telethon_is_found_with_its_dist_info_or_named_as_missing(self):
        text = SCRIPT.read_text(encoding="utf-8")
        body = re.search(r"^find_telethon\(\) \{.*?^\}$", text, re.S | re.M).group(0)
        # Told before anything is written, and copied into the release.
        self.assertLess(text.index("missing+=(\"Thiếu gói cho tài khoản Telegram"), text.index('stage/lib/"'))
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "lib" / "python3.12" / "site-packages"

            def find():
                return subprocess.run(["bash", "-c", body + "\nfind_telethon"], capture_output=True, text=True,
                                      env={"PATH": os.environ["PATH"], "PYTHON_BIN": sys.executable, "VENV_DIR": tmp})

            def put(name, version, folder):
                (site / name).mkdir(parents=True, exist_ok=True)
                (site / name / "__init__.py").write_text("", encoding="utf-8")
                (site / folder).mkdir()
                (site / folder / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")

            self.assertEqual((find().returncode, find().stderr.strip()), (1, "telethon, pyaes, rsa, pyasn1"))
            put("telethon", "1.44.0", "Telethon-1.44.0.dist-info")
            put("pyaes", "1.6.1", "pyaes-1.6.1.dist-info")
            put("rsa", "4.9.1", "rsa-4.9.1.dist-info")
            old = find()
            self.assertEqual(old.returncode, 1)
            self.assertIn("1.44.0", old.stderr)
            self.assertIn("pyasn1", old.stderr)
            shutil.rmtree(site / "Telethon-1.44.0.dist-info")
            put("telethon", "1.46.0", "telethon-1.46.0.dist-info")
            put("pyasn1", "0.6.1", "pyasn1-0.6.1.dist-info")
            good = find()
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertEqual([Path(line).name for line in good.stdout.splitlines()],
                             ["telethon", "telethon-1.46.0.dist-info", "pyaes", "pyaes-1.6.1.dist-info", "rsa", "rsa-4.9.1.dist-info", "pyasn1", "pyasn1-0.6.1.dist-info"])

    def test_installer_script_passes_bash_syntax_check(self):
        bash = shutil.which("bash")
        if not bash:
            git = shutil.which("git")
            if git:
                candidate = Path(git).resolve().parents[1] / "bin" / "bash.exe"
                if candidate.is_file():
                    bash = str(candidate)
        if not bash:
            self.skipTest("bash not available on PATH")
        res = subprocess.run([bash, "-n", str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
