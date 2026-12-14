"""codex-auth (S4): auth.json format, the dropped-privilege child with a fake App Server CLI,
rollback, secretd's metadata and the IPC contract. No live service, no real token.

The fake CLI speaks the shapes of `@openai/codex` 0.169.1 `app-server` (rust-v0.169.1,
codex-rs/app-server-protocol/schema): `initialize` -> InitializeResponse {userAgent, codexHome,
platformFamily, platformOs}; `account/read {refreshToken}` -> GetAccountResponse {account: null |
{type: apiKey} | {type: chatgpt, email, planType, workspaceName}, requiresOpenaiAuth, userId};
JSON-RPC errors -32600 (InvalidAccount) and -32603 (routing discovery). Lines have no `jsonrpc` member.
"""

from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import socket
import stat
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from tg_triage import codex_auth, secret_ipc as wire, secret_rotation as rotate, secretd, secrets_store
from tg_triage.codex_app_relay import GateError
from tg_triage.config import load_secrets_setup
from tests.test_secrets_store import SecretFixture

ACCESS = "ACCESS_TOKEN_SENTINEL_5b1e"
EMAIL = "alice.sentinel@example.com"
MASKED = "a***@example.com"
ACTOR = "admin-ui.abcdef012345"
NOW = datetime(2026, 12, 7, 10, 30, 5, tzinfo=timezone.utc)
STAMP = "2026-12-07T10:30:05Z"

FAKE_CLI = r'''
import json, os, sys, time

home = os.environ["CODEX_HOME"]
path = os.path.join(home, "auth.json")
with open(path, encoding="utf-8") as stream:
    auth = json.load(stream)
_, mode, plan, email = auth["tokens"]["refresh_token"].split(":", 3)


def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


if mode == "exit127":
    sys.exit(127)
if mode == "crash":
    sys.exit(1)
if mode == "garbage":
    sys.stdout.write("this is not json\n")
    sys.stdout.flush()
    time.sleep(30)
for line in sys.stdin:
    message = json.loads(line)
    if "id" not in message:
        assert message == {"method": "initialized"}, message
        continue
    if message["method"] == "initialize":
        assert message["params"]["clientInfo"]["name"], message
        send({"id": message["id"], "result": {"userAgent": "codex/0.169.1", "codexHome": home,
                                              "platformFamily": "unix", "platformOs": "linux"}})
    elif message["method"] == "account/read":
        assert message["params"] == {"refreshToken": True}, message
        if mode == "hang":
            time.sleep(30)
        if mode == "chatty":
            send({"method": "account/updated", "params": {"authMode": "chatgpt", "planType": plan}})
            send({"id": 900, "method": "account/chatgptAuthTokens/refresh", "params": {"reason": "x"}})
            reply = json.loads(sys.stdin.readline())
            assert reply["id"] == 900 and "error" in reply, reply
        errors = {"autherr": -32600, "neterr": -32603, "othererr": -32000}
        if mode in errors:
            send({"id": message["id"], "error": {"code": errors[mode], "message": "CLI_TEXT_MUST_NOT_TRAVEL"}})
            continue
        if mode == "noaccount":
            send({"id": message["id"], "result": {"account": None, "requiresOpenaiAuth": True, "userId": None}})
            continue
        if mode == "apikey":
            send({"id": message["id"], "result": {"account": {"type": "apiKey"}, "requiresOpenaiAuth": True,
                                                  "userId": None}})
            continue
        auth["tokens"]["access_token"] += ".refreshed"
        auth["last_refresh"] = "2026-12-07T00:00:00Z"
        if mode == "deleteauth":
            os.remove(path)
        else:
            with open(path, "w", encoding="utf-8") as stream:
                json.dump(auth, stream)
        send({"id": message["id"], "result": {
            "account": {"type": "chatgpt", "email": email, "planType": plan, "workspaceName": None},
            "requiresOpenaiAuth": True, "userId": "user-1"}})
'''


def make_auth(mode="ok", plan="plus", email=EMAIL, **changes):
    data = {"auth_mode": "chatgpt", "OPENAI_API_KEY": None,
            "tokens": {"id_token": "eyJhbGciOi.eyJlbWFpbCI6.c2ln", "access_token": ACCESS,
                       "refresh_token": f"rt:{mode}:{plan}:{email}", "account_id": "acct-1"},
            "last_refresh": "2026-12-06T00:00:00Z"}
    data.update(changes)
    return json.dumps(data, indent=2)


def free_gate(home, *, exclusive, wait_s):
    """The live session gate when nothing else holds it: any real descriptor will do."""
    return os.open(os.devnull, os.O_RDONLY)


class Calls:
    """Stands in for `os` in drop_privileges. Like the kernel, it refuses setgid/setgroups once
    root is gone, and refuses to become root again."""

    def __init__(self, *, regain=False, keep_groups=False):
        self.log = []
        self.uid = self.euid = self.gid = self.egid = 0
        self.groups = [27, 4]
        self.regain, self.keep_groups = regain, keep_groups

    def _privileged(self):
        if self.uid != 0:
            raise PermissionError()

    def setgid(self, gid):
        self._privileged()
        self.log.append(("setgid", gid))
        self.gid = self.egid = gid

    def setgroups(self, groups):
        self._privileged()
        self.log.append(("setgroups", list(groups)))
        if not self.keep_groups:
            self.groups = list(groups)

    def setuid(self, uid):
        self.log.append(("setuid", uid))
        if uid == 0 and self.uid != 0 and not self.regain:
            raise PermissionError()
        self.uid = self.euid = uid

    def getuid(self):
        return self.uid

    def geteuid(self):
        return self.euid

    def getgid(self):
        return self.gid

    def getegid(self):
        return self.egid

    def getgroups(self):
        return list(self.groups)

    def umask(self, mask):
        self.log.append(("umask", mask))


class LoggedStdin(io.BytesIO):
    def __init__(self, data, calls):
        super().__init__(data)
        self.calls = calls

    def read(self, *args):
        self.calls.log.append(("read stdin",))
        return super().read(*args)


class ChildFixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.root / "codex-home"
        self.home.mkdir()
        script = self.root / "fake_codex.py"
        script.write_text(FAKE_CLI, encoding="utf-8")
        self.command = [sys.executable, str(script)]
        self.harden = self.enterContext(patch.object(codex_auth, "harden_process"))

    def request(self, op, auth=None):
        return json.dumps({"op": op, "auth": auth}).encode("utf-8")

    def child(self, op, auth=None, *, calls=None, command=None, timeout=30, raw=None, gate=free_gate, clock=None):
        calls = Calls() if calls is None else calls
        out = io.BytesIO()
        stdin = LoggedStdin(self.request(op, auth) if raw is None else raw, calls)
        options = {} if clock is None else {"clock": clock}
        code = codex_auth.child_main(stdin, out, home=self.home, command=command or self.command,
                                     identity=(1234, 4321), calls=calls, timeout=timeout, guard=False,
                                     gate=gate, **options)
        self.last_calls, self.last_output = calls, out.getvalue()
        return code, (json.loads(out.getvalue()) if out.getvalue() else None)

    def put(self, name, text):
        (self.home / name).write_text(text, encoding="utf-8")

    def read(self, name):
        return (self.home / name).read_text(encoding="utf-8")

    def names(self):
        return sorted(entry.name for entry in self.home.iterdir())

    def runner(self, **options):
        def run(payload):
            out = io.BytesIO()
            code = codex_auth.child_main(io.BytesIO(payload), out, home=self.home, command=self.command,
                                         identity=(1234, 4321), calls=Calls(), timeout=30, guard=False,
                                         gate=free_gate, **options)
            if code != 0:
                raise OSError("child failed")
            return out.getvalue()

        return run


