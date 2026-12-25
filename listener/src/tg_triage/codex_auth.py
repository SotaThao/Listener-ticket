"""The ChatGPT account behind Code Repro's Codex App Server (secret name `codex-auth`).

Each token lives in its profile's `CODEX_HOME/auth.json` (codexapp, 0600). secretd never keeps a
copy and never writes it as root. Instead it starts `python -m tg_triage.codex_auth` as a child that
drops to codexapp (`setgid` -> `setgroups([])` -> `setuid`) before it reads the pasted auth.json from
stdin. The child verifies it with the pinned `codex app-server` on a throw-away CODEX_HOME and, only
then, installs the file the CLI left behind (a refresh may have rotated the tokens, so the pasted
bytes are never the ones installed).

What crosses back to secretd is one fixed-shape line: masked email, plan label and fixed codes. No
token, no CLI output, no path, no exception text. secretd keeps only that metadata, in its own
state directory, for the `codex` block of `status`.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

from .codex_app_relay import AUTH_FILE_LIMIT, REGISTRY, GateError, acquire
from .secret_ipc import CODEX_CHECKS, MAX_CODEX_VALUE, harden_process
from .secrets_store import CODEX_NAME, SecretError, SecretsStore

LOG = logging.getLogger(__name__)

DEFAULT_STATE = Path("/var/lib/tg-triage-secretd")
# The same paths as deploy/agentfleet_deploy.py (LISTENER_APP_HOME, LISTENER_APP_CLI) and the
# tg-triage-codex-app@.service unit. The CLI is pinned and root-owned; nothing here installs it.
CODEX_HOME = Path("/var/lib/tg-triage-codex")
CODEX_CLI = "/opt/codex-app/node_modules/.bin/codex"
CODEX_ACCOUNT = "codexapp"
VERIFY_TIMEOUT = 60.0
# After the CLI deadline the child still copies and renames files; past this it ends itself
# (secretd holds no CAP_KILL, so it cannot end a child that runs as another user).
CHILD_GRACE = 25
_CHILD_WAIT = VERIFY_TIMEOUT + CHILD_GRACE + 10
_REQUEST_LIMIT = 6 * MAX_CODEX_VALUE
_ANSWER_LIMIT = 4096
_LINE_LIMIT = 1024 * 1024
# How long the child waits for the live session gate (codex_app_relay) before it answers
# `code_repro_busy`. The wait comes out of the verification budget.
AUTH_GATE_WAIT_S = 10
# What systemd gives a service by default; the pinned launcher is `#!/usr/bin/env node`.
_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
_PLAN = re.compile(r"[A-Za-z0-9_-]{1,32}")
_MASKED = re.compile(r"[^\s@]\*\*\*@[A-Za-z0-9.-]{1,253}")
_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_REF = re.compile(r"[0-9a-f]{64}")
_JWT = re.compile(r"[A-Za-z0-9_-]{1,32768}\.[A-Za-z0-9_-]{1,32768}\.[A-Za-z0-9_-]{0,32768}")
_FAILURES = frozenset(("bad_format", "verify_failed", "no_previous", "previous_invalid", "write_failed", "recovery_required",
                       "code_repro_busy"))
_NO_STATUS = {"configured": False, "account": None, "plan": None, "verified_at": None,
              "previous_available": False}


# --- format ------------------------------------------------------------------------------------

def _members(pairs):
    data = {}
    for key, val in pairs:
        if key in data:
            raise ValueError()
        data[key] = val
    return data


def _nonfinite(_):
    raise ValueError()


def validate_auth_json(text):
    """The shape Codex 0.169.1 reads for a ChatGPT login. Raises SecretError(bad_format), no echo.

    `AuthDotJson` (codex-rs/login/src/auth/storage.rs) holds `auth_mode`, `OPENAI_API_KEY`,
    `tokens`, `last_refresh` and more. A ChatGPT login needs `tokens` (`TokenData`, codex-rs/login/
    src/token_data.rs) with `id_token` (a JWT, parsed on load), `access_token` and `refresh_token`
    as strings; `account_id` is optional. Whether the account is really usable is the CLI's verdict.
    """
    bad = SecretError(CODEX_NAME, "bad_format")
    try:
        if not isinstance(text, str) or not 0 < len(text.encode("utf-8")) <= MAX_CODEX_VALUE:
            raise bad
        data = json.loads(text, object_pairs_hook=_members, parse_constant=_nonfinite)
    except (ValueError, RecursionError):  # UnicodeEncodeError is a ValueError
        raise bad from None
    if type(data) is not dict:
        raise bad
    if data.get("auth_mode") not in (None, "chatgpt"):
        raise bad
    tokens = data.get("tokens")
    if type(tokens) is not dict:
        raise bad
    for field in ("id_token", "access_token", "refresh_token"):
        value = tokens.get(field)
        if type(value) is not str or not value or value != value.strip():
            raise bad
    account_id, refreshed = tokens.get("account_id"), data.get("last_refresh")
    if (not _JWT.fullmatch(tokens["id_token"]) or not (account_id is None or type(account_id) is str)
            or not (refreshed is None or type(refreshed) is str)):
        raise bad


def mask_email(email):
    """`a***@domain`: first character, three stars, the domain. Never the full address."""
    if not isinstance(email, str) or not 3 <= len(email) <= 254:
        return None
    local, at, domain = email.rpartition("@")
    if not at or not local or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", domain):
        return None
    return (local[0] if local[0].isalnum() else "*") + "***@" + domain


def plan_label(plan):
    return plan if isinstance(plan, str) and _PLAN.fullmatch(plan) else None


# --- the child -----------------------------------------------------------------------------------

class VerifyError(Exception):
    """Only a fixed `check` code; the CLI's own words never travel."""

    def __init__(self, check):
        super().__init__(check)
        self.check = check


