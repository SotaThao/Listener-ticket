"""Named ChatGPT logins. Only the unprivileged child ever opens a profile or runs Codex.

The relay and account list read the same atomic selection. A user's alias is only a label.
The root writer serializes jobs. The session lock is only taken for verification/commit,
never while a person is signing in.
"""

import base64
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs

from . import codex_auth as auth
from .codex_app_relay import PROFILE_ID, REGISTRY, GateError, acquire, profile_home, registry
from .secret_ipc import PROFILE_ACTIONS, PROFILE_ALIAS, PROFILE_CHECKS, RemoteError, harden_process
from .secrets_store import SecretError, SecretsStore

MAX_ACCOUNTS = 12
DEVICE_URL = "https://auth.openai.com/codex/device"
DEVICE_TIMEOUT = 15 * 60
BROWSER_TIMEOUT = 10 * 60
_AUTHORIZE = "https://auth.openai.com/oauth/authorize?"
# Public OAuth application and consent scope of the pinned Codex CLI.
_BROWSER_PARAMS = {
    "client_id": "app_EMoamEEZ73f0CkXaXp7hrann",
    "scope": "openid profile email offline_access api.connectors.read api.connectors.invoke",
    "response_type": "code",
    "code_challenge_method": "S256",
}
_LOGIN = ("add", "login")
_LIMIT = 16384


def device_code(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z0-9]{4}-?[A-Z0-9]{4,5}", value):
        raise ValueError()
    return value


def browser_port(url):
    """Only accept the Codex 0.169.1 authorization endpoint and loopback callback pair.

    The child runs without privileges. Recheck its output before showing a link or building
    an SSH command. Neither the URL nor a caller-provided string ever becomes shell input.
    """
    if (not isinstance(url, str) or len(url) > 4096 or not url.startswith(_AUTHORIZE)
            or not re.fullmatch(r"[A-Za-z0-9._~:/?&=+%-]+", url)):
        raise ValueError()
    query = parse_qs(url[len(_AUTHORIZE):], keep_blank_values=True, strict_parsing=True, max_num_fields=16)
    if (any(len(values) != 1 or not values[0] for values in query.values())
            or query.keys() - _BROWSER_PARAMS.keys() - {"redirect_uri", "state", "code_challenge", "originator",
                                                        "id_token_add_organizations", "codex_cli_simplified_flow"}
            or any(query.get(key) != [expected] for key, expected in _BROWSER_PARAMS.items())
            or any(not re.fullmatch(r"[A-Za-z0-9_-]{43}", query.get(key, [""])[0])
                   for key in ("state", "code_challenge"))):
        raise ValueError()
    match = re.fullmatch(r"http://127\.0\.0\.1:(1455|1457)/auth/callback", query.get("redirect_uri", [""])[0])
    if not match:
        raise ValueError()
    return int(match[1])


def _login_timeout(request):
    return BROWSER_TIMEOUT if request.get("method") == "browser" else DEVICE_TIMEOUT


def _login(session, publish, cancelled, request):
    browser = request.get("method") == "browser"
    kind = "chatgpt" if browser else "chatgptDeviceCode"
    reply = session.call("account/login/start", {"type": kind}, cancelled=cancelled)
    result = reply.get("result")
    if (type(result) is not dict or result.get("type") != kind
            or not isinstance(result.get("loginId"), str) or not 0 < len(result["loginId"]) <= 128):
        raise auth.VerifyError("unsupported")
    login_id = result["loginId"]
    try:
        session.deadline = session.clock() + _login_timeout(request)
        if browser:
            url = result.get("authUrl")
            try:
                browser_port(url)
            except ValueError:
                raise auth.VerifyError("unsupported") from None
            publish(url)
        else:
            if result.get("verificationUrl") != DEVICE_URL:
                raise auth.VerifyError("unsupported")
            publish(device_code(result.get("userCode")))
        while True:
            event = session._receive(cancelled)
            params = event.get("params")
            if (event.get("method") == "account/login/completed" and type(params) is dict
                    and params.get("loginId") == login_id):
                if params.get("success") is not True:
                    raise auth.VerifyError("auth")
                publish(None)  # Stop disclosing the challenge before account/read and the write gate.
                session.deadline = session.clock() + auth.VERIFY_TIMEOUT
                return
    except (auth.VerifyError, ValueError, OSError):
        session.send({"id": session.sequence + 1, "method": "account/login/cancel", "params": {"loginId": login_id}})
        raise


