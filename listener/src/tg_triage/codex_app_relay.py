"""Filtering relay between one Code Repro client connection and a ``codex app-server`` child.

systemd starts one instance per accepted connection (``Accept=yes``), so stdin and stdout are the
client's socket. The relay spawns ``codex app-server`` as a child over pipes and forwards lines
both ways, except that every request the client may make is rebuilt here: the relay, not the
client, decides the thread configuration (read-only sandbox, no approvals, every built-in tool
off) and which methods exist at all. A client that can reach the socket therefore cannot switch
the shell tool back on. An opted-in GĐ2 thread may request only fixed client-side tools.
The relay has no access to their handlers or to the ticket folder.

Only the standard library is used, so the process starts from the Listener venv without any
third-party import. Nothing here logs a message body: only method names and refusal reasons.

Session gate (R1). The Codex CLI refreshes the ChatGPT token on its own, and two CLI processes on
one ``CODEX_HOME`` that both reload ``auth.json`` before either commits spend the same refresh
token (the loser gets ``refresh_token_reused``). Before it starts a child, the relay takes a
``flock`` on ``CODEX_HOME/listener-session.lock``: shared for an ordinary session, exclusive while
the CLI would refresh (see ``refresh_due``). The fd is handed to the child and kept for the whole
session. A 401 from the API forces a refresh at any time and is not covered (residual risk).
Nothing from ``auth.json`` is ever logged: only fixed reason codes and one duration.
"""

import argparse
import base64
import binascii
import copy
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import threading
import time
from typing import NamedTuple


LOG = logging.getLogger("tg_triage.codex_app_relay")

# Largest client line: the 384 KiB text frame plus 8 MiB of image data URLs, with margin.
CLIENT_LINE_LIMIT = 10 * 1024 * 1024
# Largest server line: a 2 MiB ordinary reply plus the echo of every image the client sent.
SERVER_LINE_LIMIT = 12 * 1024 * 1024
GRACE_S = 3.0

# --- session gate ----------------------------------------------------------------------------------
SESSION_MAX_S = 960  # must equal RuntimeMaxSec of tg-triage-codex-app@.service
CLI_EXPIRY_WINDOW_S = 300  # the CLI refreshes when the access token expires within 5 minutes
CLI_SCHEDULE_S = 8 * 86400  # ... or when last_refresh is older than 8 days
MARGIN_S = 240
HORIZON_S = SESSION_MAX_S + CLI_EXPIRY_WINDOW_S + MARGIN_S  # = 1500
# Never `auth.lock`: the CLI locks that file itself and holding it would deadlock its commit.
LOCK_NAME = "listener-session.lock"
AUTH_FILE_LIMIT = 256 * 1024
GATE_WAIT_S = 8
GATE_BUSY_CODE = -32050  # the lock stayed busy: wait and retry
GATE_ERROR_CODE = -32051  # the lock itself is broken: not a wait, not retried
EXCLUSIVE_GRACE_S = 10
_POLL_S = 0.1
_B64_URL = re.compile(r"[A-Za-z0-9_-]+")
_EXP_MIN, _EXP_MAX = -8334632851200, 8210298412799  # chrono's DateTime<Utc> range, in seconds
_RFC3339 = re.compile(r"(\d{4}-\d{2}-\d{2})[Tt](\d{2}:\d{2}:\d{2})(?:\.(\d+))?([Zz]|[+-]\d{2}:\d{2})",
                      re.ASCII)

