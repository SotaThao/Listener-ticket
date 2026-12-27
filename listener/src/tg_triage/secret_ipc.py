"""The bounded, one-frame local protocol for credential rotation."""

from dataclasses import dataclass
import ctypes
import json
import os
from pathlib import Path
import platform
import re
import select
import socket
import struct
import sys
import time

from .codex_model import CLEAR_BACKUP, CODEX_MODEL_NAME, parse_route
from . import workflow_models
from .secrets_store import AUDIT_BLOCK_MESSAGES, CODEX_NAME, parse_expiry


DEFAULT_SOCKET = Path("/run/tg-triage-secretd/secretd.sock")
ADMIN_GROUP = "tg-triage-admin-ipc"
ADMIN_CGROUP = b"0::/system.slice/tg-triage-admin.service"
MAX_FRAME = 16 * 1024
VERSION = 1
MAX_VALUE = 4096
# Only `codex-auth` (an auth.json) has larger limits: 64 KiB of value, and a frame with room for
# the worst case of JSON escaping (6 bytes per character) plus the other fields. Use
# value_limit(name) / frame_limit(name); MAX_VALUE and MAX_FRAME stay the limits of every other key.
MAX_CODEX_VALUE = 64 * 1024
MAX_CODEX_FRAME = 6 * MAX_CODEX_VALUE + 4096
WRITE_NAMES = frozenset((
    "gh-token", "tg-api-id", "tg-api-hash", "tg-proxy-secret",
    "model-key.json", "router-key", "assistant-github-token", CODEX_NAME, CODEX_MODEL_NAME,
    *workflow_models.WORKFLOWS,
))
MODEL_NAMES = frozenset((CODEX_MODEL_NAME, *workflow_models.WORKFLOWS))
WRITE_OPS = frozenset(("set", "rollback"))
JOB_OPS = WRITE_OPS | {"check"}
SUBMISSION_OPS = JOB_OPS | {"profile", "main_project"}
# The last five are the fixed reasons a codex-auth verification can fail (`verify_failed`, or
# `previous_invalid` on rollback).
CODEX_CHECKS = ("auth", "network", "timeout", "unsupported", "cli_missing")
PROFILE_CHECKS = (*CODEX_CHECKS, "cancelled", "identity")
PROFILE_ACTIONS = ("add", "login", "check", "use", "remove")
PROFILE_ALIAS = re.compile(r"[a-z][a-z0-9_-]{0,31}")
PROFILE_RESULTS = {"add": "account_added", "login": "account_signed_in", "check": "account_verified",
                   "use": "account_switched", "remove": "account_removed"}
CHECKS = frozenset(("pending", "verified", "format_only", "write_unconfirmed", "skipped", "failed",
                    *PROFILE_CHECKS, *workflow_models.PROBE_FAILURES, None))