class UncertainWrite(OSError):
    """The child may have changed a credential file before the operation failed."""


def drop_privileges(uid, gid, calls=os):
    """setgid, then setgroups([]), then setuid: root is only given up by the last call, so each of
    the first two still has the capability it needs. Then prove it cannot be taken back."""
    if uid == 0 or gid == 0:
        raise OSError("refusing to run as root")
    calls.setgid(gid)
    calls.setgroups([])
    calls.setuid(uid)
    if ((calls.getuid(), calls.geteuid(), calls.getgid(), calls.getegid()) != (uid, uid, gid, gid)
            or list(calls.getgroups())):
        raise OSError("privileges not dropped")
    try:
        calls.setuid(0)
    except OSError:
        return
    raise OSError("privileges can be regained")


def _account_identity():
    import grp
    import pwd

    user = pwd.getpwnam(CODEX_ACCOUNT)
    group = grp.getgrnam(CODEX_ACCOUNT)
    if user.pw_uid == 0 or group.gr_gid == 0 or user.pw_gid != group.gr_gid:
        raise OSError("invalid App Server account")
    return user.pw_uid, group.gr_gid


class _Session:
    """Newline-delimited JSON over the CLI's stdio, no `jsonrpc` member (as the real server and
    codex_app_server.py speak it). Lines arrive through a thread so a silent CLI hits the deadline."""

    def __init__(self, process, deadline, clock):
        self.process, self.deadline, self.clock = process, deadline, clock
        self.lines = queue.Queue()
        self.sequence = 0
        threading.Thread(target=self._pump, name="codex-auth-stdout", daemon=True).start()

    def _pump(self):
        try:
            while True:
                line = self.process.stdout.readline(_LINE_LIMIT + 1)
                self.lines.put(line)
                if not line or len(line) > _LINE_LIMIT:
                    return
        except (OSError, ValueError):
            self.lines.put(b"")

    def send(self, message):
        data = json.dumps(message, separators=(",", ":")).encode("utf-8") + b"\n"
        try:
            self.process.stdin.write(data)
            self.process.stdin.flush()
        except (OSError, ValueError):
            raise VerifyError(self._exit_check()) from None

    def _exit_check(self):
        try:
            code = self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            code = None
        # 126/127: the launcher could not run (no node, not executable).
        return "cli_missing" if code in (126, 127) else "unsupported"

    def _receive(self, cancelled=None):
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            raise VerifyError("timeout")
        while True:
            if cancelled and cancelled():
                raise VerifyError("cancelled")
            try:
                line = self.lines.get(timeout=min(remaining, 0.25) if cancelled else remaining)
                break
            except queue.Empty:
                remaining = self.deadline - self.clock()
                if not cancelled or remaining <= 0:
                    raise VerifyError("timeout") from None
        if not line or len(line) > _LINE_LIMIT or not line.endswith(b"\n"):
            raise VerifyError(self._exit_check())
        try:
            message = json.loads(line)
        except ValueError:
            raise VerifyError("unsupported") from None
        if type(message) is not dict:
            raise VerifyError("unsupported")
        return message

    def call(self, method, params, *, cancelled=None):
        self.sequence += 1
        ident = self.sequence
        self.send({"id": ident, "method": method, "params": params})
        while True:
            message = self._receive(cancelled)
            if "method" in message:
                if "id" in message:  # a request from the server: nothing is brokered here
                    self.send({"id": message["id"], "error": {"code": -32601, "message": "unsupported"}})
                continue
            if message.get("id") == ident:
                return message