class FormatTests(unittest.TestCase):
    def bad(self, text):
        with self.assertRaises(secrets_store.SecretError) as caught:
            codex_auth.validate_auth_json(text)
        self.assertEqual((caught.exception.kind, caught.exception.name), ("bad_format", "codex-auth"))
        return caught.exception

    def test_valid_chatgpt_login_is_accepted(self):
        codex_auth.validate_auth_json(make_auth())
        codex_auth.validate_auth_json(make_auth(auth_mode=None))
        data = json.loads(make_auth())
        del data["tokens"]["account_id"], data["last_refresh"]
        codex_auth.validate_auth_json(json.dumps(data))

    def test_oversize_is_refused_at_the_limit(self):
        data = json.loads(make_auth())
        data["tokens"]["access_token"] = "a" * (64 * 1024)
        self.bad(json.dumps(data))
        data["tokens"]["access_token"] = "a"
        base = len(json.dumps(data, separators=(",", ":")))
        data["x"] = "y" * (64 * 1024 - base - 8)
        codex_auth.validate_auth_json(json.dumps(data, separators=(",", ":")))
        data["x"] += "yyyyyyyyy"
        self.bad(json.dumps(data, separators=(",", ":")))

    def test_not_json_is_refused(self):
        for text in ("", "not json", "[1]", "null", '"x"', '{"tokens": ', '{"a": NaN}', "\ud800"):
            self.bad(text)
        self.bad('{"tokens": {}, "tokens": {}}')
        self.bad(None)
        self.bad(b"{}")

    def test_missing_or_wrong_fields_are_refused(self):
        good = json.loads(make_auth())
        cases = []
        for field in ("id_token", "access_token", "refresh_token"):
            data = json.loads(make_auth())
            del data["tokens"][field]
            cases.append(data)
            data = json.loads(make_auth())
            data["tokens"][field] = ""
            cases.append(data)
            data = json.loads(make_auth())
            data["tokens"][field] = 7
            cases.append(data)
        cases += [{k: v for k, v in good.items() if k != "tokens"}, {**good, "tokens": []},
                  {**good, "tokens": None}, {**good, "auth_mode": "apikey"}, {**good, "auth_mode": 3}]
        data = json.loads(make_auth())
        data["tokens"]["id_token"] = "not-a-jwt"
        cases.append(data)
        data = json.loads(make_auth())
        data["tokens"]["account_id"] = 5
        cases.append(data)
        data = json.loads(make_auth())
        data["tokens"]["access_token"] = " padded "
        cases.append(data)
        cases.append({**good, "last_refresh": 12})
        for data in cases:
            with self.subTest(data=sorted(data)):
                self.bad(json.dumps(data))

    def test_errors_never_echo_the_content(self):
        secret = "ECHO_SENTINEL_77aa"
        for text in (secret, '{"tokens": {"access_token": "%s"' % secret,
                     json.dumps({"tokens": {"access_token": secret}}),
                     json.dumps({"tokens": {"id_token": secret, "access_token": secret, "refresh_token": secret}})):
            error = self.bad(text)
            self.assertNotIn(secret, str(error) + repr(error) + repr(error.args))
            self.assertIsNone(error.__cause__)

    def test_mask_email_and_plan_label(self):
        self.assertEqual(codex_auth.mask_email(EMAIL), MASKED)
        self.assertEqual(codex_auth.mask_email("x@y.io"), "x***@y.io")
        self.assertEqual(codex_auth.mask_email("+tag@example.com"), "****@example.com")
        for value in (None, 5, "", "nodomain", "@example.com", "a@", "a@exa mple.com", "a@b@c d", "a" * 300 + "@x.io"):
            self.assertIsNone(codex_auth.mask_email(value))
        self.assertNotIn("lice", codex_auth.mask_email(EMAIL))
        for plan in ("plus", "team", "self_serve_business_usage_based", "a-b_C9"):
            self.assertEqual(codex_auth.plan_label(plan), plan)
        for plan in (None, 3, "", "x" * 33, "pl us", "plüs", "a/b"):
            self.assertIsNone(codex_auth.plan_label(plan))


class DropTests(unittest.TestCase):
    def test_order_is_setgid_then_setgroups_then_setuid(self):
        calls = Calls()
        codex_auth.drop_privileges(1234, 4321, calls)
        self.assertEqual(calls.log, [("setgid", 4321), ("setgroups", []), ("setuid", 1234), ("setuid", 0)])
        self.assertEqual((calls.getuid(), calls.getgid(), calls.getgroups()), (1234, 4321, []))

    def test_the_kernels_rule_makes_any_other_order_fail(self):
        calls = Calls()
        calls.setuid(1234)
        with self.assertRaises(PermissionError):
            calls.setgroups([])
        with self.assertRaises(PermissionError):
            calls.setgid(4321)

    def test_refuses_root_ids_leftover_groups_and_a_way_back(self):
        for uid, gid, calls in ((0, 4321, Calls()), (1234, 0, Calls()), (1234, 4321, Calls(keep_groups=True)),
                                (1234, 4321, Calls(regain=True))):
            with self.subTest(uid=uid, gid=gid), self.assertRaises(OSError):
                codex_auth.drop_privileges(uid, gid, calls)

    def test_child_reads_stdin_and_touches_files_only_after_dropping(self):
        fixture = ChildFixture()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.addCleanup(fixture.doCleanups)
        calls = Calls()
        mkdir = Mock(wraps=os.mkdir)
        with patch.object(codex_auth.os, "mkdir", mkdir):
            code, answer = fixture.child("set", make_auth(), calls=calls)
        self.assertEqual((code, answer["ok"]), (0, True))
        self.assertEqual(calls.log[:5], [("setgid", 4321), ("setgroups", []), ("setuid", 1234), ("setuid", 0),
                                         ("umask", 0o077)])
        self.assertEqual(calls.log[5], ("read stdin",))
        mkdir.assert_called_once()
        fixture.harden.assert_called_once_with()

    def test_failed_drop_means_no_stdin_read_no_file_and_no_answer(self):
        fixture = ChildFixture()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.addCleanup(fixture.doCleanups)
        fixture.put("auth.json", "RUNNING")
        for calls in (Calls(regain=True), Calls(keep_groups=True)):
            code, answer = fixture.child("set", make_auth(), calls=calls)
            self.assertEqual((code, answer, fixture.last_output), (2, None, b""))
            self.assertNotIn(("read stdin",), calls.log)
        out = io.BytesIO()
        self.assertEqual(codex_auth.child_main(io.BytesIO(b""), out, home=fixture.home, command=fixture.command,
                                               identity=(0, 4321), calls=Calls(), guard=False), 2)
        self.assertEqual(out.getvalue(), b"")
        self.assertEqual(fixture.read("auth.json"), "RUNNING")
        self.assertEqual(fixture.names(), ["auth.json"])


