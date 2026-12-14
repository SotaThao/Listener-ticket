"""The App Server session gate against the real kernel: `flock`, file modes, symlinks, `pass_fds`.

The Windows suite proves the logic with a fake `fcntl`. Only here do real locks, real descriptors
inherited by a real child, and real file modes get exercised, so the whole module is skipped off
Linux. Every path is a temporary directory; nothing reads `/var/lib/...` or `/run/...`.
Run it as root and as the unprivileged user that runs the Listener tests.
"""

import importlib.util
import io
import json
import logging
import os
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tg_triage import codex_app_relay as relay

LINUX = sys.platform.startswith("linux")
NOW = 1_800_000_000
FAR_EXP = "eyJleHAiOjk5OTk5OTk5OTl9"  # {"exp":9999999999}
FRESH_AUTH = json.dumps({"tokens": {"id_token": "a.b.c", "refresh_token": "r",
                                    "access_token": f"e30.{FAR_EXP}.c2ln"}}).encode()
INITIALIZE = b'{"id":1,"method":"initialize","params":{}}\n'

# The fake launcher: records whether the lock file is open in this process, then waits for EOF.
CHILD = r'''
import os, sys
found = False
for name in os.listdir("/proc/self/fd"):
    try:
        found = found or os.readlink("/proc/self/fd/" + name).endswith("listener-session.lock")
    except OSError:
        pass
open(sys.argv[1], "w").write("inherited" if found else "missing")
for _ in sys.stdin.buffer:
    pass
'''