def public_accounts(data):
    """Strict projection both at the child boundary and on the way to the browser."""
    if (type(data) is not dict or type(data.get("managed")) is not bool
            or not isinstance(data.get("ref"), str) or not auth._REF.fullmatch(data["ref"])
            or type(data.get("accounts")) is not list or len(data["accounts"]) > MAX_ACCOUNTS):
        raise ValueError()
    rows, seen = [], set()
    for item in data["accounts"]:
        if type(item) is not dict:
            raise ValueError()
        alias, check = item.get("alias"), item.get("check")
        if (not isinstance(alias, str) or not PROFILE_ALIAS.fullmatch(alias) or alias in seen
                or check not in (None, "verified", *PROFILE_CHECKS)):
            raise ValueError()
        seen.add(alias)
        fields = {k: item[k] for k in ("account", "plan", "verified_at")}
        if any(value is not None for value in fields.values()):
            auth._record(fields)
        rows.append({"alias": alias, "check": check, **fields})
    if data["active"] is not None and data["active"] not in seen:
        raise ValueError()
    rows.sort(key=lambda row: row["alias"] != data["active"])
    return {"managed": data["managed"], "ref": data["ref"], "active": data["active"], "accounts": rows}


def summary(data):
    current = data["accounts"][0] if data["active"] else {}
    return {"configured": bool(current), "account": current.get("account"), "plan": current.get("plan"),
            "verified_at": current.get("verified_at"), "previous_available": False}


def guard(data, operation, alias, ref):
    if data["ref"] != ref:
        raise RemoteError("accounts_changed")
    exists = any(item["alias"] == alias for item in data["accounts"])
    if (operation not in PROFILE_ACTIONS or not isinstance(alias, str) or not PROFILE_ALIAS.fullmatch(alias)
            or (operation == "add") == exists
            or operation == "add" and (len(data["accounts"]) >= MAX_ACCOUNTS or alias in ("default", "previous"))
            or operation in ("remove", "use") and alias == data["active"]):
        raise RemoteError("account_conflict")


def _load(home, legacy):
    saved = registry(home)
    if saved is None:
        rows = {}
        for key, name in (("default", "auth.json"), ("previous", "auth.json.prev")):
            if os.path.lexists(home / name):
                fields = legacy.get(key) or dict(account=None, plan=None, verified_at=None)
                rows[key] = dict(alias=key, check="verified" if fields["verified_at"] else None, **fields)
        ref = hashlib.sha256(json.dumps([rows, legacy.get("ref")], sort_keys=True).encode()).hexdigest()
        saved = dict(v=1, profiles=rows, active="default" if "default" in rows else None, ref=ref)
        managed = False
    else:
        managed = True
    rows = saved["profiles"]
    if any(k not in ("default", "previous") and not PROFILE_ID.fullmatch(k) for k in rows):
        raise ValueError()
    active = rows[saved["active"]]["alias"] if saved["active"] is not None else None
    public = public_accounts(dict(managed=managed, active=active, ref=saved["ref"], accounts=list(rows.values())))
    return saved, public


def _save(home, data):
    data["ref"] = secrets.token_hex(32)
    temporary = home / (".prev-" + secrets.token_hex(16))
    try:
        auth._write_private(temporary, json.dumps(data, ensure_ascii=True).encode("ascii"))
        os.replace(temporary, home / REGISTRY)
        try:
            SecretsStore._sync_dir(home)
        except OSError:
            raise auth.UncertainWrite() from None
    finally:
        temporary.unlink(missing_ok=True)


def _file(home, key):
    if key == "previous":
        return home / "auth.json.prev"
    return profile_home(home, key) / "auth.json"


