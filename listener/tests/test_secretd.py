"""S1/S2/S4/S6/S7/S8 and X1/X2 contract tests without live services."""

from contextlib import closing, nullcontext
from dataclasses import replace
import hashlib
import io
import json
import os
import socket
import sqlite3
import struct
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from tg_triage import __main__ as cli
from tg_triage import secret_ipc as wire, secret_notices, secret_rotation as rotate, secret_verify as probe
from tg_triage import admin, secretd, secrets_store
from tg_triage.config import ConfigError, load_secrets_setup
from tests.test_secrets_cli import unit
from tests.test_secrets_store import SecretFixture
from tests.helpers import FAKE_SECRET_TOKEN

SENTINEL = "G2_SENTINEL_KEY_NEVER_SHOW_9f13"
ACTOR = "admin-ui.abcdef012345"


class DaemonTests(SecretFixture):
    def setUp(self):
        super().setUp()
        self.put("gh-token", FAKE_SECRET_TOKEN)
        self.now = 1_797_324_800
        self.state = self.root / "jobs"
        self.state.mkdir(mode=0o700)
        self.jobs = secretd.Jobs(self.state, clock=lambda: self.now)
        self.runner = Mock(return_value=unit(40))
        self.validate = Mock()
        self.probe = Mock(return_value="format_only")
        self.restart = Mock(return_value=rotate.Health("ok", 41))
        self.daemon = self.new_daemon()
        self.addCleanup(self.join)

    def new_daemon(self):
        def setup():
            env = {"TG_TRIAGE_MODE": "live", "GH_REPO": "sandbox/triage"}
            config, _ = load_secrets_setup(self.config, environ=env)
            return config, env

        return secretd.SecretDaemon(self.store, self.jobs, setup, self.validate,
                                    verify=self.probe, unit_run=self.runner, restart=self.restart)

    def join(self):
        worker = self.daemon.worker
        if worker is not None:
            worker.join(5)
            self.assertFalse(worker.is_alive(), "credential worker did not terminate")

    def test_password_requires_old_secret_and_audits_owner(self):
        self.put("admin-password", admin._encode_password_hash("old password"))
        args = dict(old="old password", new="new password")
        with self.assertRaises(wire.RemoteError):
            self.daemon.handle("password", dict(args, old="wrong"))
        peer = Mock()
        self.assertEqual(self.daemon.handle("password", args, peer_check=peer), {"changed": True})
        peer.assert_called_once_with()
        with self.assertRaises(wire.RemoteError):
            self.daemon.handle("password", args)
        self.assertEqual(self.store.history()[0]["actor"], "admin-ui.000000000000")
        salt, n, r, p, digest = admin._parse_password_hash(self.store.read("admin-password").encode())
        self.assertEqual(admin._scrypt(args["new"].encode(), salt, n, r, p), digest)

    def form(self, **changes):
        return {"id": str(uuid4()), "name": "gh-token", "actor": ACTOR, "value": SENTINEL,
                "expires_at": None, "verify": False, "restart": False, "bot_ref": None,
                "model_ref": None, **changes}

    def result(self, form, action="set"):
        ack = self.daemon.handle(action, form)
        self.assertEqual(ack["job"]["phase"], "queued")
        self.join()
        return self.daemon.handle("job_status", {"id": form["id"]})["job"]

    def recovery_command(self, *flags):
        with patch.object(secretd, "_require_root"), patch.object(secretd, "harden_process"), \
                patch.object(secretd, "STATE", self.state), patch.object(secretd, "_trusted_parents") as parents, \
                patch.object(secretd, "_trusted_directory"), \
                patch.object(secretd, "_service_setup", side_effect=lambda _: self.daemon.setup()) as setup:
            result = self.invoke("secretd", *flags)
            paths = [call.args[0] for call in parents.call_args_list]
            self.assertNotIn(secretd.DEFAULT_SOCKET, paths, "recovery must work with the helper stopped")
            if "--list-recovery" in flags:
                setup.assert_not_called()
            return result

    def admit_job(self, *, name="gh-token"):
        job_id = str(uuid4())
        with self.store.writer() as fd:
            self.jobs.admit(job_id, name, "set", ACTOR, "{}", fd, "skipped")
            self.jobs.progress(job_id, "saving", may_have_changed=True)
        return job_id

    def test_existing_job_db_adds_nullable_model_and_effort_without_changing_rows(self):
        # Recreate the pre-picker schema in a separate DB using the current base definition.
        job_id = self.admit_job()
        with self.jobs.connect() as db:
            schema = db.execute("SELECT sql FROM sqlite_master WHERE name='jobs'").fetchone()[0]
            old_columns = [column["name"] for column in db.execute("PRAGMA table_info(jobs)")
                           if column["name"] not in ("model", "effort")]
        legacy = self.root / "legacy-jobs"
        legacy.mkdir(mode=0o700)
        path = legacy / "jobs.sqlite3"
        path.touch(mode=0o600)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(schema.rsplit(",", 2)[0] + ")")
            columns = ", ".join(old_columns)
            placeholders = ", ".join("?" for _ in old_columns)
            original = self.jobs.row(job_id)
            db.execute(f"INSERT INTO jobs ({columns}) VALUES ({placeholders})",
                       tuple(original[name] for name in old_columns))
        for _ in range(2):
            migrated = secretd.Jobs(legacy).row(job_id)
            self.assertEqual(dict(migrated), dict(original))

    def test_round_f_jobs_ack_and_maintenance_share_fixed_audit_block_reasons(self):
        latched = self.admit_job()
        self.jobs.finish(latched, rotate.Outcome("recovery_required"))
        legacy = self.root / "archived-audit"
        marker = self.directory / secrets_store.AUDIT_CUTOVER_MARK
        reconcile = Mock()
        self.daemon.reconcile = reconcile
        audit_before = self.audit.read_bytes()

        def fingerprint(path):
            if reason == "audit_legacy_unsafe":
                raise PermissionError("PRIVATE_SENTINEL")
            return secrets_store._audit_fingerprint(path.lstat())

        with patch.object(secrets_store, "DEFAULT_AUDIT_LOG", self.audit), \
                patch.object(secrets_store, "LEGACY_AUDIT_LOG", legacy), \
                patch.object(secrets_store, "_legacy_audit_fingerprint", fingerprint), \
                patch.object(secrets_store, "_legacy_audit_reader", side_effect=AssertionError("helper read legacy bytes")):
            for reason in ("audit_migration_required", "audit_legacy_changed", "audit_legacy_unsafe",
                           "audit_legacy_reappeared"):
                if reason == "audit_legacy_changed":
                    legacy.write_bytes(b"frozen\n")
                    marker.write_text(json.dumps({"version": 1, "legacy": fingerprint(legacy),
                                                  "legacy_sha256": hashlib.sha256(b"frozen\n").hexdigest()}),
                                      encoding="ascii")
                    legacy.write_bytes(b"frozen\nlate\n")
                if reason == "audit_legacy_reappeared":
                    marker.write_text(json.dumps({**json.loads(marker.read_bytes()), "retired": True}), encoding="ascii")
                status = self.daemon.handle("status", {})
                self.assertFalse(status["write_ready"])
                self.assertEqual(status["write_block_reason"], reason)
                with self.assertRaisesRegex(wire.RemoteError, f"^{reason}$"):
                    self.daemon.handle("set", self.form())
                expected = "ConfigError: " + secrets_store.AUDIT_BLOCK_MESSAGES[reason] + "\n"
                self.assertEqual(self.recovery_command("--ack-recovery", latched), (2, "", expected))
                with self.assertLogs(secretd.LOG, "WARNING") as log:
                    self.daemon.maintenance()
                    self.daemon.maintenance()
                self.assertEqual(len(log.output), 1)
                self.assertIn(reason, log.output[0])
                self.assertNotIn("maintenance deferred", log.output[0])
        self.assertTrue(self.jobs.latched())
        self.assertEqual(self.audit.read_bytes(), audit_before)
        reconcile.assert_not_called()

    def test_s1_restart_is_detached_and_replay_is_not_a_second_write(self):
        stopping, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def restart(_unit, *, phase, expected, **_):
            self.assertEqual(expected, f"{40:032x}")
            phase("stopping")
            stopping.set()
            if not release.wait(4):
                raise AssertionError("test did not release fake stop")
            phase("starting")
            phase("health")
            return rotate.Health("ok", 41)

        self.restart.side_effect = restart
        form = self.form(restart=True, bot_ref=f"{40:032x}")
        initial = self.daemon.handle("set", form)
        self.assertEqual(initial["job"]["phase"], "queued")
        self.assertTrue(stopping.wait(4))
        replay = self.daemon.handle("set", {**form, "value": "OTHER_FAKE_ONLY", "actor": "admin-ui.123456789abc"})
        self.assertEqual(replay["job"]["actor"], ACTOR)
        self.assertEqual(replay["job"]["phase"], "stopping")
        self.assertTrue(replay["job"]["stored"])
        with self.assertRaisesRegex(wire.RemoteError, "^busy$"):
            self.daemon.handle("set", self.form())
        with self.assertRaisesRegex(wire.RemoteError, "^idempotency_conflict$"):
            self.daemon.handle("set", {**form, "verify": True})
        release.set()
        self.join()
        restarted_admin = self.new_daemon()
        final = restarted_admin.handle("job_status", {"id": form["id"]})["job"]
        self.assertEqual(final["result"], {"code": "ok_restarted", "unit_pid": 41, "effective": "now"})
        self.assertEqual(len(self.audit_lines()), 1)
        self.assertEqual(self.audit_lines()[0]["event_id"], form["id"])
        self.assertEqual(self.store.read("gh-token"), SENTINEL)
        self.assertNotIn(SENTINEL, json.dumps(final) + self.audit.read_text())
        self.assertNotIn(SENTINEL.encode(), self.jobs.path.read_bytes())

    def test_s2_stopped_bot_saves_only_and_rollback_checks_the_expected_copy(self):
        self.runner.return_value = unit(0, active="inactive")
        form = self.form(expires_at="2027-01-23")
        self.assertEqual(self.result(form)["result"]["effective"], "next_start")
        self.runner.assert_not_called()
        self.restart.assert_not_called()
        new = self.form(value="different-credential-fake-only")
        self.result(new)
        status = self.daemon.handle("status", {})
        self.assertEqual(status["bot"]["state"], "stopped")
        previous = status["previous"]["gh-token"]
        self.assertTrue(previous["available"])
        rollback = {k: form[k] for k in ("name", "actor", "restart", "bot_ref")}
        rollback.update(id=str(uuid4()), prev_ref="a" * 64)
        with self.assertRaisesRegex(wire.RemoteError, "^previous_changed$"):
            self.daemon.handle("rollback", rollback)
        rollback["prev_ref"] = previous["ref"]
        self.assertEqual(self.result(rollback, "rollback")["result"]["code"], "saved_next_start")
        self.assertEqual(self.store.read("gh-token"), SENTINEL)
        self.assertEqual(self.manifest()["gh-token"]["expires_at"], "2027-01-23")
        self.assertEqual(self.manifest()["gh-token"]["source"], "ui")

    def test_s4_recovery_does_not_replay_a_partly_applied_job(self):
        form = self.form()
        with self.store.writer() as fd:
            self.jobs.admit(form["id"], form["name"], "set", ACTOR, "{}", fd, "skipped")
            self.jobs.progress(form["id"], "saving", may_have_changed=True)
        self.daemon.maintenance()
        status = self.daemon.handle("status", {})
        self.assertFalse(status["write_ready"])
        job = self.daemon.handle("job_status", {"id": form["id"]})["job"]
        self.assertEqual(job["result"]["code"], "recovery_required")
        self.restart.assert_not_called()
        self.assertEqual(len(self.audit_lines()), 1)
        with self.assertRaisesRegex(wire.RemoteError, "^write_not_ready$"):
            self.daemon.handle("set", self.form())
        self.assertTrue(self.jobs.acknowledge(form["id"]))
        self.assertTrue(self.daemon.handle("status", {})["write_ready"])

    def test_s4_restart_recovers_audit_commit_without_a_second_line(self):
        form = self.form()
        with self.store.writer() as fd:
            self.jobs.admit(form["id"], form["name"], "set", ACTOR, "{}", fd, "verified")
            self.jobs.progress(form["id"], "saving", may_have_changed=True)
            self.jobs.progress(form["id"], "finalizing", result=rotate.Outcome("ok_restarted", pid=71, stored=True))
            self.store.audit(fd, action="set", name=form["name"], actor=ACTOR, source="ui",
                             restart_result="ok", event_id=form["id"])
        self.daemon.maintenance()
        self.assertEqual(self.daemon.handle("job_status", {"id": form["id"]})["job"]["result"]["unit_pid"], 71)
        self.assertEqual(len(self.audit_lines()), 1)
        self.restart.assert_not_called()

    def test_round_c_ack_recovery_appends_once_or_reuses_existing_audit(self):
        for existing in (False, True):
            with self.subTest(existing=existing):
                form = self.form()
                job_id = form["id"]
                with self.store.writer() as fd:
                    self.jobs.admit(job_id, form["name"], "set", ACTOR, "{}", fd, "skipped")
                    self.jobs.progress(job_id, "saving", may_have_changed=True)
                    if existing:
                        self.store.audit(fd, action="set", name=form["name"], actor=ACTOR, source="ui",
                                         restart_result="recovery_required", event_id=job_id,
                                         outcome="recovery_required")
                self.jobs.finish(job_id, rotate.Outcome("recovery_required"))
                self.assertFalse(self.daemon.handle("status", {})["write_ready"])
                before = self.audit.read_bytes()
                self.assertEqual(self.recovery_command("--ack-recovery", job_id), (0, "", ""))
                self.assertFalse(self.jobs.latched())
                self.assertTrue(self.daemon.handle("status", {})["write_ready"])
                self.assertEqual(self.jobs.row(job_id)["result_code"], "recovery_required")
                records = [entry for entry in self.audit_lines() if entry["event_id"] == job_id]
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["outcome"], "recovery_required")
                if existing:
                    self.assertEqual(self.audit.read_bytes(), before)
                else:
                    self.assertGreater(len(self.audit.read_bytes()), len(before))
        self.restart.assert_not_called()

    def test_round_d_ack_unreadable_positions_latch_then_append_one_new_record(self):
        for cause, error in (
                ("replaced", "secrets audit position unavailable"),
                ("truncated", "secrets audit position unavailable"),
                ("missing", None),
                ("bad_mode", "secrets audit unavailable"),
                ("incomplete_search", "secrets audit search incomplete")):
            with self.subTest(cause=cause):
                with self.store.writer() as fd:
                    self.store.audit(fd, action="set", name="router-key", actor="legacy",
                                     source="cli", restart_result="not_requested")
                job_id = self.admit_job()
                row = self.jobs.row(job_id)
                position = int(row["audit_dev"]), int(row["audit_inode"]), row["audit_offset"]
                fault = nullcontext()
                if cause == "replaced":
                    self.audit.rename(self.audit.with_suffix(".rotated"))
                    self.audit.write_bytes(b"")
                elif cause == "truncated":
                    self.audit.write_bytes(b"")
                elif cause == "missing":
                    self.audit.unlink()
                elif cause == "bad_mode":
                    # Windows doesn't implement audit DAC. The native Linux test checks this on disk.
                    fault = patch.object(secrets_store.SecretsStore, "audit_reader", side_effect=OSError(error))
                else:
                    # The scan ends on a line boundary, with a matching ID outside its search window.
                    filler = b'{"padding":"' + b"x" * 497 + b'"}\n'  # exactly 512 bytes
                    self.assertEqual(len(filler), 512)
                    with self.audit.open("ab") as audit:
                        audit.write(filler * 128)
                    with self.store.writer() as fd:
                        self.store.audit(fd, action="set", name="gh-token", actor=ACTOR, source="ui",
                                         restart_result="ok", event_id=job_id)
                before = self.audit.read_bytes() if self.audit.exists() else b""
                with fault:
                    unavailable = (self.assertRaises(FileNotFoundError) if error is None
                                   else self.assertRaisesRegex(OSError, error))
                    with unavailable:
                        self.store.audit_at(job_id, position)
                    # Failed audit_at returns without accessing the now-closed writer fd.
                    self.daemon._recover(-1)
                    self.assertTrue(self.jobs.latched())
                    self.assertFalse(self.daemon.handle("status", {})["write_ready"])
                    self.assertEqual(self.recovery_command("--ack-recovery", job_id), (0, "", ""))
                self.assertFalse(self.jobs.latched())
                self.assertTrue(self.daemon.handle("status", {})["write_ready"])
                after = self.audit.read_bytes()
                self.assertTrue(after.startswith(before))
                appended = after[len(before):].splitlines()
                self.assertEqual(len(appended), 1)
                entry = json.loads(appended[0])
                self.assertEqual((entry["event_id"], entry["outcome"]),
                                 (job_id, "recovery_required"))
        self.restart.assert_not_called()

    def test_round_d_ack_requires_durable_audit_and_is_idempotent_for_known_recovery_id(self):
        job_id = self.admit_job()
        ordinary = self.admit_job()
        self.jobs.finish(job_id, rotate.Outcome("recovery_required"))
        self.jobs.finish(ordinary, rotate.Outcome("saved_next_start"))
        with patch.object(secrets_store.SecretsStore, "_sync_dir", side_effect=OSError(SENTINEL)):
            rc, out, err = self.recovery_command("--ack-recovery", job_id)
        self.assertEqual((rc, out, err), (2, "", "ConfigError: secretd: unavailable or unsafe service configuration\n"))
        self.assertTrue(self.jobs.latched())
        before = self.audit.read_bytes()
        self.assertEqual(len(self.audit_lines()), 1)
        self.assertEqual(self.recovery_command("--ack-recovery", job_id), (0, "", ""))
        self.assertFalse(self.jobs.latched())
        self.assertEqual(self.audit.read_bytes(), before)
        self.audit.unlink()
        self.assertEqual(self.recovery_command("--ack-recovery", job_id),
                         (0, "secretd: already acknowledged\n", ""))
        self.assertFalse(self.audit.exists(), "a repeated ACK must not need an open audit")
        for never_latched in (ordinary, str(uuid4())):
            self.assertEqual(self.recovery_command("--ack-recovery", never_latched),
                             (2, "", "ConfigError: secretd: recovery id not found\n"))

    def test_round_d_list_recovery_displays_only_latches_with_redacted_metadata(self):
        first = self.admit_job()
        cleared = self.admit_job()
        self.jobs.finish(first, rotate.Outcome("recovery_required"))
        self.jobs.finish(cleared, rotate.Outcome("rollback_failed"))
        self.assertTrue(self.jobs.acknowledge(cleared))
        self.now += 60
        second = self.admit_job(name="router-key")
        self.jobs.finish(second, rotate.Outcome("rollback_failed"))
        self.admit_job()  # Still in flight, not a latch.
        self.audit.unlink()
        with patch.object(secretd.Jobs, "__init__", side_effect=AssertionError("list opened a writer")):
            rc, out, err = self.recovery_command("--list-recovery")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out.splitlines(), [
            f"{first} 2026-12-15T08:53:20+00:00 gh-token recovery_required",
            f"{second} 2026-12-15T08:54:20+00:00 router-key rollback_failed",
        ])
        self.assertNotIn(ACTOR, out)
        self.assertFalse(self.audit.exists())
        for identifier in (first, second):
            self.assertTrue(self.jobs.acknowledge(identifier))
        self.assertEqual(self.recovery_command("--list-recovery"), (0, "secretd: no recovery jobs\n", ""))

    def test_round_d_list_recovery_is_root_only_before_opening_state(self):
        with patch.object(secretd.sys, "platform", "linux"), \
                patch.object(os, "geteuid", return_value=1000, create=True), \
                patch.object(secretd.Jobs, "recovery_entries") as entries:
            self.assertEqual(self.invoke("secretd", "--list-recovery"),
                             (2, "", "ConfigError: secretd: Linux root is required\n"))
        entries.assert_not_called()

    def test_round_c_short_ipc_show_budget_is_not_used_by_rotation_guards(self):
        self.daemon.unit_run = None
        with patch.object(rotate, "health_command", return_value=unit(40)) as manager:
            self.assertEqual(self.daemon.handle("status", {})["bot"]["state"], "running")
            final = self.result(self.form(restart=True, bot_ref=f"{40:032x}"))
        self.assertEqual(final["result"]["code"], "ok_restarted")
        self.assertEqual([call.kwargs["timeout"] for call in manager.call_args_list], [1.5, 1.5, 60, 60])

    def test_s4_recovery_deduplication_survives_an_interleaved_cli_audit(self):
        form = self.form()
        with self.store.writer() as fd:
            self.jobs.admit(form["id"], form["name"], "set", ACTOR, "{}", fd, "skipped")
            self.jobs.progress(form["id"], "saving", may_have_changed=True)
        with self.store.writer() as fd:
            self.store.audit(fd, action="set", name="router-key", actor="cli-owner",
                             source="cli", restart_result="not_requested")
            with patch.object(self.jobs, "finish", side_effect=OSError("fake metadata commit failure")):
                with self.assertRaises(OSError):
                    self.daemon._recover(fd)
        self.daemon.maintenance()
        self.assertEqual(sum(row["event_id"] == form["id"] for row in self.audit_lines()), 1)
        self.assertEqual(self.daemon.handle("job_status", {"id": form["id"]})["job"]["result"]["code"],
                         "recovery_required")

    def test_s6_input_and_verify_failure_are_audited_without_values(self):
        self.probe.side_effect = ConfigError(SENTINEL)
        prior = self.store.read("gh-token")
        final = self.result(self.form(verify=True))
        self.assertEqual(final["result"]["code"], "verify_failed")
        self.assertEqual(final["check"], "failed")
        self.assertEqual(self.store.read("gh-token"), prior)
        self.assertNotIn(SENTINEL.encode(), self.audit.read_bytes())
        self.assertEqual(self.audit_lines()[0]["outcome"], "verify_failed")
        self.assertEqual(self.result(self.form(value="bad whitespace"))["result"]["code"], "bad_format")
        with self.assertRaisesRegex(wire.RemoteError, "^bad_format$"):
            self.daemon.handle("set", self.form(expires_at="2027-02-31"))
        self.assertEqual(len(self.audit_lines()), 2)
        self.restart.assert_not_called()

    def test_s6_write_unconfirmed_can_save_with_verdict(self):
        self.probe.return_value = "write_unconfirmed"
        final = self.result(self.form(verify=True))
        self.assertEqual(final["check"], "write_unconfirmed")
        self.assertEqual(final["result"]["code"], "saved_next_start")
        self.assertEqual(self.store.read("gh-token"), SENTINEL)

    def test_s7_restart_guard_changes_during_verify_and_prevents_stop(self):
        self.probe.side_effect = lambda *_: self.runner.configure_mock(return_value=unit(0, active="inactive")) or "format_only"
        prior = self.store.read("gh-token")
        final = self.result(self.form(verify=True, restart=True, bot_ref=f"{40:032x}"))
        self.assertEqual(final["result"]["code"], "bot_state_changed")
        self.assertEqual(self.store.read("gh-token"), prior)
        self.restart.assert_not_called()
        with self.assertRaisesRegex(wire.RemoteError, "^bot_state_changed$"):
            self.daemon.handle("set", self.form(restart=True, bot_ref=f"{40:032x}"))
        self.assertEqual(len(self.audit_lines()), 1)

    def test_s7_quota_is_durable_and_replays_do_not_consume_it(self):
        first = self.form()
        self.result(first)
        for _ in range(9):
            self.result(self.form())
        another = self.new_daemon()
        self.assertEqual(another.handle("set", first)["job"]["id"], first["id"])
        with self.assertRaisesRegex(wire.RemoteError, "^rate_limited$") as raised:
            another.handle("set", self.form())
        self.assertEqual(raised.exception.retry_after, 3600)
        self.now -= 1200
        with self.assertRaisesRegex(wire.RemoteError, "^rate_limited$"):
            another.handle("set", self.form())
        self.now += 4801
        self.result(self.form())
        self.now += 8 * 86400
        with self.assertRaisesRegex(wire.RemoteError, "^job_expired$"):
            another.handle("set", first)
        self.assertEqual(len(self.audit_lines()), 11)

    def test_s8_disallowed_peer_is_checked_before_body(self):
        conn = Mock()
        conn.__enter__ = Mock(return_value=conn)
        conn.__exit__ = Mock(return_value=False)
        with patch.object(wire.Peer, "connect", side_effect=PermissionError()), \
                patch.object(secretd, "read_frame") as read:
            self.daemon.connection(conn, 5001, 5002, time.monotonic())
        read.assert_not_called()
        self.assertIsNone(self.jobs.unfinished())

    def test_x1_service_setup_uses_file_not_ambient_environment(self):
        self.env_file.write_text("GH_REPO=from-file/triage\nTG_TRIAGE_MODE=live\n", encoding="utf-8")
        with patch.dict(os.environ, {"GH_REPO": "ambient/repo", "TG_TRIAGE_MODE": "dry-run"}), \
                patch.object(secretd, "_trusted_file"):
            config, env = secretd._service_setup(self.config, self.env_file)
        self.assertEqual(config.gh_repo, "from-file/triage")
        self.assertEqual(env, {"GH_REPO": "from-file/triage", "TG_TRIAGE_MODE": "live"})

    def test_x2_history_projects_only_latest_ten_valid_audit_records(self):
        with self.store.writer():
            pass
        old = {"ts": "2026-11-27T00:00:00+00:00", "name": "gh-token", "actor": "owner",
               "action": "migrate", "source": "migrate", "restart_result": "not_requested",
               "length": 40, "value": SENTINEL}
        self.audit.write_text(json.dumps(old) + "\n", encoding="utf-8")
        self.assertEqual(self.daemon.handle("history", {})["entries"][0]["result"], "saved_next_start")
        with self.store.writer() as fd:
            for index in range(12):
                self.store.audit(fd, action="set", name="router-key", actor=f"operator-{index}",
                                 source="cli", restart_result="not_requested")
        with self.audit.open("ab") as stream:
            stream.write(b'{"truncated":')
        entries = self.daemon.handle("history", {})["entries"]
        self.assertEqual(len(entries), 10)
        self.assertEqual([result["actor"] for result in entries], [f"operator-{i}" for i in range(11, 1, -1)])
        self.assertEqual(set(entries[0]), {"ts", "name", "actor", "action", "source", "result"})
        self.assertNotIn(SENTINEL, json.dumps(entries))

    def test_x1_probe_uses_stdin_and_drops_all_groups_with_total_timeout(self):
        config, _ = self.daemon.setup()
        uid, gid = 1501, 1502
        pwd = SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=uid, pw_gid=gid))
        grp = SimpleNamespace(getgrnam=lambda _: SimpleNamespace(gr_gid=gid))
        invoke = Mock(return_value=SimpleNamespace(returncode=0, stdout=b"write_unconfirmed"))
        with patch.dict("sys.modules", {"pwd": pwd, "grp": grp}):
            self.assertEqual(probe.isolated_verify("gh-token", SENTINEL, config, invoke=invoke),
                             "write_unconfirmed")
            invoke.side_effect = subprocess.TimeoutExpired(["internal-probe"], 10, output=SENTINEL)
            with self.assertRaisesRegex(ConfigError, r"^gh-token: verify_failed$"):
                probe.isolated_verify("gh-token", SENTINEL, config, invoke=invoke)
        args, kwargs = invoke.call_args
        self.assertIn(SENTINEL.encode(), kwargs["input"])
        self.assertNotIn(SENTINEL, repr(args) + repr(kwargs["env"]))
        self.assertEqual((kwargs["user"], kwargs["group"], kwargs["extra_groups"], kwargs["timeout"]),
                         (uid, gid, (), 10))

    def test_x1_direct_probe_requires_the_dropped_identity(self):
        with patch.dict("sys.modules", {"pwd": SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=501)),
                                        "grp": SimpleNamespace(getgrnam=lambda _: SimpleNamespace(gr_gid=502))}), \
                patch("os.geteuid", return_value=0, create=True):
            output = io.StringIO()
            self.assertEqual(probe.probe_main(io.BytesIO(SENTINEL.encode()), output), 2)
        self.assertEqual(output.getvalue(), "")

    def test_round_c_probe_entrypoint_uses_parent_pipe_without_config_or_key_reads(self):
        config, _ = self.daemon.setup()
        uid, gid = 1501, 1502
        pwd = SimpleNamespace(getpwnam=lambda _: SimpleNamespace(pw_uid=uid, pw_gid=gid))
        grp = SimpleNamespace(getgrnam=lambda _: SimpleNamespace(gr_gid=gid))
        output = io.StringIO()

        def run_child(command, **options):
            self.assertEqual(command[1:], ["-I", "-m", "tg_triage", "secretd-probe"])
            self.assertEqual((options["user"], options["group"], options["extra_groups"]), (uid, gid, ()))
            with patch.object(os, "geteuid", return_value=uid, create=True), \
                    patch.object(os, "getegid", return_value=gid, create=True), \
                    patch.object(os, "getgroups", return_value=[], create=True), \
                    patch.object(probe, "harden_process"), \
                    patch.object(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(options["input"]))), \
                    patch.object(sys, "stdout", output), \
                    patch("builtins.open", side_effect=PermissionError("probe may not open local credentials")) as open_file, \
                    patch("io.open", side_effect=PermissionError("probe may not open local credentials")) as open_path, \
                    patch.object(os, "open", side_effect=PermissionError("probe may not open local credentials")) as open_fd, \
                    patch.object(probe, "verify_value", return_value="verified") as verify:
                result = cli.main(["secretd-probe"])
                open_file.assert_not_called()
                open_path.assert_not_called()
                open_fd.assert_not_called()
            name, value, settings = verify.call_args.args
            self.assertEqual((name, value, settings.gh_repo), ("gh-token", SENTINEL, config.gh_repo))
            return SimpleNamespace(returncode=result, stdout=output.getvalue().encode("ascii"))

        with patch.dict(sys.modules, {"pwd": pwd, "grp": grp}):
            self.assertEqual(probe.isolated_verify("gh-token", SENTINEL, config, invoke=run_child), "verified")
        self.assertEqual(output.getvalue(), "verified")