def _account(reply):
    """`account/read` answer of 0.169.1 (GetAccountResponse.json): `account` is null or one of
    apiKey/chatgpt/amazonBedrock/gcp; a ChatGPT login is `{type, email, planType, workspaceName}`.
    A JSON-RPC error is -32600 (`InvalidAccount`) or -32603 (workspace routing discovery, which
    reaches OpenAI with the token), codex-rs/app-server/src/error_code.rs."""
    error = reply.get("error")
    if error is not None:
        if type(error) is dict:
            code, message = error.get("code"), error.get("message")
            if code == -32600:
                raise VerifyError("auth")
            if code == -32603:
                if isinstance(message, str) and message.startswith((
                    "workspace routing discovery unauthorized (401)",
                    "selected workspace missing from routing discovery",
                    "workspace routing requires a ChatGPT account id",
                )):
                    raise VerifyError("auth")
                raise VerifyError("network")
        raise VerifyError("unsupported")
    result = reply.get("result")
    if type(result) is not dict:
        raise VerifyError("unsupported")
    account = result.get("account")
    if type(account) is not dict or account.get("type") != "chatgpt":
        raise VerifyError("auth")
    return mask_email(account.get("email")), plan_label(account.get("planType"))


def _stop(process):
    try:
        process.stdin.close()
    except (OSError, ValueError):
        pass
    try:
        process.wait(timeout=2)  # the server leaves when its stdin closes
    except subprocess.TimeoutExpired:
        pass
    # The launcher starts the native binary as its child: end the whole group, not only the pid.
    try:
        if hasattr(os, "killpg"):
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except OSError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    try:
        process.stdout.close()
    except (OSError, ValueError):
        pass


@contextmanager
def app_server(directory, command, *, timeout, clock=time.monotonic, cancelled=None):
    """An initialized `codex app-server` on this CODEX_HOME; it ends with the block. Raises VerifyError."""
    env = {"CODEX_HOME": str(directory), "HOME": str(directory), "PATH": _PATH, "LANG": "C.UTF-8"}
    deadline = clock() + timeout
    try:
        # close_fds: the caller holds the live session gate (an fd) and this CLI must not inherit it.
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=directory, env=env, close_fds=True, start_new_session=os.name == "posix")
    except OSError:
        raise VerifyError("cli_missing") from None
    try:
        session = _Session(process, deadline, clock)
        reply = session.call("initialize", {"clientInfo": {"name": "listener_secretd", "version": "1.0.0"},
                                            "capabilities": {"experimentalApi": True}}, cancelled=cancelled)
        if "error" in reply or type(reply.get("result")) is not dict:
            raise VerifyError("unsupported")
        session.send({"method": "initialized"})
        yield session
    finally:
        _stop(process)


def verify_auth(directory, command, *, timeout=VERIFY_TIMEOUT, clock=time.monotonic, login=None, cancelled=None):
    """account/read{refreshToken: true} on a CODEX_HOME that holds only this auth.json.
    Returns (masked email, plan) of a ChatGPT account or raises VerifyError."""
    with app_server(directory, command, timeout=timeout, clock=clock, cancelled=cancelled) as session:
        if login:
            login(session)
        return _account(session.call("account/read", {"refreshToken": True}, cancelled=cancelled))