# Verified on 0.169.1: this override disables built-ins independently of dynamic tools
# (shell, view_image, goals, multi_agent, web search, apps/connectors, request_user_input).
LOCKED_CONFIG = {
    "features": {"shell_tool": False, "view_image": False, "goals": False, "multi_agent": False,
                 "apps": False},
    "web_search": "disabled",
    "tools": {"experimental_request_user_input": {"enabled": False}},
}
_SANDBOX_POLICY = {"type": "readOnly", "networkAccess": False}
_METHODS = frozenset({"initialize", "account/read", "thread/start", "turn/start"})
# The one definition of a valid model id, ^[A-Za-z0-9._:-]{1,128}$, always matched with fullmatch.
# The config parser and the adapter import it from here, so a model the relay would refuse cannot
# pass the config check.
MODEL_PATTERN = r"[A-Za-z0-9._:-]{1,128}"
MODEL_RE = re.compile(MODEL_PATTERN)
EFFORT_VALUES = ("low", "medium", "high")
_LABEL = re.compile(r"[A-Za-z0-9_./-]{1,64}")
_IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
_MAX_INPUT_ITEMS = 8
_MAX_ID_CHARS = 128
_MAX_MESSAGE_CHARS = 200
_ALLOWED_NOTIFICATION = "initialized"
_CLIENT_NAME = {"name": "listener_code_repro", "version": "1.0.0"}


GD2_NAMES = ("read_ticket", "list_guidance", "read_guidance", "find_modules", "codegraph",
             "search_code", "code_repro", "playwright", "finish")
GD2_TOOLS = [
    dict(type="function", name=name, description=f"Case-scoped {name}. Pass request as a JSON object encoded "
         "in a string, using the QA instructions. Use '{}' for empty arguments.",
         inputSchema=dict(type="object", properties=dict(request=dict(type="string")),
                          required=["request"], additionalProperties=False))
    for name in GD2_NAMES
]
GD2_RESULT_LIMIT = 96 * 1024


class Verdict(NamedTuple):
    action: str  # "forward" to the child, "reply" to the client, or "close" the connection
    frame: bytes | None
    reason: str


class _Invalid(Exception):
    pass


def _dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _label(value):
    """A method name that is safe to log; anything else is reported as `invalid`."""
    return value if type(value) is str and _LABEL.fullmatch(value) else "invalid"


def _error(ident, code, message):
    return _dump({"id": ident, "error": {"code": code, "message": message}})


def _reject_constant(_):
    raise ValueError("invalid constant")


def _valid_id(ident):
    return type(ident) is int or (type(ident) is str and 1 <= len(ident) <= _MAX_ID_CHARS)


def _thread_start(params, workspace):
    if type(params) is not dict:
        raise _Invalid()
    model = params.get("model")
    if type(model) is not str or not MODEL_RE.fullmatch(model):
        raise _Invalid()
    return {"model": model, "cwd": workspace, "sandbox": "read-only", "approvalPolicy": "never",
            "ephemeral": True, "config": copy.deepcopy(LOCKED_CONFIG)}


def _input_item(item):
    if type(item) is not dict:
        raise _Invalid()
    kind = item.get("type")
    if kind == "text" and type(item.get("text")) is str:
        return {"type": "text", "text": item["text"]}
    if kind == "image" and type(item.get("url")) is str:
        head, separator, body = item["url"].partition(";base64,")
        if separator and body and head.startswith("data:") and head[5:] in _IMAGE_MIMES:
            return {"type": "image", "url": item["url"]}
    raise _Invalid()


def _turn_start(params):
    if type(params) is not dict:
        raise _Invalid()
    thread, items = params.get("threadId"), params.get("input")
    if (type(thread) is not str or not 1 <= len(thread) <= _MAX_ID_CHARS
            or type(items) is not list or not 1 <= len(items) <= _MAX_INPUT_ITEMS):
        raise _Invalid()
    rebuilt = {"threadId": thread, "input": [_input_item(item) for item in items],
               "approvalPolicy": "never", "sandboxPolicy": dict(_SANDBOX_POLICY)}
    if "effort" in params:
        effort = params["effort"]
        if type(effort) is not str or effort not in EFFORT_VALUES:
            raise _Invalid()
        rebuilt["effort"] = effort
    if "outputSchema" in params:
        if type(params["outputSchema"]) is not dict:
            raise _Invalid()
        rebuilt["outputSchema"] = params["outputSchema"]
    return rebuilt


