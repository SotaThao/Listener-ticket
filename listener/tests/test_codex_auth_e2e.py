"""codex-auth end to end: admin HTTP -> real secret_ipc frames -> secretd -> codex_auth child.

Everything between the browser request and the account files is the shipped code. Only the Linux-only
socket facts are substituted (an in-process socket pair instead of AF_UNIX plus SO_PEERCRED, and the
fake Codex CLI of test_codex_auth instead of /opt/codex-app).
"""

import contextlib
import http.client
import json
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from tg_triage import admin, secret_ipc as wire, secretd
from tests import test_codex_auth as base
from tests.test_admin_service import PASSWORD, NOW, _hash_file
from tests.test_secrets_cli import unit
from tests.test_secrets_store import SecretFixture

OTHER_EMAIL = "bob.sentinel@example.org"
SIZE = 20 * 1024


class _Client:
    """The client end of a socket pair standing in for the AF_UNIX connection `request` opens."""

    def __init__(self, sock, frames):
        self._sock = sock
        self._frames = frames

    def sendall(self, data):
        self._frames.append(len(data))
        self._sock.sendall(data)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._sock.close()
        return False

    def connect(self, _path):
        pass

    def __getattr__(self, name):
        return getattr(self._sock, name)


class _Peer:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def check(self):
        pass


def padded_auth(email=base.EMAIL, plan="plus", size=SIZE):
    """A valid auth.json of about `size` bytes: the padding rides in `account_id`, which Codex ignores."""
    data = json.loads(base.make_auth("ok", plan, email))
    data["tokens"]["account_id"] = ""
    data["tokens"]["account_id"] = "p" * (size - len(json.dumps(data)))
    text = json.dumps(data)
    assert len(text.encode()) == size
    return text