def _write_private(path, data):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags, 0o600), "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _read_regular(path, limit):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise OSError("not a regular file")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise OSError("file too large")
    return data


def _clean(home):
    # A child ended in the middle leaves its own temporary names only. One writer at a time
    # (the store lock), so every such name is stale.
    for entry in home.iterdir():
        if entry.name.startswith(".verify-"):
            shutil.rmtree(entry, ignore_errors=True)
        elif entry.name.startswith(".prev-"):
            entry.unlink(missing_ok=True)


def _operate(op, text, home, command, timeout, clock):
    """The work of the child, after it dropped to codexapp. Returns the answer dict."""
    current, previous = home / "auth.json", home / "auth.json.prev"
    if op == "set":
        try:
            validate_auth_json(text)
        except SecretError:
            return {"ok": False, "code": "bad_format", "check": None}
        data, failure = text.encode("utf-8"), "verify_failed"
    else:
        failure = "previous_invalid"
        try:
            data = _read_regular(previous, MAX_CODEX_VALUE)
        except FileNotFoundError:
            return {"ok": False, "code": "no_previous", "check": None}
        try:
            validate_auth_json(data.decode("utf-8"))
        except (SecretError, UnicodeError):
            return {"ok": False, "code": failure, "check": None}
    _clean(home)
    token = secrets.token_hex(8)
    temporary = home / (".verify-" + token)
    os.mkdir(temporary, 0o700)
    try:
        _write_private(temporary / "auth.json", data)
        try:
            account, plan = verify_auth(temporary, command, timeout=timeout, clock=clock)
        except VerifyError as error:
            return {"ok": False, "code": failure, "check": error.check}
        # Install what the CLI left behind: a refresh may have rotated the tokens, and it deletes
        # the file when the login is rejected for good.
        try:
            refreshed = _read_regular(temporary / "auth.json", AUTH_FILE_LIMIT)
            validate_auth_json(refreshed.decode("utf-8"))
        except (OSError, SecretError, UnicodeError):
            return {"ok": False, "code": failure, "check": "auth"}
        try:
            running = _read_regular(current, AUTH_FILE_LIMIT)
        except FileNotFoundError:
            running = None
        changed = False
        if running is not None:
            try:
                validate_auth_json(running.decode("utf-8"))
            except (SecretError, UnicodeError):
                running = None
        if running is not None:
            # The file stays at `auth.json` throughout: first its copy becomes the previous
            # account, then the verified file replaces it.
            staged = home / (".prev-" + token)
            try:
                _write_private(staged, running)
                os.replace(staged, previous)
                changed = True
            finally:
                if not changed:
                    staged.unlink(missing_ok=True)
        try:
            os.replace(temporary / "auth.json", current)
            changed = True
            SecretsStore._sync_dir(home)
        except OSError:
            if changed:
                raise UncertainWrite() from None
            raise
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    has_previous = os.path.lexists(previous)
    answer = {"ok": True, "account": account, "plan": plan, "previous": has_previous}
    if running is None and has_previous:
        answer["kept_previous"] = True
    return answer