def gd2_call(params, thread, turn):
    """Validate both the RPC scope and the exact single-string input envelope."""
    if (type(params) is not dict or not thread or not turn or params.get("threadId") != thread
            or params.get("turnId") != turn or params.get("namespace") is not None
            or params.get("tool") not in GD2_NAMES or type(params.get("callId")) is not str
            or not 1 <= len(params["callId"]) <= 256):
        return False
    args = params.get("arguments")
    return (type(args) is dict and set(args) == {"request"} and type(args["request"]) is str
            and len(args["request"].encode("utf-8")) <= 16 * 1024)


class _Gd2Calls:
    """One ephemeral thread/turn per opted-in connection. No cross-thread result forwarding."""
    def __init__(self):
        self.thread_request = self.turn_request = self.thread = self.turn = None
        self.pending, self.seen, self.call_ids = {}, set(), set()
        self.lock = threading.Lock()

    def start(self, method, ident, params):
        with self.lock:
            if method == "thread/start":
                if self.thread_request is not None:
                    raise _Invalid()
                if params.get("dynamicTools") == GD2_TOOLS:
                    self.thread_request = ident
                    return True
            elif self.thread_request is not None:
                if not self.thread or params["threadId"] != self.thread or self.turn_request is not None:
                    raise _Invalid()
                self.turn_request = ident
        return False

    def observe(self, line):
        if self.thread_request is None:
            return
        message = _json_object(line)
        if type(message) is not dict:
            raise ValueError("invalid server event")
        ident = message.get("id")
        with self.lock:
            if "method" not in message:
                result = message.get("result", {})
                if ident == self.thread_request and self.thread is None:
                    self.thread = result.get("thread", {}).get("id")
                elif self.turn_request is not None and ident == self.turn_request and self.turn is None:
                    self.turn = result.get("turn", {}).get("id")
            elif "id" in message:
                if (message["method"] != "item/tool/call" or not _valid_id(ident)
                        or not gd2_call(message.get("params"), self.thread, self.turn)
                        or ident in self.seen or message["params"]["callId"] in self.call_ids):
                    raise ValueError("unexpected server request")
                self.pending[ident] = message["params"]["tool"]
                self.seen.add(ident)
                self.call_ids.add(message["params"]["callId"])
            elif message["method"] == "turn/completed":
                self.pending.clear()
                self.turn = None

    def consume(self, ident):
        with self.lock:
            return self.pending.pop(ident, None)


def _request(ident, method, params, workspace, calls=None):
    if method not in _METHODS:
        LOG.info("relay refused method=%s", _label(method))
        return Verdict("reply", _error(ident, -32601, "Method not available"), "method_refused")
    try:
        if method == "initialize":
            if type(params) is not dict:
                raise _Invalid()
            rebuilt = {"clientInfo": dict(_CLIENT_NAME), "capabilities": {"experimentalApi": True}}
        elif method == "account/read":
            rebuilt = {"refreshToken": False}
        elif method == "thread/start":
            rebuilt = _thread_start(params, workspace)
            if calls and calls.start(method, ident, params):
                rebuilt["dynamicTools"] = GD2_TOOLS
        else:
            rebuilt = _turn_start(params)
            if calls:
                calls.start(method, ident, rebuilt)
    except _Invalid:
        LOG.info("relay refused params method=%s", method)
        return Verdict("reply", _error(ident, -32602, "Invalid params"), "params_refused")
    return Verdict("forward", _dump({"id": ident, "method": method, "params": rebuilt}), method)


def gd2_screen(url):
    """One inline PNG per Playwright result. No file or network URL in a dynamic tool reply."""
    prefix = "data:image/png;base64,"
    if type(url) is not str or not url.startswith(prefix) or len(url) > len(prefix) + (8 << 20):
        return False
    try:
        data = base64.b64decode(url[len(prefix):], validate=True)
    except (ValueError, binascii.Error):
        return False
    return data.startswith(b"\x89PNG\r\n\x1a\n")