PHASES = frozenset((
    "queued", "validating", "verifying", "saving", "stopping", "starting", "health",
    "restoring", "rollback_stopping", "rollback_starting", "rollback_health", "done",
))
OUTCOMES = frozenset((
    "ok_restarted", "saved_next_start", "restart_failed_rolled_back", "rollback_failed",
    "recovery_required", "restart_interrupted", "rollback_restart_failed", "bad_format",
    "verify_failed", "config_invalid_rolled_back", "write_failed_rolled_back",
    "bot_state_changed", "interrupted_no_change", "no_previous", "previous_changed",
    "model_changed", "previous_invalid", "code_repro_busy", "model_staged", *PROFILE_RESULTS.values(),
))
MODEL_CHECK_OUTCOMES = frozenset(("model_verified", "verify_failed", "model_changed", "interrupted_no_change"))
_FIELDS = {
    "main_project": frozenset(("id", "actor", "kind", "ref", "public", "bot_ref")),
    "password": frozenset(("old", "new")),
    "status": frozenset(),
    "prices": frozenset(),
    "price_models": frozenset(),
    "price_change": frozenset(("actor", "revision", "change")),
    "profile": frozenset(("id", "actor", "name", "operation", "alias", "ref")),
    "device": frozenset(("id", "actor", "name")),
    "cancel": frozenset(("id", "actor", "name")),
    "history": frozenset(),
    "job_status": frozenset(("id",)),
    "set": frozenset(("id", "name", "actor", "value", "expires_at", "verify", "restart",
                      "bot_ref", "model_ref")),
    "rollback": frozenset(("id", "name", "actor", "restart", "bot_ref", "prev_ref")),
    "check": frozenset(("id", "name", "actor", "value", "expires_at", "verify", "restart",
                        "bot_ref", "model_ref")),
}
_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_ACTOR = re.compile(r"admin-ui\.[0-9a-f]{12}")
_REF = re.compile(r"[0-9a-f]{32,64}")
PUBLIC_ERRORS = frozenset((
    "settings_changed", "accounts_changed", "account_conflict",
    "bad_request", "bad_format", "unknown_secret", "busy", "code_repro_busy", "bot_state_changed",
    "no_previous", "previous_changed", "previous_invalid", "model_changed", "idempotency_conflict",
    "rate_limited", "write_not_ready", "history_unavailable", "job_not_found", "job_expired",
    "helper_incompatible", "helper_unavailable", "submission_unknown",
    *AUDIT_BLOCK_MESSAGES,
))


class RemoteError(Exception):
    def __init__(self, code, retry_after=None):
        self.code = code if isinstance(code, str) and code in PUBLIC_ERRORS else "helper_incompatible"
        self.retry_after = retry_after if type(retry_after) is int and 0 < retry_after <= 3600 else None
        super().__init__(self.code)


def value_limit(name):
    return MAX_CODEX_VALUE if name == CODEX_NAME else MAX_VALUE


def frame_limit(name):
    return MAX_CODEX_FRAME if name == CODEX_NAME else MAX_FRAME


def valid_id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _is_ref(value):
    return isinstance(value, str) and _REF.fullmatch(value) is not None


def _members(pairs):
    data = {}
    for key, val in pairs:
        if key in data:
            raise ValueError()
        data[key] = val
    return data


def _nonfinite(_):
    raise ValueError()


def decode_object(raw):
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_members, parse_constant=_nonfinite)
        if type(data) is not dict:
            raise ValueError()
        return data
    except (ValueError, RecursionError):
        raise RemoteError("bad_request") from None