def _credential(path):
    raw = auth._read_regular(path, auth.MAX_CODEX_VALUE)
    auth.validate_auth_json(raw.decode())
    return raw


def _identity(raw):
    """Compare already verified logins locally. Never expose a JWT payload or account ID."""
    tokens = json.loads(raw)["tokens"]
    try:
        encoded = tokens["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(encoded + "==="))
        subject = claims.get("sub") or claims.get("email")
    except (AttributeError, ValueError):
        subject = None
    workspace = tokens.get("account_id")
    if not isinstance(subject, str) or not subject:
        subject = None
    if not subject and not workspace:
        return None
    return hashlib.sha256(json.dumps([subject, workspace]).encode("utf-8")).hexdigest()


def _saved_identity(home, key, row):
    if "identity" in row:
        return row["identity"]
    try:
        return _identity(_credential(_file(home, key)))
    except (SecretError, UnicodeError, FileNotFoundError):
        return None


def _verify(directory, command, login=None, cancelled=None):
    try:
        account, plan = auth.verify_auth(directory, command, login=login, cancelled=cancelled)
        raw = _credential(directory / "auth.json")
    except (SecretError, UnicodeError, FileNotFoundError):
        raise auth.VerifyError("auth") from None
    return raw, dict(account=account, plan=plan, check="verified",
                     verified_at=auth._stamp(datetime.now(timezone.utc)))


def _install(directory, path, raw):
    staged = directory / "verified"
    auth._write_private(staged, raw)
    os.replace(staged, path)
    SecretsStore._sync_dir(path.parent)


def _recheck(path, row, directory, command):
    """A refresh may succeed and consume a token even when workspace discovery then fails."""
    candidate = directory / "auth.json"
    try:
        original = _credential(path)
    except (FileNotFoundError, SecretError, UnicodeError):
        raise auth.VerifyError("auth") from None
    expected = _identity(original)
    if not expected or row.get("identity", expected) != expected:
        raise auth.VerifyError("identity")
    auth._write_private(candidate, original)
    try:
        raw, fields = _verify(directory, command)
    finally:
        # Keep a valid rotation for this same identity, without advancing the active pointer
        # or the last successful verification on a failed check. Never install a deletion.
        try:
            try:
                rotated = _credential(candidate)
            except (SecretError, UnicodeError, FileNotFoundError):
                rotated = None
            if rotated and rotated != original and _identity(rotated) == expected:
                _install(directory, path, rotated)
        except OSError:
            raise auth.UncertainWrite() from None
    if _identity(raw) != expected:
        raise auth.VerifyError("identity")
    return raw, fields, expected


def _commit(home, data, operation, alias, temporary, command, login_result, managed):
    rows = data["profiles"]
    key = next((key for key, row in rows.items() if row["alias"] == alias), None)
    if operation == "remove":
        # The active key was rejected under the writer lock. Never recursively remove the root.
        path = _file(home, key)
        del rows[key]
        _save(home, data)
        try:
            if key in ("default", "previous"):
                path.unlink(missing_ok=True)
            else:
                shutil.rmtree(path.parent)
            SecretsStore._sync_dir(home)
        except OSError:
            raise auth.UncertainWrite() from None
        return
    if login_result:
        raw, fields = login_result
        ident = _identity(raw)
        if ident is None:
            raise auth.VerifyError("identity")
        for other, row in rows.items():
            if (_saved_identity(home, other, row) == ident) != (key == other):
                raise auth.VerifyError("identity")
    else:
        raw, fields, ident = _recheck(_file(home, key), rows[key], temporary, command)
        if operation == "check" and not managed:
            # A diagnostic must not turn off the old paste/rollback UI.
            return fields
    # Only the refreshed auth.json moves over. No CLI-generated config, session or log is copied.
    migrate = key == "previous" and operation == "use"
    new = key is None or migrate
    if new:
        key = secrets.token_hex(16)
        os.mkdir(home / ("account-" + key), 0o700)
    try:
        if new or login_result:
            _install(temporary, _file(home, key), raw)
        if migrate:
            del rows["previous"]
        rows[key] = dict(alias=alias, identity=ident, **fields)
        if operation == "use":
            data["active"] = key
        _save(home, data)
    except auth.UncertainWrite:
        raise
    except OSError:
        if new:
            shutil.rmtree(home / ("account-" + key), ignore_errors=True)
        raise auth.UncertainWrite() from None
    if migrate:
        # Publication is final. A failed cleanup must never remove the newly selected home.
        try:
            (home / "auth.json.prev").unlink(missing_ok=True)
            SecretsStore._sync_dir(home)
        except OSError:
            raise auth.UncertainWrite() from None


def operate(request, home, command, *, publish, cancelled, before_write, gate=acquire):
    data, public = _load(home, request["legacy"])
    operation = request["operation"]
    if operation == "list":
        return public
    alias = request["alias"]
    guard(public, operation, alias, request["ref"])
    auth._clean(home)
    with tempfile.TemporaryDirectory(dir=home, prefix=".verify-", ignore_cleanup_errors=True) as folder:
        directory = Path(folder)
        login_result = None
        if operation in _LOGIN:
            login_result = _verify(directory, command, lambda session: _login(session, publish, cancelled, request),
                                   cancelled)
        if cancelled():
            raise auth.VerifyError("cancelled")
        fd = gate(os.fspath(home), exclusive=True, wait_s=auth.AUTH_GATE_WAIT_S)
        if fd is None:
            return {"ok": False, "code": "code_repro_busy", "check": None}
        try:
            before_write()
            try:
                verified = _commit(home, data, operation, alias, directory, command, login_result, public["managed"])
            except auth.VerifyError as error:
                if operation in ("check", "use") and public["managed"]:
                    row = next(item for item in data["profiles"].values() if item["alias"] == alias)
                    row["check"] = error.check
                    _save(home, data)
                raise
        finally:
            try:
                os.close(fd)
            except OSError:
                raise auth.UncertainWrite() from None
    verified = verified or {}
    return {"ok": True, "account": verified.get("account"), "plan": verified.get("plan"), "previous": False}


def _write(stream, data):
    stream.write(json.dumps(data, separators=(",", ":")).encode("ascii") + b"\n")
    stream.flush()


def _serve_request(source, target, request, home, command, gate):
    def ready():
        _write(target, {"ready": True})
        if source.readline(4) != b"ok\n":
            raise auth.VerifyError("cancelled")

    try:
        result = operate(request, home, command, gate=gate,
                         publish=lambda value: _write(target, {"challenge": value}),
                         cancelled=lambda: bool(select.select([source], [], [], 0)[0]),
                         before_write=ready)
    except auth.VerifyError as error:
        result = {"ok": False, "code": "verify_failed", "check": error.check}
    except auth.UncertainWrite:
        result = {"ok": False, "code": "recovery_required", "check": None}
    except (GateError, OSError, ValueError, RemoteError):
        result = {"ok": False, "code": "write_failed", "check": None}
    _write(target, result)


def child_main():
    """No caller-selected command, path or UID. EOF on the control pipe cancels an open challenge."""
    try:
        harden_process()
        auth.drop_privileges(*auth._account_identity())
        os.umask(0o077)
        signal.alarm(10)
        source, target = sys.stdin.buffer, sys.stdout.buffer
        request = json.loads(source.readline(_LIMIT))
        signal.alarm(int(auth.VERIFY_TIMEOUT * 2 + auth.CHILD_GRACE +
                         (_login_timeout(request) if request["operation"] in _LOGIN else 0)))

        _serve_request(source, target, request, auth.CODEX_HOME, [auth.CODEX_CLI, "app-server"], acquire)
        return 0
    except Exception:
        return 2  # No exception text or account details on stderr.


class Approval:
    """In-memory only. Serialize cancellation with the child's request to start a write."""

    def __init__(self, job_id, actor):
        self.owner = job_id, actor
        self.lock = threading.Lock()
        self.cancelled = threading.Event()
        self.code = None
        self.auth_url = None
        self.deadline = 0
        self.started = False

    def publish(self, value, *, browser=False):
        with self.lock:
            if self.cancelled.is_set() or self.started:
                return
            if value is None:
                self.code = self.auth_url = None
                self.deadline = 0
            elif browser:
                browser_port(value)
                self.auth_url = value
                self.deadline = time.monotonic() + BROWSER_TIMEOUT
            else:
                self.code = device_code(value)
                self.deadline = time.monotonic() + DEVICE_TIMEOUT

    def challenge(self):
        with self.lock:
            seconds = max(0, math.ceil(self.deadline - time.monotonic()))
            if self.auth_url and seconds:
                return {"auth_url": self.auth_url, "seconds": seconds}
            return {"code": self.code if seconds else None, "seconds": seconds if self.code else 0}

    def cancel(self):
        with self.lock:
            if self.started:
                raise RemoteError("busy")
            self.cancelled.set()
            self.code = self.auth_url = None

    def begin(self):
        with self.lock:
            if self.cancelled.is_set():
                raise auth.VerifyError("cancelled")
            self.code = self.auth_url = None
            self.started = True


def run_child(request, approval=None, progress=None):
    # The challenge travels over private pipes, never in arguments, receipts or journal entries.
    # A disconnected parent cannot leave an approval that silently activates later.
    limit = 3 if approval is None else 2 * auth.VERIFY_TIMEOUT + auth.CHILD_GRACE + 5
    if request["operation"] in _LOGIN:
        limit += _login_timeout(request)
    deadline = time.monotonic() + limit
    with subprocess.Popen([sys.executable, "-I", "-B", "-m", "tg_triage.codex_accounts"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          close_fds=True, cwd="/", env={"LANG": "C.UTF-8"}, start_new_session=True,
                          bufsize=0) as child:
        return _exchange(child.stdout, child.stdin, request, approval, progress, deadline)


def _exchange(source, sink, request, approval, progress, deadline):
    _write(sink, request)
    while time.monotonic() < deadline:
        if approval and approval.cancelled.is_set() and not sink.closed:
            sink.close()
        if not select.select([source], [], [], 0.25)[0]:
            continue
        raw = source.readline(_LIMIT)
        if not raw.endswith(b"\n"):
            break
        message = json.loads(raw, object_pairs_hook=auth._members)
        if approval is None:
            return public_accounts(message)
        if type(message) is not dict:
            break
        if message.keys() == {"challenge"} and request["operation"] in _LOGIN:
            approval.publish(message["challenge"], browser=request.get("method") == "browser")
        elif message == {"ready": True} and not approval.started:
            approval.begin()
            progress("verifying", may_have_changed=True)
            sink.write(b"ok\n")
        else:
            result = auth.parse_answer(raw, checks=PROFILE_CHECKS)
            if result.code == "ok" and not approval.started:
                break
            return result
    raise auth.UncertainWrite()


class Accounts:
    def __init__(self, state, runner=run_child):
        self.state, self.runner = state, runner

    def _request(self, operation, **params):
        current, previous, ref = self.state.load()
        legacy = dict(default=current, previous=previous, ref=ref)
        return dict(operation=operation, legacy=legacy, **params)

    def list(self):
        try:
            return public_accounts(self.runner(self._request("list")))
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            raise RemoteError("write_not_ready") from None

    def change(self, params, approval, progress):
        request = self._request(params["operation"], alias=params["alias"], ref=params["ref"])
        if params.get("method") == "browser":
            request["method"] = "browser"
        try:
            result = self.runner(request, approval, progress)
            if result.code == "ok" and params["operation"] == "check" and (result.account or result.plan):
                legacy = request["legacy"]
                legacy[params["alias"]] = dict(account=result.account, plan=result.plan,
                                               verified_at=auth._stamp(datetime.now(timezone.utc)))
                ref = legacy["ref"] or (secrets.token_hex(32) if legacy["previous"] else None)
                self.state.save(legacy["default"], legacy["previous"], ref)
            return result
        except auth.VerifyError as error:
            return auth.CodexResult("verify_failed", error.check)
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            return auth.CodexResult("recovery_required" if approval.started else "write_failed")


if __name__ == "__main__":
    sys.exit(child_main())