class CodexAuthEndToEndTests(SecretFixture):
    child_runner = base.DaemonCodexTests.child_runner
    new_daemon = base.DaemonCodexTests.new_daemon
    join = base.DaemonCodexTests.join
    audit_text = base.DaemonCodexTests.audit_text

    def setUp(self):
        SecretFixture.setUp(self)
        self.enterContext(patch.object(base.codex_auth, "harden_process"))
        script = self.root / "fake_codex.py"
        script.write_text(base.FAKE_CLI, encoding="utf-8")
        self.command = [sys.executable, str(script)]
        self.home = self.root / "codex-home"
        self.home.mkdir()
        self.state = self.root / "jobs"
        self.state.mkdir(mode=0o700)
        self.jobs = secretd.Jobs(self.state, clock=lambda: 1_797_324_800)
        self.runner, self.validate, self.restart = Mock(return_value=unit(40)), Mock(), Mock()
        self.metadata = base.codex_auth.CodexState(self.state)
        self.codex = base.codex_auth.CodexAuth(self.metadata, runner=self.child_runner, clock=lambda: base.NOW)
        self.daemon = self.new_daemon(self.codex)
        self.addCleanup(self.join)
        self.bridge_errors = []
        self.frames = []
        shim = SimpleNamespace(socket=self.open_pair, AF_UNIX=1, SOCK_STREAM=socket.SOCK_STREAM,
                               SHUT_WR=socket.SHUT_WR, SOL_SOCKET=socket.SOL_SOCKET)
        self.enterContext(patch.object(wire, "socket", shim))
        self.enterContext(patch.object(wire, "peer_credentials", return_value=(10, 0, 0)))
        self.enterContext(patch.object(wire.Peer, "connect", lambda conn, *, uid, gid: _Peer()))
        hash_path = self.root / "passwd"
        _hash_file(hash_path)
        self.server = admin.AdminServer(("127.0.0.1", 0), self.root / "unused.sqlite3", hash_path,
                                        clock=lambda: NOW, session_hours=1, secrets_store=self.store,
                                        required_secrets=frozenset(("codex-auth",)),
                                        secret_client=wire.request)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = self.login()

    def open_pair(self, family, kind):
        """Each `request` opens one connection; the daemon serves its other end on a thread."""
        client, served = socket.socketpair()
        def serve():
            try:
                self.daemon.connection(served, 0, 0, time.monotonic())
            except BaseException as error:  # pragma: no cover - surfaced by the assertion in tearDown
                self.bridge_errors.append(error)

        thread = threading.Thread(target=serve)
        thread.start()
        self.addCleanup(thread.join, 10)
        return _Client(client, self.frames)

    def tearDown(self):
        self.assertEqual(self.bridge_errors, [])

    def request(self, path, *, method="GET", body=None, headers=None, cookie=True):
        headers = dict(headers or {})
        if cookie and getattr(self, "cookie", None):
            headers["Cookie"] = self.cookie
        if body is not None:
            body = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        with contextlib.closing(http.client.HTTPConnection(*self.server.server_address, timeout=15)) as conn:
            conn.request(method, path, body, headers)
            response = conn.getresponse()
            return response.status, response.read()

    def login(self):
        with contextlib.closing(http.client.HTTPConnection(*self.server.server_address, timeout=5)) as conn:
            conn.request("POST", "/api/login", json.dumps({"password": PASSWORD}).encode(),
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            response.read()
            self.assertEqual(response.status, 204)
            return response.headers["Set-Cookie"].split(";", 1)[0]

    def summary(self):
        status, raw = self.request("/api/secrets")
        self.assertEqual(status, 200)
        return json.loads(raw)

    def post(self, path, body):
        headers = {"Origin": f"http://127.0.0.1:{self.server.server_port}",
                   "X-CSRF-Token": self.summary()["csrf_token"], "Idempotency-Key": str(uuid4())}
        status, raw = self.request(path, method="POST", body={"confirm_password": PASSWORD, **body}, headers=headers)
        for private in (base.ACCESS, base.EMAIL, "alice.sentinel", PASSWORD, "rt:ok"):
            self.assertNotIn(private, raw.decode())
        payload = json.loads(raw)
        job = payload.get("job")
        deadline = time.monotonic() + 15
        while status == 202 and job["phase"] != "done" and time.monotonic() < deadline:
            time.sleep(0.05)
            _, raw = self.request(f"/api/secrets/jobs/{job['id']}")
            job = json.loads(raw)["job"]
        return status, (payload if job is None else job)

    def refused_before_body(self, path, length):
        """The 413 is read from the headers alone; sending the oversize body races the server's close."""
        headers = {"Origin": f"http://127.0.0.1:{self.server.server_port}",
                   "X-CSRF-Token": self.summary()["csrf_token"], "Idempotency-Key": str(uuid4()),
                   "Cookie": self.cookie, "Content-Type": "application/json", "Content-Length": str(length)}
        with contextlib.closing(http.client.HTTPConnection(*self.server.server_address, timeout=5)) as conn:
            conn.putrequest("POST", path)
            for name, value in headers.items():
                conn.putheader(name, value)
            conn.endheaders()
            response = conn.getresponse()
            return response.status, json.loads(response.read())

    def set_form(self, value):
        return {"value": value, "expires_at": None, "verify": True, "restart": False, "bot_ref": None,
                "model_ref": None}

    def test_set_then_rollback_with_the_ref_the_browser_got_from_get_api_secrets(self):
        first = self.summary()
        self.assertEqual(first["codex"], {"configured": False, "account": None, "plan": None,
                                          "verified_at": None, "previous_available": False})
        row, = [item for item in first["secrets"] if item["name"] == "codex-auth"]
        self.assertEqual((row["state"], row["required"], row["command"]), ("missing", True, None))
        self.assertEqual(first["previous"]["codex-auth"], {"available": False, "updated_at": None, "ref": None})

        # 20 KiB auth.json: over every other key's limit, inside codex-auth's 64 KiB.
        status, job = self.post("/api/secrets/codex-auth", self.set_form(padded_auth(base.EMAIL, "plus")))
        self.assertEqual(status, 202)
        self.assertEqual((job["name"], job["action"], job["phase"], job["check"], job["stored"]),
                         ("codex-auth", "set", "done", "verified", True))
        # The browser reads `check` at job level; the result carries only these three fields.
        self.assertEqual(set(job["result"]), {"code", "unit_pid", "effective"})
        self.assertEqual(job["result"], {"code": "saved_next_start", "unit_pid": None, "effective": "next_start"})
        self.assertGreater(max(self.frames), 20 * 1024)  # the real frame, not a stub, carried the 20 KiB value
        self.restart.assert_not_called()
        self.assertEqual(json.loads((self.home / "auth.json").read_text())["tokens"]["access_token"],
                         base.ACCESS + ".refreshed")
        second = self.summary()
        self.assertEqual(second["codex"], {"configured": True, "account": base.MASKED, "plan": "plus",
                                           "verified_at": base.STAMP, "previous_available": False})
        row, = [item for item in second["secrets"] if item["name"] == "codex-auth"]
        self.assertEqual((row["state"], row["updated_at"], row["command"]), ("ok", base.STAMP, None))
        self.assertFalse(second["previous"]["codex-auth"]["available"])

        # A second account makes the first one the previous; the browser reads its ref from GET.
        status, job = self.post("/api/secrets/codex-auth", self.set_form(padded_auth(OTHER_EMAIL, "team")))
        self.assertEqual((status, job["result"]["code"]), (202, "saved_next_start"))
        third = self.summary()
        previous = third["previous"]["codex-auth"]
        self.assertEqual((third["codex"]["account"], third["codex"]["previous_available"], previous["available"]),
                         ("b***@example.org", True, True))
        self.assertRegex(previous["ref"], r"^[0-9a-f]{32,64}$")

        # A stale ref is refused before anything changes; the right one rolls back.
        before = (self.home / "auth.json").read_bytes()
        status, payload = self.post("/api/secrets/codex-auth/rollback", {"restart": False, "bot_ref": None,
                                                                         "prev_ref": "c" * 64})
        self.assertEqual((status, payload), (409, {"error": "previous_changed"}))
        self.assertEqual((self.home / "auth.json").read_bytes(), before)
        status, job = self.post("/api/secrets/codex-auth/rollback", {"restart": False, "bot_ref": None,
                                                                     "prev_ref": previous["ref"]})
        self.assertEqual(status, 202)
        self.assertEqual((job["action"], job["check"], job["result"]["code"]),
                         ("rollback", "verified", "saved_next_start"))
        fourth = self.summary()
        self.assertEqual((fourth["codex"]["account"], fourth["codex"]["plan"]), (base.MASKED, "plus"))
        self.restart.assert_not_called()
        history, = [json.loads(self.request("/api/secrets/history")[1])]
        self.assertEqual([(entry["action"], entry["name"], entry["result"]) for entry in history["entries"]],
                         [("rollback", "codex-auth", "saved_next_start"), ("set", "codex-auth", "saved_next_start"),
                          ("set", "codex-auth", "saved_next_start")])
        for private in (base.ACCESS, base.EMAIL, "alice.sentinel", OTHER_EMAIL, "bob.sentinel", "rt:ok"):
            self.assertNotIn(private, json.dumps([first, second, third, fourth, history]) + self.audit_text())

    def test_over_64_kib_is_refused_at_the_door_and_other_keys_keep_their_limit(self):
        self.assertEqual(self.refused_before_body("/api/secrets/codex-auth", 64 * 1024 + 1),
                         (413, {"error": "payload_too_large"}))
        self.assertEqual(self.refused_before_body("/api/secrets/gh-token", 20 * 1024),
                         (413, {"error": "payload_too_large"}))
        self.assertIsNone(self.daemon.jobs.unfinished())
        self.assertFalse((self.home / "auth.json").exists())
        self.assertEqual(self.audit_text(), "")


if __name__ == "__main__":
    unittest.main()
