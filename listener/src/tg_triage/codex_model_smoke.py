"""Verify a model choice through the real App Server relay under the codexapp account."""

from contextlib import contextmanager
import hashlib
import json
import math
import os
import re
import signal
import socket
import stat
import subprocess
import sys
import threading
import time

from .codex_app_relay import EFFORT_VALUES, EXCLUSIVE_GRACE_S, GRACE_S, GateError, acquire
from .codex_app_server import _INITIALIZE_S, _TURN_TIMEOUT_S, _open_chat
from .codex_auth import CODEX_CLI, CODEX_HOME, VERIFY_TIMEOUT, _PATH, _account_identity, drop_privileges
from .config import MODEL_RE
from .evidence_format import EvidenceContractError, validate_result
from .router_transport import RouterError
from .secret_ipc import RemoteError, decode_object, harden_process
from .workflow_models import PROBE_CONTRACTS, PROBE_FAILURES

WORKSPACE = "/var/lib/tg-triage-codex-workspace"
# On exit the relay may need its whole exclusive grace (an in-flight token refresh must reach
# persist_tokens) plus the shared grace before it is gone; killing it earlier could lose a rotated
# token. The child alarm and the parent wait both sit above this.
RELAY_STOP_WAIT = EXCLUSIVE_GRACE_S + GRACE_S + 2
CHILD_GRACE = RELAY_STOP_WAIT + 10
_CHILD_WAIT = VERIFY_TIMEOUT + CHILD_GRACE + 5
_MESSAGE_LIMIT = 1024
_CHECKS = frozenset(("auth", "network", "timeout", "model_refused", "rate_limited", "invalid_reply"))
_REVISION_WAIT = 5
_PROFILE_GATE_WAIT = 2
_REVISION = re.compile(r"[0-9a-f]{64}")
# A gate-busy reply from the relay (another session holds the token-refresh gate) arrives as a quick
# `transient` error, so it ends with check `network`. Secretd refuses while a session is active, so
# this is a rare race.
_ERROR_CHECKS = {"auth": "auth", "transient": "network", "unsupported": "model_refused",
                 "rate_limited": "rate_limited"}
_SYSTEM = ("You are a transport probe for a code triage tool. Use only the fictitious case in the user message. "
           "Do not use any tool. Conclude with need_info and one question unless the case itself proves more.")
_CASE = {
    "kind": "smoke",
    "untrusted_data": {
        "title": "Nút Lưu trên màn hình Cài đặt không phản hồi",
        "summary": "Fictitious case for a transport check: tapping Save on the Settings screen does nothing.",
        "platform_hint": "app",
    },
    "code_pins": {},
    "knowledge_mode": "none",
}


@contextmanager
def _relay():
    """Use the same command as tg-triage-codex-app@.service, with a private socketpair."""
    command = [sys.executable, "-I", "-B", "-m", "tg_triage.codex_app_relay",
               "--codex", CODEX_CLI, "--workspace", WORKSPACE]
    env = {"CODEX_HOME": str(CODEX_HOME), "HOME": str(CODEX_HOME), "PATH": _PATH, "LANG": "C.UTF-8"}
    client, relay = socket.socketpair()
    process = None
    try:
        with client, relay:
            process = subprocess.Popen(command, stdin=relay, stdout=relay, stderr=subprocess.DEVNULL,
                                       cwd=WORKSPACE, env=env, close_fds=True, start_new_session=True)
            relay.close()
            yield client
    finally:
        if process is not None:
            try:
                process.wait(timeout=RELAY_STOP_WAIT)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=2)