class SetTests(ChildFixture):
    def test_the_installed_file_is_the_one_after_verify_and_the_old_one_becomes_previous(self):
        self.put("auth.json", make_auth("ok", "team", "bob@example.org"))
        running = self.read("auth.json")
        pasted = make_auth()
        code, answer = self.child("set", pasted)
        self.assertEqual(code, 0)
        self.assertEqual(answer, {"ok": True, "account": MASKED, "plan": "plus", "previous": True})
        installed = json.loads(self.read("auth.json"))
        self.assertEqual(installed["tokens"]["access_token"], ACCESS + ".refreshed")
        self.assertNotEqual(self.read("auth.json"), pasted)
        self.assertEqual(installed["last_refresh"], "2026-12-07T00:00:00Z")
        self.assertEqual(self.read("auth.json.prev"), running)
        self.assertEqual(self.names(), ["auth.json", "auth.json.prev"])

    def test_first_account_leaves_no_previous(self):
        code, answer = self.child("set", make_auth())
        self.assertEqual(answer, {"ok": True, "account": MASKED, "plan": "plus", "previous": False})
        self.assertEqual(self.names(), ["auth.json"])

    def test_an_existing_previous_survives_a_first_install(self):
        self.put("auth.json.prev", "OLD PREVIOUS")
        code, answer = self.child("set", make_auth())
        self.assertTrue(answer["previous"])
        self.assertEqual(self.read("auth.json.prev"), "OLD PREVIOUS")

    def test_bad_current_does_not_replace_the_previous_account(self):
        previous = make_auth()
        self.put("auth.json", "NOT AN ACCOUNT")
        self.put("auth.json.prev", previous)
        code, answer = self.child("set", make_auth())
        self.assertEqual(code, 0)
        self.assertTrue(answer["kept_previous"])
        self.assertEqual(self.read("auth.json.prev"), previous)

    def test_sync_failure_after_install_needs_recovery(self):
        with patch.object(codex_auth.SecretsStore, "_sync_dir", side_effect=OSError("disk")):
            code, answer = self.child("set", make_auth())
        self.assertEqual((code, answer), (0, {"ok": False, "code": "recovery_required", "check": None}))
        self.assertEqual(self.names(), ["auth.json"])

    def test_workspace_auth_errors_are_classified_without_exposing_the_message(self):
        for message, check in (
            ("workspace routing discovery unauthorized (401)", "auth"),
            ("selected workspace missing from routing discovery", "auth"),
            ("workspace routing requires a ChatGPT account id", "auth"),
            ("connection failed: PRIVATE_SENTINEL", "network"),
        ):
            with self.subTest(check=check), self.assertRaisesRegex(codex_auth.VerifyError, f"^{check}$"):
                codex_auth._account({"error": {"code": -32603, "message": message}})

    def test_failures_keep_the_running_account_and_clean_up(self):
        for mode, check in (("noaccount", "auth"), ("apikey", "auth"), ("autherr", "auth"), ("neterr", "network"),
                            ("othererr", "unsupported"), ("deleteauth", "auth"), ("crash", "unsupported"),
                            ("exit127", "cli_missing"), ("garbage", "unsupported")):
            with self.subTest(mode=mode):
                self.put("auth.json", "RUNNING")
                self.put("auth.json.prev", "PREVIOUS")
                code, answer = self.child("set", make_auth(mode))
                self.assertEqual((code, answer), (0, {"ok": False, "code": "verify_failed", "check": check}))
                self.assertEqual((self.read("auth.json"), self.read("auth.json.prev")), ("RUNNING", "PREVIOUS"))
                self.assertEqual(self.names(), ["auth.json", "auth.json.prev"])
                self.assertNotIn("CLI_TEXT_MUST_NOT_TRAVEL", self.last_output.decode())

    def test_a_silent_cli_times_out_and_is_ended(self):
        self.put("auth.json", "RUNNING")
        code, answer = self.child("set", make_auth("hang"), timeout=1.5)
        self.assertEqual((code, answer), (0, {"ok": False, "code": "verify_failed", "check": "timeout"}))
        self.assertEqual(self.names(), ["auth.json"])
        self.assertEqual(self.read("auth.json"), "RUNNING")

    def test_a_missing_cli_is_cli_missing(self):
        code, answer = self.child("set", make_auth(), command=[str(self.root / "no-such-codex"), "app-server"])
        self.assertEqual(answer, {"ok": False, "code": "verify_failed", "check": "cli_missing"})
        self.assertEqual(self.names(), [])

    def test_notifications_are_ignored_and_server_requests_are_refused(self):
        code, answer = self.child("set", make_auth("chatty", "pro"))
        self.assertEqual(answer, {"ok": True, "account": MASKED, "plan": "pro", "previous": False})

    def test_bad_format_never_reaches_the_cli(self):
        self.put("auth.json", "RUNNING")
        code, answer = self.child("set", '{"tokens": {"access_token": "x"}}', command=[str(self.root / "never")])
        self.assertEqual((code, answer), (0, {"ok": False, "code": "bad_format", "check": None}))
        self.assertEqual(self.names(), ["auth.json"])

    def test_stale_temporary_names_from_a_dead_child_are_removed(self):
        (self.home / ".verify-dead").mkdir()
        (self.home / ".verify-dead" / "auth.json").write_text("STALE", encoding="utf-8")
        self.put(".prev-dead", "STALE")
        code, answer = self.child("set", make_auth())
        self.assertTrue(answer["ok"])
        self.assertEqual(self.names(), ["auth.json"])

    def test_missing_home_is_write_failed_without_output_of_the_cause(self):
        self.home.rmdir()
        code, answer = self.child("set", make_auth())
        self.assertEqual((code, answer), (0, {"ok": False, "code": "write_failed", "check": None}))

    def test_requested_modes_are_private(self):
        modes = []
        real_open, real_mkdir = os.open, os.mkdir

        def record_open(path, flags, mode=0o777, **kw):
            if flags & os.O_CREAT:
                modes.append(("file", Path(path).name, mode))
            return real_open(path, flags, mode, **kw)

        def record_mkdir(path, mode=0o777, **kw):
            modes.append(("dir", Path(path).name[:8], mode))
            return real_mkdir(path, mode, **kw)

        self.put("auth.json", make_auth("ok", "team", "bob@example.org"))
        with patch.object(codex_auth.os, "open", record_open), patch.object(codex_auth.os, "mkdir", record_mkdir):
            self.assertTrue(self.child("set", make_auth())[1]["ok"])
        self.assertEqual([m for m in modes if m[0] == "dir"], [("dir", ".verify-", 0o700)])
        files = [m for m in modes if m[0] == "file"]
        self.assertEqual(sorted(name.split("-")[0] for _, name, _ in files), [".prev", "auth.json"])
        self.assertTrue(all(mode == 0o600 for _, _, mode in files))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE((self.home / "auth.json").stat().st_mode), 0o600)

    def test_bad_requests_get_no_answer_and_change_nothing(self):
        self.put("auth.json", "RUNNING")
        for raw in (b"", b"not json", b"[]", b'{"op": "set"}', b'{"op": "wipe", "auth": null}',
                    b'{"op": "set", "auth": null}', b'{"op": "rollback", "auth": "x"}',
                    b'{"op": "set", "auth": "x", "extra": 1}', b'{"op": "set", "op": "set", "auth": "x"}'):
            with self.subTest(raw=raw):
                code, answer = self.child("set", raw=raw)
                self.assertEqual((code, self.last_output), (2, b""))
        self.assertEqual(self.names(), ["auth.json"])
        self.assertEqual(self.read("auth.json"), "RUNNING")

    def test_the_answer_carries_no_token_email_or_path(self):
        self.child("set", make_auth())
        text = self.last_output.decode("ascii")
        for forbidden in (ACCESS, EMAIL, "refresh", str(self.home), "alice", "sentinel"):
            self.assertNotIn(forbidden, text)