def child_main(stdin=None, stdout=None, *, home=CODEX_HOME, command=None, identity=None, calls=os,
               timeout=VERIFY_TIMEOUT, clock=time.monotonic, guard=True, gate=acquire):
    """Entry of `python -m tg_triage.codex_auth`. Returns 0 only after it wrote an answer."""
    stdin = sys.stdin.buffer if stdin is None else stdin
    stdout = sys.stdout.buffer if stdout is None else stdout
    command = [CODEX_CLI, "app-server"] if command is None else list(command)
    try:
        if guard and hasattr(signal, "SIGALRM"):
            signal.alarm(int(timeout) + CHILD_GRACE)
        uid, gid = _account_identity() if identity is None else identity
        harden_process()
        drop_privileges(uid, gid, calls)
        calls.umask(0o077)
        raw = stdin.read(_REQUEST_LIMIT + 1)
        if len(raw) > _REQUEST_LIMIT:
            return 2
        request = json.loads(raw.decode("utf-8"), object_pairs_hook=_members, parse_constant=_nonfinite)
        if type(request) is not dict or request.keys() != {"op", "auth"}:
            return 2
        op, auth = request["op"], request["auth"]
        if op not in ("set", "rollback") or (op == "set") != isinstance(auth, str):
            return 2
        # No live App Server session may run while the account changes: the exclusive gate is held
        # through verify and install. A lock failure never reaches `return 2` (that would read as
        # `recovery_required`): nothing was touched yet, so it is a plain `write_failed`.
        waited_from = clock()
        try:
            fd = gate(os.fspath(home), exclusive=True, wait_s=AUTH_GATE_WAIT_S)
        except (GateError, OSError):
            fd = False
        if fd is False:
            answer = {"ok": False, "code": "write_failed", "check": None}
        elif fd is None:
            answer = {"ok": False, "code": "code_repro_busy", "check": None}
        else:
            try:
                # Never let an old browser overwrite the legacy file behind a managed selection.
                if os.path.lexists(Path(home) / REGISTRY):
                    answer = {"ok": False, "code": "write_failed", "check": None}
                else:
                    answer = _operate(op, auth, Path(home), command, timeout - (clock() - waited_from), clock)
            except UncertainWrite:
                answer = {"ok": False, "code": "recovery_required", "check": None}
            except OSError:
                answer = {"ok": False, "code": "write_failed", "check": None}
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
        del request, auth, raw
        stdout.write(json.dumps(answer, separators=(",", ":")).encode("ascii"))
        stdout.flush()
        return 0
    except Exception:
        # Deliberately no traceback or message: it could carry part of the token.
        return 2


# --- secretd's side --------------------------------------------------------------------------------

