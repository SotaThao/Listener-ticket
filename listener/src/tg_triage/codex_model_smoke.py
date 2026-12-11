"""Verify a model choice through the real App Server relay under the codexapp account."""

from contextlib import contextmanager
import json
import math
import os
import signal
import socket
import subprocess
import sys
import threading
import time

from .codex_app_relay import EFFORT_VALUES, EXCLUSIVE_GRACE_S, GRACE_S
from .codex_app_server import _INITIALIZE_S, _TURN_TIMEOUT_S, _open_chat
from .codex_auth import CODEX_CLI, CODEX_HOME, VERIFY_TIMEOUT, _PATH, _account_identity, drop_privileges
from .config import MODEL_RE
from .evidence_format import EvidenceContractError, validate_result
from .router_transport import RouterError
from .secret_ipc import RemoteError, decode_object, harden_process

WORKSPACE = "/var/lib/tg-triage-codex-workspace"
# On exit the relay may need its whole exclusive grace (an in-flight token refresh must reach
# persist_tokens) plus the shared grace before it is gone; killing it earlier could lose a rotated
# token. The child alarm and the parent wait both sit above this.
RELAY_STOP_WAIT = EXCLUSIVE_GRACE_S + GRACE_S + 2
CHILD_GRACE = RELAY_STOP_WAIT + 10
_CHILD_WAIT = VERIFY_TIMEOUT + CHILD_GRACE + 5
_MESSAGE_LIMIT = 1024
_CHECKS = frozenset(("auth", "network", "timeout", "model_refused", "rate_limited", "invalid_reply"))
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


def child_main(stdin=None, stdout=None, *, timeout=VERIFY_TIMEOUT, connection=_relay,
               open_chat=_open_chat, clock=time.monotonic):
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
            if (request.keys() != {"model", "effort"} or not isinstance(model, str) or not MODEL_RE.fullmatch(model)
                    or (effort is not None and (not isinstance(effort, str) or effort not in EFFORT_VALUES))):
                raise RemoteError("bad_format")
        except RemoteError:
            check = "invalid_reply"
        else:
            try:
                harden_process()
                drop_privileges(*_account_identity())
                harden_process()  # setuid can reset Linux dumpability
                os.umask(0o077)
            except (KeyError, OSError):
                check = "network"
            else:
                check = _smoke(model, effort, timeout=timeout, connection=connection, open_chat=open_chat, clock=clock)
        answer = {"ok": True} if check is None else {"ok": False, "check": check}
        stdout.write(json.dumps(answer, separators=(",", ":")).encode("ascii") + b"\n")
        stdout.flush()
        return 0
    except Exception:
        return 2  # No exception text crosses the process boundary.
    finally:
        if alarm:
            signal.alarm(0)


def run_child(payload, *, wait=_CHILD_WAIT):
    process = subprocess.Popen(
        [sys.executable, "-I", "-B", "-m", "tg_triage.codex_model_smoke"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        close_fds=True, cwd="/", env={"LANG": "C.UTF-8"}, start_new_session=True)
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
    try:
        raw = runner(json.dumps({"model": model, "effort": effort}).encode("ascii"))
    except TimeoutError:
        return "timeout"
    except OSError:
        return "network"
    try:
        data = decode_object(raw) if isinstance(raw, bytes) and len(raw) <= _MESSAGE_LIMIT else {}
    except RemoteError:
        return "invalid_reply"
    if data.keys() == {"ok"} and data["ok"] is True:
        return None
    check = data.get("check")
    if (data.keys() == {"ok", "check"} and data["ok"] is False
            and isinstance(check, str) and check in _CHECKS):
        return check
    return "invalid_reply"


if __name__ == "__main__":
    sys.exit(child_main())