class GateChildTests(ChildFixture):
    """The child holds the live session gate exclusively; failing to get it changes nothing."""

    def seed(self):
        self.put("auth.json", make_auth("ok", "team", "cur@example.com"))
        self.put("auth.json.prev", make_auth("ok", "plus", "old@example.com"))
        return (self.read("auth.json"), self.read("auth.json.prev"))

    def test_a_busy_gate_answers_code_repro_busy_without_starting_the_cli_or_touching_a_file(self):
        for op in ("set", "rollback"):
            with self.subTest(op=op):
                before = self.seed()
                code, answer = self.child(op, make_auth() if op == "set" else None, gate=lambda *a, **k: None,
                                          command=[str(self.root / "never")])
                self.assertEqual((code, answer), (0, {"ok": False, "code": "code_repro_busy", "check": None}))
                self.assertEqual((self.read("auth.json"), self.read("auth.json.prev")), before)
                self.assertEqual(self.names(), ["auth.json", "auth.json.prev"])

    def test_a_gate_failure_is_write_failed_and_never_the_exit_code_that_means_recovery_required(self):
        for failure in (GateError("lock_unavailable"), GateError("lock_invalid"), GateError("unsupported_platform"),
                        OSError("flock"), PermissionError("open")):
            for op in ("set", "rollback"):
                with self.subTest(failure=repr(failure), op=op):
                    before = self.seed()

                    def broken(home, *, exclusive, wait_s, failure=failure):
                        raise failure

                    code, answer = self.child(op, make_auth() if op == "set" else None, gate=broken,
                                              command=[str(self.root / "never")])
                    self.assertEqual((code, answer), (0, {"ok": False, "code": "write_failed", "check": None}))
                    self.assertEqual((self.read("auth.json"), self.read("auth.json.prev")), before)
                    self.assertEqual(self.names(), ["auth.json", "auth.json.prev"])

    def test_the_gate_is_taken_exclusively_on_the_live_home_with_the_documented_wait(self):
        calls = []

        def gate(home, *, exclusive, wait_s):
            calls.append((home, exclusive, wait_s))
            return free_gate(home, exclusive=exclusive, wait_s=wait_s)

        self.child("set", make_auth(), gate=gate)
        self.assertEqual(calls, [(os.fspath(self.home), True, codex_auth.AUTH_GATE_WAIT_S)])
        self.assertEqual(codex_auth.AUTH_GATE_WAIT_S, 10)

    def test_the_gate_is_held_through_verify_and_install_and_released_afterwards(self):
        fd = os.open(os.devnull, os.O_RDONLY)
        self.addCleanup(lambda: self.closed(fd) or os.close(fd))
        seen = []

        def open_now():
            try:
                os.fstat(fd)
                return True
            except OSError:
                return False

        real_verify, real_sync = codex_auth.verify_auth, codex_auth.SecretsStore._sync_dir

        def verify(*args, **kwargs):
            seen.append(("verify", open_now()))
            return real_verify(*args, **kwargs)

        def sync(home):
            seen.append(("install", open_now()))
            return real_sync(home)

        with patch.object(codex_auth, "verify_auth", verify), \
                patch.object(codex_auth.SecretsStore, "_sync_dir", staticmethod(sync)):
            code, answer = self.child("set", make_auth(), gate=lambda home, *, exclusive, wait_s: fd)
        self.assertEqual((code, answer["ok"]), (0, True))
        self.assertEqual(seen, [("verify", True), ("install", True)])
        self.assertFalse(open_now())

    @staticmethod
    def closed(fd):
        try:
            os.fstat(fd)
        except OSError:
            return True
        return False

    def test_the_gate_is_released_when_the_work_fails(self):
        fd = os.open(os.devnull, os.O_RDONLY)
        self.addCleanup(lambda: self.closed(fd) or os.close(fd))
        self.child("set", make_auth("autherr"), gate=lambda home, *, exclusive, wait_s: fd)
        self.assertTrue(self.closed(fd))

    def test_the_wait_for_the_gate_comes_out_of_the_verification_budget(self):
        now = [100.0]
        budgets = []

        def gate(home, *, exclusive, wait_s):
            now[0] += 7.5  # the child waited 7.5 s for the live sessions to end
            return free_gate(home, exclusive=exclusive, wait_s=wait_s)

        def verify(directory, command, *, timeout, clock):
            budgets.append(timeout)
            return None, None

        with patch.object(codex_auth, "verify_auth", verify):
            code, answer = self.child("set", make_auth(), gate=gate, timeout=30, clock=lambda: now[0])
        self.assertEqual((code, answer["ok"]), (0, True))
        self.assertEqual(budgets, [22.5])

    def test_no_wait_leaves_the_whole_budget(self):
        budgets = []
        with patch.object(codex_auth, "verify_auth", lambda d, c, *, timeout, clock: budgets.append(timeout) or (None, None)):
            self.child("set", make_auth(), timeout=30, clock=lambda: 5.0)
        self.assertEqual(budgets, [30.0])


class RollbackTests(ChildFixture):
    def test_without_a_previous_account(self):
        self.put("auth.json", "RUNNING")
        code, answer = self.child("rollback")
        self.assertEqual((code, answer), (0, {"ok": False, "code": "no_previous", "check": None}))
        self.assertEqual(self.names(), ["auth.json"])

    def test_a_previous_that_no_longer_verifies_keeps_the_current_one(self):
        for mode, check in (("autherr", "auth"), ("noaccount", "auth"), ("neterr", "network")):
            with self.subTest(mode=mode):
                self.put("auth.json", make_auth("ok", "plus", "cur@example.com"))
                self.put("auth.json.prev", make_auth(mode))
                current, previous = self.read("auth.json"), self.read("auth.json.prev")
                code, answer = self.child("rollback")
                self.assertEqual((code, answer), (0, {"ok": False, "code": "previous_invalid", "check": check}))
                self.assertEqual((self.read("auth.json"), self.read("auth.json.prev")), (current, previous))
                self.assertEqual(self.names(), ["auth.json", "auth.json.prev"])

    def test_a_malformed_previous_is_invalid_without_starting_the_cli(self):
        self.put("auth.json", "RUNNING")
        for text in ("garbage", '{"tokens": {}}', ""):
            self.put("auth.json.prev", text)
            code, answer = self.child("rollback", command=[str(self.root / "never")])
            self.assertEqual((code, answer), (0, {"ok": False, "code": "previous_invalid", "check": None}))
        (self.home / "auth.json.prev").write_bytes(b"\xff\xfe")
        self.assertEqual(self.child("rollback", command=[str(self.root / "never")])[1]["code"], "previous_invalid")
        self.assertEqual(self.read("auth.json"), "RUNNING")

    def test_swap_installs_the_verified_previous_and_keeps_the_current_as_previous(self):
        current = make_auth("ok", "team", "cur@example.com")
        self.put("auth.json", current)
        self.put("auth.json.prev", make_auth("ok", "plus", EMAIL))
        code, answer = self.child("rollback")
        self.assertEqual(answer, {"ok": True, "account": MASKED, "plan": "plus", "previous": True})
        self.assertEqual(json.loads(self.read("auth.json"))["tokens"]["access_token"], ACCESS + ".refreshed")
        self.assertEqual(self.read("auth.json.prev"), current)
        self.assertEqual(self.names(), ["auth.json", "auth.json.prev"])
        # And back again.
        code, answer = self.child("rollback")
        self.assertEqual(answer["account"], "c***@example.com")
        self.assertEqual(answer["plan"], "team")


class ParseAnswerTests(unittest.TestCase):
    def test_code_repro_busy_is_a_fixed_failure_without_a_check(self):
        self.assertIn("code_repro_busy", codex_auth._FAILURES)
        raw = b'{"ok":false,"code":"code_repro_busy","check":null}'
        self.assertEqual(codex_auth.parse_answer(raw), codex_auth.CodexResult("code_repro_busy"))
        self.assertEqual(codex_auth.parse_answer(b'{"ok":false,"code":"code_repro_busy","check":"x"}').code,
                         "recovery_required")

    def test_only_the_exact_shapes_are_read(self):
        ok = {"ok": True, "account": MASKED, "plan": "plus", "previous": True}
        self.assertEqual(codex_auth.parse_answer(json.dumps(ok).encode()),
                         codex_auth.CodexResult("ok", None, MASKED, "plus", True))
        self.assertEqual(codex_auth.parse_answer(json.dumps({**ok, "account": None, "plan": None}).encode()).account,
                         None)
        failed = {"ok": False, "code": "verify_failed", "check": "timeout"}
        self.assertEqual(codex_auth.parse_answer(json.dumps(failed).encode()),
                         codex_auth.CodexResult("verify_failed", "timeout"))
        uncertain = codex_auth.CodexResult("recovery_required")
        for bad in (b"", b"x", b"[]", b"\xff", json.dumps({**ok, "extra": 1}).encode(),
                    json.dumps({**ok, "account": EMAIL}).encode(), json.dumps({**ok, "account": "a***@"}).encode(),
                    json.dumps({**ok, "plan": "has space"}).encode(), json.dumps({**ok, "previous": 1}).encode(),
                    json.dumps({"ok": False, "code": "weird", "check": None}).encode(),
                    json.dumps({"ok": False, "code": "verify_failed", "check": "dns"}).encode(),
                    json.dumps({"ok": False, "code": "verify_failed"}).encode(),
                    json.dumps({"ok": "yes", "code": "bad_format", "check": None}).encode(),
                    b'{"ok": true, "ok": false}', None):
            with self.subTest(bad=bad):
                self.assertEqual(codex_auth.parse_answer(bad), uncertain)

    def test_run_child_sends_the_token_only_on_stdin_of_a_minimal_child(self):
        process = Mock()
        process.communicate.return_value = (b'{"ok":false,"code":"bad_format","check":null}', None)
        process.returncode = 0
        with patch.object(codex_auth.subprocess, "Popen", return_value=process) as popen:
            out = codex_auth.run_child(b"PAYLOAD_WITH_TOKEN")
        self.assertEqual(out, b'{"ok":false,"code":"bad_format","check":null}')
        argv = popen.call_args.args[0]
        self.assertEqual(argv[1:], ["-I", "-B", "-m", "tg_triage.codex_auth"])
        self.assertEqual(popen.call_args.kwargs["env"], {"LANG": "C.UTF-8"})
        self.assertEqual(popen.call_args.kwargs["cwd"], "/")
        self.assertNotIn("PAYLOAD_WITH_TOKEN", repr(popen.call_args))
        process.communicate.assert_called_once_with(b"PAYLOAD_WITH_TOKEN", timeout=codex_auth._CHILD_WAIT)
        process.returncode = 2
        with patch.object(codex_auth.subprocess, "Popen", return_value=process), self.assertRaises(OSError):
            codex_auth.run_child(b"x")