def run_child(payload, *, wait=_CHILD_WAIT):
    """Start the child with a minimal environment, send the request on stdin, return its stdout."""
    process = subprocess.Popen(
        [sys.executable, "-I", "-B", "-m", "tg_triage.codex_auth"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        close_fds=True, cwd="/", env={"LANG": "C.UTF-8"}, start_new_session=True)
    try:
        out, _ = process.communicate(payload, timeout=wait)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass  # It runs as codexapp and secretd has no CAP_KILL: its own alarm ends it.
        raise UncertainWrite() from None
    except OSError:
        raise UncertainWrite() from None
    if process.returncode != 0:
        raise UncertainWrite()
    return out[:_ANSWER_LIMIT]


@dataclass(frozen=True)
class CodexResult:
    code: str  # "ok" or one of _FAILURES
    check: str | None = None
    account: str | None = None
    plan: str | None = None
    previous: bool = False
    kept_previous: bool = False


def parse_answer(raw, *, checks=CODEX_CHECKS):
    """Strict reading of the child answer. A missing or invalid reply cannot confirm a write."""
    failed = CodexResult("recovery_required")
    try:
        data = json.loads(raw.decode("ascii"), object_pairs_hook=_members, parse_constant=_nonfinite)
    except (UnicodeError, ValueError, AttributeError, RecursionError):
        return failed
    if type(data) is not dict:
        return failed
    if data.get("ok") is True:
        account, plan, previous = data.get("account"), data.get("plan"), data.get("previous")
        kept_previous = data.get("kept_previous", False)
        if (data.keys() - {"kept_previous"} != {"ok", "account", "plan", "previous"}
                or type(previous) is not bool or type(kept_previous) is not bool
                or (kept_previous and not previous)
                or not (account is None or (isinstance(account, str) and _MASKED.fullmatch(account)))
                or not (plan is None or (isinstance(plan, str) and _PLAN.fullmatch(plan)))):
            return failed
        return CodexResult("ok", None, account, plan, previous, kept_previous)
    code, check = data.get("code"), data.get("check")
    if (data.get("ok") is not False or data.keys() != {"ok", "code", "check"}
            or not isinstance(code, str) or code not in _FAILURES
            or not (check is None or (isinstance(check, str) and check in checks))):
        return failed
    return CodexResult(code, check)


def _stamp(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _record(value):
    if value is None:
        return None
    if type(value) is not dict or value.keys() != {"account", "plan", "verified_at"}:
        raise ValueError()
    account, plan, stamp = value["account"], value["plan"], value["verified_at"]
    if ((account is not None and not (isinstance(account, str) and _MASKED.fullmatch(account)))
            or (plan is not None and not (isinstance(plan, str) and _PLAN.fullmatch(plan)))
            or not (isinstance(stamp, str) and _STAMP.fullmatch(stamp))):
        raise ValueError()
    return {"account": account, "plan": plan, "verified_at": stamp}


class CodexState:
    """Metadata only, in secretd's StateDirectory (root, 0700): the account that is current, the one
    held as previous, and an opaque `ref` of the previous that changes every time it does."""

    def __init__(self, directory=DEFAULT_STATE):
        self.directory = Path(directory)
        self.path = self.directory / "codex-auth.json"

    def load(self):
        """(current, previous, ref). Missing, unreadable or malformed reads as nothing configured."""
        try:
            data = json.loads(_read_regular(self.path, 4096).decode("utf-8"), object_pairs_hook=_members)
            if type(data) is not dict or data.keys() != {"v", "current", "previous", "ref"} or data["v"] != 1:
                raise ValueError()
            current, previous, ref = _record(data["current"]), _record(data["previous"]), data["ref"]
            if (previous is None) != (ref is None) or (ref is not None and not (
                    isinstance(ref, str) and _REF.fullmatch(ref))):
                raise ValueError()
            return current, previous, ref
        except (OSError, ValueError, UnicodeError, RecursionError):
            return None, None, None

    def save(self, current, previous, ref):
        body = json.dumps({"v": 1, "current": current, "previous": previous, "ref": ref},
                          sort_keys=True).encode("ascii") + b"\n"
        handle, name = tempfile.mkstemp(prefix=".tmp-", dir=self.directory)
        temporary = Path(name)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            SecretsStore._sync_dir(self.directory)
        finally:
            temporary.unlink(missing_ok=True)


def read_status(directory=DEFAULT_STATE):
    """Best-effort read for processes that are not secretd (the CLI as root). Never raises."""
    try:
        state = CodexState(directory)
        if directory == DEFAULT_STATE and sys.platform == "linux" and os.geteuid() == 0:
            from .codex_accounts import Accounts, summary
            data = Accounts(state).list()
            if data["managed"]:
                return summary(data)
        return CodexAuth(state).status()
    except Exception:
        return dict(_NO_STATUS)


class CodexAuth:
    def __init__(self, state, *, runner=run_child, clock=None):
        self.state = state
        self.runner = runner
        self.clock = clock if clock is not None else lambda: datetime.now(timezone.utc)

    def status(self):
        current, previous, _ = self.state.load()
        if current is None:
            return {**_NO_STATUS, "previous_available": previous is not None}
        return {"configured": True, "account": current["account"], "plan": current["plan"],
                "verified_at": current["verified_at"], "previous_available": previous is not None}

    def previous_info(self):
        _, previous, ref = self.state.load()
        if previous is None:
            return {"available": False, "updated_at": None, "ref": None}
        stamp = datetime.strptime(previous["verified_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return {"available": True, "updated_at": stamp.isoformat(timespec="seconds"), "ref": ref}

    def install(self, op, value):
        """`op` is `set` (value = the pasted auth.json) or `rollback` (value = None)."""
        request = json.dumps({"op": op, "auth": value}, ensure_ascii=False).encode("utf-8")
        try:
            result = parse_answer(self.runner(request))
        except UncertainWrite:
            return CodexResult("recovery_required")
        except Exception:
            return CodexResult("write_failed")
        finally:
            del request
        if result.code == "ok":
            try:
                self._record(result)
            except (OSError, ValueError):
                LOG.warning("Codex account metadata not saved")
                return CodexResult("recovery_required")
        return result

    def _record(self, result):
        current, previous, ref = self.state.load()
        fresh = {"account": result.account, "plan": result.plan, "verified_at": _stamp(self.clock())}
        if not result.previous:
            previous = None
        elif not result.kept_previous:
            previous = current  # what ran until now is the account to go back to
        if result.previous and previous is None:
            previous = {"account": None, "plan": None, "verified_at": fresh["verified_at"]}
        if previous is None:
            ref = None
        elif not result.kept_previous or ref is None:
            ref = hashlib.sha256(os.urandom(32)).hexdigest()
        self.state.save(fresh, previous, ref)


if __name__ == "__main__":
    sys.exit(child_main())