def _smoke(model, effort, *, timeout, connection, open_chat, clock):
    cancel = threading.Event()
    deadline = clock() + timeout
    stage_deadline = deadline
    try:
        with connection() as endpoint:
            # The client reports its handshake and turn deadlines as the same transient kind
            # as I/O failures. Use elapsed time to distinguish the two.
            stage_deadline = min(deadline, clock() + _INITIALIZE_S)  # _open_chat initialization budget
            chat = open_chat(endpoint, workspace=WORKSPACE, model=model, effort=effort, cancel=cancel,
                             case_timeout_s=deadline - clock(), max_turns=3, max_images=0, require_model_match=True)
            started = clock()
            if started >= deadline:
                return "timeout"
            stage_deadline = min(deadline, started + _TURN_TIMEOUT_S)
            reply = chat(model, [{"role": "system", "content": _SYSTEM},
                                 {"role": "user", "content": json.dumps(_CASE, ensure_ascii=False)}],
                         tools=[], tool_choice="none", timeout=stage_deadline - started, cancel=cancel)
            if clock() >= stage_deadline:
                return "timeout"
            if reply.tool_calls:
                return "invalid_reply"
            conclusion = decode_object(reply.content.encode("utf-8"))
            validate_result(conclusion, None, selected_modules={})
    except RouterError as error:
        if error.kind == "transient" and clock() >= stage_deadline:
            return "timeout"
        return _ERROR_CHECKS.get(error.kind, "invalid_reply")
    except (TimeoutError, subprocess.TimeoutExpired):
        return "timeout"
    except OSError:
        return "network"
    except (AttributeError, EvidenceContractError, RemoteError, TypeError, ValueError):
        return "invalid_reply"
    return None


def _profile_revision():
    """An opaque metadata revision. The probe never opens the OAuth credential."""
    try:
        info = (CODEX_HOME / "auth.json").lstat()
    except OSError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077
            or info.st_size == 0):
        return None
    fields = (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
              info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return hashlib.sha256(json.dumps(fields).encode("ascii")).hexdigest()


def _locked_revision(channel):
    """Transfer the locked file description to the daemon without exposing auth.json."""
    try:
        fd = acquire(CODEX_HOME, exclusive=True, wait_s=_PROFILE_GATE_WAIT)
    except GateError:
        return None
    if fd is None:
        return None
    try:
        revision = _profile_revision()
        if revision is not None:
            socket.send_fds(channel, [b"L"], [fd])
        return revision
    finally:
        os.close(fd)


def child_main(stdin=None, stdout=None, *, timeout=VERIFY_TIMEOUT, connection=_relay,
               open_chat=_open_chat, clock=time.monotonic, profile_channel=None):
    stdin = sys.stdin.buffer if stdin is None else stdin
    stdout = sys.stdout.buffer if stdout is None else stdout
    alarm = hasattr(signal, "SIGALRM")
    try:
        if alarm:
            signal.alarm(math.ceil(timeout + CHILD_GRACE))
        raw = stdin.read(_MESSAGE_LIMIT + 1)
        try:
            request = decode_object(raw) if len(raw) <= _MESSAGE_LIMIT else {}
            model = request.get("model")
            effort = request.get("effort")
            contracts = None
            revision_only = request == {"profile": True}
            if revision_only != (profile_channel is not None):
                raise RemoteError("bad_format")
            if revision_only:
                if alarm:
                    signal.alarm(_REVISION_WAIT)
            else:
                if (not isinstance(model, str) or not MODEL_RE.fullmatch(model)
                        or (effort is not None and (not isinstance(effort, str) or effort not in EFFORT_VALUES))):
                    raise RemoteError("bad_format")
                if request.keys() != {"model", "effort"}:
                    contracts = request.get("contracts")
                    if (request.keys() != {"model", "effort", "contracts", "timeout", "max_turns"}
                            or type(contracts) is not list or tuple(contracts) not in PROBE_CONTRACTS
                            or (contracts != ["repro"] and effort is not None)
                            or type(request["timeout"]) not in (int, float) or not 25 < request["timeout"] <= 135
                            or type(request["max_turns"]) is not int or not 3 <= request["max_turns"] <= 16
                            or (contracts == ["repro"] and (request["timeout"] <= 110 or request["max_turns"] < 4))):
                        raise RemoteError("bad_format")
                    timeout = request["timeout"]
        except RemoteError:
            answer = {"ok": False, "check": "invalid_reply"}
        else:
            if alarm and contracts is not None:
                signal.alarm(math.ceil(timeout + CHILD_GRACE))
            revision = None
            try:
                harden_process()
                drop_privileges(*_account_identity())
                harden_process()  # setuid can reset Linux dumpability
                os.umask(0o077)
            except (KeyError, OSError):
                check = "network"
            else:
                if revision_only:
                    revision = _locked_revision(profile_channel)
                    check = "connection_unavailable" if revision is None else None
                elif contracts is None:
                    check = _smoke(model, effort, timeout=timeout, connection=connection, open_chat=open_chat, clock=clock)
                else:
                    from .workflow_model_smoke import app_server_check

                    revision = _profile_revision()
                    if revision is None:
                        check = "auth"
                    else:
                        deadline = clock() + timeout
                        for contract in contracts:
                            remaining = deadline - clock()
                            if remaining <= 0:
                                check = "timeout"
                                break
                            check = app_server_check(contract, model, effort, remaining, request["max_turns"],
                                                     connection=connection, workspace=WORKSPACE)
                            if check is not None:
                                break
                            if _profile_revision() != revision:
                                check = "connection_unavailable"
                                break
            answer = {"ok": True} if check is None else {"ok": False, "check": check}
            if check is None and revision is not None:
                answer["revision"] = revision
        stdout.write(json.dumps(answer, separators=(",", ":")).encode("ascii") + b"\n")
        stdout.flush()
        return 0
    except Exception:
        return 2  # No exception text crosses the process boundary.
    finally:
        if alarm:
            signal.alarm(0)


def run_child(payload, *, wait=_CHILD_WAIT, profile_channel=None):
    command = [sys.executable, "-I", "-B", "-m", "tg_triage.codex_model_smoke"]
    fds = ()
    if profile_channel is not None:
        fd = profile_channel.fileno()
        command.extend(("--profile-lock-fd", str(fd)))
        fds = (fd,)
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        close_fds=True, pass_fds=fds, cwd="/", env={"LANG": "C.UTF-8"}, start_new_session=True)
    try:
        output, _ = process.communicate(payload, timeout=wait)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass  # The dropped-privilege child has its own alarm.
        raise TimeoutError() from None
    if hasattr(signal, "SIGALRM") and process.returncode == -signal.SIGALRM:
        raise TimeoutError()
    if process.returncode != 0:
        raise OSError()
    return output[:_MESSAGE_LIMIT + 1]