class CodexModelDaemonTests(SecretFixture):
    DEFAULT = "gpt-6.2-sol"
    OTHER = "gpt-6.2-astra"
    NAME = secrets_store.CODEX_MODEL_NAME

    def setUp(self):
        super().setUp()
        config, _ = load_secrets_setup(self.config, environ={})
        self.allowed = (self.DEFAULT, self.OTHER)
        self.default_effort = None
        self.efforts = ("low", "medium", "high")
        self.transport = "app_server"
        self.smoke = Mock(return_value=b'{"ok":true}')
        self.restart = Mock()
        self.probe = Mock()
        self.unit_list = Mock(return_value="")
        state = self.root / "jobs"
        state.mkdir(mode=0o700)

        def setup():
            app = replace(config.code_repro.app_server, model=self.DEFAULT, models=self.allowed,
                          effort=self.default_effort, efforts=self.efforts)
            return replace(config, code_repro=replace(config.code_repro, transport=self.transport,
                                                       app_server=app)), {}

        def unit_run(argv):
            return self.unit_list(argv) if argv[1] == "list-units" else unit(40)

        self.daemon = secretd.SecretDaemon(self.store, secretd.Jobs(state), setup, Mock(),
                                           unit_run=unit_run, restart=self.restart,
                                           verify=self.probe, model_runner=self.smoke)
        self.addCleanup(self.join)

    def join(self):
        if self.daemon.worker is not None:
            self.daemon.worker.join(5)
            self.assertFalse(self.daemon.worker.is_alive())

    def set_form(self, **updates):
        return {"id": str(uuid4()), "name": self.NAME, "actor": ACTOR,
                "value": self.OTHER, "expires_at": None, "verify": True, "restart": False,
                "bot_ref": None, "model_ref": None, **updates}

    def test_job_admission_refuses_a_malformed_model_id(self):
        jobs = self.daemon.jobs
        for bad in (None, "", 7, "bad/path", "../x", "gpt 6", "x" * 500, "gpt-6.2-sol\n"):
            with self.subTest(model=bad), self.store.writer() as fd:
                with self.assertRaisesRegex(ValueError, "invalid public job model"):
                    jobs.admit(str(uuid4()), self.NAME, "set", ACTOR, "{}", fd, "skipped", model=bad)
        with self.store.writer() as fd:
            jobs.admit(str(uuid4()), self.NAME, "set", ACTOR, "{}", fd, "skipped", model=self.OTHER)

    def test_job_effort_is_validated_and_only_stored_for_codex_model(self):
        jobs = self.daemon.jobs
        with self.store.writer() as fd:
            for bad in ("invalid", "ultra", "", 5, ["high"]):
                with self.subTest(effort=bad), self.assertRaisesRegex(ValueError, "invalid public job effort"):
                    jobs.admit(str(uuid4()), self.NAME, "set", ACTOR, "{}", fd, "skipped",
                               model=self.OTHER, effort=bad)
            job_id = str(uuid4())
            jobs.admit(job_id, "gh-token", "set", ACTOR, "{}", fd, "skipped", model=self.OTHER, effort="high")
        self.assertEqual((jobs.row(job_id)["model"], jobs.row(job_id)["effort"]), (None, None))

    def rollback_form(self):
        previous = self.daemon.handle("status", {})["previous"][self.NAME]
        return {"id": str(uuid4()), "name": self.NAME, "actor": ACTOR, "restart": False,
                "bot_ref": None, "prev_ref": previous["ref"]}

    def done(self, action, form):
        self.assertEqual(self.daemon.handle(action, form)["job"]["phase"], "queued")
        self.join()
        return self.daemon.handle("job_status", {"id": form["id"]})["job"]

    def test_verifies_before_saving_and_preserves_previous_for_smoke_free_rollback(self):
        choice = f"{self.OTHER} high"

        def smoke(payload):
            expected = None if self.smoke.call_count == 1 else choice
            self.assertEqual(self.store.read(self.NAME, required=False), expected)
            self.assertEqual(json.loads(payload), {"model": self.OTHER, "effort": "high"} if expected is None
                             else {"model": self.OTHER, "effort": None})
            return b'{"ok":true}'

        self.smoke.side_effect = smoke
        result = self.done("set", self.set_form(value=choice + "\n"))
        self.assertEqual((result["stored"], result["check"], result["result"]["code"]),
                         (True, "verified", "saved_next_start"))
        self.assertEqual(self.store.path(self.NAME).read_bytes(), b"gpt-6.2-astra high\n")
        self.done("set", self.set_form())
        rollback = self.rollback_form()
        result = self.done("rollback", rollback)
        self.assertEqual((result["stored"], result["check"], result["result"]["code"]),
                         (True, None, "saved_next_start"))
        self.assertEqual(self.store.read(self.NAME), choice)
        self.assertEqual(self.store.previous_choice(), (self.OTHER, None))
        job = self.daemon.jobs.row(rollback["id"])
        self.assertEqual((job["model"], job["effort"]), (self.OTHER, "high"))
        self.assertEqual(self.smoke.call_count, 2)
        self.probe.assert_not_called()
        self.restart.assert_not_called()
        self.assertEqual([(row["model"], row.get("effort")) for row in self.audit_lines()],
                         [(self.OTHER, "high"), (self.OTHER, None), (self.OTHER, "high")])
        entry = self.store.history()[0]
        self.assertEqual((entry["model"], entry["effort"]), (self.OTHER, "high"))

    def test_custom_availability_check_never_saves_or_creates_a_rotation_event(self):
        self.default_effort = "medium"
        form = self.set_form(value="custom/model.preview")
        for action in ("check", "set"):
            with self.assertRaisesRegex(wire.RemoteError, "^bad_format$"):
                self.daemon.handle(action, {**form, "value": "custom/model.preview\n"})
        self.smoke.assert_not_called()
        result = self.done("check", form)
        self.assertEqual((result["action"], result["stored"], result["check"], result["result"]),
                         ("check", False, "verified",
                          {"code": "model_verified", "unit_pid": None, "effective": None}))
        self.assertEqual(json.loads(self.smoke.call_args.args[0]), {"model": "model.preview", "effort": "medium"})
        with self.assertRaisesRegex(wire.RemoteError, "^idempotency_conflict$"):
            self.daemon.handle("check", {**form, "value": "custom/another-model"})
        self.smoke.return_value = b'{"ok":false,"check":"model_refused"}'
        failed = self.done("check", self.set_form(value="custom/model.preview high"))
        self.assertEqual((failed["stored"], failed["check"], failed["result"]["code"]),
                         (False, "model_refused", "verify_failed"))
        self.assertEqual(json.loads(self.smoke.call_args.args[0]), {"model": "model.preview", "effort": "high"})
        self.assertFalse(self.store.path(self.NAME).exists())
        self.assertEqual(self.store.history(), [])
        self.assertEqual(self.daemon.handle("status", {})["codex_model"]["effective"], self.DEFAULT)

    def test_a_connected_provider_as_backup_is_tried_by_its_own_probe(self):
        choice, name = f"{self.OTHER} high | antigravity:gemini-4-neon low", "antigravity:gemini-4-neon"
        catalog = self.enterContext(patch("tg_triage.microbig_models.catalog", return_value=({name: ["low"]}, "a" * 64)))
        probe = self.enterContext(patch("tg_triage.workflow_model_smoke.vendor_tool_probe", return_value="tool_round_failed"))
        self.smoke.return_value = b'{"ok":true}'
        failed = self.done("set", self.set_form(value=choice))
        self.assertEqual((failed["stored"], failed["check"], failed["failed_slot"]), (False, "invalid_reply", "fallback"))
        probe.assert_called_once_with(name, "low")
        self.assertEqual(self.smoke.call_count, 1)  # Codex is only asked for its own model
        probe.return_value = None
        self.efforts = ("high",)  # the levels of Codex say nothing about a provider
        self.assertTrue(self.done("set", self.set_form(value=choice))["stored"])
        status = self.daemon.handle("status", {})["codex_model"]
        self.assertEqual((status["selected_state"], status["fallback_model"], status["fallback_effort"]), ("ok", name, "low"))
        self.assertTrue(self.done("set", self.set_form(value=f"{self.OTHER} high | ~"))["stored"])
        catalog.return_value = ({}, "")  # removed since
        with self.assertRaisesRegex(wire.RemoteError, "^previous_invalid$"):
            self.daemon.handle("rollback", self.rollback_form())
        with self.assertRaisesRegex(wire.RemoteError, "^model_changed$"):
            self.daemon.handle("set", self.set_form(value=choice))

    def test_only_the_side_that_changed_is_tried(self):
        neon, claude = "antigravity:gemini-4-neon", "claude:claude-opus-5-6"
        self.enterContext(patch("tg_triage.microbig_models.catalog", return_value=({neon: ["low"], claude: ["low"]}, "a" * 64)))
        probe = self.enterContext(patch("tg_triage.workflow_model_smoke.vendor_tool_probe", return_value=None))
        self.smoke.return_value = b'{"ok":true}'
        self.default_effort = "medium"

        def tried(action, value):
            self.smoke.reset_mock(); probe.reset_mock()
            self.assertIn(self.done(action, self.set_form(value=value))["result"]["code"], ("saved_next_start", "model_verified"))
            return self.smoke.call_count, probe.call_count

        # Nothing was ever saved: Code Repro runs with the model of the config, and that one is not new.
        self.assertEqual(tried("check", f"{self.DEFAULT} medium | {neon} low"), (0, 1))
        self.assertEqual(tried("set", f"{self.DEFAULT} | {neon} low"), (0, 1))
        self.assertEqual(tried("set", f"{self.DEFAULT} | {claude} low"), (0, 1))
        self.assertEqual(tried("set", f"{self.OTHER} | {claude} low"), (1, 0))
        self.assertEqual(tried("set", f"{self.OTHER} high | {claude} low"), (1, 0))  # another level is another choice
        self.assertEqual(tried("check", f"{self.OTHER} high | {claude} low"), (1, 1))  # nothing new: the Owner asks about both
        self.assertEqual(tried("set", f"{self.DEFAULT} | {neon} low"), (1, 1))
        self.assertEqual(tried("set", f"{self.DEFAULT} | ~"), (0, 0))
        # A model in use that no longer answers does not stand in the way of another fallback.
        self.smoke.return_value = b'{"ok":false,"check":"model_refused"}'
        self.assertEqual(tried("set", f"{self.DEFAULT} | {neon} low"), (0, 1))
        self.store.path(self.NAME).write_bytes(b"?? broken\n")
        self.smoke.return_value = b'{"ok":true}'
        self.assertEqual(tried("set", f"{self.DEFAULT} | {neon} low"), (1, 1))  # what cannot be read proves nothing

    def test_a_connected_provider_as_first_model_never_asks_codex(self):
        name = "deepseek:deepseek-flash"
        self.enterContext(patch("tg_triage.microbig_models.catalog", return_value=({name: ["low", "high"]}, "a" * 64)))
        probe = self.enterContext(patch("tg_triage.workflow_model_smoke.vendor_tool_probe", return_value="auth"))
        self.smoke.return_value = b'{"ok":true}'
        failed = self.done("set", self.set_form(value=name + " high"))
        self.assertEqual((failed["stored"], failed["check"], failed.get("failed_slot")), (False, "auth", None))
        probe.return_value = None
        self.assertTrue(self.done("set", self.set_form(value=name + " high"))["stored"])
        self.assertEqual((self.smoke.call_count, probe.call_count), (0, 2))
        self.assertTrue(self.done("set", self.set_form(value=f"{name} low | {self.OTHER} high"))["stored"])
        self.assertEqual(self.smoke.call_count, 1)  # the backup is Codex's
        status = self.daemon.handle("status", {})["codex_model"]
        self.assertEqual((status["selected_state"], status["effective"], status["effective_effort"], status["fallback_model"], status["previous"]),
                         ("ok", name, "low", self.OTHER, name))
        self.assertEqual(admin._public_codex_model(status)["effective"], name)
        self.assertEqual([row.get("model") for row in self.store.history()], [name] * 3)  # the refused one too
        with self.assertRaisesRegex(wire.RemoteError, "^model_changed$"):
            self.daemon.handle("set", self.set_form(value=name + " medium | ~"))  # a level it does not have

    def test_backup_is_checked_before_write_and_restored_with_primary(self):
        backup = "model.backup"
        choice = f"{self.OTHER} high | {backup} low"
        good, refused = b'{"ok":true}', b'{"ok":false,"check":"model_refused"}'
        self.smoke.side_effect = [good, refused]
        failed = self.done("set", self.set_form(value=choice))
        self.assertEqual((failed["stored"], failed["check"], failed["failed_slot"]),
                         (False, "model_refused", "fallback"))
        self.assertFalse(self.store.path(self.NAME).exists())
        self.assertEqual(
            [json.loads(args.args[0]) for args in self.smoke.call_args_list],
            [{"model": self.OTHER, "effort": "high"}, {"model": backup, "effort": "low"}],
        )
        self.smoke.side_effect = None
        self.smoke.return_value = good
        form = self.set_form(value=choice)
        verified = self.done("check", form)
        self.assertEqual((verified["stored"], verified["result"]["code"]), (False, "model_verified"))
        self.assertFalse(self.store.path(self.NAME).exists())
        with self.assertRaisesRegex(wire.RemoteError, "^idempotency_conflict$"):
            self.daemon.handle("check", {**form, "value": f"{self.OTHER} high | other"})
        self.assertTrue(self.done("set", self.set_form(value=choice))["stored"])
        self.assertEqual(self.daemon.handle("status", {})["codex_model"]["fallback_model"], backup)
        self.efforts = ("high",)
        inactive = self.daemon.handle("status", {})["codex_model"]
        self.assertEqual((inactive["selected_state"], inactive["fallback_model"]), ("effort_not_allowed", None))
        implicit = self.set_form(value=f"{self.OTHER} high")
        for action in ("set", "check"):
            with self.assertRaisesRegex(wire.RemoteError, "^model_changed$"):
                self.daemon.handle(action, implicit)
        self.assertEqual(self.store.read(self.NAME), choice)
        self.assertEqual(self.done("check", self.set_form(value=f"{self.OTHER} high | ~"))["result"]["code"],
                         "model_verified")
        self.assertTrue(self.done("set", self.set_form(value=f"{self.OTHER} high | ~"))["stored"])
        self.assertEqual(self.store.read(self.NAME), f"{self.OTHER} high")
        previous = self.daemon.handle("status", {})["codex_model"]
        self.assertEqual((previous["fallback_model"], previous["previous_fallback_model"]), (None, backup))
        self.assertEqual(previous["previous_fallback_effort"], "low")
        with self.assertRaisesRegex(wire.RemoteError, "^previous_invalid$"):
            self.daemon.handle("rollback", self.rollback_form())
        self.efforts = ("low", "medium", "high")
        before = self.smoke.call_count
        self.assertTrue(self.done("rollback", self.rollback_form())["stored"])
        self.assertEqual(self.smoke.call_count, before)
        self.assertEqual(self.store.read(self.NAME), choice)
        active = self.daemon.handle("status", {})["codex_model"]
        self.assertEqual((active["fallback_model"], active["fallback_effort"]), (backup, "low"))
        self.restart.assert_not_called()

    def test_custom_choice_is_verified_on_save_and_restored_after_preset(self):
        choice = "custom/model.preview high"
        self.smoke.return_value = b'{"ok":false,"check":"model_refused"}'
        self.assertEqual(self.done("set", self.set_form(value=choice))["result"]["code"], "verify_failed")
        self.assertFalse(self.store.path(self.NAME).exists())
        self.smoke.return_value = b'{"ok":true}'
        self.assertTrue(self.done("set", self.set_form(value=choice))["stored"])
        self.assertEqual(json.loads(self.smoke.call_args.args[0]), {"model": "model.preview", "effort": "high"})
        active = self.daemon.handle("status", {})["codex_model"]
        self.assertEqual((active["effective"], active["effective_effort"]), ("model.preview", "high"))
        self.assertNotIn("model.preview", active["allowed"])
        self.assertTrue(active["selected_custom"])
        self.allowed = (*self.allowed, "model.preview")
        self.assertTrue(self.daemon.handle("status", {})["codex_model"]["selected_custom"])
        self.allowed = (self.DEFAULT, self.OTHER)
        self.assertEqual(self.store.read(self.NAME), choice)
        self.assertTrue(self.done("set", self.set_form())["stored"])
        previous = self.daemon.handle("status", {})["codex_model"]
        self.assertTrue(previous["previous_custom"])
        self.assertEqual((previous["previous"], previous["previous_effort"]), ("model.preview", "high"))
        self.assertTrue(self.done("rollback", self.rollback_form())["stored"])
        self.assertEqual(self.store.read(self.NAME), choice)
        self.assertEqual(self.smoke.call_count, 3)

    def test_disallowed_effort_is_refused_for_set_and_rollback(self):
        choice = f"{self.OTHER} high"
        self.done("set", self.set_form(value=choice))
        self.done("set", self.set_form(value=f"{self.DEFAULT} medium"))
        self.efforts = ("medium",)
        for action, form, code in (("set", self.set_form(value=choice), "model_changed"),
                                   ("rollback", self.rollback_form(), "previous_invalid")):
            with self.subTest(action=action), self.assertRaisesRegex(wire.RemoteError, f"^{code}$"):
                self.daemon.handle(action, form)
            self.assertIsNone(self.daemon.jobs.row(form["id"]))
        self.assertEqual(self.store.read(self.NAME), f"{self.DEFAULT} medium")
        self.assertEqual(self.store.previous_choice(), (self.OTHER, "high"))
        self.assertEqual(self.smoke.call_count, 2)

    def test_failed_verification_keeps_both_revisions_and_returns_the_check(self):
        self.done("set", self.set_form(value=self.OTHER))
        self.done("set", self.set_form(value=self.DEFAULT))
        original = self.store.path(self.NAME).read_bytes()
        manifest = self.manifest()
        for check in ("model_refused", "rate_limited", "invalid_reply"):
            self.smoke.return_value = json.dumps({"ok": False, "check": check}).encode()
            result = self.done("set", self.set_form())
            self.assertEqual((result["stored"], result["check"], result["result"]["code"]),
                             (False, check, "verify_failed"))
        self.assertEqual(self.store.path(self.NAME).read_bytes(), original)
        self.assertEqual(self.store.previous_model(), self.OTHER)
        self.assertEqual(self.manifest(), manifest)

    def test_disallowed_and_malformed_previous_models_are_refused(self):
        with self.assertRaisesRegex(wire.RemoteError, "^model_changed$"):
            self.daemon.handle("set", self.set_form(value="unlisted"))
        self.smoke.assert_not_called()
        self.assertFalse(self.store.path(self.NAME).exists())
        self.done("set", self.set_form())
        self.done("set", self.set_form(value=self.DEFAULT))
        self.allowed = (self.DEFAULT,)
        with self.assertRaisesRegex(wire.RemoteError, "^previous_invalid$"):
            self.daemon.handle("rollback", self.rollback_form())
        (self.directory / ".prev" / self.NAME).write_bytes(b"bad/path\n")
        with self.assertRaisesRegex(wire.RemoteError, "^previous_invalid$"):
            self.daemon.handle("rollback", self.rollback_form())
        self.assertEqual(self.store.read(self.NAME), self.DEFAULT)
        self.assertEqual(self.smoke.call_count, 2)
        self.transport = "router"
        with self.assertRaisesRegex(wire.RemoteError, "^model_changed$"):
            self.daemon.handle("set", self.set_form(value=self.DEFAULT))

    def test_model_removed_during_the_smoke_is_refused_before_saving(self):
        def smoke(_payload):
            self.allowed = (self.DEFAULT,)
            return b'{"ok":true}'

        self.smoke.side_effect = smoke
        result = self.done("set", self.set_form())
        self.assertEqual((result["stored"], result["result"]["code"]), (False, "model_changed"))
        self.assertFalse(self.store.path(self.NAME).exists())

    def test_effort_removed_during_the_smoke_is_refused_before_saving(self):
        def smoke(_payload):
            self.efforts = ("medium",)
            return b'{"ok":true}'

        self.smoke.side_effect = smoke
        result = self.done("set", self.set_form(value=f"{self.OTHER} high"))
        self.assertEqual((result["stored"], result["result"]["code"]), (False, "model_changed"))
        self.assertFalse(self.store.path(self.NAME).exists())

    def configure_smoke_effort(self, effort):
        extra = (
            '\n[code_repro]\ntransport = "app_server"\n[code_repro.app_server]\n'
            f'model = "{self.DEFAULT}"\nmodels = ["{self.DEFAULT}", "{self.OTHER}"]\n'
            'efforts = ["low", "medium", "high"]\n'
        )
        if effort is not None:
            extra += f'effort = "{effort}"\n'
        self.configure(self.source + extra)

    def setup_from_toml(self):
        config, _ = load_secrets_setup(self.config, environ={})
        return config, {}

    def test_model_only_save_smokes_configured_effort_and_preserves_explicit_metadata(self):
        self.daemon.setup = self.setup_from_toml
        self.configure_smoke_effort("medium")
        form = self.set_form()
        result = self.done("set", form)
        self.assertEqual((result["stored"], result["check"]), (True, "verified"))
        self.assertEqual(json.loads(self.smoke.call_args.args[0]), {"model": self.OTHER, "effort": "medium"})
        self.assertEqual(self.store.path(self.NAME).read_bytes(), b"gpt-6.2-astra\n")
        self.assertIsNone(self.daemon.jobs.row(form["id"])["effort"])
        self.assertNotIn("effort", self.audit_lines()[-1])
        status = self.daemon.handle("status", {})["codex_model"]
        self.assertEqual((status["selected_effort"], status["effective_effort"]), (None, "medium"))

        self.done("set", self.set_form(value=f"{self.DEFAULT} high"))
        self.assertEqual(json.loads(self.smoke.call_args.args[0]), {"model": self.DEFAULT, "effort": "high"})
        self.configure_smoke_effort("low")
        rollback = self.rollback_form()
        self.assertTrue(self.done("rollback", rollback)["stored"])
        self.assertEqual(self.store.read(self.NAME), self.OTHER)
        self.assertIsNone(self.daemon.jobs.row(rollback["id"])["effort"])
        self.assertNotIn("effort", self.audit_lines()[-1])
        self.assertEqual(self.smoke.call_count, 2)

    def test_model_only_save_refuses_a_default_effort_changed_during_smoke(self):
        self.daemon.setup = self.setup_from_toml
        for admitted, changed in (("low", "medium"), (None, "high"), ("medium", None)):
            with self.subTest(admitted=admitted, changed=changed):
                self.configure_smoke_effort(admitted)

                def smoke(payload):
                    self.assertEqual(json.loads(payload), {"model": self.OTHER, "effort": admitted})
                    self.configure_smoke_effort(changed)
                    return b'{"ok":true}'

                self.smoke.side_effect = smoke
                with patch.object(self.store, "set", wraps=self.store.set) as write:
                    form = self.set_form()
                    result = self.done("set", form)
                    write.assert_not_called()
                self.assertEqual((result["stored"], result["result"]["code"]), (False, "model_changed"))
                self.assertIsNone(self.daemon.jobs.row(form["id"])["effort"])
                self.assertNotIn("effort", self.audit_lines()[-1])

    def test_recovery_audit_and_notice_use_the_choice_recorded_at_admission(self):
        self.done("set", self.set_form(value=f"{self.DEFAULT} high"))
        self.done("set", self.set_form())

        def interrupt(lock, *_):
            lock.close()

        actions = (
            ("set", self.set_form(value=f"{self.OTHER} low"), self.OTHER, "low", "interrupted_no_change", False),
            ("rollback", self.rollback_form(), self.DEFAULT, "high", "interrupted_no_change", False),
            ("rollback", self.rollback_form(), self.DEFAULT, "high", "recovery_required", True),
        )
        for action, form, model, effort, outcome, audit_unavailable in actions:
            with self.subTest(action=action, outcome=outcome), patch.object(self.daemon, "_run", side_effect=interrupt):
                self.daemon.handle(action, form)
                self.join()
                job_id = form["id"]
                jobs = self.daemon.jobs
                job = jobs.row(job_id)
                self.assertEqual((job["model"], job["effort"]), (model, effort))
                if not audit_unavailable:
                    with self.store.writer() as fd:
                        self.daemon._recover(fd)
                else:
                    with patch.object(self.store, "audit_at", side_effect=OSError()):
                        with self.store.writer() as fd:
                            self.daemon._recover(fd)
                        self.assertEqual(secretd._ack_recovery(self.store, jobs, job_id), 0)
                entry = self.audit_lines()[-1]
                self.assertEqual((entry["event_id"], entry["model"], entry["effort"], entry["outcome"]),
                                 (job_id, model, effort, outcome))
                self.assertIn(f"({model} · {effort})", secret_notices._text(secret_notices._event(entry)))

    def test_failed_smokes_count_against_the_shared_admission_quota(self):
        self.smoke.return_value = b'{"ok":false,"check":"model_refused"}'
        for _ in range(10):
            self.assertEqual(self.done("set", self.set_form())["result"]["code"], "verify_failed")
        with self.assertRaisesRegex(wire.RemoteError, "^rate_limited$"):
            self.daemon.handle("set", self.set_form())
        self.assertEqual(self.smoke.call_count, 10)

    def test_active_app_server_refuses_model_smoke_and_default_reset_without_admission(self):
        self.done("set", self.set_form(value=self.DEFAULT))
        self.smoke.reset_mock()
        before = self.store.path(self.NAME).read_bytes(), self.manifest(), self.audit.read_bytes()
        self.unit_list.return_value = (
            "tg-triage-codex-app@1-2.service loaded active running Codex App Server\n"
        )
        for value in (self.OTHER, self.DEFAULT):
            form = self.set_form(value=value)
            with patch.object(self.store, "writer", wraps=self.store.writer) as writer:
                with self.assertRaisesRegex(wire.RemoteError, "^code_repro_busy$"):
                    self.daemon.handle("set", form)
                writer.assert_not_called()
            self.assertIsNone(self.daemon.jobs.row(form["id"]))
        self.smoke.assert_not_called()
        self.assertEqual((self.store.path(self.NAME).read_bytes(), self.manifest(), self.audit.read_bytes()), before)

    def test_unit_query_failure_or_unreadable_output_refuses_model_smoke(self):
        self.unit_list.side_effect = [OSError("private error"), TimeoutError(), None]
        for _ in range(3):
            form = self.set_form()
            with self.assertRaisesRegex(wire.RemoteError, "^code_repro_busy$"):
                self.daemon.handle("set", form)
            self.assertIsNone(self.daemon.jobs.row(form["id"]))
        self.smoke.assert_not_called()
        self.assertFalse(self.store.path(self.NAME).exists())

    def test_empty_active_unit_list_allows_smoke_and_active_units_do_not_block_rollback(self):
        self.done("set", self.set_form(value=self.DEFAULT))
        self.assertEqual(self.smoke.call_count, 1)
        self.unit_list.assert_called_once()
        self.done("set", self.set_form())
        self.unit_list.reset_mock()
        self.unit_list.return_value = "tg-triage-codex-app@1-2.service loaded active running\n"
        self.assertEqual(self.done("rollback", self.rollback_form())["result"]["code"], "saved_next_start")
        self.assertEqual(self.store.read(self.NAME), self.DEFAULT)
        self.unit_list.assert_not_called()
        self.assertEqual(self.smoke.call_count, 2)

    def test_status_has_the_shared_shape_in_all_override_states(self):
        def expect(state, *, selected=None, effective=self.DEFAULT, updated_at=None, previous=None,
                   selected_effort=None, effective_effort=None, previous_effort=None):
            self.assertEqual(self.daemon.handle("status", {})["codex_model"], {
                "transport": self.transport, "default": self.DEFAULT, "allowed": list(self.allowed),
                "selected": selected, "selected_state": state, "effective": effective,
                "updated_at": updated_at, "previous": previous,
                "default_effort": self.default_effort, "efforts": list(self.efforts),
                "selected_effort": selected_effort, "effective_effort": effective_effort,
                "previous_effort": previous_effort, "custom_supported": True,
                "selected_custom": False, "previous_custom": False, "fallback_model": None, "previous_fallback_model": None,
                "fallback_effort": None, "previous_fallback_effort": None,
            })

        expect("none")
        self.default_effort = "low"
        expect("none", effective_effort="low")
        self.done("set", self.set_form(value=f"{self.DEFAULT} medium"))
        self.done("set", self.set_form(value=f"{self.OTHER} high"))
        stamp = self.manifest()[self.NAME]["updated_at"]
        previous = {"updated_at": stamp, "previous": self.DEFAULT, "previous_effort": "medium"}
        expect("ok", selected=self.OTHER, effective=self.OTHER, selected_effort="high", effective_effort="high",
               **previous)
        self.efforts = ("low", "medium")
        expect("effort_not_allowed", selected=self.OTHER, selected_effort="high", effective_effort="low", **previous)
        self.efforts = ("low", "medium", "high")
        self.allowed = (self.DEFAULT,)
        expect("not_allowed", selected=self.OTHER, selected_effort="high", effective_effort="low", **previous)
        path = self.store.path(self.NAME)
        path.write_bytes(b"bad/path\n")
        expect("bad_format", effective_effort="low", **previous)
        path.unlink()
        path.mkdir()
        self.transport = "router"
        expect("unreadable", effective_effort="low", **previous)


