"""X3 — the GĐ2 driver never swaps Listener code outside the shared writer lease."""

import configparser
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from . import agentfleet_deploy as driver


class ControllerFixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / "listener.toml"
        self.secret_dir = self.root / "secrets"
        self.secret_dir.mkdir(mode=0o750)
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
        self.web_active = {driver.LISTENER_ADMIN: "active", driver.LISTENER_HELPER: "inactive"}
        self.start_failures = set()
        self.settings = driver.Settings(
            "listener", self.stage, self.code, self.config, self.state_dir,
            self.root / "backups", "fake-python", (self.site,), self.prefix,
            "fake-listener", "fake-other", systemctl="fake-systemctl", journalctl="fake-journal",
            health_wait=0, test_paths=True)
        self.deployer = driver.Deployment(self.settings, runner=self.run_command,
                                          sleep=lambda delay: None, writer_lock=self.lock,
                                          recovery_check=lambda: None, provisioning_check=lambda: None)
        self.enterContext(patch.object(driver, "verify_stage", return_value={
            "wheel": "package.whl", "commit": "reviewed", "wheel_sha256": "fakehash",
            "source_files": {driver.LISTENER_HELPER_STAGE: "reviewed-helper"},
        }))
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
        if args[0] == "fake-systemctl":
            verb, unit = args[1:3]
            if verb == "show":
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

    def state_bytes(self):
        paths = [self.database, Path(str(self.database) + "-wal"), Path(str(self.database) + "-shm"),
                 self.receipts, self.key, self.envfile]
        return {path: path.read_bytes() for path in paths}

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