class StateTests(ChildFixture):
    def setUp(self):
        super().setUp()
        self.state_dir = self.root / "state"
        self.state_dir.mkdir()
        self.state = codex_auth.CodexState(self.state_dir)
        self.codex = codex_auth.CodexAuth(self.state, runner=self.runner(), clock=lambda: NOW)

    def test_nothing_configured(self):
        self.assertEqual(self.codex.status(), {"configured": False, "account": None, "plan": None,
                                               "verified_at": None, "previous_available": False})
        self.assertEqual(self.codex.previous_info(), {"available": False, "updated_at": None, "ref": None})

    def test_set_then_set_then_rollback_track_account_plan_time_and_previous(self):
        first = self.codex.install("set", make_auth("ok", "team", "bob@example.org"))
        self.assertEqual(first.code, "ok")
        self.assertEqual(self.codex.status(), {"configured": True, "account": "b***@example.org", "plan": "team",
                                               "verified_at": STAMP, "previous_available": False})
        self.assertEqual(self.codex.install("set", make_auth()).code, "ok")
        self.assertEqual(self.codex.status(), {"configured": True, "account": MASKED, "plan": "plus",
                                               "verified_at": STAMP, "previous_available": True})
        info = self.codex.previous_info()
        self.assertEqual((info["available"], info["updated_at"]), (True, "2026-12-07T10:30:05+00:00"))
        self.assertRegex(info["ref"], r"^[0-9a-f]{64}$")
        self.assertEqual(self.codex.install("rollback", None).code, "ok")
        status = self.codex.status()
        self.assertEqual((status["account"], status["plan"], status["previous_available"]),
                         ("b***@example.org", "team", True))
        self.assertNotEqual(self.codex.previous_info()["ref"], info["ref"])

    def test_a_failure_changes_neither_files_nor_metadata(self):
        self.codex.install("set", make_auth())
        before = (self.state.path.read_bytes(), self.read("auth.json"))
        for op, auth, code in (("set", make_auth("autherr"), "verify_failed"), ("rollback", None, "no_previous")):
            result = self.codex.install(op, auth)
            self.assertEqual(result.code, code)
        self.assertEqual((self.state.path.read_bytes(), self.read("auth.json")), before)

    def test_a_runner_that_fails_is_write_failed_and_changes_nothing(self):
        def broken(payload):
            raise OSError("PRIVATE_SENTINEL")

        codex = codex_auth.CodexAuth(self.state, runner=broken, clock=lambda: NOW)
        self.assertEqual(codex.install("set", make_auth()).code, "write_failed")
        self.assertFalse(self.state.path.exists())
        garbage = codex_auth.CodexAuth(self.state, runner=lambda payload: b"nonsense", clock=lambda: NOW)
        self.assertEqual(garbage.install("set", make_auth()).code, "recovery_required")

    def test_metadata_holds_no_token_and_no_full_email(self):
        self.codex.install("set", make_auth("ok", "team", "bob.sentinel@example.org"))
        self.codex.install("set", make_auth())
        text = self.state.path.read_text(encoding="ascii")
        for forbidden in (ACCESS, EMAIL, "bob.sentinel", "refresh", "rt:", "eyJ"):
            self.assertNotIn(forbidden, text)
        self.assertEqual(sorted(json.loads(text)), ["current", "previous", "ref", "v"])

    def test_corrupt_or_foreign_metadata_reads_as_not_configured(self):
        for text in ("", "nonsense", "[]", '{"v": 2, "current": null, "previous": null, "ref": null}',
                     json.dumps({"v": 1, "current": {"account": EMAIL, "plan": "plus", "verified_at": STAMP},
                                 "previous": None, "ref": None}),
                     json.dumps({"v": 1, "current": None, "previous": {"account": None, "plan": None,
                                                                       "verified_at": STAMP}, "ref": None})):
            with self.subTest(text=text[:30]):
                self.state.path.write_text(text, encoding="ascii")
                self.assertFalse(self.codex.status()["configured"])
                self.assertFalse(self.codex.previous_info()["available"])

    def test_read_status_never_raises(self):
        self.assertEqual(codex_auth.read_status(self.root / "missing"),
                         {"configured": False, "account": None, "plan": None, "verified_at": None,
                          "previous_available": False})
        self.codex.install("set", make_auth())
        self.assertEqual(codex_auth.read_status(self.state_dir)["account"], MASKED)

    def test_bad_current_preserves_previous_metadata_and_ref(self):
        self.codex.install("set", make_auth())
        self.codex.install("set", make_auth("ok", "team", "bob@example.org"))
        previous = self.codex.previous_info()
        self.put("auth.json", "NOT AN ACCOUNT")
        self.assertEqual(self.codex.install("set", make_auth()).code, "ok")
        self.assertEqual(self.codex.previous_info(), previous)

    def test_metadata_write_failure_requires_recovery(self):
        with patch.object(self.state, "save", side_effect=OSError("disk")), self.assertLogs(codex_auth.LOG, "WARNING"):
            result = self.codex.install("set", make_auth())
        self.assertEqual(result.code, "recovery_required")
        self.assertEqual(json.loads(self.read("auth.json"))["tokens"]["access_token"], ACCESS + ".refreshed")


class FakeStore:
    def __init__(self, error=None):
        self.error, self.lines = error, []

    def audit(self, fd, **entry):
        if self.error is not None:
            raise self.error
        self.lines.append(entry)


class RotateCodexTests(unittest.TestCase):
    def codex(self, result):
        codex = Mock()
        codex.install.return_value = result
        return codex

    def run_it(self, result, action="set", value="VALUE", store=None):
        store = FakeStore() if store is None else store
        progress = Mock()
        codex = self.codex(result)
        outcome = rotate.rotate_codex(store, 7, codex, action=action, actor=ACTOR, value=value, progress=progress,
                                      event_id="3ac5b60e-86df-4092-b014-261904a16000")
        return outcome, store, codex, progress

    def test_success_is_saved_next_start_with_verified_check_and_one_audit_line(self):
        outcome, store, codex, progress = self.run_it(codex_auth.CodexResult("ok", None, MASKED, "plus", False),
                                                      value=make_auth())
        self.assertEqual((outcome.code, outcome.stored, outcome.check, outcome.pid),
                         ("saved_next_start", True, "verified", None))
        self.assertEqual(outcome.result(), {"code": "saved_next_start", "unit_pid": None, "effective": "next_start"})
        self.assertEqual(store.lines, [{
            "action": "set", "name": "codex-auth", "actor": ACTOR, "source": "ui",
            "restart_result": "not_requested", "error_type": None,
            "event_id": "3ac5b60e-86df-4092-b014-261904a16000", "outcome": "saved_next_start"}])
        phases = [call.args[0] for call in progress.call_args_list]
        self.assertEqual(phases, ["validating", "verifying", "saving", "finalizing"])
        self.assertTrue(progress.call_args_list[1].kwargs["may_have_changed"])
        codex.install.assert_called_once_with("set", make_auth())

    def test_bad_format_is_decided_before_any_child(self):
        outcome, store, codex, _ = self.run_it(codex_auth.CodexResult("ok"), value='{"tokens": 1}')
        self.assertEqual((outcome.code, outcome.error_type, outcome.stored), ("bad_format", "bad_format", False))
        codex.install.assert_not_called()
        self.assertEqual(store.lines[0]["outcome"], "bad_format")

    def test_each_child_failure_has_its_fixed_code(self):
        cases = (
            (codex_auth.CodexResult("verify_failed", "network"), "set", ("verify_failed", "network")),
            (codex_auth.CodexResult("verify_failed", None), "set", ("verify_failed", "failed")),
            (codex_auth.CodexResult("bad_format"), "set", ("bad_format", None)),
            (codex_auth.CodexResult("no_previous"), "rollback", ("no_previous", None)),
            (codex_auth.CodexResult("previous_invalid", "auth"), "rollback", ("previous_invalid", "auth")),
            (codex_auth.CodexResult("write_failed"), "set", ("write_failed_rolled_back", None)),
            (codex_auth.CodexResult("recovery_required"), "set", ("recovery_required", None)),
            (codex_auth.CodexResult("code_repro_busy"), "set", ("code_repro_busy", None)),
            (codex_auth.CodexResult("code_repro_busy"), "rollback", ("code_repro_busy", None)),
        )
        for result, action, expected in cases:
            with self.subTest(code=result.code):
                outcome, store, _, _ = self.run_it(result, action, make_auth() if action == "set" else None)
                self.assertEqual((outcome.code, outcome.check), expected)
                self.assertFalse(outcome.stored)
                self.assertEqual(store.lines[0]["outcome"], expected[0])
                self.assertEqual(store.lines[0]["action"], action)

    def test_a_lost_audit_line_is_never_green(self):
        ok = codex_auth.CodexResult("ok", None, MASKED, "plus", False)
        outcome, *_ = self.run_it(ok, value=make_auth(), store=FakeStore(secrets_store.AuditError(uncertain=False)))
        self.assertEqual((outcome.code, outcome.audit_failed, outcome.stored), ("saved_next_start", True, True))
        outcome, *_ = self.run_it(ok, value=make_auth(), store=FakeStore(secrets_store.AuditError(uncertain=True)))
        self.assertEqual((outcome.code, outcome.audit_failed), ("recovery_required", True))

    def test_failing_to_persist_the_write_boundary_changes_nothing(self):
        store, codex = FakeStore(), self.codex(codex_auth.CodexResult("ok"))

        def progress(phase, **kw):
            if kw.get("may_have_changed"):
                raise OSError("cannot persist")

        outcome = rotate.rotate_codex(store, 7, codex, action="set", actor=ACTOR, value=make_auth(), progress=progress)
        self.assertEqual(outcome.code, "write_failed_rolled_back")
        codex.install.assert_not_called()


