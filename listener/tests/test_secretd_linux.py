"""Kernel checks for X1/S7. No running systemd units are contacted by this suite."""

import configparser
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from tg_triage import __main__ as cli, secret_ipc as wire, secretd, secrets_store

LINUX = sys.platform == "linux"
ROOT = LINUX and os.geteuid() == 0


def _outside_fixture_is_trusted(root):
    original = Path.stat

    def metadata(path, *, follow_symlinks=True):
        if path.is_relative_to(root):
            return original(path, follow_symlinks=follow_symlinks)
        return SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0, st_gid=0)

    return patch.object(Path, "stat", metadata)


@unittest.skipUnless(ROOT, "Linux root and the provisioned codexapp account are required")
class CodexModelSmokePrivilegeTests(unittest.TestCase):
    def test_smoke_child_drops_to_codexapp_and_cannot_regain_root(self):
        import pwd

        try:
            account = pwd.getpwnam("codexapp")
        except KeyError:
            self.skipTest("codexapp is not provisioned")
        script = """
import io
import os
import sys
from contextlib import nullcontext
from tg_triage import codex_model_smoke as smoke
from tg_triage.router_transport import RouterError

uid, gid = map(int, sys.argv[1:])

def connection():
    assert (os.getuid(), os.geteuid(), os.getgid(), os.getegid()) == (uid, uid, gid, gid)
    assert os.getgroups() == []
    try:
        os.setuid(0)
    except PermissionError:
        return nullcontext(object())
    raise AssertionError("smoke regained root")

def open_chat(*args, **kwargs):
    assert kwargs["effort"] == "high"
    assert kwargs["max_images"] == 0
    raise RouterError("auth")

sys.exit(smoke.child_main(io.BytesIO(b'{"model":"fixture","effort":"high"}'), connection=connection, open_chat=open_chat))
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", script, str(account.pw_uid), str(account.pw_gid)],
            capture_output=True, timeout=10)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, b'{"ok":false,"check":"auth"}\n', b""))


@unittest.skipUnless(LINUX, "Linux kernel AF_UNIX peer pidfd, cgroup v2 and POSIX DAC are required")
class KernelPeerTests(unittest.TestCase):
    def test_x1_actual_socket_pins_its_peer_pid_and_reads_exact_cgroup(self):
        left, right = socket.socketpair()
        with left, right:
            uid, gid = os.geteuid(), os.getegid()
            actual = wire.read_cgroup(os.getpid()).removesuffix(b"\n")
            self.assertTrue(actual.startswith(b"0::/"), "expected cgroup v2 on the Linux verification host")
            # Force the generic Linux ABI fallback on runtimes exposing the name too.
            with patch.object(socket, "SO_PEERPIDFD", None, create=True):
                with wire.Peer.connect(left, uid=uid, gid=gid, cgroup=actual) as peer:
                    self.assertEqual(peer.pid, os.getpid())
                    self.assertFalse(os.get_inheritable(peer.fd))
                    peer.check()
            with self.assertRaises(PermissionError):
                wire.Peer.connect(left, uid=uid, gid=gid, cgroup=actual + b"-different")
            with self.assertRaises(PermissionError):
                wire.Peer.connect(left, uid=uid, gid=(gid + 1) & 0xFFFFFFFF, cgroup=actual)

    def test_x1_real_peer_exit_rejects_even_if_numeric_proc_is_later_reused(self):
        with tempfile.TemporaryDirectory() as temp, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            path = str(Path(temp) / "s")
            server.bind(path)
            server.listen()
            server.settimeout(5)
            child_script = (
                "import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.recv(1); s.close()"
            )
            child = subprocess.Popen([sys.executable, "-I", "-c", child_script, path])
            try:
                conn, _ = server.accept()
                with conn:
                    group = wire.read_cgroup(child.pid).removesuffix(b"\n")
                    with wire.Peer.connect(conn, uid=os.geteuid(), gid=os.getegid(), cgroup=group) as peer:
                        self.assertEqual(peer.pid, child.pid)
                        conn.sendall(b"x")
                        self.assertEqual(child.wait(5), 0)
                        # A recycled numeric PID must not even be consulted.
                        with patch.object(wire, "read_cgroup", return_value=group + b"\n") as fake_reused:
                            with self.assertRaises(PermissionError):
                                peer.check()
                            fake_reused.assert_not_called()
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(5)

    @unittest.skipUnless(ROOT, "root is required to run two real peers with the same UID and different primary GIDs")
    def test_x1_dac_denies_a_bot_peer_of_same_uid_but_different_gid(self):
        uid, admin_gid, bot_gid = 65534, 60001, 60002
        guessed_child = (
            "import socket,sys; s=socket.socket(socket.AF_UNIX); "
            "s.connect(sys.argv[1]); s.sendall(b'x'); s.recv(1); s.close()"
        )
        with tempfile.TemporaryDirectory() as temp, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            temp = Path(temp)
            os.chmod(temp, 0o755)
            directory = temp / "ipc"
            directory.mkdir(mode=0o750)
            os.chown(directory, 0, admin_gid)
            os.chmod(directory, 0o750)
            path = directory / "s"
            server.bind(str(path))
            os.chown(path, 0, admin_gid)
            os.chmod(path, 0o660)
            server.listen()
            server.settimeout(5)
            denied = subprocess.run(
                [sys.executable, "-I", "-c", guessed_child, str(path)], user=uid, group=bot_gid,
                extra_groups=(), capture_output=True, timeout=5,
            )
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn(b"PermissionError", denied.stderr)
            child = subprocess.Popen([sys.executable, "-I", "-c", guessed_child, str(path)],
                                     user=uid, group=admin_gid, extra_groups=())
            try:
                conn, _ = server.accept()
                with conn:
                    cgroup = wire.read_cgroup(child.pid).removesuffix(b"\n")
                    with wire.Peer.connect(conn, uid=uid, gid=admin_gid, cgroup=cgroup) as peer:
                        self.assertEqual(peer.pid, child.pid)
                        self.assertEqual(conn.recv(1), b"x")
                        conn.sendall(b"y")
                self.assertEqual(child.wait(5), 0)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(5)

    @unittest.skipUnless(ROOT, "root is required to assert native root-owned audit/key modes")
    def test_x1_real_store_modes_and_s7_nonblocking_shared_writer(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            paths = secrets_store.SecretPaths(root / "secrets", root / "log" / "audit")
            platform = secrets_store.Platform(group_id=os.getegid)
            store = secrets_store.SecretsStore(paths, platform=platform)
            with patch("tg_triage.secret_notices.publish") as notify, store.writer() as fd:
                store.set("tg-api-id", secrets_store.format_value("tg-api-id", "1234", None), actor="owner")
                store.audit(fd, action="set", name="tg-api-id", actor="owner", source="cli",
                            restart_result="not_requested", event_id=str(uuid4()))
                worker_store = secrets_store.SecretsStore(paths, platform=platform)
                with self.assertRaises(secrets_store.WriterBusy), worker_store.writer(blocking=False):
                    self.fail("The second writer acquired the same inode")
            notify.assert_called_once()
            for path, expected, gid in (
                    (paths.dir, 0o750, os.getegid()), (paths.dir / ".prev", 0o700, 0),
                    (paths.dir / ".lock", 0o600, 0), (paths.audit_log, 0o600, 0),
                    (paths.dir / "tg-api-id", 0o640, os.getegid())):
                with self.subTest(path=path.name):
                    info = path.stat()
                    self.assertEqual((info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)), (0, gid, expected))
            os.chmod(paths.audit_log, 0o640)
            with self.assertRaises(OSError):
                store.history()

    @unittest.skipUnless(ROOT, "root is required to assert native Codex choice ownership and modes")
    def test_codex_choice_and_previous_enforce_native_ownership_and_modes(self):
        import grp

        try:
            listener_gid = grp.getgrnam("tglistener").gr_gid
        except KeyError:
            self.skipTest("tglistener is not provisioned")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            paths = secrets_store.SecretPaths(root / "secrets", root / "log" / "audit")
            platform = secrets_store.Platform(group_id=lambda: listener_gid)
            store = secrets_store.SecretsStore(paths, platform=platform)
            name = secrets_store.CODEX_MODEL_NAME
            with store.writer():
                store.set(name, secrets_store.format_value(name, "previous high", None), actor="owner")
                store.set(name, secrets_store.format_value(name, "current medium", None), actor="owner")
            current, previous = paths.dir / name, paths.dir / ".prev" / name
            for path, mode, gid in ((current, 0o640, listener_gid), (previous, 0o600, 0)):
                info = path.stat()
                self.assertEqual((info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)), (0, gid, mode))
            self.assertEqual(store.read(name), "current medium")
            self.assertEqual(store.previous_choice(), ("previous", "high"))
            previous.chmod(0o640)
            with self.assertRaisesRegex(secrets_store.SecretError, "bad_mode"):
                store.previous_choice()
            current.chmod(0o644)
            with self.assertRaisesRegex(secrets_store.SecretError, "bad_mode"):
                store.read(name)
            current.chmod(0o640)
            os.chown(current, 65534, listener_gid)
            with self.assertRaisesRegex(secrets_store.SecretError, "bad_owner"):
                store.read(name)

    @unittest.skipUnless(ROOT, "root is required for the native root-owned jobs database fixture")
    def test_codex_jobs_migrate_existing_native_db_and_preserve_old_model(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            jobs = secretd.Jobs(root)
            name = secrets_store.CODEX_MODEL_NAME
            old_id, new_id = str(uuid4()), str(uuid4())
            with (root / "audit").open("w+b") as audit:
                fd = audit.fileno()
                jobs.admit(old_id, name, "set", "admin-ui.0123456789ab", "{}", fd, "verified",
                           model="gpt-6.2-astra")
                original = dict(jobs.row(old_id))
                with jobs.connect() as db:
                    db.execute("ALTER TABLE jobs DROP COLUMN effort")
                migrated = secretd.Jobs(root)
                self.assertEqual(dict(migrated.row(old_id)), original)
                migrated.admit(new_id, name, "rollback", "admin-ui.0123456789ab", "{}", fd, None,
                               model="gpt-6.2-astra", effort="high")
            row = secretd.Jobs(root).row(new_id)
            self.assertEqual((row["model"], row["effort"]), ("gpt-6.2-astra", "high"))
            info = jobs.path.stat()
            self.assertEqual((info.st_uid, stat.S_IMODE(info.st_mode)), (0, 0o600))

    @unittest.skipUnless(ROOT, "root is required to quarantine a native root-owned audit with bad mode")
    def test_round_d_ack_quarantines_bad_mode_without_relaxing_normal_writer(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            paths = secrets_store.SecretPaths(root / "secrets", root / "log" / "audit")
            store = secrets_store.SecretsStore(paths, platform=secrets_store.Platform(group_id=os.getegid))
            jobs = secretd.Jobs(root)
            daemon = secretd.SecretDaemon(store, jobs, None, None)
            job_id = str(uuid4())
            with patch("tg_triage.secret_notices.publish"), store.writer() as fd:
                store.audit(fd, action="set", name="gh-token", actor="old-audit", source="cli",
                            restart_result="not_requested")
                jobs.admit(job_id, "gh-token", "set", "admin-ui.0123456789ab", "{}", fd, "skipped")
                before = paths.audit_log.read_bytes()
                paths.audit_log.chmod(0o644)
                daemon._recover(fd)
            self.assertTrue(jobs.latched())
            with self.assertRaises(secrets_store.SecretError), store.writer():
                self.fail("normal writer must not open the unsafe audit")
            with patch("tg_triage.secret_notices.publish") as publish:
                self.assertEqual(secretd._ack_recovery(store, jobs, job_id), 0)
            self.assertFalse(jobs.latched())
            publish.assert_called_once()
            self.assertEqual(stat.S_IMODE(paths.audit_log.stat().st_mode), 0o600)
            active = paths.audit_log.read_bytes().splitlines()
            self.assertEqual(len(active), 1)
            self.assertEqual((json.loads(active[0])["event_id"], json.loads(active[0])["outcome"]),
                             (job_id, "recovery_required"))
            quarantine, = paths.audit_log.parent.glob(".audit-recovery-*")
            self.assertEqual(stat.S_IMODE(quarantine.stat().st_mode), 0o700)
            self.assertEqual((quarantine / paths.audit_log.name).read_bytes(), before)

    @unittest.skipUnless(ROOT, "root is required to test root-owned audit import and native modes")
    def test_round_e_native_audit_import_keeps_shared_lock_modes_and_source_inode(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            legacy = root / "var/log/tg-triage/secrets-audit.log"
            audit = root / "var/lib/tg-triage-audit/secrets-audit.log"
            legacy.parent.mkdir(parents=True, mode=0o700)
            legacy.parent.parent.chmod(0o775)
            os.chown(legacy.parent.parent, 0, 101)  # Ubuntu syslog ancestor.
            audit.parent.parent.mkdir()
            data = b'{"sample": "old audit"}\n'
            legacy.write_bytes(data)
            legacy.chmod(0o600)
            before = legacy.stat()
            store = secrets_store.SecretsStore(secrets_store.SecretPaths(root / "secrets", audit),
                                             platform=secrets_store.Platform(group_id=os.getegid))
            with _outside_fixture_is_trusted(root), \
                    patch.object(secrets_store, "DEFAULT_AUDIT_LOG", audit), \
                    patch.object(secrets_store, "LEGACY_AUDIT_LOG", legacy):
                with self.assertRaisesRegex(OSError, "unsafe credential service directory"):
                    secretd._trusted_parents(legacy)
                with store.writer_lock():
                    with self.assertRaises(secrets_store.WriterBusy):
                        store.migrate_audit()
                    self.assertFalse(audit.exists())
                store.migrate_audit()
                secretd._trusted_parents(audit)
                self.assertEqual(audit.read_bytes(), data)
                store.migrate_audit()
            after = legacy.stat()
            self.assertEqual((before.st_ino, before.st_mode, before.st_mtime_ns, before.st_atime_ns),
                             (after.st_ino, after.st_mode, after.st_mtime_ns, after.st_atime_ns))
            self.assertEqual(legacy.read_bytes(), data)
            self.assertNotEqual(after.st_ino, audit.stat().st_ino)
            for path, mode in ((audit.parent, 0o700), (audit, 0o600),
                               (store.paths.dir / secrets_store.AUDIT_CUTOVER_MARK, 0o600)):
                info = path.stat()
                self.assertEqual((info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)), (0, 0, mode))

    @unittest.skipUnless(ROOT, "root is required for native legacy root ownership and no-follow checks")
    def test_round_e_native_legacy_reader_rejects_symlink_and_unowned_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            legacy = root / "var/log/tg-triage/secrets-audit.log"
            legacy.parent.mkdir(parents=True)
            alternate = root / "protected"
            alternate.mkdir(mode=0o700)
            target = alternate / legacy.name
            target.write_bytes(b"MUST_NOT_READ\n")
            target.chmod(0o600)
            with _outside_fixture_is_trusted(root):
                legacy.symlink_to(target)
                with self.assertRaises(OSError), secrets_store._legacy_audit_reader(legacy):
                    self.fail("legacy reader followed a symlink")
                legacy.unlink()
                legacy.parent.rmdir()
                legacy.parent.symlink_to(alternate, target_is_directory=True)
                with self.assertRaises(OSError), secrets_store._legacy_audit_reader(legacy):
                    self.fail("legacy reader followed a directory symlink")
                legacy.parent.unlink()
                legacy.parent.mkdir(mode=0o700)
                legacy.write_bytes(b"UNOWNED_AUDIT\n")
                legacy.chmod(0o600)
                os.chown(legacy, 65534, 65534)
                with self.assertRaises(OSError), secrets_store._legacy_audit_reader(legacy):
                    self.fail("legacy reader accepted a non-root file")


@unittest.skipUnless(ROOT, "Linux root required for real audit migration, dir_fd, UID/mode and atomic link")
class NativeAuditMigrationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.legacy = self.root / "var/log/tg-triage/secrets-audit.log"
        self.audit = self.root / "var/lib/tg-triage-audit/secrets-audit.log"
        self.legacy.parent.mkdir(parents=True, mode=0o700)
        self.legacy.parent.parent.chmod(0o775)
        os.chown(self.legacy.parent.parent, 0, 101)
        self.audit.parent.parent.mkdir()
        self.original = b'{"event_id":"3ac5b60e-86df-4092-b014-261904a16000"}\n'
        self.legacy.write_bytes(self.original)
        self.legacy.chmod(0o600)
        paths = secrets_store.SecretPaths(self.root / "secrets", self.audit)
        self.marker = paths.dir / secrets_store.AUDIT_CUTOVER_MARK
        platform = secrets_store.Platform(group_id=os.getegid)
        self.store = secrets_store.SecretsStore(paths, platform=platform)
        self.env = self.root / "empty.env"
        self.env.touch()
        self.enterContext(_outside_fixture_is_trusted(self.root))
        self.enterContext(patch.object(secrets_store, "PLATFORM", platform))
        self.enterContext(patch.object(secrets_store, "DEFAULT_AUDIT_LOG", self.audit))
        self.enterContext(patch.object(secrets_store, "LEGACY_AUDIT_LOG", self.legacy))
        # Exercise the real audit syscalls without reading the verification host's logrotate config.
        self.enterContext(patch.object(secrets_store, "check_legacy_logrotate"))
        self.enterContext(patch.object(cli, "load_secrets_setup", return_value=(SimpleNamespace(secrets=paths), {})))

    def migrate(self, *options):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli.main(["secrets", "migrate-audit", "--env-file", str(self.env), *options])
        return rc, out.getvalue(), err.getvalue()

    def test_round_f_native_migrate_audit_fingerprints_real_files(self):
        before = self.legacy.stat()
        self.assertEqual(self.migrate(), (0, "secrets: audit ready\n", ""))
        self.assertEqual(json.loads(self.marker.read_bytes()), {
            "version": 1, "legacy": [before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns],
            "legacy_sha256": hashlib.sha256(self.original).hexdigest()})
        self.assertEqual(self.audit.read_bytes(), self.original)
        self.assertEqual(self.legacy.stat().st_atime_ns, before.st_atime_ns)
        self.assertNotEqual(self.audit.stat().st_ino, before.st_ino)
        self.assertEqual(self.migrate(), (0, "secrets: audit ready\n", ""))

    def test_round_f_native_missing_file_and_directory_fail_without_flag(self):
        self.legacy.unlink()
        for directory_exists in (True, False):
            with self.subTest(directory_exists=directory_exists):
                if not directory_exists:
                    self.legacy.parent.rmdir()
                rc, _, err = self.migrate()
                self.assertEqual(rc, 2)
                self.assertIn("legacy audit missing or unreadable", err)
                self.assertFalse(self.audit.exists())
                self.assertFalse(self.marker.exists())

    def test_round_f_native_no_legacy_refuses_existing_log_then_initializes_empty(self):
        self.assertIn("--no-legacy refused", self.migrate("--no-legacy")[2])
        self.assertFalse(self.audit.exists())
        self.legacy.unlink()
        self.legacy.symlink_to(self.root / "missing-target")
        self.assertIn("--no-legacy refused", self.migrate("--no-legacy")[2])
        self.assertFalse(self.marker.exists())
        self.legacy.unlink()
        self.assertEqual(self.migrate("--no-legacy"), (0, "secrets: audit ready\n", ""))
        self.assertEqual(self.audit.read_bytes(), b"")
        self.assertIsNone(json.loads(self.marker.read_bytes())["legacy"])
        with self.store.writer():
            pass

    def test_round_f_native_late_append_blocks_without_opening_legacy_contents(self):
        self.assertEqual(self.migrate()[0], 0)
        mark = self.marker.read_bytes()
        with self.legacy.open("ab") as stream:
            stream.write(b'{"late":true}\n')
        real_open = os.open

        def metadata_open(path, flags, *args, **kwargs):
            self.assertNotEqual(path, self.legacy.name, "writer opened the legacy leaf instead of stat")
            return real_open(path, flags, *args, **kwargs)

        with patch.object(secrets_store.os, "open", side_effect=metadata_open):
            with self.assertRaisesRegex(secrets_store.AuditMigrationError, "legacy audit changed"), self.store.writer():
                self.fail("writer admitted after legacy append")
        self.assertIn("legacy audit changed", self.migrate()[2])
        self.assertEqual(self.audit.read_bytes(), self.original)
        self.assertEqual(self.marker.read_bytes(), mark)

    def test_round_f_native_stale_link_retired_without_replacing_published_copy(self):
        self.audit.parent.mkdir(mode=0o700)
        self.audit.write_bytes(self.original)
        self.audit.chmod(0o600)
        stale = self.audit.parent / ".audit-copy-killed"
        os.link(self.audit, stale)
        inode = self.audit.stat().st_ino
        with self.assertRaisesRegex(secrets_store.AuditMigrationError, "audit not initialized"), self.store.writer():
            self.fail("writer used audit without marker after crash")
        self.assertTrue(stale.exists())
        self.assertEqual(self.migrate()[0], 0)
        self.assertFalse(stale.exists())
        self.assertEqual(self.audit.stat().st_ino, inode)
        self.assertEqual(self.audit.read_bytes(), self.original)

    def test_round_f_native_destination_mismatch_in_both_modes_never_overwrites(self):
        self.audit.parent.mkdir(mode=0o700)
        self.audit.write_bytes(b"other audit\n")
        self.audit.chmod(0o600)
        self.assertIn("destination differs", self.migrate()[2])
        self.legacy.unlink()
        self.assertIn("destination differs", self.migrate("--no-legacy")[2])
        self.assertEqual(self.audit.read_bytes(), b"other audit\n")
        self.assertFalse(self.marker.exists())

    def archive(self, data, *, name="retirement.archive"):
        archive = self.root / name
        archive.write_bytes(data)
        archive.chmod(0o600)
        return archive

    def retire(self, archive):
        return self.migrate("--retire-legacy", "--archive", str(archive))

    def test_round_g_native_deleted_legacy_can_retire_with_archive_and_reappearing_log_blocks(self):
        self.assertEqual(self.migrate()[0], 0)
        active_inode = self.audit.stat().st_ino
        archive = self.archive(self.original)
        alias = self.root / "symlink.archive"
        alias.symlink_to(archive)
        self.legacy.unlink()
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_changed")
        self.assertIn("archive missing or unsafe", self.retire(alias)[2])
        self.assertFalse(json.loads(self.marker.read_bytes()).get("retired"))
        self.assertEqual(self.retire(archive), (0, "secrets: legacy audit retired\n", ""))
        self.assertTrue(json.loads(self.marker.read_bytes())["retired"])
        with self.store.writer():
            self.assertEqual(self.audit.stat().st_ino, active_inode)
        self.legacy.write_bytes(b"unknown new history\n")
        self.legacy.chmod(0o600)
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_reappeared")
        with self.assertRaisesRegex(secrets_store.AuditMigrationError, "retired legacy audit reappeared"), self.store.writer():
            self.fail("writer admitted a reappeared legacy file")
        self.assertIn("unconfirmed bytes", self.retire(archive)[2])
        self.assertEqual(self.legacy.read_bytes(), b"unknown new history\n")

    def test_round_g_native_truncated_legacy_blocks_but_can_retire_with_complete_archive(self):
        self.assertEqual(self.migrate()[0], 0)
        old = self.marker.read_bytes()
        with self.legacy.open("r+b") as stream:
            stream.truncate(len(self.original) - 5)
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_changed")
        with self.assertRaisesRegex(secrets_store.AuditMigrationError, "legacy audit changed"), self.store.writer():
            self.fail("truncated legacy file did not block")
        self.assertIn("archive does not match", self.retire(self.archive(self.original[:-5]))[2])
        self.assertEqual(self.marker.read_bytes(), old)
        self.assertEqual(self.legacy.read_bytes(), self.original[:-5])
        archive = self.archive(self.original)
        self.assertEqual(self.retire(archive), (0, "secrets: legacy audit retired\n", ""))
        self.assertFalse(self.legacy.exists())
        self.assertEqual(self.audit.read_bytes(), self.original)
        self.assertEqual(archive.read_bytes(), self.original)
        self.assertIsNone(self.store.audit_write_block_reason())

    def test_round_g_native_unsafe_legacy_namespace_uses_unsafe_code(self):
        self.assertEqual(self.migrate()[0], 0)
        self.legacy.parent.chmod(0o770)
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_unsafe")
        self.assertIn("legacy audit path is unsafe", self.migrate("--confirm-reconciled")[2])
        self.legacy.parent.chmod(0o700)
        self.assertIsNone(self.store.audit_write_block_reason())

    def test_round_g_native_confirm_reconciled_then_retire_requires_archive_with_confirmed_suffix(self):
        self.assertEqual(self.migrate()[0], 0)
        suffix = b'{"late":true}\n'
        with self.store.writer_lock():
            with self.legacy.open("ab") as source, self.audit.open("ab") as active:
                source.write(suffix)
                active.write(suffix)
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_changed")
        self.assertEqual(self.migrate("--confirm-reconciled"), (0, "secrets: audit ready\n", ""))
        self.assertIsNone(self.store.audit_write_block_reason())
        marker = json.loads(self.marker.read_bytes())
        self.assertEqual(marker["legacy"][2], len(self.original + suffix))
        self.assertEqual(marker["legacy_sha256"], hashlib.sha256(self.original + suffix).hexdigest())
        self.assertIn("archive does not match", self.retire(self.archive(self.original))[2])
        self.assertTrue(self.legacy.exists())
        self.assertEqual(self.retire(self.archive(self.original + suffix))[0], 0)
        self.assertEqual(self.audit.read_bytes(), self.original + suffix)

    def test_round_g_native_confirm_reconciled_rejects_missing_suffix_altered_prefix_and_partial_row(self):
        self.assertEqual(self.migrate()[0], 0)
        before = self.marker.read_bytes()
        suffix = b'{"late":true}\n'
        for legacy, active, diagnostic in (
                (self.original + suffix, self.original, "append the reviewed legacy audit suffix"),
                (b"!" + self.original[1:] + suffix, self.original + suffix, "not an append-only continuation"),
                (self.original + suffix[:-1], self.original + suffix[:-1], "ends with an incomplete row")):
            with self.subTest(diagnostic=diagnostic):
                with self.store.writer_lock():
                    self.legacy.write_bytes(legacy)
                    self.audit.write_bytes(active)
                self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_changed")
                rc, _, err = self.migrate("--confirm-reconciled")
                self.assertEqual(rc, 2)
                self.assertIn(diagnostic, err)
                self.assertEqual(self.marker.read_bytes(), before)
                self.assertEqual(self.audit.read_bytes(), active)

    def reappear_after_retirement(self, data):
        self.assertEqual(self.migrate()[0], 0)
        old_archive = self.archive(self.original)
        self.assertEqual(self.retire(old_archive)[0], 0)
        self.assertFalse(self.legacy.exists())
        self.legacy.write_bytes(data)
        self.legacy.chmod(0o600)
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_reappeared")
        return old_archive

    def test_round_h_native_reappeared_new_history_can_confirm_and_retire_again(self):
        fresh = b'{"rollback":"created a new legacy audit"}\n{"new_event":true}\n'
        self.assertGreater(len(fresh), len(self.original))  # Exercise digest mismatch, not only a shorter file.
        old_archive = self.reappear_after_retirement(fresh)
        with self.store.writer_lock(), self.audit.open("ab") as active:
            active.write(fresh)
        self.assertEqual(self.migrate("--confirm-reconciled"), (0, "secrets: audit ready\n", ""))
        expected = self.original + fresh
        marker = json.loads(self.marker.read_bytes())
        self.assertNotIn("retired", marker)
        self.assertEqual(tuple(marker["legacy"]), secrets_store._audit_fingerprint(self.legacy.stat()))
        self.assertEqual(marker["legacy_sha256"], hashlib.sha256(fresh).hexdigest())
        self.assertEqual(self.audit.read_bytes(), expected)
        self.assertEqual(self.retire(self.archive(fresh, name="second-retirement.archive")),
                         (0, "secrets: legacy audit retired\n", ""))
        self.assertFalse(self.legacy.exists())
        self.assertTrue(json.loads(self.marker.read_bytes())["retired"])
        with self.store.writer():
            self.assertEqual(self.audit.read_bytes(), expected)
        self.assertEqual(old_archive.read_bytes(), self.original)

    def test_round_h_native_reappeared_history_requires_whole_file_and_complete_rows(self):
        first, last = b'{"fresh":1}\n', b'{"fresh":2}\n'
        self.reappear_after_retirement(first + last)
        before = self.marker.read_bytes()
        # A matching last row alone must not authorize any marker change.
        with self.store.writer_lock(), self.audit.open("ab") as active:
            active.write(last)
        for legacy, active, diagnostic in (
                (first + last, self.original + last, "append the entire reviewed reappeared legacy audit"),
                (first + last[:-1], self.original + first + last[:-1], "ends with an incomplete row")):
            with self.subTest(diagnostic=diagnostic):
                with self.store.writer_lock():
                    self.legacy.write_bytes(legacy)
                    self.audit.write_bytes(active)
                rc, _, err = self.migrate("--confirm-reconciled")
                self.assertEqual(rc, 2)
                self.assertIn(diagnostic, err)
                self.assertEqual(self.marker.read_bytes(), before)
                self.assertEqual(self.audit.read_bytes(), active)
                self.assertEqual(self.legacy.read_bytes(), legacy)
                self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_reappeared")

    def test_round_h_native_reappeared_matching_prefix_needs_only_new_suffix(self):
        suffix = b'{"late_after_retirement":true}\n'
        self.reappear_after_retirement(self.original + suffix)
        # Put a different row between the original legacy bytes and the approved suffix.
        active_rows = b'{"active_only":true}\n' + suffix
        with self.store.writer_lock(), self.audit.open("ab") as active:
            active.write(active_rows)
        self.assertEqual(self.migrate("--confirm-reconciled"), (0, "secrets: audit ready\n", ""))
        self.assertNotIn("retired", json.loads(self.marker.read_bytes()))
        self.assertEqual(self.audit.read_bytes(), self.original + active_rows)
        self.assertIsNone(self.store.audit_write_block_reason())

    def test_round_i_native_double_append_refused_without_changing_audit_or_marker(self):
        self.assertEqual(self.migrate()[0], 0)
        before = self.marker.read_bytes()
        suffix = json.dumps({"event_id": str(uuid4())}).encode() + b"\n"
        with self.store.writer_lock():
            with self.legacy.open("ab") as legacy, self.audit.open("ab") as active:
                legacy.write(suffix)
                active.write(suffix + suffix)
        rc, out, err = self.migrate("--confirm-reconciled")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("reviewed rows already present earlier in the active audit", err)
        self.assertEqual(self.marker.read_bytes(), before)
        self.assertEqual(self.audit.read_bytes(), self.original + suffix + suffix)
        self.assertEqual(self.legacy.read_bytes(), self.original + suffix)
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_changed")

    def test_round_i_native_reappended_retired_prefix_refused_without_changing_audit_or_marker(self):
        suffix = json.dumps({"event_id": str(uuid4())}).encode() + b"\n"
        legacy = self.original + suffix
        self.reappear_after_retirement(legacy)
        before = self.marker.read_bytes()
        active_only = b'{"active_only":true}\n'
        with self.store.writer_lock(), self.audit.open("ab") as active:
            active.write(active_only + legacy)
        rc, out, err = self.migrate("--confirm-reconciled")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("reviewed rows already present earlier in the active audit", err)
        self.assertEqual(self.marker.read_bytes(), before)
        self.assertEqual(self.audit.read_bytes(), self.original + active_only + legacy)
        self.assertEqual(self.legacy.read_bytes(), legacy)
        self.assertEqual(self.store.audit_write_block_reason(), "audit_legacy_reappeared")

    def test_round_h_native_refuses_unsafe_archive_owner_modes_and_file_types(self):
        self.assertEqual(self.migrate()[0], 0)
        before = self.marker.read_bytes()
        for name in ("unowned", "0644", "0620", "fifo", "directory"):
            with self.subTest(archive=name):
                path = self.root / name
                if name == "fifo":
                    os.mkfifo(path, 0o600)
                elif name == "directory":
                    path.mkdir(mode=0o700)
                else:
                    path.write_bytes(self.original)
                    path.chmod(0o600 if name == "unowned" else int(name, 8))
                    if name == "unowned":
                        os.chown(path, 65534, 0)
                rc, _, err = self.retire(path)
                self.assertEqual(rc, 2)
                self.assertIn("archive missing or unsafe", err)
                self.assertEqual(self.marker.read_bytes(), before)
                self.assertEqual(self.legacy.read_bytes(), self.original)
                self.assertEqual(self.audit.read_bytes(), self.original)

    def test_round_h_native_refuses_hardlinked_archives_for_both_audits(self):
        self.assertEqual(self.migrate()[0], 0)
        before = self.marker.read_bytes()
        for name, source, diagnostic in (
                ("legacy-alias", self.legacy, "provide a separate archive copy"),
                ("active-alias", self.audit, "must not share the active audit inode")):
            with self.subTest(archive=name):
                alias = self.root / name
                os.link(source, alias)
                self.assertEqual(alias.stat().st_ino, source.stat().st_ino)
                rc, _, err = self.retire(alias)
                self.assertEqual(rc, 2)
                self.assertIn(diagnostic, err)
                self.assertEqual(self.marker.read_bytes(), before)
                self.assertEqual(self.legacy.read_bytes(), self.original)
                self.assertEqual(self.audit.read_bytes(), self.original)


def _omitted_web_unit_fixtures(source, missing):
    if source.name != "source" or set(missing) - {"tg-triage-admin.service", "tg-triage-secretd.service"}:
        return False
    try:
        manifest = json.loads((source.parent / "build.json").read_text(encoding="utf-8"))
        files = manifest["source_files"]
        return (manifest["service"] == "listener" and isinstance(files, dict)
                and "systemd/tg-triage.service" in files
                and "listener/tests/test_secretd_linux.py" in files
                and all("systemd/" + name not in files for name in missing))
    except (OSError, TypeError, ValueError, KeyError):
        return False


class UnitContractTests(unittest.TestCase):
    def test_round_e_strict_ancestor_check_rejects_syslog_tree_but_accepts_var_lib_default(self):
        old, active = secrets_store.LEGACY_AUDIT_LOG, secrets_store.DEFAULT_AUDIT_LOG
        if os.name == "nt":
            # Exercise the same guard on a Windows drive with POSIX metadata supplied below.
            old, active = (Path(Path.cwd().drive + str(path)) for path in (old, active))
        self.assertTrue(active.as_posix().endswith("/var/lib/tg-triage-audit/secrets-audit.log"))

        def layout(path, *, follow_symlinks):
            self.assertFalse(follow_symlinks)
            mode, gid = ((0o775, 101) if path == old.parent.parent else
                         (0o700, 0) if path in (old.parent, active.parent) else (0o755, 0))
            return SimpleNamespace(st_mode=stat.S_IFDIR | mode, st_uid=0, st_gid=gid)

        with patch.object(Path, "stat", layout):
            with self.assertRaisesRegex(OSError, "unsafe credential service directory"):
                secretd._trusted_parents(old)
            secretd._trusted_parents(active)
            secretd._trusted_directory(active.parent, gid=0, mode=0o700)

    def test_round_e_tmpfiles_keeps_legacy_dir_and_creates_private_active_dir(self):
        source = Path(__file__).resolve().parents[2]
        rules = (source / "systemd/agentfleet-tmpfiles.conf").read_text(encoding="utf-8").splitlines()
        self.assertIn("d /var/log/tg-triage 0700 root root -".split(), [line.split() for line in rules])
        self.assertIn("d /var/lib/tg-triage-audit 0700 root root -".split(), [line.split() for line in rules])

    def test_round_c_stage_skip_requires_deliberate_manifest_omission(self):
        missing = ("tg-triage-admin.service", "tg-triage-secretd.service")
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            source = stage / "source"
            source.mkdir()
            manifest = stage / "build.json"
            self.assertFalse(_omitted_web_unit_fixtures(source, missing))
            files = {"systemd/tg-triage.service": "fixture-digest",
                     "listener/tests/test_secretd_linux.py": "fixture-digest"}
            manifest.write_text(json.dumps({"service": "listener", "source_files": files}), encoding="utf-8")
            self.assertTrue(_omitted_web_unit_fixtures(source, missing))
            self.assertFalse(_omitted_web_unit_fixtures(source, (*missing, "tg-triage.service")))
            files["systemd/tg-triage-admin.service"] = "fixture-digest"
            manifest.write_text(json.dumps({"service": "listener", "source_files": files}), encoding="utf-8")
            self.assertFalse(_omitted_web_unit_fixtures(source, missing))

    def test_x1_installed_unit_sources_keep_admin_egress_and_distinct_gid(self):
        source = Path(__file__).resolve().parents[2]
        root = source / "systemd"
        names = ("tg-triage-admin.service", "tg-triage.service", "tg-triage-secretd.service")
        missing = [name for name in names if not (root / name).is_file()]
        if missing and _omitted_web_unit_fixtures(source, missing):
            self.skipTest("Listener wheel stage omits Admin/helper unit fixtures; verify them in the full checkout")
        self.assertFalse(missing, f"Missing systemd unit fixtures: {missing}")

        def unit(name):
            parser = configparser.ConfigParser(interpolation=None, strict=False)
            with (root / name).open(encoding="utf-8") as stream:
                parser.read_file(stream)
            return parser

        admin, bot, daemon = (unit(name) for name in names)
        self.assertEqual(admin["Service"]["User"], bot["Service"]["User"])
        self.assertEqual(admin["Service"]["Group"], "tg-triage-admin-ipc")
        self.assertEqual(admin["Service"]["SupplementaryGroups"], "tglistener")
        self.assertNotEqual(admin["Service"]["Group"], bot["Service"]["Group"])
        self.assertEqual(admin["Service"]["IPAddressDeny"], "any")
        self.assertEqual(set(admin["Service"]["IPAddressAllow"].split()), {"127.0.0.0/8", "100.64.0.0/10"})
        self.assertIn("tg-triage-secretd.service", admin["Unit"]["Wants"])
        self.assertNotIn("Requires", admin["Unit"])
        self.assertNotIn("User", daemon["Service"])
        self.assertEqual(daemon["Service"]["KillMode"], "mixed")
        self.assertEqual(daemon["Service"]["InaccessiblePaths"], "/var/lib/agentfleet/tg")
        self.assertEqual(daemon["Service"].getint("LimitNOFILE"), 256)
        for unit in (admin, bot, daemon):
            self.assertNotIn("/var/log/tg-triage", unit["Service"].get("ReadWritePaths", "").split())
        self.assertIn("/var/lib/tg-triage-audit", daemon["Service"]["ReadWritePaths"].split())
