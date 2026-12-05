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
        self.missing_blob = None
        self.settings = driver.Settings(
            "listener", self.stage, self.code, self.config, self.state_dir,
            self.root / "backups", "fake-python", (self.site,), self.prefix,
            "fake-listener", "fake-other", systemctl="fake-systemctl", journalctl="fake-journal",
            health_wait=0, test_paths=True)
        self.deployer = driver.Deployment(self.settings, runner=self.run_command,
                                          sleep=lambda delay: None, writer_lock=self.lock,
                                          recovery_check=lambda: None, provisioning_check=lambda: None)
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
            self.assertIn(unit, driver.LISTENER_SYNC_UNITS)
            if "ls-tree" in args:
                entry = f"100644 blob {'2' * 40}\t{source}\n"
                return SimpleNamespace(stdout=entry if unit != self.missing_blob else "")
            self.assertIn("cat-file", args)
            self.assertIn(self.manifest["commit"] + ":" + source, args)
            return SimpleNamespace(stdout=self.sync_unit_bytes[unit].decode("ascii"))
        if args[0] == "fake-systemctl":
            if args[1:] == ["daemon-reload"]:
                self.assertEqual(self.lease[-1:], ["acquired"])
                for unit, content in self.sync_unit_bytes.items():
                    self.assertEqual((self.sync_unit_dir / unit).read_bytes(), content)
                    self.sync_states[unit]["LoadState"] = "loaded"
                return SimpleNamespace(stdout="")
            verb, unit = args[1:3]
            if verb in ("disable", "enable") and unit == "--runtime":
                unit = args[3]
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