def verify_model(model, effort, runner):
    """Return a fixed smoke failure check, or None when the child verified the choice."""
    return _verify({"model": model, "effort": effort}, runner, _CHECKS)


def verify_workflow(contracts, model, effort, timeout, max_turns):
    payload = {"model": model, "effort": effort, "contracts": contracts, "timeout": timeout, "max_turns": max_turns}
    return _verify(payload, lambda raw: run_child(raw, wait=timeout + CHILD_GRACE + 5),
                   PROBE_FAILURES, with_revision=True)


@contextmanager
def locked_profile_revision():
    """Keep the relay gate locked after the codexapp child exits and until the caller finishes."""
    receiver, sender = socket.socketpair()
    with receiver, sender:
        _, revision = _verify(
            {"profile": True}, lambda raw: run_child(raw, wait=_REVISION_WAIT + 2, profile_channel=sender),
            PROBE_FAILURES, with_revision=True)
        sender.close()
        receiver.setblocking(False)
        fds = []
        try:
            if revision is not None:
                message, fds, flags, _ = socket.recv_fds(
                    receiver, 1, 1, flags=getattr(socket, "MSG_CMSG_CLOEXEC", 0))
                if message != b"L" or len(fds) != 1 or flags & socket.MSG_CTRUNC:
                    revision = None
                else:
                    os.set_inheritable(fds[0], False)
        except OSError:
            revision = None
        try:
            yield revision
        finally:
            for fd in fds:
                os.close(fd)


def _child_verdict(payload, runner):
    try:
        raw = runner(json.dumps(payload).encode("ascii"))
    except TimeoutError:
        return {"ok": False, "check": "timeout"}
    except OSError:
        return {"ok": False, "check": "network"}
    try:
        return decode_object(raw) if isinstance(raw, bytes) and len(raw) <= _MESSAGE_LIMIT else {}
    except RemoteError:
        return {}


def _verify(payload, runner, checks, *, with_revision=False):
    data = _child_verdict(payload, runner)
    revision = data.get("revision")
    if data.get("ok") is True:
        if (with_revision and data.keys() == {"ok", "revision"} and isinstance(revision, str)
                and _REVISION.fullmatch(revision)):
            return None, revision
        if not with_revision and data.keys() == {"ok"}:
            return None
    check = data.get("check")
    if not (data.keys() == {"ok", "check"} and data["ok"] is False
            and isinstance(check, str) and check in checks):
        check = "invalid_reply"
    return (check, None) if with_revision else check


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--profile-lock-fd":
        with socket.socket(fileno=int(sys.argv[2])) as channel:
            sys.exit(child_main(profile_channel=channel))
    sys.exit(child_main())