def _response(message, calls=None):
    """Keep screenshots scoped to the outstanding Playwright request on this turn."""
    tool = calls.consume(message["id"]) if calls else None
    if tool and set(message) == {"id", "result"}:
        result = message["result"]
        if type(result) is dict and set(result) == {"contentItems", "success"} and result["success"] is True:
            items = result["contentItems"]
            if (type(items) is list and len(items) in (1, 2) and type(items[0]) is dict
                    and set(items[0]) == {"type", "text"} and items[0]["type"] == "inputText"
                    and type(items[0]["text"]) is str and len(items[0]["text"].encode()) <= GD2_RESULT_LIMIT):
                if len(items) == 1 or (tool == "playwright" and type(items[1]) is dict
                        and set(items[1]) == {"type", "imageUrl"} and items[1]["type"] == "inputImage"
                        and gd2_screen(items[1]["imageUrl"])):
                    return Verdict("forward", _dump(message), "tool_result")
    error = message.get("error")
    if "result" in message or type(error) is not dict:
        return Verdict("close", None, "response_refused")
    code, text = error.get("code"), error.get("message")
    if type(code) is not int or type(text) is not str:
        return Verdict("close", None, "response_refused")
    return Verdict("forward", _error(message["id"], code, text[:_MAX_MESSAGE_CHARS]), "response")