def validate_args(op, args):
    if not isinstance(op, str) or op not in _FIELDS or type(args) is not dict or args.keys() != _FIELDS[op]:
        raise RemoteError("bad_request")
    if op == "price_change":
        if (not isinstance(args["actor"], str) or not _ACTOR.fullmatch(args["actor"])
                or not _is_ref(args["revision"]) or type(args["change"]) is not dict):
            raise RemoteError("bad_request")
        return
    if op in ("status", "history", "prices", "price_models"):
        return
    if op == "password":
        try:
            if not all(isinstance(v, str) and 0 < len(v.encode()) <= 1024 for v in args.values()) or len(args["new"]) < 12:
                raise RemoteError("bad_request")
        except UnicodeError:
            raise RemoteError("bad_request") from None
        return
    if not valid_id(args["id"]):
        raise RemoteError("bad_request")
    if op == "main_project":
        from .admin_people import OWNER
        if (args["actor"] != OWNER or args["kind"] not in ("groups", "repo", "rollback")
                or type(args["public"]) is not bool or not _is_ref(args["ref"]) or not _is_ref(args["bot_ref"])):
            raise RemoteError("bad_request")
        return
    if op == "job_status":
        return
    if op in ("profile", "device", "cancel"):
        if (args["name"] != CODEX_NAME or not isinstance(args["actor"], str)
                or not _ACTOR.fullmatch(args["actor"])):
            raise RemoteError("bad_request")
        if op == "profile" and (args["operation"] not in PROFILE_ACTIONS or not _is_ref(args["ref"])
                                or not isinstance(args["alias"], str) or not PROFILE_ALIAS.fullmatch(args["alias"])):
            raise RemoteError("bad_request")
        return
    name, actor, restart, bot = (args[k] for k in ("name", "actor", "restart", "bot_ref"))
    if not isinstance(name, str) or name not in WRITE_NAMES:
        raise RemoteError("unknown_secret")
    if op == "check" and name not in MODEL_NAMES:
        raise RemoteError("bad_request")
    if not isinstance(actor, str) or not _ACTOR.fullmatch(actor) or type(restart) is not bool:
        raise RemoteError("bad_request")
    if (restart and not _is_ref(bot)) or (not restart and bot is not None):
        raise RemoteError("bad_request")
    if (name == CODEX_NAME or name in MODEL_NAMES) and restart:
        raise RemoteError("bad_request")
    if op == "rollback":
        if not _is_ref(args["prev_ref"]):
            raise RemoteError("bad_request")
        return
    model_ref = args["model_ref"]
    needs_ref = name == "model-key.json" or name in workflow_models.WORKFLOWS
    if (needs_ref and not _is_ref(model_ref)) or (not needs_ref and model_ref is not None):
        raise RemoteError("bad_request")
    value = args["value"]
    if (name == CODEX_NAME or name in MODEL_NAMES) and args["expires_at"] is not None:
        raise RemoteError("bad_request")
    try:
        if not isinstance(value, str) or not 0 < len(value.encode("utf-8")) <= value_limit(name):
            raise ValueError()
        if args["expires_at"] is not None:
            parse_expiry(args["expires_at"])
    except ValueError:  # UnicodeEncodeError is one
        raise RemoteError("bad_format") from None
    if type(args["verify"]) is not bool:
        raise RemoteError("bad_request")
    if name in workflow_models.WORKFLOWS:
        if not args["verify"]:
            raise RemoteError("bad_request")
        try:
            workflow_models.pair(value, name=name)
        except (ValueError, RecursionError):
            raise RemoteError("bad_format") from None
    if name == CODEX_MODEL_NAME:
        if not args["verify"]:
            raise RemoteError("bad_request")
        try:
            _, _, custom, backup, _ = parse_route(value, allow_clear=True)
            # Preserve the legacy preset set payload that accepted one final LF.
            if value.endswith("\n") and (
                custom or backup or value.removesuffix("\n").endswith(CLEAR_BACKUP) or op == "check"
            ):
                raise ValueError()
        except ValueError:
            raise RemoteError("bad_format") from None


def decode_request(frame):
    if frame.keys() != {"v", "op", "args"}:
        raise RemoteError("bad_request")
    if type(frame["v"]) is not int or frame["v"] != VERSION:
        raise RemoteError("helper_incompatible")
    op, args = frame["op"], frame["args"]
    validate_args(op, args)
    if type(args.get("name")) is not str or args["name"] != CODEX_NAME:
        # The socket reads up to MAX_CODEX_FRAME so codex-auth fits; nothing else may use that room.
        size = len(json.dumps(frame, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        if size > MAX_FRAME:
            raise RemoteError("bad_request")
    return op, args


def _timeout(conn, deadline):
    remain = deadline - time.monotonic()
    if remain <= 0:
        raise TimeoutError()
    conn.settimeout(remain)


def _recv(conn, size, deadline):
    data = bytearray()
    while len(data) < size:
        _timeout(conn, deadline)
        block = conn.recv(size - len(data))
        if not block:
            raise RemoteError("bad_request")
        data.extend(block)
    return bytes(data)


def read_frame(conn, deadline, limit=MAX_FRAME):
    size = struct.unpack("!I", _recv(conn, 4, deadline))[0]
    if not 1 <= size <= limit:
        raise RemoteError("bad_request")
    raw = _recv(conn, size, deadline)
    _timeout(conn, deadline)
    if conn.recv(1):
        raise RemoteError("bad_request")
    return decode_object(raw)


def send_frame(conn, data, deadline, limit=MAX_FRAME):
    try:
        payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError):
        raise RemoteError("bad_request") from None
    if not 1 <= len(payload) <= limit:
        raise RemoteError("bad_request")
    _timeout(conn, deadline)
    conn.sendall(struct.pack("!I", len(payload)) + payload)
    conn.shutdown(socket.SHUT_WR)


def peer_credentials(conn):
    if sys.platform != "linux" or not hasattr(socket, "SO_PEERCRED"):
        raise OSError("peer credentials unavailable")
    return struct.unpack("=iII", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))


