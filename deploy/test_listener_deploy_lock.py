"""X3 — the GĐ2 driver never swaps Listener code outside the shared writer lease."""

import configparser
import io
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from . import agentfleet_deploy as driver


class ControllerFixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / "listener.toml"
        self.secret_dir = self.root / "secrets"
        self.secret_dir.mkdir(mode=0o750)
        self.active_audit = self.root / "var/lib/tg-triage-audit/secrets-audit.log"
        self.legacy_audit = self.root / "var/log/tg-triage/secrets-audit.log"
        self.enterContext(patch.object(driver, "LISTENER_AUDIT", self.active_audit))
        self.enterContext(patch.object(driver, "LISTENER_LEGACY_AUDIT", self.legacy_audit))
        self.config.write_text(
            f"[secrets]\ndir = {json.dumps(self.secret_dir.as_posix())}\n", encoding="utf-8")
        self.code = self.root / "code"
        self.prefix = self.code / ".venv"
        self.site = self.prefix / "site"
        self.site.mkdir(parents=True)
        self.installed = self.code / "release.txt"
        self.installed.write_text("bafedbf", encoding="ascii")
        self.envfile = self.root / "tg-triage.env"
        self.envfile.write_bytes(b"GH_REPO=test/project\nTG_TRIAGE_MODE=live\n")
        self.state_dir = self.root / "state"
        self.state_dir.mkdir(mode=0o700)
        self.stage = self.root / "stage"
        source = self.stage / "source" / "listener"
        source.mkdir(parents=True)
        (source / "pyproject.toml").write_text("[project]\ndependencies=[]\n", encoding="utf-8")
        self.receipts = self.state_dir / "secret-notice-receipts.sqlite3"
        self.receipts.write_bytes(b"existing receipt state")
        self.key = self.secret_dir / "gh-token"
        self.key.write_bytes(b"synthetic-current-key\n")
        self.key.chmod(0o640)
        self.database = self.state_dir / "triage.sqlite3"
        self.db = sqlite3.connect(self.database)
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE events (label TEXT)")
        self.db.execute("INSERT INTO events VALUES ('before')")
        self.db.commit()

        self.calls, self.lease = [], []
        self.active = "active"
        self.fail_health = False
        self.unit_load = {unit: "loaded" for unit in driver.LISTENER_WEB_UNITS}
        self.helper_rw_paths = [self.active_audit.parent, self.legacy_audit.parent]
        self.web_active = {driver.LISTENER_ADMIN: "active", driver.LISTENER_HELPER: "inactive"}
        self.start_failures = set()
        self.sync_unit_dir = self.root / "units"
        self.sync_unit_dir.mkdir()
        self.sync_unit_bytes = {unit: f"[Unit]\nDescription=Reviewed {unit} fixture\n".encode("ascii")
                                for unit in driver.LISTENER_SYNC_UNITS}
        self.enterContext(patch.object(driver, "LISTENER_SYNC_UNIT_DIR", self.sync_unit_dir))
        self.sync_states = {unit: dict(LoadState="not-found", ActiveState="inactive", UnitFileState="disabled")
                            for unit in driver.LISTENER_SYNC_UNITS}
        self.app_unit_bytes = {unit: f"[Unit]\nDescription=Reviewed {unit} fixture\n".encode("ascii")
                               for unit in driver.LISTENER_APP_UNITS}
        self.app_socket = dict(LoadState="not-found", ActiveState="inactive", UnitFileState="disabled")
        self.app_account_error = None
        self.app_account_calls = 0
        self.dropin = self.root / "bot.d" / "codex-app.conf"
        self.enterContext(patch.object(driver, "LISTENER_APP_DROPIN", self.dropin))
        self.app_group_present = True
        self.enterContext(patch.object(driver, "codex_app_group_exists",
                                       side_effect=lambda name: self.app_group_present and name == "tgcodex"))
        self.missing_blob = None
        self.settings = driver.Settings(
            "listener", self.stage, self.code, self.config, self.state_dir,
            self.root / "backups", "fake-python", (self.site,), self.prefix,
            "fake-listener", "fake-other", systemctl="fake-systemctl", journalctl="fake-journal",
            health_wait=0, test_paths=True)
        self.deployer = driver.Deployment(self.settings, runner=self.run_command,
                                          sleep=lambda delay: None, writer_lock=self.lock,
                                          recovery_check=lambda: None, provisioning_check=lambda: None,
                                          app_account_check=self.app_account)
        self.audit_ancestors = self.enterContext(patch.object(self.deployer, "helper_audit_ancestors_safe", return_value=True))
        self.manifest = {
            "wheel": "package.whl", "commit": "reviewed", "wheel_sha256": "fakehash",
            "source_files": {driver.LISTENER_HELPER_STAGE: "reviewed-helper"},
        }
        self.enterContext(patch.object(driver, "verify_stage", return_value=self.manifest))
        self.enterContext(patch.object(driver, "guard_environment", return_value={"allowed_removed": []}))
        self.enterContext(patch.object(self.deployer, "test_package", return_value={"passed": True}))
        self.enterContext(patch.object(self.deployer, "verify_installed", return_value={"bytes_match": True}))

    @contextmanager
    def lock(self, config, *, test_paths):
        self.assertEqual(config, self.config)
        self.assertTrue(test_paths)
        self.assertNotEqual(self.lease[-1:] if self.lease else [], ["acquired"])
        self.lease.append("acquired")
        try:
            yield
        finally:
            self.lease.append("released")

    def run_command(self, args, **kwargs):
        self.calls.append(tuple(str(arg) for arg in args))
        if args[0] == "git":
            self.assertIn(self.manifest["commit"], " ".join(args))
            source = args[-1].split(":")[-1]
            unit = source.removeprefix("systemd/")
            self.assertIn(unit, driver.LISTENER_SYNC_UNITS + driver.LISTENER_APP_UNITS)
            if "ls-tree" in args:
                entry = f"100644 blob {'2' * 40}\t{source}\n"
                return SimpleNamespace(stdout=entry if unit != self.missing_blob else "")
            self.assertIn("cat-file", args)
            self.assertIn(self.manifest["commit"] + ":" + source, args)
            return SimpleNamespace(stdout={**self.sync_unit_bytes, **self.app_unit_bytes}[unit].decode("ascii"))
        if args[0] == "fake-systemctl":
            if args[1:] == ["daemon-reload"]:
                self.assertEqual(self.lease[-1:], ["acquired"])
                for unit, content in {**self.sync_unit_bytes, **self.app_unit_bytes}.items():
                    path = self.sync_unit_dir / unit
                    if not path.exists():
                        continue
                    self.assertEqual(path.read_bytes(), content)
                    if unit == driver.LISTENER_APP_SOCKET:
                        self.app_socket["LoadState"] = "loaded"
                    elif unit in self.sync_states:
                        self.sync_states[unit]["LoadState"] = "loaded"
                return SimpleNamespace(stdout="")
            verb, unit = args[1:3]
            if verb in ("disable", "enable") and unit == "--runtime":
                unit = args[3]
            if unit == driver.LISTENER_APP_INSTANCES:
                self.assertEqual(verb, "stop")
                return SimpleNamespace(stdout="")
            if unit == driver.LISTENER_APP_SOCKET:
                if verb == "show":
                    return SimpleNamespace(stdout="".join(f"{key}={value}\n" for key, value in self.app_socket.items()))
                self.assertIn(verb, ("stop", "disable"), f"deploy unexpectedly invoked {verb} for the App Server socket")
                self.assertEqual(self.lease[-1:], ["acquired"])
                if verb == "stop":
                    self.app_socket["ActiveState"] = "inactive"
                else:
                    self.app_socket["UnitFileState"] = "disabled"
                return SimpleNamespace(stdout="")
            if unit in driver.LISTENER_SYNC_UNITS:
                state = self.sync_states[unit]
                if verb == "show":
                    return SimpleNamespace(stdout="".join(f"{key}={value}\n" for key, value in state.items()))
                self.assertEqual(self.lease[-1:], ["acquired"])
                if verb == "stop":
                    state["ActiveState"] = "inactive"
                elif verb == "disable":
                    self.assertEqual(unit, driver.LISTENER_SYNC_TIMER)
                    state["UnitFileState"] = "disabled"
                elif verb in ("enable", "start"):
                    self.assertEqual(unit, driver.LISTENER_SYNC_TIMER)
                    self.assertTrue((self.site / driver.LISTENER_SYNC_STATUS_SOURCE).is_file())
                    if verb == "enable":
                        state["UnitFileState"] = "enabled-runtime" if "--runtime" in args else "enabled"
                    else:
                        state["ActiveState"] = "active"
                else:
                    self.fail(f"deploy unexpectedly invoked {verb} for code-sync")
                return SimpleNamespace(stdout="")
            if verb == "show":
                if "--property=ReadWritePaths" in args:
                    paths = " ".join(path.as_posix() for path in self.helper_rw_paths)
                    return SimpleNamespace(stdout=f"LoadState={self.unit_load[unit]}\nReadWritePaths={paths}\n")
                if "--property=LoadState" in args:
                    return SimpleNamespace(
                        stdout=f"LoadState={self.unit_load[unit]}\nActiveState={self.web_active[unit]}\n")
                state = self.active if unit == "fake-listener" else "active"
                pid = 12 if state == "active" else 0
                return SimpleNamespace(stdout=f"MainPID={pid}\nNRestarts=0\nActiveState={state}\n")
            if unit == "fake-listener":
                self.assertEqual(self.lease[-1:], ["acquired"])
                self.active = "active" if verb == "start" else "inactive"
            elif unit not in driver.LISTENER_WEB_UNITS or verb not in ("stop", "start"):
                self.fail("deploy unexpectedly changed another service")
            elif verb == "stop":
                self.assertEqual(self.lease[-1:], ["acquired"])
                self.web_active[unit] = "inactive"
            else:
                self.assertEqual(self.lease[-1:], ["released"], "Web startup must be outside the writer lease")
                if unit == driver.LISTENER_HELPER:
                    self.assertTrue((self.site / driver.LISTENER_HELPER_SOURCE).is_file())
                if unit == driver.LISTENER_ADMIN and self.web_active[driver.LISTENER_HELPER] != "active":
                    # The GĐ2 unit declares Wants=secretd, even if the restored wheel is GĐ1.
                    self.assertIn("--job-mode=ignore-dependencies", args)
                if unit in self.start_failures:
                    raise subprocess.CalledProcessError(1, args, stderr="do not print this")
                self.web_active[unit] = "active"
            return SimpleNamespace(stdout="")
        if args[0] == "fake-python" and args[1:3] == ["-m", "pip"]:
            self.assertEqual(self.lease[-1:], ["acquired"])
            self.assertIn("--no-index", args)
            self.mark_installed("GĐ2", helper=True)
            self.mark_sync_installed(driver.LISTENER_SYNC_STAGE in self.manifest["source_files"],
                                     status=driver.LISTENER_SYNC_STATUS_STAGE in self.manifest["source_files"])
            self.mark_app_installed(driver.LISTENER_APP_STAGE in self.manifest["source_files"])
            staged = self.stage / "source" / driver.LISTENER_STORE_STAGE
            if staged.exists():
                (self.site / driver.LISTENER_STORE_SOURCE).write_bytes(staged.read_bytes())
            return SimpleNamespace(stdout="")
        if args[0] == "fake-journal":
            return SimpleNamespace(stdout="new PID ERROR failed test readiness" if self.fail_health else "")
        self.fail(f"unexpected fake command {args[0]}")

    def mark_installed(self, release, *, helper):
        self.installed.write_text(release, encoding="utf-8")
        source = self.site / driver.LISTENER_HELPER_SOURCE
        if helper:
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_text("# synthetic helper in restored wheel\n", encoding="ascii")
        else:
            source.unlink(missing_ok=True)

    def web_starts(self):
        return [call[2:] for call in self.calls
                if call[1] == "start" and call[2] in driver.LISTENER_WEB_UNITS]

    def mark_sync_installed(self, installed, *, status=None):
        for module, exists in (
            (driver.LISTENER_SYNC_SOURCE, installed),
            (driver.LISTENER_SYNC_STATUS_SOURCE, installed if status is None else status),
        ):
            path = self.site / module
            if exists:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("# synthetic sync module\n", encoding="ascii")
            else:
                path.unlink(missing_ok=True)

    def app_account(self):
        self.app_account_calls += 1
        if self.app_account_error:
            raise driver.DeploymentError(self.app_account_error)

    def mark_app_installed(self, installed):
        path = self.site / driver.LISTENER_APP_SOURCE
        if installed:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# synthetic App Server wiring\n", encoding="ascii")
        else:
            path.unlink(missing_ok=True)

    def stage_app(self):
        self.manifest["commit"] = "1" * 40
        self.manifest["source_files"][driver.LISTENER_APP_STAGE] = "reviewed-app-server"

    def app_actions(self):
        return [call[1:] for call in self.calls if call[0] == "fake-systemctl"
                and (call[1] == "daemon-reload" or
                     (call[1] != "show" and call[-1] in (driver.LISTENER_APP_SOCKET, driver.LISTENER_APP_INSTANCES)))]

    def stage_sync(self):
        self.manifest["commit"] = "1" * 40
        for path in (driver.LISTENER_SYNC_STAGE, driver.LISTENER_SYNC_STATUS_STAGE):
            self.manifest["source_files"][path] = "reviewed-code-sync"

    def sync_actions(self):
        return [call[1:] for call in self.calls if call[0] == "fake-systemctl"
                and (call[1] == "daemon-reload" or
                     (call[1] != "show" and call[-1] in driver.LISTENER_SYNC_UNITS))]

    def set_sync_state(self, *, enabled="enabled", active="active", service="inactive"):
        self.sync_states[driver.LISTENER_SYNC_TIMER].update(
            LoadState="loaded", ActiveState=active, UnitFileState=enabled)
        self.sync_states[driver.LISTENER_SYNC_SERVICE].update(
            LoadState="loaded", ActiveState=service, UnitFileState="static")

    def test_s1_installs_commit_bound_service_and_timer_without_activating(self):
        self.stage_sync()
        result = self.deployer.deploy()
        self.assertTrue(result["success"])
        self.assertEqual(result["code_sync_units_installed"], list(driver.LISTENER_SYNC_UNITS))
        self.assertIsNone(result["code_sync_timer_before"])
        for unit, content in self.sync_unit_bytes.items():
            self.assertEqual((self.sync_unit_dir / unit).read_bytes(), content)
        self.assertEqual(self.sync_actions(), [("daemon-reload",)])
        self.assertEqual(self.sync_states[driver.LISTENER_SYNC_TIMER]["ActiveState"], "inactive")
        self.assertEqual(self.sync_states[driver.LISTENER_SYNC_TIMER]["UnitFileState"], "disabled")

    def test_s1_missing_commit_timer_fails_before_systemd_or_wheel_changes(self):
        self.stage_sync()
        self.missing_blob = driver.LISTENER_SYNC_TIMER
        with self.assertRaisesRegex(driver.DeploymentError, "verified stage commit"):
            self.deployer.deploy()
        self.assertTrue(self.calls)
        self.assertTrue(all(call[0] == "git" for call in self.calls))
        self.assertEqual(list(self.sync_unit_dir.iterdir()), [])

    def test_s1_masked_timer_or_service_blocks_install_before_stopping_any_unit(self):
        self.stage_sync()
        for unit, mask in ((driver.LISTENER_SYNC_TIMER, "masked"), (driver.LISTENER_SYNC_SERVICE, "masked-runtime")):
            with self.subTest(unit=unit, mask=mask):
                self.set_sync_state()
                self.sync_states[unit]["LoadState"] = "masked"
                self.sync_states[unit]["UnitFileState"] = mask
                self.calls.clear()
                with self.assertRaisesRegex(driver.DeploymentError, "code sync is masked"):
                    self.deployer.deploy()
                self.assertTrue(all(call[0] == "git" or call[1] == "show" for call in self.calls))
                self.assertEqual(list(self.sync_unit_dir.iterdir()), [])
                self.assertEqual(self.active, "active")

    def test_s1_deploy_waits_for_oneshot_then_refreshes_without_restart(self):
        self.stage_sync()
        self.mark_sync_installed(True)
        self.set_sync_state(service="activating")
        for unit in driver.LISTENER_SYNC_UNITS:
            (self.sync_unit_dir / unit).write_bytes(b"old fixture")
        timer_before = self.sync_states[driver.LISTENER_SYNC_TIMER].copy()
        waited = []

        def finish_oneshot(delay):
            if delay > 0:
                self.assertFalse(any(call[1] == "stop" for call in self.calls))
                waited.append(delay)
                self.sync_states[driver.LISTENER_SYNC_SERVICE]["ActiveState"] = "inactive"

        moments = iter((0, 181))
        self.deployer.clock = lambda: next(moments, 181)
        self.deployer.sleep = finish_oneshot
        result = self.deployer.deploy()
        self.assertEqual(waited, [1])
        self.assertEqual(self.sync_actions(), [("daemon-reload",)])
        self.assertEqual(self.sync_states[driver.LISTENER_SYNC_TIMER], timer_before)
        self.assertEqual(result["code_sync_timer_before"], timer_before)
        backup = json.loads((Path(result["backup_path"]) / "backup.json").read_text(encoding="utf-8"))
        self.assertEqual(backup["code_sync_timer_before"], timer_before)

    def test_s1_wait_timeout_never_stops_bot_or_replaces_wheel(self):
        self.stage_sync()
        self.set_sync_state(service="activating")
        self.deployer.clock = iter((0, driver.LISTENER_SYNC_WAIT_S)).__next__
        with self.assertRaisesRegex(driver.DeploymentError, "oneshot finishes"):
            self.deployer.deploy()
        self.assertEqual(self.active, "active")
        self.assertTrue(all(call[0] == "git" or call[1] == "show" for call in self.calls))

    def test_s1_compatible_rollback_does_not_restart_sync_units(self):
        self.stage_sync()
        self.mark_sync_installed(True)
        self.set_sync_state()
        deployment = self.deployer.deploy()
        self.calls.clear()
        self.deployer.rollback(Path(deployment["backup_path"]))
        self.assertEqual(self.sync_actions(), [])
        self.assertTrue((self.site / driver.LISTENER_SYNC_SOURCE).is_file())

    def test_s1_rollback_without_timer_compatible_code_disables_before_swap(self):
        self.stage_sync()
        # A pre-timer build with the service but no status reader is incompatible.
        self.mark_sync_installed(True, status=False)
        deployment = self.deployer.deploy()
        self.set_sync_state(enabled="enabled-runtime", service="activating")
        self.calls.clear()
        run = self.deployer.runner

        def check(args, **kwargs):
            if args[1] in ("stop", "disable") and args[-1] in driver.LISTENER_SYNC_UNITS:
                self.assertTrue((self.site / driver.LISTENER_SYNC_STATUS_SOURCE).is_file())
            return run(args, **kwargs)

        self.deployer.runner = check
        self.deployer.rollback(Path(deployment["backup_path"]))
        self.assertEqual(self.sync_actions(), [
            ("stop", driver.LISTENER_SYNC_TIMER),
            ("disable", "--runtime", driver.LISTENER_SYNC_TIMER),
            ("stop", driver.LISTENER_SYNC_SERVICE),
        ])
        self.assertEqual(self.sync_states[driver.LISTENER_SYNC_TIMER]["ActiveState"], "inactive")
        self.assertEqual(self.sync_states[driver.LISTENER_SYNC_TIMER]["UnitFileState"], "disabled")
        self.assertFalse((self.site / driver.LISTENER_SYNC_STATUS_SOURCE).exists())

    def test_s1_auto_rollback_without_sync_leaves_installed_timer_disabled(self):
        self.stage_sync()
        self.fail_health = True
        with self.assertRaises(driver.DeploymentError) as failure:
            self.deployer.deploy()
        result = json.loads(str(failure.exception))
        self.assertTrue(result["rollback"]["restored"])
        self.assertEqual(self.sync_actions(), [
            ("daemon-reload",),
            ("stop", driver.LISTENER_SYNC_TIMER),
            ("disable", driver.LISTENER_SYNC_TIMER),
            ("stop", driver.LISTENER_SYNC_SERVICE),
        ])
        self.assertEqual(self.sync_states[driver.LISTENER_SYNC_TIMER]["UnitFileState"], "disabled")
        self.assertFalse((self.site / driver.LISTENER_SYNC_SOURCE).exists())

    def test_s1_failed_downgrade_restores_previous_timer_enablement_and_activity(self):
        self.fail_health = True
        for enabled, active in (("enabled", "active"), ("enabled", "inactive"),
                                ("enabled-runtime", "active"), ("disabled", "active")):
            with self.subTest(enabled=enabled, active=active):
                self.mark_sync_installed(True)
                self.set_sync_state(enabled=enabled, active=active)
                before = self.sync_states[driver.LISTENER_SYNC_TIMER].copy()
                self.calls.clear()
                with self.assertRaises(driver.DeploymentError) as failure:
                    self.deployer.deploy()
                result = json.loads(str(failure.exception))
                self.assertTrue(result["rollback"]["restored"])
                self.assertEqual(result["code_sync_timer_before"], before)
                self.assertEqual(self.sync_states[driver.LISTENER_SYNC_TIMER], before)
                expected = [
                    ("stop", driver.LISTENER_SYNC_TIMER),
                    ("disable", *(("--runtime",) if enabled == "enabled-runtime" else ()), driver.LISTENER_SYNC_TIMER),
                    ("stop", driver.LISTENER_SYNC_SERVICE),
                ]
                if enabled != "disabled":
                    opts = ("--runtime",) if enabled == "enabled-runtime" else ()
                    expected.append(("enable", *opts, driver.LISTENER_SYNC_TIMER))
                if active == "active":
                    expected.append(("start", driver.LISTENER_SYNC_TIMER))
                self.assertEqual(self.sync_actions(), expected)
                self.assertTrue((self.site / driver.LISTENER_SYNC_STATUS_SOURCE).is_file())

    def use_app_server(self):
        self.config.write_text(self.config.read_text(encoding="utf-8")
                               + '\n[code_repro]\ntransport = "app_server"\n', encoding="utf-8")

    def test_app_installs_commit_bound_units_inert(self):
        self.stage_app()
        self.use_app_server()
        result = self.deployer.deploy()
        self.assertTrue(result["success"])
        self.assertEqual(result["codex_app_units_installed"], list(driver.LISTENER_APP_UNITS))
        self.assertNotIn("code_sync_units_installed", result)
        self.assertIsNone(result["codex_app_socket_before"])
        self.assertEqual(self.app_account_calls, 1)
        for unit, content in self.app_unit_bytes.items():
            self.assertEqual((self.sync_unit_dir / unit).read_bytes(), content)
        # Files and daemon-reload only: enabling is the Owner's explicit `codex-app enable`.
        self.assertEqual(self.app_actions(), [("daemon-reload",)])
        self.assertEqual(self.app_socket["UnitFileState"], "disabled")
        self.assertEqual(self.app_socket["ActiveState"], "inactive")
        backup = json.loads((Path(result["backup_path"]) / "backup.json").read_text(encoding="utf-8"))
        self.assertIsNone(backup["codex_app_socket_before"])

    def test_app_deploy_never_installs_or_removes_the_bot_dropin(self):
        self.stage_app()
        self.use_app_server()
        self.assertTrue(self.deployer.deploy()["success"])
        self.assertFalse(self.dropin.exists())
        self.assertFalse(self.dropin.parent.exists())
        # An existing drop-in is left exactly as the Owner's `codex-app enable` wrote it.
        self.dropin.parent.mkdir()
        self.dropin.write_bytes(b"[Service]\nSupplementaryGroups=tgcodex\n")
        self.assertTrue(self.deployer.deploy()["success"])
        self.assertEqual(self.dropin.read_bytes(), b"[Service]\nSupplementaryGroups=tgcodex\n")

    def test_deploy_stops_before_the_bot_when_the_dropin_names_a_missing_group(self):
        self.dropin.parent.mkdir()
        self.dropin.write_text("[Service]\nSupplementaryGroups=tgcodex\n", encoding="ascii")
        self.app_group_present = False
        for staged in (False, True):
            with self.subTest(app_staged=staged):
                if staged:
                    self.stage_app()
                self.calls.clear()
                with self.assertRaisesRegex(driver.DeploymentError, "tgcodex.*does not exist.*would not start"):
                    self.deployer.deploy()
                # Nothing was asked of systemd, git or the wheel: the bot never stopped.
                self.assertEqual(self.calls, [])
                self.assertEqual(self.active, "active")
                self.assertEqual(self.installed.read_text(encoding="ascii"), "bafedbf")
        self.app_group_present = True
        self.assertTrue(self.deployer.deploy()["success"])

    def test_deploy_without_a_dropin_ignores_a_missing_group(self):
        self.app_group_present = False
        self.assertTrue(self.deployer.deploy()["success"])
        driver.codex_app_group_exists.assert_not_called()

    def test_rollback_stops_before_the_bot_when_the_dropin_names_a_missing_group(self):
        deployment = self.deployer.deploy()
        self.dropin.parent.mkdir()
        self.dropin.write_text("[Service]\nSupplementaryGroups=tgcodex\n", encoding="ascii")
        self.app_group_present = False
        self.calls.clear()
        with self.assertRaisesRegex(driver.DeploymentError, "tgcodex.*does not exist"):
            self.deployer.rollback(Path(deployment["backup_path"]))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.active, "active")

    def test_app_with_sync_installs_both_sets_with_one_reload(self):
        self.stage_sync()
        self.stage_app()
        self.use_app_server()
        result = self.deployer.deploy()
        self.assertEqual(result["code_sync_units_installed"], list(driver.LISTENER_SYNC_UNITS))
        self.assertEqual(result["codex_app_units_installed"], list(driver.LISTENER_APP_UNITS))
        self.assertEqual(self.sync_actions(), [("daemon-reload",)])
        self.assertEqual(self.app_actions(), [("daemon-reload",)])

    def test_app_not_staged_never_touches_units_or_account_check(self):
        result = self.deployer.deploy()
        self.assertNotIn("codex_app_units_installed", result)
        self.assertNotIn("codex_app_socket_before", result)
        self.assertEqual(self.app_account_calls, 0)
        self.assertFalse(any(driver.LISTENER_APP_SOCKET in " ".join(call) for call in self.calls))
        backup = json.loads((Path(result["backup_path"]) / "backup.json").read_text(encoding="utf-8"))
        self.assertNotIn("codex_app_socket_before", backup)

    def test_app_missing_user_stops_before_any_systemd_or_wheel_change(self):
        self.stage_app()
        self.use_app_server()
        self.app_account_error = "Missing Codex App Server user codexapp; provision it first"
        with self.assertRaisesRegex(driver.DeploymentError, "codexapp"):
            self.deployer.deploy()
        self.assertTrue(all(call[0] == "git" or call[1] == "show" for call in self.calls))
        self.assertEqual(list(self.sync_unit_dir.iterdir()), [])
        self.assertEqual(self.active, "active")

    def test_app_on_the_router_transport_with_the_socket_off_is_not_blocked_by_a_missing_account(self):
        self.stage_app()
        self.app_account_error = "Missing Codex App Server user codexapp; provision it first"
        for config in ("", "[code_repro]\ntransport = \"router\"\n", "[code_repro]\nenabled = false\n"):
            with self.subTest(config=config):
                self.config.write_text(f"[secrets]\ndir = {json.dumps(self.secret_dir.as_posix())}\n" + config,
                                       encoding="utf-8")
                self.calls.clear()
                result = self.deployer.deploy()
                self.assertTrue(result["success"])
                # The units are still installed, inert; only the prerequisite check is skipped.
                self.assertEqual(result["codex_app_units_installed"], list(driver.LISTENER_APP_UNITS))
                self.assertEqual(self.app_account_calls, 0)

    def test_app_with_an_enabled_or_running_socket_requires_the_account_even_on_the_router_transport(self):
        self.stage_app()
        self.app_account_error = "Missing Codex App Server client group tgcodex"
        for enabled, active in (("enabled", "inactive"), ("enabled-runtime", "inactive"), ("disabled", "active")):
            with self.subTest(enabled=enabled, active=active):
                self.app_socket.update(LoadState="loaded", ActiveState=active, UnitFileState=enabled)
                with self.assertRaisesRegex(driver.DeploymentError, "tgcodex"):
                    self.deployer.deploy()
                self.assertEqual(self.active, "active")
        self.assertEqual(self.app_account_calls, 3)

    def test_app_with_a_disabled_idle_or_masked_socket_does_not_require_the_account(self):
        self.stage_app()
        self.app_account_error = "must not be asked"
        self.app_socket.update(LoadState="loaded", ActiveState="inactive", UnitFileState="disabled")
        self.assertTrue(self.deployer.codex_app_required() is False)
        self.app_socket.update(LoadState="masked", ActiveState="inactive", UnitFileState="masked")
        self.assertTrue(self.deployer.codex_app_required() is False)
        self.assertEqual(self.app_account_calls, 0)

    def test_app_config_that_cannot_be_read_counts_as_using_the_app_server(self):
        self.config.write_text("[code_repro\nbroken", encoding="utf-8")
        self.assertTrue(self.deployer.codex_app_required())
        self.config.write_text("code_repro = 3\n", encoding="utf-8")
        self.assertTrue(self.deployer.codex_app_required())
        self.config.unlink()
        self.assertTrue(self.deployer.codex_app_required())

    def test_app_missing_commit_blob_fails_before_systemd_or_wheel_changes(self):
        self.stage_app()
        self.use_app_server()
        self.missing_blob = driver.LISTENER_APP_SERVICE
        with self.assertRaisesRegex(driver.DeploymentError, "verified stage commit"):
            self.deployer.deploy()
        self.assertTrue(self.calls)
        self.assertTrue(all(call[0] == "git" for call in self.calls))
        self.assertEqual(list(self.sync_unit_dir.iterdir()), [])
        self.assertEqual(self.app_account_calls, 0)

    def test_app_masked_socket_blocks_install_before_stopping_any_unit(self):
        self.stage_app()
        self.app_socket.update(LoadState="masked", UnitFileState="masked")
        with self.assertRaisesRegex(driver.DeploymentError, "socket is masked"):
            self.deployer.deploy()
        self.assertTrue(all(call[0] == "git" or call[1] == "show" for call in self.calls))
        self.assertEqual(list(self.sync_unit_dir.iterdir()), [])
        self.assertEqual(self.active, "active")

    def test_app_symlinked_unit_path_blocks_install_before_stopping_any_unit(self):
        self.stage_app()
        target = self.root / "elsewhere"
        target.write_text("x", encoding="ascii")
        try:
            (self.sync_unit_dir / driver.LISTENER_APP_SOCKET).symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaisesRegex(driver.DeploymentError, "symlink, mask or non-file"):
            self.deployer.deploy()
        self.assertTrue(all(call[0] == "git" or call[1] == "show" for call in self.calls))
        self.assertEqual(self.active, "active")

    def test_app_records_enabled_socket_state_and_leaves_it_alone(self):
        self.stage_app()
        self.mark_app_installed(True)
        self.app_socket.update(LoadState="loaded", ActiveState="active", UnitFileState="enabled")
        before = self.app_socket.copy()
        result = self.deployer.deploy()
        self.assertEqual(result["codex_app_socket_before"], before)
        self.assertEqual(self.app_socket, before)
        self.assertEqual(self.app_actions(), [("daemon-reload",)])

    def test_app_rollback_to_build_without_wiring_closes_socket_before_swap(self):
        self.stage_app()
        deployment = self.deployer.deploy()
        self.app_socket.update(LoadState="loaded", ActiveState="active", UnitFileState="enabled-runtime")
        self.calls.clear()
        run = self.deployer.runner

        def check(args, **kwargs):
            if args[1] == "stop" and args[-1] in (driver.LISTENER_APP_SOCKET, driver.LISTENER_APP_INSTANCES):
                self.assertTrue((self.site / driver.LISTENER_APP_SOURCE).is_file(), "must close before the swap")
            return run(args, **kwargs)

        self.deployer.runner = check
        self.deployer.rollback(Path(deployment["backup_path"]))
        self.assertEqual(self.app_actions(), [
            ("stop", driver.LISTENER_APP_SOCKET),
            ("disable", "--runtime", driver.LISTENER_APP_SOCKET),
            ("stop", driver.LISTENER_APP_INSTANCES),
        ])
        self.assertEqual(self.app_socket["ActiveState"], "inactive")
        self.assertEqual(self.app_socket["UnitFileState"], "disabled")
        self.assertFalse((self.site / driver.LISTENER_APP_SOURCE).exists())
        # Unit files stay installed, like the code-sync units.
        for unit in driver.LISTENER_APP_UNITS:
            self.assertTrue((self.sync_unit_dir / unit).is_file())

    def test_app_rollback_tolerates_no_live_instance(self):
        self.stage_app()
        deployment = self.deployer.deploy()
        self.app_socket.update(LoadState="loaded", ActiveState="active", UnitFileState="enabled")
        run = self.deployer.runner

        def no_instance(args, **kwargs):
            if args[-1] == driver.LISTENER_APP_INSTANCES:
                raise subprocess.CalledProcessError(5, args)
            return run(args, **kwargs)

        self.deployer.runner = no_instance
        self.assertTrue(self.deployer.rollback(Path(deployment["backup_path"]))["restored"])
        self.assertEqual(self.app_socket["UnitFileState"], "disabled")

    def test_app_rollback_to_build_with_wiring_leaves_socket_alone(self):
        self.stage_app()
        self.mark_app_installed(True)
        self.app_socket.update(LoadState="loaded", ActiveState="active", UnitFileState="enabled")
        deployment = self.deployer.deploy()
        self.calls.clear()
        self.deployer.rollback(Path(deployment["backup_path"]))
        self.assertEqual(self.app_actions(), [])
        self.assertEqual(self.app_socket["UnitFileState"], "enabled")
        self.assertTrue((self.site / driver.LISTENER_APP_SOURCE).is_file())

    def test_app_rollback_without_installed_socket_unit_does_nothing(self):
        self.stage_app()
        deployment = self.deployer.deploy()
        self.app_socket.update(LoadState="not-found")
        self.calls.clear()
        self.deployer.rollback(Path(deployment["backup_path"]))
        self.assertEqual(self.app_actions(), [])

    def test_app_failed_health_rolls_back_and_closes_socket(self):
        self.stage_app()
        self.fail_health = True
        with self.assertRaises(driver.DeploymentError) as failure:
            self.deployer.deploy()
        result = json.loads(str(failure.exception))
        self.assertTrue(result["rollback"]["restored"])
        self.assertEqual(self.app_actions(), [
            ("daemon-reload",),
            ("stop", driver.LISTENER_APP_SOCKET),
            ("disable", driver.LISTENER_APP_SOCKET),
            ("stop", driver.LISTENER_APP_INSTANCES),
        ])
        self.assertEqual(self.app_socket["UnitFileState"], "disabled")
        self.assertFalse((self.site / driver.LISTENER_APP_SOURCE).exists())

    def test_app_main_routes_codex_app_subcommand_without_deploy_arguments(self):
        with patch.object(driver, "codex_app_main", return_value=0) as route:
            self.assertEqual(driver.main(["codex-app", "check"]), 0)
        route.assert_called_once_with(["check"])

    def state_bytes(self):
        paths = [self.database, Path(str(self.database) + "-wal"), Path(str(self.database) + "-shm"),
                 self.receipts, self.key, self.envfile]
        return {path: path.read_bytes() for path in paths}

    def stage_audit_default(self, path):
        source = self.stage / "source" / driver.LISTENER_STORE_STAGE
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(f"DEFAULT_AUDIT_LOG = Path({str(path)!r})\n", encoding="utf-8")
        self.manifest["source_files"][driver.LISTENER_STORE_STAGE] = "reviewed-store"

    def test_round_e_deploy_preflight_allows_missing_destination_with_only_legacy_history(self):
        self.legacy_audit.parent.mkdir(parents=True)
        self.legacy_audit.write_bytes(b"old audit stays put\n")
        self.stage_audit_default(self.active_audit)
        self.web_active[driver.LISTENER_HELPER] = "active"
        self.assertFalse(self.active_audit.parent.exists())
        result = self.deployer.deploy()
        self.assertTrue(result["success"])
        self.assertIn("migrate-audit", result["web_start_deferred"])
        self.assertEqual(self.web_starts(), [])
        self.assertIn(("fake-systemctl", "start", "fake-listener"), self.calls)
        self.assertEqual(set(self.web_active.values()), {"inactive"})
        # Production tmpfiles and the explicit Owner command handle creation, not the driver.
        self.assertFalse(self.active_audit.parent.exists())
        self.assertEqual(self.legacy_audit.read_bytes(), b"old audit stays put\n")

    def test_round_e_guard_blocks_pre_cutover_wheel_and_backup_after_migration(self):
        initial = self.deployer.deploy()
        (self.secret_dir / driver.LISTENER_AUDIT_MARK).touch(mode=0o600)
        self.active_audit.parent.mkdir(parents=True)
        self.active_audit.write_bytes(b"only active audit\n")
        self.calls.clear()
        self.stage_audit_default(self.legacy_audit)
        with self.assertRaisesRegex(driver.DeploymentError, "would change the active Listener audit path"):
            self.deployer.deploy()
        with self.assertRaisesRegex(driver.DeploymentError, "would change the active Listener audit path"):
            self.deployer.rollback(Path(initial["backup_path"]))
        self.assertFalse(any(call[1] in ("start", "stop", "-m") for call in self.calls))
        self.assertEqual(self.active_audit.read_bytes(), b"only active audit\n")
        self.stage_audit_default(self.active_audit)
        self.assertTrue(self.deployer.deploy()["success"])

    def test_round_e_rollback_with_explicit_same_path_preserves_audit(self):
        with self.config.open("a", encoding="utf-8") as config:
            config.write(f"audit_log = {json.dumps(self.active_audit.as_posix())}\n")
        self.mark_installed("6fdca7e", helper=True)
        initial = self.deployer.deploy()
        (self.secret_dir / driver.LISTENER_AUDIT_MARK).touch(mode=0o600)
        self.active_audit.parent.mkdir(parents=True)
        self.active_audit.write_bytes(b"preserved audit\n")
        self.web_active[driver.LISTENER_HELPER] = "active"
        self.calls.clear()
        result = self.deployer.rollback(Path(initial["backup_path"]))
        self.assertTrue(result["restored"])
        self.assertIsNone(result["helper_restart_deferred"])
        self.assertIn((driver.LISTENER_HELPER,), self.web_starts())
        self.assertEqual(self.active_audit.read_bytes(), b"preserved audit\n")
        self.assertIn(self.active_audit.as_posix(), self.config.read_text(encoding="utf-8"))

    def test_round_f_explicit_rollback_to_gd1_warns_and_records_audit_override(self):
        initial = self.deployer.deploy()
        marker = self.secret_dir / driver.LISTENER_AUDIT_MARK
        record = json.dumps({"version": 1, "legacy": [1, 2, 14, 3], "legacy_sha256": "a" * 64}) + "\n"
        marker.write_text(record, encoding="ascii")
        self.active_audit.parent.mkdir(parents=True)
        self.active_audit.write_bytes(b"active audit stays put\n")
        self.web_active[driver.LISTENER_HELPER] = "active"
        self.calls.clear()
        backup = Path(initial["backup_path"])
        host = Mock(wraps=os)
        host.name = "posix"
        host.geteuid = Mock(return_value=0)
        host.chown = Mock()
        host.umask = Mock()
        with patch.object(driver, "os", host), patch.object(driver, "Settings", return_value=self.settings), \
                patch.object(driver, "Deployment", return_value=self.deployer), \
                redirect_stderr(io.StringIO()) as warning, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(driver.main(["--service", "listener", "--stage", str(self.stage),
                                          "--rollback", str(backup), "--allow-audit-path-change", "--test-paths"]), 0)
        report = json.loads((backup / "rollback.json").read_text(encoding="utf-8"))
        self.assertEqual(json.loads(output.getvalue()), report)
        self.assertTrue(report["allow_audit_path_change"])
        result = report["rollback"]
        self.assertTrue(result["restored"])
        self.assertTrue(result["allow_audit_path_change"])
        self.assertTrue(result["audit_path_changed"])
        self.assertEqual(result["helper_restart_deferred"], "target_has_no_helper")
        self.assertIn("WARNING: --allow-audit-path-change accepted", warning.getvalue())
        self.assertEqual(self.installed.read_text(encoding="ascii"), "bafedbf")
        self.assertNotIn(("fake-systemctl", "start", driver.LISTENER_HELPER), self.calls)
        self.assertEqual(marker.read_text(encoding="ascii"), record)
        self.assertEqual(self.active_audit.read_bytes(), b"active audit stays put\n")
        self.assertFalse(self.legacy_audit.exists(), "driver must not copy or write the legacy log itself")

    def test_round_g_rollback_restores_code_but_does_not_start_an_incompatible_helper(self):
        self.mark_installed("6fdca7e", helper=True)
        initial = self.deployer.deploy()
        (self.secret_dir / driver.LISTENER_AUDIT_MARK).write_text(
            '{"version":1,"legacy":null,"legacy_sha256":null}\n', encoding="ascii")
        backup = Path(initial["backup_path"])

        def check_fixture_ancestors(audit):
            def fake_stat(path, *, follow_symlinks):
                self.assertFalse(follow_symlinks)
                mode = 0o775 if path == self.legacy_audit.parent.parent else 0o755
                return SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | mode)

            with patch.object(Path, "stat", fake_stat):
                return driver.Deployment.helper_audit_ancestors_safe(audit)

        self.audit_ancestors.side_effect = check_fixture_ancestors
        for mounts, reason in (([self.active_audit.parent], "audit_mount_unavailable"),
                               ([self.legacy_audit.parent], "audit_path_unsafe")):
            with self.subTest(reason=reason):
                self.web_active = dict.fromkeys(driver.LISTENER_WEB_UNITS, "active")
                self.helper_rw_paths = mounts
                self.calls.clear()
                with redirect_stderr(io.StringIO()) as warning:
                    restored = self.deployer.rollback(backup, allow_audit_path_change=True)
                self.assertTrue(restored["audit_path_changed"])
                self.assertEqual(restored["helper_restart_deferred"], reason)
                self.assertIn(reason, warning.getvalue())
                self.assertIn(("fake-systemctl", "stop", driver.LISTENER_HELPER), self.calls)
                self.assertEqual(self.web_active[driver.LISTENER_HELPER], "inactive")
                self.assertEqual(self.web_starts(), [(driver.LISTENER_ADMIN, "--job-mode=ignore-dependencies")])
                self.assertEqual(self.installed.read_text(encoding="ascii"), "6fdca7e")

    def test_round_f_reupgrade_from_legacy_defers_web_even_with_fingerprint(self):
        self.mark_installed("6fdca7e", helper=True)
        self.stage_audit_default(self.active_audit)
        (self.secret_dir / driver.LISTENER_AUDIT_MARK).write_text(
            '{"version":1,"legacy":null,"legacy_sha256":null}\n', encoding="ascii")
        self.web_active[driver.LISTENER_HELPER] = "active"
        result = self.deployer.deploy()
        self.assertIn("migrate-audit", result["web_start_deferred"])
        self.assertEqual(self.web_starts(), [])
        # A normal deploy of already-cut-over code still resumes the previous units.
        self.web_active = dict.fromkeys(driver.LISTENER_WEB_UNITS, "active")
        self.calls.clear()
        result = self.deployer.deploy()
        self.assertNotIn("web_start_deferred", result)
        self.assertEqual(self.web_starts(), [(driver.LISTENER_HELPER,), (driver.LISTENER_ADMIN,)])

    def test_round_f_cli_override_is_manual_listener_rollback_only(self):
        for options in (("--service", "listener"), ("--service", "nailhub", "--rollback", str(self.root))):
            with self.subTest(options=options), redirect_stderr(io.StringIO()) as output:
                with self.assertRaises(SystemExit) as error:
                    driver.main([*options, "--stage", str(self.stage), "--allow-audit-path-change"])
                self.assertEqual(error.exception.code, 2)
                self.assertIn("requires --service listener and --rollback", output.getvalue())

    def test_x3_stage_then_downgrade_preserves_live_db_wal_env_and_receipts(self):
        mode = self.key.stat().st_mode
        self.unit_load["tg-triage-secretd.service"] = "not-found"
        result = self.deployer.deploy()
        self.assertTrue(result["success"])
        self.assertEqual(self.installed.read_text(encoding="utf-8"), "GĐ2")
        self.assertEqual([call for call in self.calls if call[1] == "stop"], [
            ("fake-systemctl", "stop", "tg-triage-admin.service"),
            ("fake-systemctl", "stop", "fake-listener"),
        ])
        self.assertEqual(self.web_starts(), [(driver.LISTENER_ADMIN, "--job-mode=ignore-dependencies")])
        self.db.execute("INSERT INTO events VALUES ('after update')")
        self.db.commit()
        self.unit_load[driver.LISTENER_HELPER] = "loaded"
        self.web_active[driver.LISTENER_HELPER] = "active"
        snapshot = self.state_bytes()
        self.calls.clear()
        self.deployer.provisioning_check = lambda: self.fail("GĐ1 rollback must not require GĐ2 identities")
        rollback = self.deployer.rollback(Path(result["backup_path"]))
        self.assertTrue(rollback["listener_started"])
        self.assertFalse(rollback["database_restored"])
        self.assertEqual(self.installed.read_text(encoding="ascii"), "bafedbf")
        self.assertEqual(self.state_bytes(), snapshot)
        self.assertEqual(self.key.stat().st_mode, mode)
        self.assertEqual(self.lease, ["acquired", "released", "acquired", "released"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone(), (2,))
        self.assertEqual(self.web_starts(), [(driver.LISTENER_ADMIN, "--job-mode=ignore-dependencies")])
        self.assertEqual(self.web_active[driver.LISTENER_HELPER], "inactive")

    def test_x3_health_failure_rolls_back_inside_same_lock_after_start(self):
        self.fail_health = True
        with self.assertRaises(driver.DeploymentError) as failure:
            self.deployer.deploy()
        result = json.loads(str(failure.exception))
        self.assertFalse(result["success"])
        self.assertTrue(result["start_issued"])
        self.assertFalse(result["rollback"]["database_restored"])
        self.assertEqual(self.installed.read_text(encoding="ascii"), "bafedbf")
        self.assertEqual(self.lease, ["acquired", "released"])
        self.assertEqual(self.calls.count(("fake-systemctl", "start", "fake-listener")), 2)
        self.assertEqual(self.web_starts(), [(driver.LISTENER_ADMIN, "--job-mode=ignore-dependencies")])

    def test_x3_deploy_and_gd2_manual_rollback_resume_active_web_units_in_order(self):
        self.mark_installed("GĐ2 previous", helper=True)
        self.web_active[driver.LISTENER_HELPER] = "active"
        result = self.deployer.deploy()
        expected = [(driver.LISTENER_HELPER,), (driver.LISTENER_ADMIN,)]
        self.assertEqual(self.web_starts(), expected)
        self.calls.clear()
        restored = self.deployer.rollback(Path(result["backup_path"]))
        self.assertTrue(restored["restored"])
        self.assertEqual(self.installed.read_text(encoding="utf-8"), "GĐ2 previous")
        self.assertEqual(self.web_starts(), expected)

    def test_x3_auto_rollback_to_gd2_resumes_both_web_units_after_unlock(self):
        self.mark_installed("GĐ2 previous", helper=True)
        self.web_active[driver.LISTENER_HELPER] = "active"
        self.fail_health = True
        with self.assertRaises(driver.DeploymentError) as failure:
            self.deployer.deploy()
        result = json.loads(str(failure.exception))
        self.assertTrue(result["rollback"]["restored"])
        self.assertEqual(self.installed.read_text(encoding="utf-8"), "GĐ2 previous")
        self.assertEqual(self.web_starts(), [(driver.LISTENER_HELPER,), (driver.LISTENER_ADMIN,)])

    def test_x3_full_deploy_leaves_inactive_admin_inactive(self):
        self.mark_installed("GĐ2 previous", helper=True)
        self.web_active[driver.LISTENER_ADMIN] = "inactive"
        self.web_active[driver.LISTENER_HELPER] = "active"
        self.deployer.deploy()
        self.assertEqual(self.web_starts(), [(driver.LISTENER_HELPER,)])
        self.assertEqual(self.web_active[driver.LISTENER_ADMIN], "inactive")

    def test_x3_failed_helper_start_still_resumes_admin_without_helper_dependency(self):
        self.mark_installed("GĐ2 previous", helper=True)
        self.web_active[driver.LISTENER_HELPER] = "active"
        self.start_failures.add(driver.LISTENER_HELPER)
        with self.assertRaisesRegex(driver.DeploymentError, "Cannot resume Listener web unit") as error:
            self.deployer.deploy()
        self.assertNotIn("do not print this", str(error.exception))
        self.assertEqual(self.web_starts(),
                         [(driver.LISTENER_HELPER,), (driver.LISTENER_ADMIN, "--job-mode=ignore-dependencies")])
        self.assertEqual(self.web_active[driver.LISTENER_ADMIN], "active")

    def test_x3_web_resume_error_does_not_mask_original_deploy_failure(self):
        self.mark_installed("GĐ2 previous", helper=True)
        self.web_active[driver.LISTENER_HELPER] = "active"
        self.fail_health = True
        self.start_failures.add(driver.LISTENER_HELPER)
        warnings = io.StringIO()
        with redirect_stderr(warnings), self.assertRaises(driver.DeploymentError) as failure:
            self.deployer.deploy()
        self.assertIn("error journal lines since start", json.loads(str(failure.exception))["error"])
        self.assertIn("Cannot resume Listener web unit: " + driver.LISTENER_HELPER, warnings.getvalue())
        self.assertNotIn("do not print this", warnings.getvalue())
        self.assertEqual(self.web_active[driver.LISTENER_ADMIN], "active")

    def test_x3_neither_deploy_nor_manual_rollback_boots_halted_bot(self):
        self.active = "inactive"
        deployed = self.deployer.deploy()
        self.assertTrue(deployed["success"])
        self.assertFalse(deployed["start_issued"])
        self.assertIn("health_skipped", deployed)
        restored = self.deployer.rollback(Path(deployed["backup_path"]), {"ActiveState": "active"})
        self.assertFalse(restored["listener_started"])
        self.assertNotIn(("fake-systemctl", "start", "fake-listener"), self.calls)
        self.assertEqual(self.active, "inactive")

    def test_s7_busy_before_any_systemd_or_wheel_change(self):
        @contextmanager
        def busy(*args, **kwargs):
            raise driver.DeploymentError("busy")
            yield

        self.deployer.writer_lock = busy
        with self.assertRaisesRegex(driver.DeploymentError, "busy"):
            self.deployer.deploy()
        self.assertFalse(self.calls)
        self.assertEqual(self.installed.read_text(encoding="ascii"), "bafedbf")

    def test_assistant_cutover_keeps_clients_stopped_until_config_is_compatible(self):
        self.stage_app()
        self.use_app_server()
        self.mark_installed("prior-release", helper=True)
        self.mark_app_installed(True)
        old = self.config.read_bytes()
        candidate = old + b'\n[assistant.app_server]\nmodel = "fixture-model"\n'
        self.active = "inactive"
        self.web_active = dict.fromkeys(driver.LISTENER_WEB_UNITS, "inactive")
        self.app_socket.update(LoadState="loaded", UnitFileState="enabled", ActiveState="inactive")
        driver_settings = self.deployer.deploy()
        backup = Path(driver_settings["backup_path"])
        self.assertEqual((backup / "config.toml").read_bytes(), old)
        self.assertEqual(self.config.read_bytes(), old)
        self.assertIn("health_skipped", driver_settings)
        self.assertEqual(self.web_starts(), [])
        self.assertEqual(self.app_actions(), [("daemon-reload",)])
        self.assertNotIn(("fake-systemctl", "start", "fake-listener"), self.calls)

        # In both rollback windows the operator stops the clients first and uses the pre-cutover
        # backup. Simulate one rollback before applying the new config and one after applying it.
        for config_on_disk in (old, candidate):
            with self.subTest(applied=config_on_disk == candidate):
                self.mark_installed("candidate-release", helper=True)
                self.config.write_bytes(config_on_disk)
                self.calls.clear()
                restored = self.deployer.rollback(backup)
                self.assertTrue(restored["restored"])
                self.assertFalse(restored["listener_started"])
                self.assertEqual(self.config.read_bytes(), old)
                self.assertEqual(self.installed.read_text(encoding="utf-8"), "prior-release")
                self.assertEqual(self.web_starts(), [])
                self.assertEqual(self.app_socket["ActiveState"], "inactive")

        runbook = Path(__file__).with_name("README.md").read_text(encoding="utf-8")
        cutover = runbook.split("5. **Cutover", 1)[1].split("6. **Hậu kiểm", 1)[0]
        steps = [cutover.index(fragment) for fragment in (
            "> units.before", "sudo systemctl stop tg-triage.service tg-triage-admin.service",
            "sudo systemctl stop tg-triage-secretd.service tg-triage-codex-app.socket",
            "--service listener --stage", "sudo cmp <LISTENER_BACKUP>/config.toml",
            "sudo cp -p /var/tmp", "check-config --config", "sudo systemctl start tg-triage-codex-app.socket",
        )]
        self.assertEqual(steps, sorted(steps))

    def test_app_server_maintenance_snapshot_and_preflight_precede_synthetic_gate(self):
        document = Path(__file__).with_name("README.md").read_text(encoding="utf-8")
        section = document.split("**3a.", 1)[1].split("5. **Cutover", 1)[0]
        landmarks = (
            "exec 9>>/run/lock/tg-triage-appserver-maintenance.lock",
            "flock -n 9",
            "> acceptance-units.before",
            "systemctl stop tg-triage.service tg-triage-admin.service",
            "systemctl stop tg-triage-secretd.service",
            "test -z \"$sessions\"",
            "app-server-smoke.py --decide",
            "pr2-assistant-acceptance.py --stage",
            "Khôi phục đúng các service",
            "exec 9>&-",
        )
        offsets = [section.index(landmark) for landmark in landmarks]
        self.assertEqual(offsets, sorted(offsets))
        self.assertIn("15/15", section)

    def test_x3_incomplete_or_latched_job_blocks_deploy_before_stop(self):
        ledger = self.root / "jobs.sqlite3"
        db = sqlite3.connect(ledger)
        try:
            db.execute("CREATE TABLE jobs (id TEXT, phase TEXT, recovery INTEGER)")
            self.deployer.recovery_check = lambda: driver.check_secret_recovery(
                ledger, owner=getattr(os, "geteuid", lambda: 0)())
            ledger.chmod(0o600)
            active = str(uuid4())
            latched = sorted((str(uuid4()), str(uuid4())))
            with db:
                db.execute("INSERT INTO jobs VALUES (?, 'saving', 0)", (active,))
            with self.assertRaisesRegex(driver.DeploymentError, "requires reconciliation") as failure:
                self.deployer.deploy()
            self.assertNotIn(active, str(failure.exception))
            with db:
                db.executemany("INSERT INTO jobs VALUES (?, 'done', 1)", [(ident,) for ident in reversed(latched)])
            with self.assertRaises(driver.DeploymentError) as failure:
                self.deployer.deploy()
            self.assertEqual(str(failure.exception),
                             "Listener secret job requires reconciliation before deploy/rollback; "
                             "latched recovery IDs: " + ", ".join(latched))
            self.assertEqual(self.calls, [])
            self.assertEqual(self.lease, ["acquired", "released", "acquired", "released"])
        finally:
            db.close()

    def test_round_d_recovery_guard_does_not_print_malformed_recovery_id(self):
        ledger = self.root / "jobs.sqlite3"
        db = sqlite3.connect(ledger)
        self.addCleanup(db.close)
        ledger.chmod(0o600)
        with db:
            db.execute("CREATE TABLE jobs (id TEXT, phase TEXT, recovery INTEGER)")
            db.execute("INSERT INTO jobs VALUES ('KEEP_LOG_SENTINEL_PRIVATE', 'done', 1)")
        with self.assertRaisesRegex(driver.DeploymentError, "^Cannot read Listener secret job ledger safely$"):
            driver.check_secret_recovery(ledger, owner=getattr(os, "geteuid", lambda: 0)())

    def test_x3_uncertain_helper_stop_does_not_swap_the_wheel_or_start_bot(self):
        def timed_out(args, **kwargs):
            if args == ["fake-systemctl", "stop", "tg-triage-secretd.service"]:
                raise subprocess.TimeoutExpired(args, kwargs["timeout"], output="never display raw output")
            return self.run_command(args, **kwargs)

        self.deployer.runner = timed_out
        with self.assertRaises(driver.DeploymentError) as failure:
            self.deployer.deploy()
        result = json.loads(str(failure.exception))
        self.assertFalse(result["start_issued"])
        self.assertIn("Cannot confirm Listener web unit stopped", result["error"])
        self.assertNotIn("never display raw output", str(failure.exception))
        self.assertNotIn(("fake-systemctl", "stop", "fake-listener"), self.calls)
        self.assertEqual(self.installed.read_text(encoding="ascii"), "bafedbf")
        self.assertEqual(self.lease, ["acquired", "released"])
        self.assertEqual(self.web_starts(), [(driver.LISTENER_ADMIN, "--job-mode=ignore-dependencies")])

    def test_x3_provisioning_fails_before_tests_or_systemd_for_missing_accounts(self):
        groups = {
            "tg-triage-admin-ipc": SimpleNamespace(gr_gid=201, gr_mem=[]),
            "tg-triage-probe": SimpleNamespace(gr_gid=202, gr_mem=[]),
            "tglistener": SimpleNamespace(gr_gid=203, gr_mem=[]),
        }
        users = {
            "tg-triage-probe": SimpleNamespace(pw_uid=202, pw_gid=202, pw_shell="/usr/sbin/nologin"),
            "tglistener": SimpleNamespace(pw_uid=203, pw_gid=203),
        }
        self.deployer.provisioning_check = driver.check_listener_web_accounts
        for registry, kind, name in ((groups, "group", "tg-triage-admin-ipc"),
                                     (groups, "group", "tg-triage-probe"),
                                     (users, "user", "tg-triage-probe")):
            missing = registry.pop(name)
            try:
                with self.subTest(kind=kind, name=name), patch.dict(sys.modules, {
                    "grp": SimpleNamespace(getgrnam=groups.__getitem__),
                    "pwd": SimpleNamespace(getpwnam=users.__getitem__),
                }):
                    with self.assertRaisesRegex(driver.DeploymentError, f"Missing Listener GĐ2 {kind} {name}"):
                        self.deployer.deploy()
                    self.assertFalse(self.calls)
                    self.assertFalse(self.lease)
                    self.deployer.test_package.assert_not_called()
            finally:
                registry[name] = missing

    def test_x3_provisioning_rejects_ipc_membership_and_probe_with_wrong_primary_group(self):
        groups = {
            "tg-triage-admin-ipc": SimpleNamespace(gr_gid=201, gr_mem=[]),
            "tg-triage-probe": SimpleNamespace(gr_gid=202, gr_mem=[]),
            "tglistener": SimpleNamespace(gr_gid=203, gr_mem=[]),
        }
        users = {
            "tg-triage-probe": SimpleNamespace(pw_uid=202, pw_gid=202, pw_shell="/usr/sbin/nologin"),
            "tglistener": SimpleNamespace(pw_uid=203, pw_gid=203),
        }
        with patch.dict(sys.modules, {
            "grp": SimpleNamespace(getgrnam=groups.__getitem__),
            "pwd": SimpleNamespace(getpwnam=users.__getitem__),
        }):
            self.assertIsNone(driver.check_listener_web_accounts())
            groups["tg-triage-admin-ipc"].gr_mem.append("tglistener")
            with self.assertRaisesRegex(driver.DeploymentError, "Unsafe Listener GĐ2 group"):
                driver.check_listener_web_accounts()
            groups["tg-triage-admin-ipc"].gr_mem.clear()
            users["tg-triage-probe"].pw_gid = 201
            with self.assertRaisesRegex(driver.DeploymentError, "Unsafe Listener GĐ2 user"):
                driver.check_listener_web_accounts()

    def test_x3_gd2_manual_rollback_checks_provisioning_before_stop(self):
        self.mark_installed("GĐ2 previous", helper=True)
        self.web_active[driver.LISTENER_HELPER] = "active"
        result = self.deployer.deploy()
        self.calls.clear()

        def missing_probe():
            raise driver.DeploymentError("Missing Listener GĐ2 user tg-triage-probe")

        self.deployer.provisioning_check = missing_probe
        with self.assertRaisesRegex(driver.DeploymentError, "Missing Listener GĐ2 user tg-triage-probe"):
            self.deployer.rollback(Path(result["backup_path"]))
        self.assertEqual({call[1] for call in self.calls}, {"show"})
        self.assertEqual(self.installed.read_text(encoding="utf-8"), "GĐ2")
        self.assertEqual(self.web_active, {driver.LISTENER_ADMIN: "active", driver.LISTENER_HELPER: "active"})

    @unittest.skipUnless(sys.platform == "linux", "Linux flock and actual POSIX lock metadata required")
    def test_s7_linux_same_inode_as_cli_writer_and_refuses_symlink(self):
        import fcntl

        path = self.secret_dir / ".lock"
        fd = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        try:
            inode = os.fstat(fd).st_ino
            fcntl.flock(fd, fcntl.LOCK_EX)
            with self.assertRaisesRegex(driver.DeploymentError, "writer busy"):
                with driver.listener_writer_lock(self.config, test_paths=True):
                    self.fail("same inode was not locked")
            fcntl.flock(fd, fcntl.LOCK_UN)
            with driver.listener_writer_lock(self.config, test_paths=True):
                self.assertEqual(path.stat().st_ino, inode)
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
        path.unlink()
        path.symlink_to(self.key)
        with self.assertRaises(OSError):
            with driver.listener_writer_lock(self.config, test_paths=True):
                self.fail("symlink accepted")
        self.assertEqual(self.key.read_bytes(), b"synthetic-current-key\n")


class UnitContracts(unittest.TestCase):
    def test_round_g_runbook_uses_one_installed_tmpfiles_name(self):
        root = Path(__file__).resolve().parents[1]
        runbook = (root / "deploy/README.md").read_text(encoding="utf-8")
        self.assertIn('"$SRC/systemd/agentfleet-tmpfiles.conf" /etc/tmpfiles.d/agentfleet.conf', runbook)
        self.assertIn("systemd-tmpfiles --create /etc/tmpfiles.d/agentfleet.conf", runbook)
        self.assertNotIn("/etc/tmpfiles.d/agentfleet-tmpfiles.conf", runbook)

    def test_x1_ordered_helper_distinct_primary_group_and_narrow_mounts(self):
        root = Path(__file__).resolve().parents[1] / "systemd"

        def unit(name):
            parsed = configparser.ConfigParser(interpolation=None)
            with (root / (name + ".service")).open(encoding="utf-8") as config:
                parsed.read_file(config)
            return parsed

        admin, helper, bot = unit("tg-triage-admin"), unit("tg-triage-secretd"), unit("tg-triage")
        self.assertEqual(admin["Service"]["User"], bot["Service"]["User"])
        self.assertNotEqual(admin["Service"]["Group"], bot["Service"]["Group"])
        self.assertEqual(admin["Service"]["Group"], helper["Service"]["Group"])
        self.assertEqual(admin["Service"]["SupplementaryGroups"], "tglistener")
        self.assertEqual(admin["Service"]["IPAddressDeny"], "any")
        self.assertEqual(admin["Service"]["IPAddressAllow"], "127.0.0.0/8 100.64.0.0/10")
        self.assertIn("tg-triage-secretd.service", admin["Unit"]["Wants"])
        self.assertIn("tg-triage-secretd.service", admin["Unit"]["After"])
        self.assertNotIn("Requires", admin["Unit"])
        self.assertEqual(helper["Service"]["Type"], "notify")
        self.assertEqual(helper["Service"]["RuntimeDirectoryMode"], "0750")
        self.assertEqual(helper["Service"]["StateDirectoryMode"], "0700")
        self.assertIn("/var/lib/agentfleet/tg", helper["Service"]["InaccessiblePaths"])
        self.assertNotIn("/var/lib/agentfleet/tg", helper["Service"]["ReadWritePaths"])
        self.assertEqual(bot["Service"]["TimeoutStopSec"], "150")
        self.assertIn("-/var/lib/tg-triage-secret-notices", bot["Service"]["ReadOnlyPaths"])
        self.assertIn("d /var/lib/tg-triage-secret-notices 0750 root tglistener -",
                      (root / "agentfleet-tmpfiles.conf").read_text(encoding="utf-8"))


class CodexAppPrerequisites(unittest.TestCase):
    """Account, pinned CLI and directory checks that gate `codex-app enable`. No host access."""

    def accounts(self, *, app_uid=990, app_gid=990, shell="/usr/sbin/nologin", members=(), listener_gid=980,
                 with_app=True, client_gid=970, client_members=(), with_client=True, client_primary_of=()):
        users = {"tglistener": SimpleNamespace(pw_uid=981, pw_gid=listener_gid, pw_shell="/usr/sbin/nologin")}
        groups = {"tglistener": SimpleNamespace(gr_gid=listener_gid, gr_mem=[])}
        if with_app:
            users["codexapp"] = SimpleNamespace(pw_uid=app_uid, pw_gid=app_gid, pw_shell=shell)
            groups["codexapp"] = SimpleNamespace(gr_gid=app_gid, gr_mem=list(members))
        if with_client:
            groups["tgcodex"] = SimpleNamespace(gr_gid=client_gid, gr_mem=list(client_members))
        for name in client_primary_of:
            users[name] = SimpleNamespace(pw_uid=2000, pw_gid=client_gid, pw_shell="/bin/bash")

        def lookup(table):
            def get(name):
                try:
                    return table[name]
                except KeyError:
                    raise KeyError(name) from None
            return get

        return (SimpleNamespace(getpwnam=lookup(users), getpwall=lambda: list(users.values())),
                SimpleNamespace(getgrnam=lookup(groups)))

    def check_account(self, **options):
        pwd_module, grp_module = self.accounts(**options)
        with patch.dict(sys.modules, {"pwd": pwd_module, "grp": grp_module}):
            return driver.check_codex_app_account()

    def test_account_passes_with_distinct_nologin_identity(self):
        app, group, client_group = self.check_account()
        self.assertEqual((app.pw_uid, group.gr_gid, client_group.gr_gid), (990, 990, 970))

    def test_missing_client_group_stops_with_the_groupadd_hint_and_creates_nothing(self):
        with self.assertRaisesRegex(driver.DeploymentError,
                                    r"Missing Codex App Server client group tgcodex.*groupadd --system tgcodex"):
            self.check_account(with_client=False)

    def test_a_client_group_with_any_member_or_a_shared_gid_is_refused(self):
        for name, options in {
            "member in /etc/group": dict(client_members=("alice",)),
            "tglistener member": dict(client_members=("tglistener",)),
            "primary group of an account": dict(client_primary_of=("operator",)),
            "root group": dict(client_gid=0),
            "listener group": dict(client_gid=980),
            "codexapp group": dict(client_gid=990),
        }.items():
            with self.subTest(name):
                with self.assertRaisesRegex(driver.DeploymentError, "Unsafe Codex App Server client group"):
                    self.check_account(**options)

    def test_missing_user_stops_with_provisioning_hint_and_creates_nothing(self):
        with self.assertRaisesRegex(driver.DeploymentError, r"Missing Codex App Server user codexapp.*useradd --system"):
            self.check_account(with_app=False)

    def test_unsafe_identities_are_refused(self):
        for name, options in {
            "root uid": dict(app_uid=0),
            "listener uid": dict(app_uid=981),
            "shared group": dict(app_gid=980),
            "login shell": dict(shell="/bin/bash"),
            "listener in group": dict(members=("tglistener",)),
            "root group": dict(app_gid=0),
        }.items():
            with self.subTest(name):
                with self.assertRaisesRegex(driver.DeploymentError, "Unsafe Codex App Server user"):
                    self.check_account(**options)

    def package(self, directory, *, name="@openai/codex", version=driver.LISTENER_APP_VERSION):
        package = Path(directory) / "package.json"
        package.write_text(json.dumps({"name": name, "version": version}), encoding="utf-8")
        launcher = Path(directory) / "codex"
        launcher.write_text("#!/usr/bin/env node\n", encoding="utf-8")
        return package, launcher

    def test_cli_version_pin_is_read_from_the_package_and_nothing_is_executed(self):
        owner = os.geteuid() if hasattr(os, "geteuid") else 0
        with tempfile.TemporaryDirectory() as directory, patch.object(driver.subprocess, "run") as run:
            package, launcher = self.package(directory)
            driver.check_codex_app_cli(package, launcher, owner=owner)
            for version in ("0.169.0", "0.170.1", "0.169.1-beta.1", "latest"):
                with self.subTest(version=version):
                    package, launcher = self.package(directory, version=version)
                    with self.assertRaisesRegex(driver.DeploymentError, "version mismatch.*never installs"):
                        driver.check_codex_app_cli(package, launcher, owner=owner)
            package, launcher = self.package(directory, name="codex-impostor")
            with self.assertRaisesRegex(driver.DeploymentError, "version mismatch"):
                driver.check_codex_app_cli(package, launcher, owner=owner)
        run.assert_not_called()

    def test_cli_not_installed_or_unreadable_stops_with_install_hint(self):
        owner = os.geteuid() if hasattr(os, "geteuid") else 0
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "absent"
            with self.assertRaisesRegex(driver.DeploymentError, "not installed.*install it as root"):
                driver.check_codex_app_cli(missing, missing, owner=owner)
            package, launcher = self.package(directory)
            package.write_text("{not json", encoding="utf-8")
            with self.assertRaisesRegex(driver.DeploymentError, "not installed"):
                driver.check_codex_app_cli(package, launcher, owner=owner)

    def test_cli_owned_by_someone_else_is_refused_on_posix(self):
        if os.name != "posix":
            self.skipTest("ownership is a POSIX property")
        with tempfile.TemporaryDirectory() as directory:
            package, launcher = self.package(directory)
            with self.assertRaisesRegex(driver.DeploymentError, "not installed"):
                driver.check_codex_app_cli(package, launcher, owner=os.geteuid() + 1)

    def directories(self, *, overrides=None, entries=()):
        app, group, client_group = self.check_account()
        table = {
            driver.LISTENER_APP_SOCKET_DIR: (0o750, 0, 970),
            driver.LISTENER_APP_HOME: (0o700, 990, 990),
            driver.LISTENER_APP_WORKSPACE: (0o555, 0, 0),
        }
        table.update(overrides or {})

        def lstat(path):
            if table.get(path) is None:
                raise FileNotFoundError(path)
            mode, uid, gid = table[path]
            return SimpleNamespace(st_mode=stat.S_IFDIR | mode, st_uid=uid, st_gid=gid)

        return driver.check_codex_app_directories(app, group, client_group, lstat=lstat,
                                                  listdir=lambda path: list(entries))

    def test_directories_match_the_shared_contract(self):
        self.directories()
        for path, change in (
            (driver.LISTENER_APP_SOCKET_DIR, (0o755, 0, 970)),
            (driver.LISTENER_APP_SOCKET_DIR, (0o770, 0, 970)),
            # Owned by codexapp (the old layout) or by the listener group: both let the wrong party replace the socket.
            (driver.LISTENER_APP_SOCKET_DIR, (0o750, 990, 970)),
            (driver.LISTENER_APP_SOCKET_DIR, (0o750, 0, 980)),
            (driver.LISTENER_APP_SOCKET_DIR, (0o750, 0, 990)),
            (driver.LISTENER_APP_HOME, (0o750, 990, 990)),
            (driver.LISTENER_APP_HOME, (0o700, 0, 0)),
            (driver.LISTENER_APP_WORKSPACE, (0o755, 0, 0)),
            (driver.LISTENER_APP_WORKSPACE, (0o555, 990, 990)),
        ):
            with self.subTest(path=str(path), change=change):
                with self.assertRaisesRegex(driver.DeploymentError, "Unexpected owner/mode"):
                    self.directories(overrides={path: change})

    def test_missing_directory_points_at_tmpfiles_and_workspace_must_stay_empty(self):
        with self.assertRaisesRegex(driver.DeploymentError, "Missing .*codex-app.*systemd-tmpfiles --create"):
            self.directories(overrides={driver.LISTENER_APP_SOCKET_DIR: None})
        with self.assertRaisesRegex(driver.DeploymentError, "workspace must stay empty"):
            self.directories(entries=["notes.txt"])

    REAL_PYTHON = Path("/usr/bin/python3.12")  # what the venv's bin/python symlink resolves to

    def relay_module(self):
        python = driver.LISTENER_APP_RELAY_PYTHON
        return python.parent.parent / "lib/python3.12/site-packages" / driver.LISTENER_APP_RELAY_SOURCE

    def relay_pth(self):
        return [self.relay_module().parent.parent / "distutils-precedence.pth",
                self.relay_module().parent.parent / "__editable__.fixture.pth"]

    def relay_tree(self, *, hidden=(), mode_of=None, owner_of=None, with_module=True):
        python = driver.LISTENER_APP_RELAY_PYTHON
        module = self.relay_module()
        modes = {parent: stat.S_IFDIR | 0o755 for parent in python.parents}
        modes.update({parent: stat.S_IFDIR | 0o755 for parent in module.parents})
        modes[python] = stat.S_IFREG | 0o755
        modes[self.REAL_PYTHON] = stat.S_IFREG | 0o755
        modes[module] = stat.S_IFREG | 0o644
        modes[module.parent / "__init__.py"] = stat.S_IFREG | 0o644
        modes.update({pth: stat.S_IFREG | 0o644 for pth in self.relay_pth()})
        modes.update(mode_of or {})
        owners = owner_of or {}

        def stat_fn(path):
            if path in hidden:
                raise PermissionError(13, "denied")
            return SimpleNamespace(st_mode=modes[path], st_uid=owners.get(path, 0))

        return python, module, stat_fn

    def check_relay(self, **options):
        python, module, stat_fn = self.relay_tree(**options)
        modules = [module] if options.get("with_module", True) else []
        return driver.check_codex_app_relay(python, stat_fn=stat_fn, modules=modules,
                                            realpath=lambda path: str(self.REAL_PYTHON),
                                            pth_files=self.relay_pth())

    def test_the_relay_venv_must_be_readable_by_codexapp(self):
        self.check_relay()
        python = driver.LISTENER_APP_RELAY_PYTHON
        module = self.relay_module()
        venv = python.parent.parent
        for name, change in {
            "a directory without search for others": {python.parent.parent: stat.S_IFDIR | 0o750},
            "a closed top directory": {list(python.parents)[-2]: stat.S_IFDIR | 0o700},
            "interpreter not executable by others": {python: stat.S_IFREG | 0o750},
            "interpreter not readable by others": {python: stat.S_IFREG | 0o711},
            "module not readable by others": {module: stat.S_IFREG | 0o640},
            # codexapp must also walk the real import path, not just down to the interpreter.
            "venv lib not searchable": {venv / "lib": stat.S_IFDIR | 0o750},
            "pythonX.Y not searchable": {venv / "lib/python3.12": stat.S_IFDIR | 0o750},
            "site-packages not searchable": {venv / "lib/python3.12/site-packages": stat.S_IFDIR | 0o750},
            "tg_triage package not searchable": {module.parent: stat.S_IFDIR | 0o750},
            "package __init__ not readable": {module.parent / "__init__.py": stat.S_IFREG | 0o640},
            "a .pth file not readable": {self.relay_pth()[1]: stat.S_IFREG | 0o640},
        }.items():
            with self.subTest(name):
                with self.assertRaisesRegex(driver.DeploymentError, "codexapp cannot run the relay"):
                    self.check_relay(mode_of=change)

    def relay_guarded(self):
        """Every path whose ownership and mode the integrity check must cover, with its normal mode."""
        module = self.relay_module()
        python = driver.LISTENER_APP_RELAY_PYTHON
        venv = python.parent.parent
        directory, regular = stat.S_IFDIR | 0o755, stat.S_IFREG | 0o644
        return {
            "relay module": (module, regular),
            "tg_triage directory": (module.parent, directory),
            "site-packages": (module.parent.parent, directory),
            "pythonX.Y": (module.parent.parent.parent, directory),
            "lib": (venv / "lib", directory),
            ".venv": (venv, directory),
            "interpreter": (python, stat.S_IFREG | 0o755),
            "interpreter symlink target": (self.REAL_PYTHON, stat.S_IFREG | 0o755),
            ".venv/bin": (python.parent, directory),
            "tg_triage/__init__.py": (module.parent / "__init__.py", regular),
            "first .pth": (self.relay_pth()[0], regular),
            "second .pth": (self.relay_pth()[1], regular),
            "directory holding the venv": (venv.parent, directory),
        }

    def test_the_relay_and_everything_python_loads_for_it_must_belong_to_root_and_stay_unwritable(self):
        self.check_relay()
        guarded = self.relay_guarded()
        self.assertEqual(len(guarded), 13)
        for label, (path, mode) in guarded.items():
            for name, changes in {
                "group-writable": dict(mode_of={path: mode | 0o020}),
                "world-writable": dict(mode_of={path: mode | 0o002}),
                "mode 0777": dict(mode_of={path: mode | 0o777}),
                "owned by a service account": dict(owner_of={path: 990}),
            }.items():
                with self.subTest(path=label, case=name):
                    with self.assertRaisesRegex(driver.DeploymentError,
                                                "Unsafe Codex App Server relay installation"):
                        self.check_relay(**changes)
        # Root-owned and owner-writable only (the normal pip layout) is accepted.
        self.check_relay(mode_of={path: mode for path, mode in guarded.values()})

    def test_the_relay_integrity_check_does_not_reach_above_the_venv_parent(self):
        python = driver.LISTENER_APP_RELAY_PYTHON
        above = python.parent.parent.parent.parent  # e.g. /opt/agentfleet: only traversed
        self.assertIn(above, python.parents)
        self.check_relay(owner_of={above: 1000}, mode_of={above: stat.S_IFDIR | 0o775})

    def test_the_interpreter_symlink_is_resolved_and_its_target_is_what_gets_checked(self):
        seen = []
        python, module, stat_fn = self.relay_tree()

        def tracking(path):
            seen.append(path)
            return stat_fn(path)

        driver.check_codex_app_relay(python, stat_fn=tracking, modules=[module], pth_files=self.relay_pth(),
                                     realpath=lambda path: str(self.REAL_PYTHON))
        self.assertIn(self.REAL_PYTHON, seen)

    def test_the_relay_check_reports_a_missing_module_and_an_unreadable_tree(self):
        with self.assertRaisesRegex(driver.DeploymentError, "codex_app_relay.py is not installed in the venv"):
            self.check_relay(with_module=False)
        with self.assertRaisesRegex(driver.DeploymentError, "Cannot read the Listener venv"):
            self.check_relay(hidden={driver.LISTENER_APP_RELAY_PYTHON})

    def test_the_relay_check_reads_modes_only_and_never_runs_anything(self):
        python, module, stat_fn = self.relay_tree()
        with patch.object(driver.subprocess, "run") as run, patch.object(driver.subprocess, "Popen") as popen:
            driver.check_codex_app_relay(python, stat_fn=stat_fn, modules=[module], pth_files=self.relay_pth(),
                                         realpath=lambda path: str(self.REAL_PYTHON))
        run.assert_not_called()
        popen.assert_not_called()

    DROPIN_TEXT = ("# fixture comment\n[Service]\nSupplementaryGroups=tgcodex\n"
                   "ReadWritePaths=-/run/tg-triage-codex-app\n")

    def dropin_paths(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = root / "source.conf"
        source.write_text(self.DROPIN_TEXT, encoding="utf-8")
        return source, root / "etc" / "tg-triage.service.d" / "codex-app.conf"

    def run_main(self, action, *, cli=None, account=None, directories=None, relay=None, source=None, target=None,
                 runner=None):
        calls = []
        if source is None or target is None:
            default_source, default_target = self.dropin_paths()
            source, target = source or default_source, target or default_target

        def record(args, **kwargs):
            calls.append(tuple(args))
            return SimpleNamespace(stdout="")

        ok = lambda *args: None
        with redirect_stderr(io.StringIO()) as error, redirect_stdout(io.StringIO()) as output:
            code = driver.codex_app_main(
                [action], runner=runner or record, account_check=account or (lambda: ("app", "group", "listener")),
                cli_check=cli or ok, directory_check=directories or ok, relay_check=relay or ok,
                dropin_source=source, dropin_target=target)
        self.last_output = output.getvalue()
        return code, calls, error.getvalue()

    def test_enable_needs_every_prerequisite_before_systemctl_enable(self):
        source, target = self.dropin_paths()
        code, calls, _ = self.run_main("enable", source=source, target=target)
        self.assertEqual((code, calls), (0, [("systemctl", "daemon-reload"),
                                             ("systemctl", "enable", "--now", driver.LISTENER_APP_SOCKET)]))
        # The drop-in is in place before the reload that makes systemd read it; the bot is not restarted.
        self.assertEqual(target.read_text(encoding="utf-8"), self.DROPIN_TEXT)
        if os.name == "posix":  # Windows reports no group/other bits
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
        self.assertEqual([name for name in os.listdir(target.parent) if name != "codex-app.conf"], [])
        self.assertFalse(any("tg-triage.service" in " ".join(call) or "restart" in call for call in calls))
        self.assertIn("restart tg-triage", self.last_output)
        for name, options in {
            "cli": dict(cli=Mock(side_effect=driver.DeploymentError("Codex CLI version mismatch"))),
            "account": dict(account=Mock(side_effect=driver.DeploymentError("Missing Codex App Server user"))),
            "directories": dict(directories=Mock(side_effect=driver.DeploymentError("Missing /run"))),
            "relay": dict(relay=Mock(side_effect=driver.DeploymentError("Missing venv access"))),
        }.items():
            with self.subTest(name):
                source, target = self.dropin_paths()
                code, calls, error = self.run_main("enable", source=source, target=target, **options)
                self.assertEqual((code, calls), (1, []))
                self.assertIn("Missing" if name != "cli" else "mismatch", error)
                self.assertFalse(target.parent.exists(), "no drop-in before every check has passed")

    def test_enable_installs_the_dropin_before_the_reload_and_the_reload_before_the_socket(self):
        source, target = self.dropin_paths()
        seen = []

        def runner(args, **kwargs):
            seen.append((tuple(args), target.exists()))
            return SimpleNamespace(stdout="")

        self.assertEqual(self.run_main("enable", source=source, target=target, runner=runner)[0], 0)
        self.assertEqual(seen, [(("systemctl", "daemon-reload"), True),
                                (("systemctl", "enable", "--now", driver.LISTENER_APP_SOCKET), True)])

    def test_enable_installs_the_dropin_only_from_the_expected_settings(self):
        source, target = self.dropin_paths()
        for name, text in {
            "extra group": self.DROPIN_TEXT.replace("tgcodex", "tgcodex agentfleet"),
            "extra setting": self.DROPIN_TEXT + "User=root\n",
            "other path": self.DROPIN_TEXT.replace("/run/tg-triage-codex-app", "/run/agentfleet"),
            "missing path": "[Service]\nSupplementaryGroups=tgcodex\n",
            "other section": self.DROPIN_TEXT.replace("[Service]", "[Unit]"),
        }.items():
            with self.subTest(name):
                source.write_text(text, encoding="utf-8")
                code, calls, error = self.run_main("enable", source=source, target=target)
                self.assertEqual((code, calls), (1, []))
                self.assertIn("Unexpected Codex App Server drop-in settings", error)
                self.assertFalse(target.parent.exists())
        source.unlink()
        code, calls, error = self.run_main("enable", source=source, target=target)
        self.assertEqual((code, calls), (1, []))
        self.assertIn("Cannot read the Codex App Server drop-in", error)

    def test_enable_refuses_a_symlink_in_the_way_and_replaces_an_older_dropin(self):
        source, target = self.dropin_paths()
        target.parent.mkdir(parents=True)
        target.write_text("[Service]\nSupplementaryGroups=old\n", encoding="utf-8")
        self.assertEqual(self.run_main("enable", source=source, target=target)[0], 0)
        self.assertEqual(target.read_text(encoding="utf-8"), self.DROPIN_TEXT)
        elsewhere = target.parent / "elsewhere"
        elsewhere.write_text("x", encoding="ascii")
        target.unlink()
        try:
            target.symlink_to(elsewhere)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        code, calls, error = self.run_main("enable", source=source, target=target)
        self.assertEqual((code, calls), (1, []))
        self.assertIn("symlink or non-file", error)
        self.assertEqual(elsewhere.read_text(encoding="ascii"), "x")

    def test_enable_leaves_crlf_checkouts_with_lf_installed_text(self):
        source, target = self.dropin_paths()
        source.write_bytes(self.DROPIN_TEXT.replace("\n", "\r\n").encode("utf-8"))
        self.assertEqual(self.run_main("enable", source=source, target=target)[0], 0)
        self.assertEqual(target.read_bytes(), self.DROPIN_TEXT.encode("utf-8"))

    def test_the_shipped_dropin_has_exactly_two_settings_and_the_driver_accepts_it(self):
        source = driver.LISTENER_APP_DROPIN_SOURCE
        if not source.is_file():
            self.skipTest("Listener wheel stage omits the drop-in fixture; lint it in the full checkout")
        text = driver.read_codex_app_dropin(source)
        parsed = configparser.ConfigParser(interpolation=None)
        parsed.read_string(text)
        self.assertEqual(dict(parsed["Service"]), {"supplementarygroups": "tgcodex",
                                                  "readwritepaths": "-/run/tg-triage-codex-app"})
        self.assertEqual(list(parsed.sections()), ["Service"])

    def test_check_never_changes_systemd_and_disable_has_no_prerequisites(self):
        source, target = self.dropin_paths()
        code, calls, _ = self.run_main("check", source=source, target=target)
        self.assertEqual((code, calls), (0, []))
        self.assertFalse(target.parent.exists())
        broken = Mock(side_effect=driver.DeploymentError("broken"))
        # `disable` removes the drop-in and reloads, with every prerequisite broken and the source gone.
        target.parent.mkdir(parents=True)
        target.write_text(self.DROPIN_TEXT, encoding="utf-8")
        source.unlink()
        code, calls, _ = self.run_main("disable", cli=broken, account=broken, directories=broken, relay=broken,
                                       source=source, target=target)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [("systemctl", "disable", "--now", driver.LISTENER_APP_SOCKET),
                                 ("systemctl", "stop", driver.LISTENER_APP_INSTANCES),
                                 ("systemctl", "daemon-reload")])
        self.assertFalse(target.exists())
        broken.assert_not_called()
        # Disabling twice, with no drop-in left, still succeeds.
        self.assertEqual(self.run_main("disable", source=source, target=target)[0], 0)

    def test_disable_reloads_only_after_the_socket_is_closed_and_the_dropin_is_gone(self):
        source, target = self.dropin_paths()
        target.parent.mkdir(parents=True)
        target.write_text(self.DROPIN_TEXT, encoding="utf-8")
        seen = []

        def runner(args, **kwargs):
            seen.append((tuple(args), target.exists()))
            if args[1] == "stop":
                raise subprocess.CalledProcessError(5, args)  # no live instance matched
            return SimpleNamespace(stdout="")

        code, _, _ = self.run_main("disable", source=source, target=target, runner=runner)
        self.assertEqual(code, 0)
        self.assertEqual(seen, [(("systemctl", "disable", "--now", driver.LISTENER_APP_SOCKET), True),
                                (("systemctl", "stop", driver.LISTENER_APP_INSTANCES), True),
                                (("systemctl", "daemon-reload"), False)])

    def test_disable_reports_a_directory_where_the_dropin_should_be_but_still_reloads(self):
        source, target = self.dropin_paths()
        target.mkdir(parents=True)
        code, calls, error = self.run_main("disable", source=source, target=target)
        self.assertEqual(code, 1)
        self.assertIn("failed steps: remove the bot drop-in", error)
        self.assertIn(("systemctl", "daemon-reload"), calls)
        self.assertEqual(calls[:2], [("systemctl", "disable", "--now", driver.LISTENER_APP_SOCKET),
                                     ("systemctl", "stop", driver.LISTENER_APP_INSTANCES)])

    def test_disable_does_every_step_even_when_one_fails_and_then_exits_nonzero(self):
        leaked = subprocess.CalledProcessError(1, ["systemctl"], stderr="token=do-not-print")
        timeout = subprocess.TimeoutExpired(["systemctl"], 60)
        failures = {
            "the socket unit is missing": ("disable", leaked, "disable and stop the socket"),
            "the socket action times out": ("disable", timeout, "disable and stop the socket"),
            "the instances cannot be stopped": ("stop", timeout, "stop the connection instances"),
            "systemctl cannot run": ("disable", OSError(2, "no systemctl"), "disable and stop the socket"),
            "the reload fails": ("daemon-reload", leaked, "daemon-reload"),
        }
        for name, (verb, failure, label) in failures.items():
            with self.subTest(name):
                source, target = self.dropin_paths()
                target.parent.mkdir(parents=True)
                target.write_text(self.DROPIN_TEXT, encoding="utf-8")
                seen = []

                def runner(args, **kwargs):
                    seen.append(tuple(args))
                    if args[1] == verb:
                        raise failure
                    return SimpleNamespace(stdout="")

                code, _, error = self.run_main("disable", source=source, target=target, runner=runner)
                self.assertEqual(code, 1)
                self.assertIn("failed steps: " + label, error)
                self.assertNotIn("do-not-print", error)
                self.assertFalse(target.exists(), "the drop-in is removed whatever failed before")
                self.assertEqual([call[1] for call in seen], ["disable", "stop", "daemon-reload"])

    def test_disable_with_everything_failing_names_every_step(self):
        source, target = self.dropin_paths()
        target.mkdir(parents=True)

        def runner(args, **kwargs):
            raise subprocess.TimeoutExpired(args, 60)

        code, _, error = self.run_main("disable", source=source, target=target, runner=runner)
        self.assertEqual(code, 1)
        for label in ("disable and stop the socket", "stop the connection instances", "remove the bot drop-in",
                      "daemon-reload"):
            self.assertIn(label, error)

    def test_install_writes_the_dropin_through_a_temporary_file_and_an_atomic_replace(self):
        source, target = self.dropin_paths()
        target.parent.mkdir(parents=True)
        target.write_text("[Service]\nSupplementaryGroups=old\n", encoding="utf-8")
        real_replace = os.replace
        replaced = []

        def spy(src, dst):
            src_path = Path(src)
            replaced.append((src_path.parent, Path(dst), src_path.read_text(encoding="utf-8"),
                             target.read_text(encoding="utf-8")))
            return real_replace(src, dst)

        with patch.object(driver.os, "replace", side_effect=spy) as replace:
            driver.install_codex_app_dropin(self.DROPIN_TEXT, target)
        replace.assert_called_once()
        directory, destination, staged, visible_during = replaced[0]
        self.assertEqual((directory, destination), (target.parent, target))  # same directory: the swap is atomic
        self.assertEqual(staged, self.DROPIN_TEXT)  # complete before it becomes visible
        self.assertEqual(visible_during, "[Service]\nSupplementaryGroups=old\n")  # the old one stays until the swap
        self.assertEqual(target.read_text(encoding="utf-8"), self.DROPIN_TEXT)
        self.assertEqual(os.listdir(target.parent), ["codex-app.conf"])

    def test_a_failure_while_installing_leaves_the_old_dropin_and_no_temporary_file(self):
        source, target = self.dropin_paths()
        target.parent.mkdir(parents=True)
        target.write_text("[Service]\nSupplementaryGroups=old\n", encoding="utf-8")
        with patch.object(driver.os, "replace", side_effect=OSError(28, "no space")):
            with self.assertRaises(OSError):
                driver.install_codex_app_dropin(self.DROPIN_TEXT, target)
        self.assertEqual(target.read_text(encoding="utf-8"), "[Service]\nSupplementaryGroups=old\n")
        self.assertEqual(os.listdir(target.parent), ["codex-app.conf"])
        # Fresh install: a failure leaves no half-written destination at all.
        fresh = target.parent / "fresh" / "codex-app.conf"
        with patch.object(driver.os, "replace", side_effect=OSError(28, "no space")):
            with self.assertRaises(OSError):
                driver.install_codex_app_dropin(self.DROPIN_TEXT, fresh)
        self.assertFalse(fresh.exists())
        self.assertEqual(os.listdir(fresh.parent), [])

    def test_systemctl_failure_is_reported_without_command_output(self):
        def runner(args, **kwargs):
            raise subprocess.CalledProcessError(1, args, stderr="token=do-not-print")

        source, target = self.dropin_paths()
        with redirect_stderr(io.StringIO()) as error, redirect_stdout(io.StringIO()):
            code = driver.codex_app_main(["enable"], runner=runner, account_check=lambda: (1, 2, 3),
                                         cli_check=lambda: None, directory_check=lambda *args: None,
                                         relay_check=lambda: None, dropin_source=source, dropin_target=target)
        self.assertEqual(code, 1)
        self.assertNotIn("do-not-print", error.getvalue())