class StoreContractTests(SecretFixture):
    def test_catalog_entry_and_required_only_for_app_server(self):
        self.assertEqual(secrets_store.CATALOG["codex-auth"], "Tài khoản Codex (App Server)")
        self.assertEqual(secrets_store.CODEX_NAME, "codex-auth")
        self.assertNotIn("codex-auth", secrets_store.LEGACY_ENV.values())
        self.assertNotIn("codex-auth", secrets_store.LEGACY_TOML.values())
        base = dict(proxy=False, hosted=False, router_live=False, admin=True)
        for mode in ("dry-run", "live"):
            self.assertNotIn("codex-auth", secrets_store.required_names(mode, **base))
            self.assertNotIn("codex-auth", secrets_store.required_names(mode, **base, app_server=False))
            self.assertIn("codex-auth", secrets_store.required_names(mode, **base, app_server=True))

    def rows(self, **kw):
        required = secrets_store.required_names("dry-run", proxy=False, hosted=False, router_live=False,
                                                admin=False, app_server=True)
        return {row["name"]: row for row in self.store.status(required, metadata_only=True, **kw)}

    def test_status_row_comes_from_metadata_not_from_a_file(self):
        self.assertFalse((self.directory / "codex-auth").exists())
        row = self.rows(codex={"configured": True, "account": MASKED, "plan": "plus", "verified_at": STAMP,
                               "previous_available": False})["codex-auth"]
        self.assertEqual((row["state"], row["status"], row["required"], row["updated_at"], row["updated_by"]),
                         ("ok", "OK", True, STAMP, None))
        self.assertEqual(row["description"], "Tài khoản Codex (App Server)")
        self.assertIsNone(row["command"])
        for blank in (self.rows(codex={"configured": False, "account": None, "plan": None, "verified_at": None,
                                       "previous_available": False}), self.rows()):
            self.assertEqual((blank["codex-auth"]["state"], blank["codex-auth"]["required"]), ("missing", True))
        self.assertEqual(set(self.rows()), set(secrets_store.CATALOG) - {secrets_store.CODEX_MODEL_NAME})
        self.assertFalse((self.directory / "codex-auth").exists())
        self.assertNotIn(MASKED, json.dumps(self.rows(codex={"configured": False})))

    def test_fixture_never_falls_back_to_host_codex_state(self):
        self.assertNotEqual(codex_auth.read_status.__defaults__[0], codex_auth.DEFAULT_STATE)
        self.assertEqual(codex_auth.read_status.__defaults__[0], self.codex_state_dir)
        self.assertEqual(self.rows()["codex-auth"]["state"], "missing")

    def test_no_file_operation_can_reach_codex_auth(self):
        with self.assertRaises(secrets_store.SecretError):
            secrets_store.format_value("codex-auth", make_auth(), "scope")
        with self.assertRaises(secrets_store.SecretError):
            self.store.read("codex-auth")
        with self.assertRaises(secrets_store.SecretError):
            self.store.path("codex-auth")
        with self.assertRaises(secrets_store.SecretError):
            self.store.rollback("codex-auth", actor="x")
        for action in ("set", "rollback", "verify"):
            with self.subTest(action=action), self.assertRaises(SystemExit) as error:
                self.invoke("secrets", action, "codex-auth")
            self.assertEqual(error.exception.code, 2)
        self.assertFalse(self.audit.exists())
        self.assertFalse((self.directory / "codex-auth").exists())
        self.assertFalse((self.directory / ".prev" / "codex-auth").exists())

    def test_audit_history_accepts_the_name(self):
        entry = {"name": "codex-auth", "actor": ACTOR, "ts": "2026-12-07T10:00:00+00:00", "action": "set",
                 "source": "ui", "restart_result": "previous_invalid", "outcome": "previous_invalid",
                 "event_id": str(uuid4())}
        self.assertEqual(secrets_store.audit_metadata(json.dumps(entry).encode())["name"], "codex-auth")


class IpcContractTests(unittest.TestCase):
    def args(self, **changes):
        base = {"id": str(uuid4()), "name": "codex-auth", "actor": ACTOR, "value": make_auth(),
                "expires_at": None, "verify": True, "restart": False, "bot_ref": None, "model_ref": None}
        return {**base, **changes}

    def test_name_codes_and_checks_are_part_of_the_wire_contract(self):
        self.assertIn("codex-auth", wire.WRITE_NAMES)
        self.assertIn("previous_invalid", wire.OUTCOMES)
        for code in ("saved_next_start", "bad_format", "verify_failed", "write_failed_rolled_back", "no_previous",
                     "code_repro_busy"):
            self.assertIn(code, wire.OUTCOMES)
        self.assertEqual(wire.CODEX_CHECKS, ("auth", "network", "timeout", "unsupported", "cli_missing"))
        for check in wire.CODEX_CHECKS:
            self.assertIn(check, wire.CHECKS)

    def test_restart_and_expiry_are_refused_for_codex_auth(self):
        wire.validate_args("set", self.args())
        wire.validate_args("set", self.args(verify=False))
        for changes in ({"restart": True, "bot_ref": "a" * 32}, {"restart": True}, {"expires_at": "2027-01-01"},
                        {"model_ref": "a" * 32}, {"bot_ref": "a" * 32}):
            with self.subTest(changes=changes), self.assertRaisesRegex(wire.RemoteError, "^bad_request$"):
                wire.validate_args("set", self.args(**changes))
        rollback = {"id": str(uuid4()), "name": "codex-auth", "actor": ACTOR, "restart": False, "bot_ref": None,
                    "prev_ref": "a" * 64}
        wire.validate_args("rollback", rollback)
        with self.assertRaisesRegex(wire.RemoteError, "^bad_request$"):
            wire.validate_args("rollback", {**rollback, "restart": True, "bot_ref": "a" * 32})

    def test_value_limit_is_64_kib_for_codex_auth_only(self):
        self.assertEqual((wire.MAX_CODEX_VALUE, wire.MAX_VALUE, wire.MAX_FRAME), (65536, 4096, 16384))
        self.assertEqual((wire.value_limit("codex-auth"), wire.value_limit("gh-token")), (65536, 4096))
        self.assertEqual((wire.frame_limit("codex-auth"), wire.frame_limit("model-key.json")),
                         (wire.MAX_CODEX_FRAME, 16384))
        wire.validate_args("set", self.args(value="x" * 65536))
        for value in ("x" * 65537, "", "\ud800", "é" * 32769):
            with self.assertRaisesRegex(wire.RemoteError, "^bad_format$"):
                wire.validate_args("set", self.args(value=value))
        wire.validate_args("set", self.args(name="gh-token", value="x" * 4096))
        with self.assertRaisesRegex(wire.RemoteError, "^bad_format$"):
            wire.validate_args("set", self.args(name="gh-token", value="x" * 4097))

    def test_a_worst_case_escaped_auth_json_fits_one_frame(self):
        value = '"' * wire.MAX_CODEX_VALUE
        request = {"v": 1, "op": "set", "args": self.args(value=value)}
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        sender = threading.Thread(target=wire.send_frame, args=(left, request, wire.time.monotonic() + 10,
                                                                wire.frame_limit("codex-auth")))
        sender.start()
        frame = wire.read_frame(right, wire.time.monotonic() + 10, wire.MAX_CODEX_FRAME)
        sender.join(10)
        self.assertEqual(frame["args"]["value"], value)
        op, args = wire.decode_request(frame)
        self.assertEqual((op, args["name"]), ("set", "codex-auth"))

    def test_only_codex_auth_may_use_a_frame_above_the_old_limit(self):
        conn = Mock()
        conn.recv.side_effect = [wire.struct.pack("!I", wire.MAX_FRAME + 1)]
        with self.assertRaisesRegex(wire.RemoteError, "^bad_request$"):
            wire.read_frame(conn, wire.time.monotonic() + 2)  # the default limit is unchanged
        with self.assertRaises(wire.RemoteError):
            wire.send_frame(Mock(), {"x": "y" * wire.MAX_FRAME}, wire.time.monotonic() + 2)
        with patch.object(wire, "MAX_FRAME", 100):  # a non-codex request cannot ride the larger limit
            frame = {"v": 1, "op": "set", "args": self.args(name="gh-token", value="x" * 50)}
            with self.assertRaisesRegex(wire.RemoteError, "^bad_request$"):
                wire.decode_request(frame)
            wire.decode_request({"v": 1, "op": "set", "args": self.args(value="x" * 50)})