def filter_client_line(line, workspace, *, calls=None):
    """Decide what to do with one client line (without its newline). No I/O or logging of bodies."""
    try:
        message = json.loads(line, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return Verdict("close", None, "invalid_json")
    if type(message) is not dict:
        return Verdict("close", None, "not_an_object")
    has_id, method = "id" in message, message.get("method")
    if "method" in message:
        if type(method) is not str:
            return Verdict("close", None, "invalid_method")
        if not has_id:
            if method == _ALLOWED_NOTIFICATION:
                return Verdict("forward", _dump({"method": method}), method)
            LOG.info("relay refused notification=%s", _label(method))
            return Verdict("close", None, "notification_refused")
        if not _valid_id(message["id"]):
            return Verdict("close", None, "invalid_id")
        return _request(message["id"], method, message.get("params"), workspace, calls)
    if has_id and _valid_id(message["id"]):
        return _response(message, calls)
    return Verdict("close", None, "invalid_message")


class _TooLong(Exception):
    pass


def _read_line(stream, limit):
    """One line without its newline; None at end of stream (a partial last line is dropped)."""
    line = stream.readline(limit + 1)
    if line.endswith(b"\n"):
        return line[:-1]
    if len(line) > limit:
        raise _TooLong()
    return None


class _Sink:
    """A stream that two threads may write to; every frame is written whole and flushed."""

    def __init__(self, stream):
        self._stream = stream
        self._lock = threading.Lock()

    def send(self, frame):
        with self._lock:
            self._stream.write(frame + b"\n")
            self._stream.flush()


# --- session gate code -----------------------------------------------------------------------------

class GateError(Exception):
    """Only a fixed code: `unsupported_platform`, `lock_unavailable` or `lock_invalid`."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Gate(NamedTuple):
    fd: int
    mode: str  # "shared" or "exclusive"
    reason: str


def _no_duplicates(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("duplicate key")
        data[key] = value
    return data


def _json_object(raw):
    """Strict JSON the way serde reads it: valid UTF-8, no duplicate key, no NaN or Infinity."""
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicates, parse_constant=_reject_constant)
    except (ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        return None


def _jwt_exp(token):
    """`exp` of a JWT as the CLI reads it (`decode_jwt_payload` + `StandardJwtClaims`), or None."""
    if type(token) is not str:
        return None
    parts = token.split(".")
    if len(parts) < 3 or not all(parts[:3]):
        return None
    payload = parts[1]
    if not _B64_URL.fullmatch(payload) or len(payload) % 4 == 1:
        return None
    try:
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
    except (ValueError, binascii.Error):
        return None
    # URL_SAFE_NO_PAD refuses non-zero trailing bits: only the canonical text decodes.
    if base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii") != payload:
        return None
    claims = _json_object(raw)
    if type(claims) is not dict:
        return None
    exp = claims.get("exp")
    if type(exp) is not int or not _EXP_MIN <= exp <= _EXP_MAX:
        return None
    return exp


def _last_refresh(value):
    """Epoch seconds of an RFC 3339 string (the CLI writes nanoseconds and `Z`), or None."""
    if type(value) is not str:
        return None
    found = _RFC3339.fullmatch(value)
    if found is None:
        return None
    day, clock, fraction, zone = found.groups()
    zone = "+00:00" if zone in ("Z", "z") else zone
    try:
        stamp = datetime.fromisoformat(f"{day}T{clock}.{(fraction or '')[:6].ljust(6, '0')}{zone}")
        return stamp.astimezone(timezone.utc).timestamp()
    except (ValueError, OverflowError):  # e.g. 9999-12-31T23:59:59-01:00 leaves datetime's range
        return None


def refresh_due(auth_bytes, now):
    """Would the CLI refresh the token during a session that starts at `now`? -> (due, reason).

    Mirrors the CLI's order (`manager.rs`): when the access token's `exp` parses, only `exp`
    decides; otherwise `last_refresh` does. Both are read earlier by `HORIZON_S`, so a session that
    starts before the window ends before the CLI would refresh. `reason` is a fixed word."""
    if type(auth_bytes) is not bytes or len(auth_bytes) > AUTH_FILE_LIMIT:
        return True, "unknown"
    data = _json_object(auth_bytes)
    tokens = data.get("tokens") if type(data) is dict else None
    if type(tokens) is not dict:
        return True, "unknown"
    exp = _jwt_exp(tokens.get("access_token"))
    if exp is not None:
        due = exp - now <= HORIZON_S
        return due, "expiry" if due else "none"
    refreshed = _last_refresh(data.get("last_refresh"))
    if refreshed is not None:
        due = now - refreshed >= CLI_SCHEDULE_S - HORIZON_S
        return due, "scheduled" if due else "none"
    return True, "unknown"


def read_auth(home):
    """The bytes of `home/auth.json`, or None for anything but a small regular file."""
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
             | getattr(os, "O_BINARY", 0))
    try:
        fd = os.open(os.path.join(home, "auth.json"), flags)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as stream:
            fd = None
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > AUTH_FILE_LIMIT:
                return None
            data = stream.read(AUTH_FILE_LIMIT + 1)
    except OSError:
        return None
    finally:
        if fd is not None:
            os.close(fd)
    return data if len(data) <= AUTH_FILE_LIMIT else None


def acquire(home, *, exclusive, wait_s, clock=time.monotonic, sleep=time.sleep):
    """Take the session lock; return the fd, or None when `wait_s` ran out. Raises GateError."""
    try:
        import fcntl
    except ImportError:
        raise GateError("unsupported_platform") from None
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(os.path.join(home, LOCK_NAME), flags, 0o600)
    except OSError:  # includes ELOOP for a symlink
        raise GateError("lock_unavailable") from None
    try:
        try:
            info = os.fstat(fd)
        except OSError:
            raise GateError("lock_unavailable") from None
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise GateError("lock_invalid")
        operation = (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB
        deadline = clock() + wait_s
        while True:
            try:
                fcntl.flock(fd, operation)
                return fd
            except BlockingIOError:
                pass
            except OSError:
                raise GateError("lock_unavailable") from None
            if clock() >= deadline:
                break
            sleep(_POLL_S)
    except BaseException:
        os.close(fd)
        raise
    os.close(fd)
    return None


REGISTRY = "listener-accounts.json"
PROFILE_ID = re.compile(r"[0-9a-f]{32}")


def registry(home):
    """The one atomic selection record. Only its absence denotes a legacy installation."""
    try:
        fd = os.open(Path(home) / REGISTRY, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 32768:
            raise ValueError()
        data = json.loads(stream.read(32769), object_pairs_hook=_no_duplicates)
    if (type(data) is not dict or data.get("v") != 1 or type(data.get("profiles")) is not dict
            or "active" not in data or data["active"] is not None and data["active"] not in data["profiles"]):
        raise ValueError()
    return data


def profile_home(home, key):
    if key == "default":
        return Path(home)
    if not isinstance(key, str) or not PROFILE_ID.fullmatch(key):
        raise ValueError()
    path = Path(home) / ("account-" + key)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or (os.name == "posix" and (
            info.st_uid != os.geteuid() or info.st_mode & 0o077)):
        raise ValueError()
    return path


def active_home(home):
    try:
        data = registry(home)
        return Path(home) if data is None else profile_home(home, data["active"])
    except (OSError, ValueError, TypeError, RecursionError):
        raise GateError("profile_invalid") from None


def enter(home, *, wait_s, now=time.time, read=read_auth, lock=acquire):
    """Decide the mode from `auth.json`, take the lock, return a Gate; None when it stayed busy."""
    data = read(active_home(home))
    due, reason = refresh_due(data, now())
    del data
    mode = "exclusive" if due else "shared"
    fd = lock(home, exclusive=due, wait_s=wait_s)
    # A switch or refresh can finish between the optimistic read and acquiring the root lock.
    if fd is not None and not due:
        try:
            due, reason = refresh_due(read(active_home(home)), now())
        except BaseException:
            os.close(fd)
            raise
        if due:
            os.close(fd)
            mode = "exclusive"
            fd = lock(home, exclusive=True, wait_s=wait_s)
    if fd is None:
        LOG.info("codex gate busy mode=%s", mode)
        return None
    LOG.info("codex gate mode=%s reason=%s", mode, reason)
    return Gate(fd, mode, reason)


class Relay:
    def __init__(self, client_in, client_out, child, workspace, *, grace=None, spawned_at=None):
        self._calls = _Gd2Calls()
        self._client_in = client_in
        self._client = _Sink(client_out)
        self._child = child
        self._server = _Sink(child.stdin)
        self._workspace = workspace
        self._grace = grace
        self._spawned_at = time.monotonic() if spawned_at is None else spawned_at
        self._ready_logged = False
        self._done = threading.Event()
        self._lock = threading.Lock()
        self.reason = None

    def _finish(self, reason):
        with self._lock:
            if self.reason is None:
                self.reason = reason
        self._done.set()

    def _from_client(self):
        try:
            while True:
                line = _read_line(self._client_in, CLIENT_LINE_LIMIT)
                if line is None:
                    return self._finish("client_closed")
                verdict = filter_client_line(line, self._workspace, calls=self._calls)
                if verdict.action == "forward":
                    self._server.send(verdict.frame)
                elif verdict.action == "reply":
                    self._client.send(verdict.frame)
                else:
                    return self._finish(verdict.reason)
        except _TooLong:
            self._finish("client_line_too_long")
        except (OSError, ValueError):
            self._finish("client_io")

    def _from_server(self):
        try:
            while True:
                line = _read_line(self._child.stdout, SERVER_LINE_LIMIT)
                if line is None:
                    return self._finish("server_closed")
                if not self._ready_logged:
                    self._ready_logged = True
                    LOG.info("relay ready_ms=%d", max(0, int((time.monotonic() - self._spawned_at) * 1000)))
                self._calls.observe(line)
                self._client.send(line)
        except _TooLong:
            self._finish("server_line_too_long")
        except (OSError, ValueError):
            self._finish("server_io")

    def _stop_child(self, graceful):
        if graceful:
            try:
                self._child.stdin.close()
                self._child.wait(timeout=GRACE_S if self._grace is None else self._grace)
                return
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        try:
            self._child.kill()
            self._child.wait(timeout=GRACE_S)
        except (OSError, subprocess.SubprocessError):
            pass

    def _guarded(self, pump):
        try:
            pump()
        finally:
            # A pump that ended without a reason must not leave the relay waiting for ever.
            self._finish("internal_error")

    def run(self):
        for pump in (self._from_client, self._from_server):
            threading.Thread(target=self._guarded, args=(pump,), daemon=True).start()
        self._done.wait()
        # A client that hangs up cleanly gets a short grace period; every other end is a kill.
        self._stop_child(graceful=self.reason == "client_closed")
        if self.reason != "client_closed":
            LOG.warning("relay closed reason=%s", self.reason)
            return 1
        return 0


def _command(codex):
    return [codex, "app-server"]


def _spawn(codex, workspace, pass_fds=()):
    home = str(active_home(os.environ["CODEX_HOME"]))
    return subprocess.Popen(_command(codex), stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=workspace,
                            env={**os.environ, "HOME": home, "CODEX_HOME": home}, pass_fds=pass_fds)


def _refuse(stdin, stdout, code=GATE_BUSY_CODE, text="Session gate busy"):
    """Answer the first client request with a fixed gate error, so the client sees a fixed code."""
    try:
        first = _read_line(stdin, CLIENT_LINE_LIMIT)
        message = json.loads(first, parse_constant=_reject_constant) if first is not None else None
        if type(message) is dict and "method" in message and "id" in message and _valid_id(message["id"]):
            stdout.write(_error(message["id"], code, text) + b"\n")
            stdout.flush()
    except (_TooLong, OSError, ValueError, RecursionError):
        pass


def main(argv=None, *, enter=enter, stdin=None, stdout=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--codex", required=True, help="absolute path of the pinned codex launcher")
    parser.add_argument("--workspace", required=True, help="absolute path of the empty read-only workspace")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(levelname)s %(name)s %(message)s")
    if not PurePosixPath(args.codex).is_absolute() or not PurePosixPath(args.workspace).is_absolute():
        parser.error("--codex and --workspace must be absolute POSIX paths")
    stdin = sys.stdin.buffer if stdin is None else stdin
    stdout = sys.stdout.buffer if stdout is None else stdout
    home = os.environ.get("CODEX_HOME", "")
    if not home or "\0" in home or not PurePosixPath(home).is_absolute():
        LOG.error("relay closed reason=codex_home_invalid")
        return 1
    try:
        gate = enter(home, wait_s=GATE_WAIT_S)
    except GateError as error:
        # A broken lock is not a wait: the client must not read it as "busy".
        _refuse(stdin, stdout, GATE_ERROR_CODE, "Session gate error")
        LOG.error("relay closed reason=gate_error code=%s", error.code)
        return 1
    if gate is None:
        _refuse(stdin, stdout)
        # Routine and expected under load: exit 0 so it does not pile up in `systemctl --failed`.
        LOG.info("relay closed reason=gate_busy")
        return 0
    spawned_at = time.monotonic()
    try:
        # The child inherits the lock; this process never closes the fd before it exits.
        child = _spawn(args.codex, args.workspace, pass_fds=(gate.fd,))
    except (OSError, GateError):
        LOG.error("relay could not start the App Server")
        return 1
    # An exclusive session may be refreshing the token: a client that hangs up must not cut the
    # commit of the new tokens short.
    grace = EXCLUSIVE_GRACE_S if gate.mode == "exclusive" else None  # None: GRACE_S
    return Relay(stdin, stdout, child, args.workspace, grace=grace, spawned_at=spawned_at).run()


if __name__ == "__main__":
    status = main()
    logging.shutdown()
    # A pump thread may still be blocked reading a pipe; a normal interpreter exit would then wait for
    # the buffer lock it holds. Every frame is already flushed and the child is already stopped.
    os._exit(status)