def _peer_pidfd_option():
    if sys.platform != "linux":
        raise OSError("peer pidfd unavailable")
    option = getattr(socket, "SO_PEERPIDFD", None)
    if option is not None:
        return option
    # Linux asm-generic UAPI. Do not guess for architectures with a different SOL_SOCKET ABI.
    if platform.machine().lower() not in ("x86_64", "amd64", "i386", "i686", "aarch64", "arm64", "riscv64"):
        raise OSError("peer pidfd unavailable")
    return 77


def read_cgroup(pid):
    with open(f"/proc/{pid}/cgroup", "rb") as stream:
        return stream.read(4097)


@dataclass
class Peer:
    pid: int
    fd: int
    cgroup: bytes = ADMIN_CGROUP

    @classmethod
    def connect(cls, conn, *, uid, gid, cgroup=ADMIN_CGROUP):
        pid, actual_uid, actual_gid = peer_credentials(conn)
        if pid <= 0 or (actual_uid, actual_gid) != (uid, gid):
            raise PermissionError("peer not permitted")
        # Pin the kernel's socket peer, never open a pidfd using an unpinned numeric PID.
        fd = conn.getsockopt(socket.SOL_SOCKET, _peer_pidfd_option())
        try:
            os.set_inheritable(fd, False)
            peer = cls(pid, fd, cgroup)
            peer.check()
            return peer
        except BaseException:
            os.close(fd)
            raise

    def check(self):
        poller = select.poll()
        poller.register(self.fd, select.POLLIN)
        if poller.poll(0):
            raise PermissionError("peer exited")
        identity = read_cgroup(self.pid)
        if identity != self.cgroup + b"\n" or poller.poll(0):
            raise PermissionError("peer not permitted")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        os.close(self.fd)


def harden_process():
    if sys.platform == "linux":
        # PR_SET_DUMPABLE=0 also handles piped coredumps, unlike RLIMIT_CORE alone.
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(4, 0, 0, 0, 0) != 0:
            raise OSError("process hardening unavailable")


def request(op, args=None, *, path=DEFAULT_SOCKET):
    args = {} if args is None else args
    validate_args(op, args)
    sent = False
    try:
        start = time.monotonic()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            _timeout(conn, start + 1)
            conn.connect(os.fspath(path))
            pid, uid, _ = peer_credentials(conn)
            if uid != 0 or pid <= 0:
                raise RemoteError("helper_incompatible")
            sent = True
            send_frame(conn, {"v": VERSION, "op": op, "args": args}, start + 1,
                       frame_limit(args.get("name")))
            try:
                response = read_frame(conn, start + 3, MAX_CODEX_FRAME if op == "prices" else MAX_FRAME)
            except RemoteError:
                if op in SUBMISSION_OPS:
                    raise RemoteError("submission_unknown") from None
                raise RemoteError("helper_incompatible") from None
    except (AttributeError, OSError):
        raise RemoteError("submission_unknown" if sent and op in SUBMISSION_OPS else "helper_unavailable") from None
    if type(response.get("v")) is not int or response["v"] != VERSION or type(response.get("ok")) is not bool:
        raise RemoteError("helper_incompatible")
    if response["ok"] and response.keys() == {"v", "ok", "data"} and type(response["data"]) is dict:
        return response["data"]
    error = response.get("error")
    if response.keys() == {"v", "ok", "error"} and not response["ok"] and type(error) is dict:
        raise RemoteError(error.get("code"), error.get("retry_after"))
    raise RemoteError("helper_incompatible")
