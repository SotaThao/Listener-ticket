"""Kernel checks for X1/S7. No running systemd units are contacted by this suite."""

import configparser
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from tg_triage import secret_ipc as wire, secretd, secrets_store

LINUX = sys.platform == "linux"
ROOT = LINUX and os.geteuid() == 0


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
        self.assertEqual(daemon["Service"]["User"], "root")
        self.assertEqual(daemon["Service"]["KillMode"], "mixed")
        self.assertEqual(daemon["Service"]["InaccessiblePaths"], "/var/lib/agentfleet/tg")
        self.assertEqual(daemon["Service"].getint("LimitNOFILE"), 256)
