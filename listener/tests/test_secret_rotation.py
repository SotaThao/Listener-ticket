"""S3/S4/S5 rotation compensation, health deadlines, and audit durability."""

from datetime import datetime, timedelta, timezone
import os
import subprocess
import sys
from unittest.mock import Mock, patch

from tg_triage import secret_rotation as rotation, secrets_store
from tests.test_secrets_cli import unit, restart_outputs
from tests.test_secrets_store import SecretFixture, NEXT
from tests.helpers import FAKE_SECRET_TOKEN


class RotationTests(SecretFixture):
    def setUp(self):
        super().setUp()
        self.put("gh-token", "ORIGINAL_PREVIOUS_TOKEN_FAKE_ONLY")
        self.assertEqual(self.install("gh-token", FAKE_SECRET_TOKEN, "--expires", "2027-01-07")[0], 0)
        self.before = self.manifest()
        self.old_previous = (self.directory / ".prev" / "gh-token").read_bytes()
        self.progress = Mock()

    def apply(self, **settings):
        with self.store.writer() as audit:
            return rotation.rotate(
                self.store, audit, action="set", name="gh-token", actor="admin-ui.abcdef012345",
                source="ui", restart=True, make_candidate=lambda _: rotation.prepare(
                    "gh-token", NEXT, None, None),
                progress=self.progress, **settings,
            )

    def assert_restored(self):
        self.assertEqual(self.store.read("gh-token"), FAKE_SECRET_TOKEN)
        self.assertEqual(self.manifest(), self.before)
        self.assertEqual((self.directory / ".prev" / "gh-token").read_bytes(), self.old_previous)

    def test_typed_verify_failure_reaches_the_outcome_without_a_write(self):
        name = secrets_store.CODEX_MODEL_NAME
        candidate = Mock(side_effect=rotation.VerifyFailed("model_refused"))
        with self.store.writer() as audit:
            result = rotation.rotate(self.store, audit, action="set", name=name,
                                     actor="admin-ui.abcdef012345", source="ui",
                                     make_candidate=candidate, model="gpt-6.2-astra", effort="high")
        self.assertEqual((result.code, result.check, result.stored), ("verify_failed", "model_refused", False))
        self.assertFalse(self.store.path(name).exists())
        entry = self.audit_lines()[-1]
        self.assertEqual((entry["model"], entry["effort"]), ("gpt-6.2-astra", "high"))
        self.assert_restored()

    def test_codex_activity_query_uses_only_the_fixed_bounded_systemctl_command(self):
        command = ["/usr/bin/systemctl", "list-units", "tg-triage-codex-app@*.service",
                   "--state=active,activating,deactivating,reloading", "--no-legend", "--plain", "--no-pager"]
        with patch.object(rotation.subprocess, "run", return_value=subprocess.CompletedProcess(
                command, 0, stdout="", stderr="")) as call:
            self.assertFalse(rotation.codex_app_smoke_blocked())
            call.assert_called_once_with(command, check=True, capture_output=True, encoding="utf-8",
                                         errors="replace", timeout=rotation.IPC_SHOW_TIMEOUT,
                                         env={"LANG": "C.UTF-8"})
            call.reset_mock()
            with self.assertRaisesRegex(ValueError, "unexpected systemd operation"):
                rotation.health_command(["systemctl", "list-units", "*", *command[3:]])
            call.assert_not_called()

    def test_codex_activity_query_blocks_on_manager_stderr_even_with_empty_stdout(self):
        with patch.object(rotation.subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, stdout="", stderr="unreadable data")):
            self.assertTrue(rotation.codex_app_smoke_blocked())

    def apply_with_journal(self, *, has_error):
        reports = [(41, has_error), (42, False)] if has_error else [(41, False)]
        manager_outputs = iter(sum((restart_outputs(pid - 1, pid)[:-1] for pid, _ in reports), []))
        journals = iter(reports)
        starts = []
        popen = subprocess.Popen

        def launch(command, **kwargs):
            pid, error = next(journals)
            self.assertEqual(command[:3], ["/usr/bin/journalctl", "-u", rotation.BOT_UNIT])
            self.assertIn(f"_PID={pid}", command)
            self.assertIn(f"_SYSTEMD_INVOCATION_ID={pid:032x}", command)
            self.assertFalse(any(argument.startswith("--lines") for argument in command))
            # The error precedes another 500 lines. It must not be hidden by a tail cap.
            prefix = "service ERROR startup sentinel\n" if error else ""
            script = ("import sys; sys.stderr.write('synthetic journal warning\\n'); "
                      f"sys.stdout.write({prefix!r}); "
                      "sys.stdout.write(('service INFO ' + 'x' * 160 + '\\n') * 500)")
            return popen([sys.executable, "-I", "-c", script], **kwargs)

        def run(argv):
            if argv[0] == "journalctl":
                return rotation.health_command(argv)
            if argv[1] == "start":
                starts.append(self.store.read("gh-token"))
            return next(manager_outputs)

        def restart(unit, **options):
            return rotation.restart_unit(unit, run=run, wait=Mock(), **options)

        with patch.object(rotation.subprocess, "Popen", side_effect=launch):
            outcome = self.apply(run_restart=restart)
        return outcome, starts

    def test_round_c_500_info_lines_and_success_warning_keep_new_key(self):
        result, starts = self.apply_with_journal(has_error=False)
        self.assertEqual(result.code, "ok_restarted")
        self.assertEqual(result.pid, 41)
        self.assertEqual(starts, [NEXT])
        self.assertEqual(self.store.read("gh-token"), NEXT)
        self.assertEqual(self.audit_lines()[-1]["outcome"], "ok_restarted")

    def test_round_c_real_error_before_500_info_lines_still_rolls_back(self):
        result, starts = self.apply_with_journal(has_error=True)
        self.assertEqual(result.code, "restart_failed_rolled_back")
        self.assertEqual(result.pid, 42)
        self.assertEqual(starts, [NEXT, FAKE_SECRET_TOKEN])
        self.assert_restored()
        self.assertNotIn("startup sentinel", self.audit.read_text())

    def test_s3_restores_both_revisions_then_restarts_old_value(self):
        seen = []

        def restart(unit, *, phase, **_):
            seen.append((unit, self.store.read("gh-token")))
            for stage in ("stopping", "starting", "health"):
                phase(stage)
            return rotation.Health("ok", 4) if len(seen) == 2 else rotation.Health("unhealthy")

        result = self.apply(run_restart=restart)
        self.assertEqual(result.result(), {"code": "restart_failed_rolled_back", "unit_pid": 4, "effective": None})
        self.assertEqual(seen, [(rotation.BOT_UNIT, NEXT), (rotation.BOT_UNIT, FAKE_SECRET_TOKEN)])
        self.assert_restored()
        stages = [call.args[0] for call in self.progress.call_args_list]
        self.assertIn("rollback_health", stages)
        self.assertLess(stages.index("restoring"), stages.index("rollback_starting"))
        entry = self.audit_lines()[-1]
        self.assertEqual(entry["outcome"], "restart_failed_rolled_back")
        self.assertNotIn("length", entry)
        self.assertNotIn(NEXT.encode(), self.audit.read_bytes())

    def test_s4_failed_restore_never_runs_again_and_sanitizes_diagnostic(self):
        restart = Mock(return_value=rotation.Health("unhealthy"))
        with patch.object(self.store, "restore", side_effect=PermissionError("RESTORE_SENTINEL_LITERAL")):
            result = self.apply(run_restart=restart)
        self.assertEqual(result.code, "rollback_failed")
        restart.assert_called_once()
        self.assertEqual(self.audit_lines()[-1]["error_type"], "PermissionError")
        self.assertNotIn("RESTORE_SENTINEL_LITERAL", self.audit.read_text())

    def test_s5_halt_and_uncertain_manager_job_do_not_start_again(self):
        for reason in ("halt", "blocked"):
            with self.subTest(reason=reason):
                restart = Mock(return_value=rotation.Health(reason))
                self.assertEqual(self.apply(run_restart=restart).code, "restart_interrupted")
                restart.assert_called_once()
                self.assert_restored()

    def test_s6_bad_config_restores_before_any_systemd_transition(self):
        restart = Mock(side_effect=AssertionError("unexpected systemd call"))
        result = self.apply(validate=Mock(side_effect=ValueError("CONFIG_DIAGNOSTIC_SECRET")), run_restart=restart)
        self.assertEqual(result.code, "config_invalid_rolled_back")
        restart.assert_not_called()
        self.assert_restored()
        self.assertNotIn("CONFIG_DIAGNOSTIC_SECRET", self.audit.read_text())

    def test_s4_short_audit_write_is_repaired_without_a_duplicate(self):
        native_write = os.write
        counts = []

        with self.store.writer() as fd:
            def write(target, data):
                if target == fd and not counts:
                    counts.append(native_write(target, data[:30]))
                    return counts[-1]
                return native_write(target, data)

            with patch.object(secrets_store.os, "write", write):
                result = rotation.rotate(
                    self.store, fd, action="set", name="gh-token", actor="admin-ui.abcdef012345", source="ui",
                    make_candidate=lambda _: rotation.prepare("gh-token", NEXT, None, None),
                )
        self.assertEqual(result.code, "write_failed_rolled_back")
        self.assert_restored()
        self.assertEqual(len(self.audit_lines()), 2)
        self.assertEqual(self.audit_lines()[-1]["outcome"], "write_failed_rolled_back")

    def test_s4_complete_audit_line_after_fsync_error_is_not_appended_again(self):
        native_sync = os.fsync
        attempted = []

        with self.store.writer() as fd:
            def sync(target):
                if target == fd and not attempted:
                    attempted.append(target)
                    raise OSError("FSYNC_SENTINEL_LITERAL")
                return native_sync(target)

            with patch.object(secrets_store.os, "fsync", sync):
                result = rotation.rotate(
                    self.store, fd, action="set", name="gh-token", actor="admin-ui.abcdef012345", source="ui",
                    make_candidate=lambda _: rotation.prepare("gh-token", NEXT, None, None),
                )
        self.assertEqual(result.code, "saved_next_start")
        self.assertEqual(len(self.audit_lines()), 2)
        self.assertNotIn("FSYNC_SENTINEL_LITERAL", self.audit.read_text())