@unittest.skipUnless(LINUX, "flock, /proc and file modes are Linux behaviour")
class SessionGateTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.fds = []
        self.addCleanup(self.release_all)

    def release_all(self):
        for fd in self.fds:
            try:
                os.close(fd)
            except OSError:
                pass

    def take(self, *, exclusive, wait_s=0.0):
        fd = relay.acquire(str(self.home), exclusive=exclusive, wait_s=wait_s)
        if fd is not None:
            self.fds.append(fd)
        return fd

    def release(self, fd):
        os.close(fd)
        self.fds.remove(fd)

    @property
    def lock_path(self):
        return self.home / relay.LOCK_NAME

    def test_shared_and_shared_succeed_together(self):
        first, second = self.take(exclusive=False), self.take(exclusive=False)
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        self.assertNotEqual(first, second)

    def test_shared_blocks_exclusive_until_it_is_released(self):
        shared = self.take(exclusive=False)
        started = time.monotonic()
        self.assertIsNone(self.take(exclusive=True, wait_s=0.35))
        self.assertGreaterEqual(time.monotonic() - started, 0.3)  # it waited, polling, before giving up
        self.release(shared)
        self.assertIsNotNone(self.take(exclusive=True))

    def test_exclusive_blocks_shared_and_exclusive_until_it_is_released(self):
        exclusive = self.take(exclusive=True)
        self.assertIsNone(self.take(exclusive=False))
        self.assertIsNone(self.take(exclusive=True))
        self.release(exclusive)
        self.assertIsNotNone(self.take(exclusive=False))

    def test_a_waiter_gets_the_lock_when_the_holder_lets_go_during_the_wait(self):
        holder = self.take(exclusive=True)
        threading.Timer(0.3, self.release, args=(holder,)).start()
        self.assertIsNotNone(self.take(exclusive=False, wait_s=5))

    def test_a_failed_wait_does_not_leak_a_descriptor(self):
        self.take(exclusive=True)
        before = len(os.listdir("/proc/self/fd"))
        for _ in range(5):
            self.assertIsNone(self.take(exclusive=False))
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)

    def test_a_child_given_the_fd_through_pass_fds_keeps_the_lock_after_the_parent_exits(self):
        spec = importlib.util.find_spec("tg_triage.codex_app_relay")
        script = f"""
import importlib.util, subprocess, sys
spec = importlib.util.spec_from_file_location("gate_under_test", {spec.origin!r})
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
fd = gate.acquire({str(self.home)!r}, exclusive=True, wait_s=0)
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], pass_fds=(fd,),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print(child.pid, flush=True)
"""
        done = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        pid = int(done.stdout.strip())
        self.addCleanup(self.kill, pid)
        # The parent has exited and closed its own descriptor; the child still holds the lock.
        self.assertIsNone(self.take(exclusive=True))
        self.assertIsNone(self.take(exclusive=False))
        os.kill(pid, signal.SIGKILL)
        self.assertIsNotNone(self.take(exclusive=True, wait_s=10))

    @staticmethod
    def kill(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def test_a_descriptor_that_is_not_passed_does_not_reach_a_child(self):
        fd = self.take(exclusive=True)
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.release(fd)
        self.assertIsNotNone(self.take(exclusive=True))  # the child holds nothing

    def test_the_lock_file_is_created_0600_whatever_the_umask(self):
        previous = os.umask(0)
        try:
            self.assertIsNotNone(self.take(exclusive=False))
        finally:
            os.umask(previous)
        self.assertEqual(stat.S_IMODE(os.stat(self.lock_path).st_mode), 0o600)
        self.assertEqual(os.stat(self.lock_path).st_uid, os.geteuid())

    def test_an_existing_private_lock_file_is_reused(self):
        self.lock_path.write_bytes(b"")
        os.chmod(self.lock_path, 0o600)
        self.assertIsNotNone(self.take(exclusive=True))

    def test_a_symlink_in_the_place_of_the_lock_file_is_lock_unavailable(self):
        target = self.home / "elsewhere"
        target.write_bytes(b"")
        os.chmod(target, 0o600)
        os.symlink(target, self.lock_path)
        with self.assertRaises(relay.GateError) as caught:
            self.take(exclusive=True)
        self.assertEqual(caught.exception.code, "lock_unavailable")

    def test_a_group_or_other_accessible_lock_file_is_lock_invalid(self):
        for mode in (0o640, 0o604, 0o660, 0o666, 0o610):
            with self.subTest(mode=oct(mode)):
                self.lock_path.write_bytes(b"")
                os.chmod(self.lock_path, mode)
                with self.assertRaises(relay.GateError) as caught:
                    self.take(exclusive=False)
                self.assertEqual(caught.exception.code, "lock_invalid")
                self.lock_path.unlink()

    def test_a_directory_in_the_place_of_the_lock_file_is_lock_unavailable(self):
        self.lock_path.mkdir()
        with self.assertRaises(relay.GateError) as caught:
            self.take(exclusive=False)
        self.assertEqual(caught.exception.code, "lock_unavailable")

    def test_a_missing_home_is_lock_unavailable(self):
        with self.assertRaises(relay.GateError) as caught:
            relay.acquire(str(self.home / "absent"), exclusive=False, wait_s=0)
        self.assertEqual(caught.exception.code, "lock_unavailable")

    def test_a_rejected_lock_file_leaves_no_descriptor_behind(self):
        self.lock_path.write_bytes(b"")
        os.chmod(self.lock_path, 0o644)
        before = len(os.listdir("/proc/self/fd"))
        with self.assertRaises(relay.GateError):
            self.take(exclusive=False)
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)

    # --- enter(): the mode follows auth.json ---------------------------------------------------

    def test_enter_takes_shared_for_a_fresh_token_and_exclusive_when_the_cli_would_refresh(self):
        (self.home / "auth.json").write_bytes(FRESH_AUTH)
        with self.assertLogs("tg_triage.codex_app_relay", "INFO") as logs:
            first = relay.enter(str(self.home), wait_s=0, now=lambda: NOW)
            second = relay.enter(str(self.home), wait_s=0, now=lambda: NOW)
        self.fds.extend(gate.fd for gate in (first, second))
        self.assertEqual((first.mode, second.mode, first.reason), ("shared", "shared", "none"))
        self.assertEqual(logs.output, ["INFO:tg_triage.codex_app_relay:codex gate mode=shared reason=none"] * 2)
        for gate in (first, second):
            self.release(gate.fd)
        # A token that expires in a minute: this session would be the one that refreshes.
        soon = FRESH_AUTH.replace(FAR_EXP.encode(), b"eyJleHAiOjE4MDAwMDAwNjB9")  # {"exp":1800000060}
        (self.home / "auth.json").write_bytes(soon)
        gate = relay.enter(str(self.home), wait_s=0, now=lambda: NOW)
        self.fds.append(gate.fd)
        self.assertEqual((gate.mode, gate.reason), ("exclusive", "expiry"))
        with self.assertLogs("tg_triage.codex_app_relay", "INFO") as logs:
            self.assertIsNone(relay.enter(str(self.home), wait_s=0, now=lambda: NOW))
        self.assertEqual(logs.output, ["INFO:tg_triage.codex_app_relay:codex gate busy mode=exclusive"])

    # --- the codex-auth child takes the same lock ------------------------------------------------

    def test_the_codex_auth_child_answers_code_repro_busy_while_a_relay_session_holds_the_lock(self):
        from tg_triage import codex_auth
        from tests.test_codex_auth import Calls, make_auth
        for op, auth in (("set", make_auth()), ("rollback", None)):
            with self.subTest(op=op):
                (self.home / "auth.json").write_bytes(b"CURRENT")
                (self.home / "auth.json.prev").write_bytes(b"PREVIOUS")
                session = self.take(exclusive=False)  # a live relay session
                out = io.BytesIO()
                request = json.dumps({"op": op, "auth": auth}).encode()
                with patch.object(codex_auth, "harden_process"), patch.object(codex_auth, "AUTH_GATE_WAIT_S", 0.3):
                    # The default gate: the real flock.
                    code = codex_auth.child_main(io.BytesIO(request), out, home=self.home,
                                                 command=[str(self.home / "never")], identity=(1234, 4321),
                                                 calls=Calls(), timeout=30, guard=False)
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(out.getvalue()), {"ok": False, "code": "code_repro_busy", "check": None})
                self.assertEqual((self.home / "auth.json").read_bytes(), b"CURRENT")
                self.assertEqual((self.home / "auth.json.prev").read_bytes(), b"PREVIOUS")
                self.assertEqual(sorted(p.name for p in self.home.iterdir()),
                                 ["auth.json", "auth.json.prev", relay.LOCK_NAME])
                self.release(session)

    # --- main(): the relay end to end with the real lock and a real child ------------------------

    def launcher(self):
        script = self.home / "child.py"
        script.write_text(CHILD, encoding="utf-8")
        launcher = self.home / "codex"
        launcher.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(script))} "
                            f"{shlex.quote(str(self.home / 'seen'))}\n", encoding="utf-8")
        os.chmod(launcher, 0o700)
        return str(launcher)

    def main(self, **options):
        # Run the launcher through /bin/sh so the temp dir may be mounted noexec.
        with patch.object(relay, "_command", lambda codex: ["/bin/sh", codex, "app-server"]):
            return relay.main(["--codex", self.launcher(), "--workspace", str(self.home)], **options)

    def test_main_answers_busy_and_exits_zero_while_another_session_holds_the_lock(self):
        self.take(exclusive=True)
        out = io.BytesIO()
        with patch.dict(os.environ, {"CODEX_HOME": str(self.home)}), patch.object(relay, "GATE_WAIT_S", 0.3), \
                patch.object(logging, "basicConfig"), self.assertLogs("tg_triage.codex_app_relay", "INFO") as logs:
            status = self.main(stdin=io.BytesIO(INITIALIZE), stdout=out)
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(out.getvalue()), {"id": 1, "error": {"code": -32050,
                                                                          "message": "Session gate busy"}})
        self.assertIn("relay closed reason=gate_busy", "\n".join(logs.output))
        self.assertFalse((self.home / "seen").exists())  # no child was started

    def test_main_lock_failure_exits_one_with_a_fixed_code(self):
        self.lock_path.write_bytes(b"")
        os.chmod(self.lock_path, 0o644)
        out = io.BytesIO()
        with patch.dict(os.environ, {"CODEX_HOME": str(self.home)}), patch.object(logging, "basicConfig"), \
                self.assertLogs("tg_triage.codex_app_relay", "ERROR") as logs:
            status = self.main(stdin=io.BytesIO(INITIALIZE), stdout=out)
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(out.getvalue())["error"]["code"], relay.GATE_ERROR_CODE)
        self.assertEqual(logs.output, ["ERROR:tg_triage.codex_app_relay:relay closed reason=gate_error code=lock_invalid"])

    def test_main_holds_a_shared_lock_through_the_whole_session_and_the_child_inherits_it(self):
        (self.home / "auth.json").write_bytes(FRESH_AUTH)
        read_end, write_end = os.pipe()
        gates, result = [], []

        def tracking(home, *, wait_s):
            gate = relay.enter(home, wait_s=wait_s, now=lambda: NOW)
            gates.append(gate)
            return gate

        def run():
            with patch.dict(os.environ, {"CODEX_HOME": str(self.home)}), patch.object(logging, "basicConfig"):
                result.append(self.main(enter=tracking, stdin=os.fdopen(read_end, "rb"), stdout=io.BytesIO()))

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 15
        seen = self.home / "seen"
        while not (seen.exists() and seen.read_text()) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.addCleanup(lambda: [os.close(gate.fd) for gate in gates if gate])
        try:
            self.assertEqual((self.home / "seen").read_text(), "inherited")
            self.assertEqual(gates[0].mode, "shared")
            self.assertIsNotNone(self.take(exclusive=False))  # other shared sessions still get in
            self.assertIsNone(self.take(exclusive=True))      # the refresh window stays closed
        finally:
            os.close(write_end)  # the client hangs up
            thread.join(30)
        self.assertEqual(result, [0])


if __name__ == "__main__":
    unittest.main()