class FramingTests(SecretFixture):
    def test_model_write_args_require_verification_and_forbid_other_options(self):
        name = secrets_store.CODEX_MODEL_NAME
        form = {"id": str(uuid4()), "name": name, "actor": ACTOR, "value": "gpt-6.2-astra",
                "expires_at": None, "verify": True, "restart": False, "bot_ref": None, "model_ref": None}
        for value in ("gpt-6.2-astra", "id\n", "gpt-6.2-astra high", "gpt-6.2-astra medium\n"):
            with self.subTest(value=value):
                wire.validate_args("set", {**form, "value": value})
        for invalid in ({"verify": False}, {"verify": 1}, {"restart": True, "bot_ref": "a" * 32},
                        {"expires_at": "2027-01-01"}, {"model_ref": "a" * 32}):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(wire.RemoteError, "^bad_request$"):
                wire.validate_args("set", {**form, **invalid})
        for malformed in ("id\n\n", "bad/path", "x" * 129, "id ultra", "id  high", "id\thigh", "id "):
            with self.subTest(malformed=malformed), self.assertRaisesRegex(wire.RemoteError, "^bad_format$"):
                wire.validate_args("set", {**form, "value": malformed})
        rollback = {"id": str(uuid4()), "name": name, "actor": ACTOR, "restart": False,
                    "bot_ref": None, "prev_ref": "a" * 32}
        wire.validate_args("rollback", rollback)
        with self.assertRaisesRegex(wire.RemoteError, "^bad_request$"):
            wire.validate_args("rollback", {**rollback, "restart": True, "bot_ref": "a" * 32})
        self.assertIn("previous_invalid", wire.PUBLIC_ERRORS)
        self.assertTrue({"rate_limited", "model_refused", "invalid_reply"} <= wire.CHECKS)

    def test_s6_duplicate_nonfinite_and_unsupported_operations_fail_without_echo(self):
        for raw in (b'{"v":1,"v":2}', b'{"value":NaN}', b'\xff', b"[]"):
            with self.subTest(raw=raw), self.assertRaisesRegex(wire.RemoteError, "^bad_request$"):
                wire.decode_object(raw)
        with self.assertRaisesRegex(wire.RemoteError, "^helper_incompatible$"):
            wire.decode_request({"v": 99, "op": "history", "args": {}})
        with self.assertRaisesRegex(wire.RemoteError, "^bad_request$"):
            wire.decode_request({"v": 1, "op": "migrate", "args": {}})
        with self.assertRaisesRegex(wire.RemoteError, "^unknown_secret$"):
            wire.validate_args("set", {"name": "admin-password", "actor": ACTOR, "value": SENTINEL,
                                      "id": str(uuid4()), "restart": False, "bot_ref": None,
                                      "model_ref": None, "verify": False, "expires_at": None})

    def test_s6_rejects_trailing_and_oversized_frames(self):
        cases = ([struct.pack("!I", wire.MAX_FRAME + 1)],
                 [struct.pack("!I", 2), b"{}", b"x"],
                 [struct.pack("!I", 4), b"{}", b""])
        for chunks in cases:
            with self.subTest(chunks=len(chunks)):
                conn = Mock()
                conn.recv.side_effect = chunks
                with self.assertRaisesRegex(wire.RemoteError, "^bad_request$"):
                    wire.read_frame(conn, time.monotonic() + 2)

    def test_x1_unsupported_socket_pidfd_does_not_read_a_numeric_proc_identity(self):
        conn = Mock()
        conn.getsockopt.side_effect = OSError("not supported")
        with patch.object(wire, "peer_credentials", return_value=(20, 51, 52)), \
                patch.object(wire, "_peer_pidfd_option", return_value=77), \
                patch.object(wire, "read_cgroup") as proc:
            with self.assertRaises(OSError):
                wire.Peer.connect(conn, uid=51, gid=52)
        proc.assert_not_called()

    def test_s8_missing_socket_and_lost_ack_are_distinct(self):
        for connected in (False, True):
            conn = Mock()
            conn.__enter__ = Mock(return_value=conn)
            conn.__exit__ = Mock(return_value=False)
            if not connected:
                conn.connect.side_effect = FileNotFoundError()
            args = {"name": "gh-token", "actor": ACTOR, "value": SENTINEL, "id": str(uuid4()),
                    "restart": False, "bot_ref": None, "model_ref": None, "verify": False, "expires_at": None}
            with self.subTest(connected=connected), patch.object(socket, "socket", return_value=conn), \
                    patch.object(socket, "AF_UNIX", 1, create=True), \
                    patch.object(wire, "peer_credentials", return_value=(10, 0, 0)), \
                    patch.object(wire, "read_frame", side_effect=TimeoutError(SENTINEL)):
                code = "submission_unknown" if connected else "helper_unavailable"
                with self.assertRaisesRegex(wire.RemoteError, f"^{code}$"):
                    wire.request("set", args)