class ManagerTests(SecretFixture):
    def test_s1_179_second_stop_then_30_second_health_uses_post_stop_timestamp(self):
        start = datetime(2026, 11, 27, tzinfo=timezone.utc)
        ticks = 0
        calls = []
        outputs = iter(restart_outputs(50, 52))

        def run(argv):
            nonlocal ticks
            calls.append(argv)
            if argv[1] == "stop":
                ticks += 179
            return next(outputs)

        def wait(duration):
            nonlocal ticks
            ticks += duration

        result = rotation.restart_unit(rotation.BOT_UNIT, run=run, wait=wait,
                                       now=lambda: start + timedelta(seconds=ticks))
        self.assertEqual(result.pid, 52)
        self.assertEqual(ticks, 209)
        self.assertEqual(calls[-1][4], "2026-11-27 00:02:59.000000 UTC")
        self.assertIn("_PID=52", calls[-1])
        self.assertNotIn("_PID=50", calls[-1])

    def test_s5_stop_timeout_and_pending_job_never_issue_start(self):
        for effects in (
                [unit(4), subprocess.TimeoutExpired(["secret-unit"], 180, output="TIMEOUT_SENTINEL")],
                [unit(4), "", unit(0, active="deactivating", job=18)],
                [unit(4, job=19)]):
            with self.subTest(calls=len(effects)):
                manager = Mock(side_effect=effects)
                self.assertEqual(rotation.restart_unit(rotation.BOT_UNIT, run=manager).reason, "blocked")
                self.assertNotIn("start", [call.args[0][1] for call in manager.call_args_list])

    def test_s5_known_rules_halt_blocks_rollback_restart_even_if_pid_has_exited(self):
        manager = Mock(side_effect=[unit(4), "", unit(0, active="inactive"), "", unit(6),
                                    unit(0, active="failed"), "RulesHalt: dry-fixture"])
        result = rotation.restart_unit(rotation.BOT_UNIT, run=manager, wait=Mock())
        self.assertEqual(result.reason, "halt")
        self.assertIn("_PID=6", manager.call_args.args[0])

    def test_s5_busy_manager_and_changed_web_instance_fail_closed(self):
        manager = Mock(return_value=unit(40))
        result = rotation.restart_unit(rotation.BOT_UNIT, expected=f"{39:032x}", run=manager)
        self.assertEqual(result.reason, "changed")
        self.assertEqual([call.args[0][1] for call in manager.call_args_list], ["show"])
        manager = Mock(return_value="ActiveState=active\nMainPID=40")
        self.assertEqual(rotation.bot_status(manager)["state"], "unknown")

    def test_s5_external_stop_after_health_cannot_be_undone_by_recovery(self):
        recorded = rotation.unit_status(rotation.BOT_UNIT, lambda _: unit(50))
        manager = Mock(return_value=unit(0, active="inactive"))
        result = rotation.restart_unit(rotation.BOT_UNIT, recovery=recorded, run=manager)
        self.assertEqual(result.reason, "blocked")
        self.assertEqual([call.args[0][1] for call in manager.call_args_list], ["show"])

    def test_round_c_nonzero_journal_exit_is_not_treated_as_clean(self):
        popen = subprocess.Popen

        def launch(_command, **kwargs):
            script = "import sys; sys.stderr.write('permission LOG_SENTINEL_LITERAL'); sys.exit(1)"
            return popen([sys.executable, "-I", "-c", script], **kwargs)

        with patch.object(rotation.subprocess, "Popen", side_effect=launch):
            with self.assertRaisesRegex(OSError, "^unit health journal unavailable$"):
                rotation.health_command(["journalctl", "-u", rotation.BOT_UNIT])