class DaemonCodexTests(SecretFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(codex_auth, "harden_process"))
        script = self.root / "fake_codex.py"
        script.write_text(FAKE_CLI, encoding="utf-8")
        self.command = [sys.executable, str(script)]
        self.home = self.root / "codex-home"
        self.home.mkdir()
        self.state = self.root / "jobs"
        self.state.mkdir(mode=0o700)
        self.jobs = secretd.Jobs(self.state, clock=lambda: 1_797_324_800)
        # The unit query of the pre-admission: an empty list means no App Server session is active.
        self.runner, self.validate, self.restart = Mock(return_value=""), Mock(), Mock()
        self.gate = free_gate
        self.metadata = codex_auth.CodexState(self.state)
        self.codex = codex_auth.CodexAuth(self.metadata, runner=self.child_runner, clock=lambda: NOW)
        self.daemon = self.new_daemon(self.codex)
        self.addCleanup(self.join)

    def child_runner(self, payload):
        out = io.BytesIO()
        code = codex_auth.child_main(io.BytesIO(payload), out, home=self.home, command=self.command,
                                     identity=(1234, 4321), calls=Calls(), timeout=30, guard=False,
                                     gate=self.gate)
        if code != 0:
            raise OSError()
        return out.getvalue()

    def new_daemon(self, codex):
        def setup():
            env = {"TG_TRIAGE_MODE": "live", "GH_REPO": "sandbox/triage"}
            config, _ = load_secrets_setup(self.config, environ=env)
            return config, env

        return secretd.SecretDaemon(self.store, self.jobs, setup, self.validate, verify=Mock(),
                                    unit_run=self.runner, restart=self.restart, codex=codex)

    def join(self):
        worker = self.daemon.worker
        if worker is not None:
            worker.join(10)
            self.assertFalse(worker.is_alive(), "credential worker did not terminate")

    def form(self, **changes):
        return {"id": str(uuid4()), "name": "codex-auth", "actor": ACTOR, "value": make_auth(),
                "expires_at": None, "verify": True, "restart": False, "bot_ref": None, "model_ref": None, **changes}

    def run_job(self, form, action="set"):
        ack = self.daemon.handle(action, form)
        self.assertEqual(ack["job"]["phase"], "queued")
        self.join()
        return self.daemon.handle("job_status", {"id": form["id"]})["job"]

    def rollback_form(self, **changes):
        ref = self.daemon.handle("status", {})["previous"]["codex-auth"]["ref"]
        return {"id": str(uuid4()), "name": "codex-auth", "actor": ACTOR, "restart": False, "bot_ref": None,
                "prev_ref": ref, **changes}

    def audit_text(self):
        return self.audit.read_text(encoding="utf-8") if self.audit.exists() else ""

    def assert_no_secrets(self, *places):
        state = self.metadata.path.read_text(encoding="ascii") if self.metadata.path.exists() else ""
        text = "\n".join(str(place) for place in places) + self.audit_text() + state
        for forbidden in (ACCESS, EMAIL, "alice.sentinel", "bob.sentinel", "rt:ok", "CLI_TEXT_MUST_NOT_TRAVEL"):
            self.assertNotIn(forbidden, text)

    def test_status_carries_the_codex_block_even_when_nothing_is_configured(self):
        data = self.daemon.handle("status", {})
        self.assertEqual(data["codex"], {"configured": False, "account": None, "plan": None, "verified_at": None,
                                         "previous_available": False})
        self.assertEqual(data["previous"]["codex-auth"], {"available": False, "updated_at": None, "ref": None})
        self.assertEqual(data["codex"]["previous_available"], data["previous"]["codex-auth"]["available"])
        self.assertEqual(set(data["codex"]), {"configured", "account", "plan", "verified_at", "previous_available"})
        bare = self.new_daemon(None).handle("status", {})
        self.assertEqual(bare["codex"]["configured"], False)
        with self.assertRaisesRegex(wire.RemoteError, "^write_not_ready$"):
            self.new_daemon(None).handle("set", self.form())

    def test_set_saves_for_the_next_connection_and_never_restarts_the_bot(self):
        job = self.run_job(self.form())
        self.assertEqual(job["result"], {"code": "saved_next_start", "unit_pid": None, "effective": "next_start"})
        self.assertEqual((job["name"], job["action"], job["check"], job["stored"], job["phase"]),
                         ("codex-auth", "set", "verified", True, "done"))
        self.restart.assert_not_called()
        self.validate.assert_not_called()
        self.runner.assert_called_once_with(list(rotate._ACTIVE_CODEX_APP_UNITS))  # only the pre-admission query
        status = self.daemon.handle("status", {})
        self.assertEqual(status["codex"], {"configured": True, "account": MASKED, "plan": "plus",
                                           "verified_at": STAMP, "previous_available": False})
        self.assertEqual(json.loads((self.home / "auth.json").read_text())["tokens"]["access_token"],
                         ACCESS + ".refreshed")
        self.assertFalse((self.directory / "codex-auth").exists())
        self.assertEqual(self.daemon.handle("history", {})["entries"][0]["name"], "codex-auth")
        self.assert_no_secrets(job, status)

    def test_restart_true_is_a_bad_request_and_nothing_is_admitted(self):
        for form in (self.form(restart=True, bot_ref="a" * 32), self.form(restart=True)):
            with self.assertRaisesRegex(wire.RemoteError, "^bad_request$"):
                self.daemon.handle("set", form)
        with self.assertRaisesRegex(wire.RemoteError, "^bad_request$"):
            self.daemon.handle("rollback", {**self.rollback_form(), "restart": True, "bot_ref": "a" * 32})
        self.assertIsNone(self.daemon.jobs.unfinished())
        self.assertEqual(self.audit_text(), "")
        self.assertFalse(self.metadata.path.exists())

    def test_bad_format_is_a_job_result_and_is_not_echoed(self):
        bad = json.dumps({"tokens": {"access_token": ACCESS}})
        job = self.run_job(self.form(value=bad))
        self.assertEqual(job["result"]["code"], "bad_format")
        self.assertFalse((self.home / "auth.json").exists())
        self.assert_no_secrets(job)
        self.assertIn('"outcome": "bad_format"', self.audit_text())

    def test_verify_failures_report_a_fixed_check_and_keep_the_account(self):
        self.run_job(self.form())
        before = ((self.home / "auth.json").read_bytes(), self.metadata.path.read_bytes())
        for mode, check in (("autherr", "auth"), ("neterr", "network"), ("noaccount", "auth"), ("exit127", "cli_missing")):
            with self.subTest(mode=mode):
                job = self.run_job(self.form(value=make_auth(mode)))
                self.assertEqual(job["result"], {"code": "verify_failed", "unit_pid": None, "effective": None})
                self.assertEqual((job["check"], job["stored"]), (check, False))
                self.assertEqual(((self.home / "auth.json").read_bytes(), self.metadata.path.read_bytes()), before)
                self.assert_no_secrets(job)
        self.assertEqual(self.audit_text().count('"outcome": "verify_failed"'), 4)

    def test_a_gate_that_is_busy_or_broken_finishes_clean_for_set_and_rollback(self):
        self.run_job(self.form(value=make_auth("ok", "team", "bob.sentinel@example.org")))
        self.run_job(self.form())
        cases = (("code_repro_busy", "code_repro_busy", lambda home, *, exclusive, wait_s: None),
                 ("write_failed_rolled_back", "write_failed_rolled_back", self.broken_gate))
        for action in ("set", "rollback"):
            for result, outcome, gate in cases:
                with self.subTest(action=action, result=result):
                    self.gate = gate
                    before = ((self.home / "auth.json").read_bytes(), (self.home / "auth.json.prev").read_bytes(),
                              self.metadata.path.read_bytes())
                    audit_lines = len(self.audit_text().splitlines())
                    form = self.form() if action == "set" else self.rollback_form()
                    job = self.run_job(form, action)
                    self.assertEqual(job["result"], {"code": result, "unit_pid": None, "effective": None})
                    self.assertFalse(job["stored"])
                    self.assertEqual(self.daemon.jobs.row(form["id"])["recovery"], 0)
                    self.assertFalse(self.daemon.jobs.latched())
                    audit = [json.loads(line) for line in self.audit_text().splitlines()]
                    self.assertEqual(len(audit), audit_lines + 1)
                    self.assertEqual(audit[-1]["outcome"], outcome)
                    self.assertEqual(((self.home / "auth.json").read_bytes(), (self.home / "auth.json.prev").read_bytes(),
                                      self.metadata.path.read_bytes()), before)
                    self.assert_no_secrets(job)

    @staticmethod
    def broken_gate(home, *, exclusive, wait_s):
        raise GateError("lock_invalid")

    def test_an_active_app_server_session_refuses_codex_auth_before_any_job_exists(self):
        self.run_job(self.form(value=make_auth("ok", "team", "bob.sentinel@example.org")))
        self.run_job(self.form())
        for action, form in (("set", None), ("rollback", None)):
            with self.subTest(action=action):
                self.runner.return_value = "tg-triage-codex-app@1-2.service loaded active running Codex App Server\n"
                form = self.form() if action == "set" else self.rollback_form()
                before = ((self.home / "auth.json").read_bytes(), self.audit_text())
                with patch.object(self.store, "writer", wraps=self.store.writer) as writer:
                    with self.assertRaisesRegex(wire.RemoteError, "^code_repro_busy$"):
                        self.daemon.handle(action, form)
                    writer.assert_not_called()
                self.assertIsNone(self.daemon.jobs.row(form["id"]))
                self.assertEqual(((self.home / "auth.json").read_bytes(), self.audit_text()), before)

    def test_an_unreadable_unit_query_also_refuses_codex_auth(self):
        for failure in (OSError("private"), TimeoutError()):
            with self.subTest(failure=type(failure).__name__):
                self.runner.side_effect = failure
                form = self.form()
                with self.assertRaisesRegex(wire.RemoteError, "^code_repro_busy$"):
                    self.daemon.handle("set", form)
                self.assertIsNone(self.daemon.jobs.row(form["id"]))

    def test_child_that_cannot_be_started_is_write_failed(self):
        def broken(payload):
            raise OSError("PRIVATE_SENTINEL")

        daemon = self.new_daemon(codex_auth.CodexAuth(self.metadata, runner=broken, clock=lambda: NOW))
        self.daemon = daemon
        job = self.run_job(self.form())
        self.assertEqual(job["result"]["code"], "write_failed_rolled_back")
        self.assertNotIn("PRIVATE_SENTINEL", json.dumps(job) + self.audit_text())

    def test_rollback_swaps_and_the_error_codes_are_fixed(self):
        with self.assertRaisesRegex(wire.RemoteError, "^no_previous$"):
            self.daemon.handle("rollback", {"id": str(uuid4()), "name": "codex-auth", "actor": ACTOR,
                                            "restart": False, "bot_ref": None, "prev_ref": "a" * 64})
        self.run_job(self.form(value=make_auth("ok", "team", "bob.sentinel@example.org")))
        self.run_job(self.form())
        status = self.daemon.handle("status", {})
        self.assertEqual((status["codex"]["previous_available"], status["previous"]["codex-auth"]["available"]),
                         (True, True))
        self.assertRegex(status["previous"]["codex-auth"]["ref"], r"^[0-9a-f]{32,64}$")
        with self.assertRaisesRegex(wire.RemoteError, "^previous_changed$"):
            self.daemon.handle("rollback", self.rollback_form(prev_ref="b" * 64))
        job = self.run_job(self.rollback_form(), "rollback")
        self.assertEqual(job["result"], {"code": "saved_next_start", "unit_pid": None, "effective": "next_start"})
        self.assertEqual((job["action"], job["check"]), ("rollback", "verified"))
        status = self.daemon.handle("status", {})
        self.assertEqual((status["codex"]["account"], status["codex"]["plan"], status["codex"]["previous_available"]),
                         ("b***@example.org", "team", True))
        self.restart.assert_not_called()
        self.assert_no_secrets(job, status)

    def test_previous_invalid_keeps_the_current_account(self):
        self.run_job(self.form(value=make_auth("ok", "team", "bob.sentinel@example.org")))
        self.run_job(self.form())
        (self.home / "auth.json.prev").write_text(make_auth("autherr"), encoding="utf-8")
        before = ((self.home / "auth.json").read_bytes(), self.metadata.path.read_bytes())
        job = self.run_job(self.rollback_form(), "rollback")
        self.assertEqual(job["result"], {"code": "previous_invalid", "unit_pid": None, "effective": None})
        self.assertEqual((job["check"], job["stored"]), ("auth", False))
        self.assertEqual(((self.home / "auth.json").read_bytes(), self.metadata.path.read_bytes()), before)
        self.assertEqual(self.daemon.handle("status", {})["codex"]["account"], MASKED)
        self.assertIn('"outcome": "previous_invalid"', self.audit_text())
        self.assert_no_secrets(job)

    def test_audit_holds_no_token_and_no_full_email_and_one_line_per_job(self):
        self.run_job(self.form(value=make_auth("ok", "plus", "bob.sentinel@example.org")))
        self.run_job(self.form(value=make_auth("autherr")))
        self.run_job(self.form(value="nonsense"))
        lines = [json.loads(line) for line in self.audit_text().splitlines()]
        self.assertEqual([(line["name"], line["source"], line["outcome"]) for line in lines],
                         [("codex-auth", "ui", "saved_next_start"), ("codex-auth", "ui", "verify_failed"),
                          ("codex-auth", "ui", "bad_format")])
        self.assertTrue(all(set(line) <= {"ts", "action", "name", "actor", "source", "restart_result", "event_id",
                                          "outcome", "error_type"} for line in lines))
        self.assert_no_secrets()
        self.assertNotIn("length", self.audit_text())

    def test_idempotent_replay_does_not_verify_again(self):
        form = self.form()
        self.run_job(form)
        calls = Mock(wraps=self.child_runner)
        self.codex.runner = calls
        again = self.daemon.handle("set", {**form, "value": make_auth("autherr")})
        self.assertEqual(again["job"]["result"]["code"], "saved_next_start")
        calls.assert_not_called()


if __name__ == "__main__":
    unittest.main()
