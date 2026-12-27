"""One rotation transaction for CLI and the socket worker."""

from dataclasses import dataclass, field, replace
from contextlib import nullcontext
from datetime import datetime, timezone
import re
import subprocess
import threading
import time
from uuid import uuid4

from .codex_auth import validate_auth_json
from .codex_model import CODEX_MODEL_NAME
from .workflow_models import WORKFLOWS
from .config import ConfigError
from .secret_ipc import PROFILE_RESULTS, RemoteError
from .secrets_store import CODEX_NAME, AuditError, SecretError, format_value, parse_expiry

BOT_UNIT = "tg-triage"
ADMIN_UNIT = "tg-triage-admin"
HEALTH_WAIT = 30
STOP_TIMEOUT = 180
START_TIMEOUT = 60
SHOW_TIMEOUT = 60
IPC_SHOW_TIMEOUT = 1.5
_ACTIVE_CODEX_APP_UNITS = (
    "systemctl", "list-units", "tg-triage-codex-app@*.service",
    "--state=active,activating,deactivating,reloading", "--no-legend", "--plain", "--no-pager",
)
_JOURNAL_TIMEOUT = 60
_JOURNAL_CHUNK = 64 * 1024
_UNIT_PROPERTIES = ("MainPID", "NRestarts", "ActiveState", "SubState", "InvocationID", "Job")
_INVOCATION = re.compile(r"[0-9a-f]{32}")
_PROCESS_ERRORS = (OSError, subprocess.SubprocessError, ValueError, KeyError)
_HEALTH_ERRORS = (" ERROR ", "Traceback", "RulesHalt")
_JOURNAL_MARKERS = tuple(marker.encode("ascii") for marker in _HEALTH_ERRORS)
_MARKER_OVERLAP = max(map(len, _JOURNAL_MARKERS)) - 1

_LEGACY_RESULTS = {
    "saved_next_start": "not_requested", "ok_restarted": "ok",
    "config_invalid_rolled_back": "validation_failed_rolled_back",
    "restart_failed_rolled_back": "unhealthy_rolled_back",
    "restart_interrupted": "unhealthy_rollback_interrupted",
    "rollback_restart_failed": "unhealthy_rollback_restart_failed",
}


@dataclass(frozen=True)
class Unit:
    state: str
    substate: str
    pid: int
    restarts: int
    instance: str | None
    pending: bool

    def public(self):
        if self.state == "active" and self.substate == "running" and self.pid > 0 and self.instance:
            return {"state": "running" if not self.pending else "transitioning",
                    "pid": self.pid, "instance": self.instance}
        if self.state in ("inactive", "failed") and not self.pending:
            return {"state": "stopped", "pid": None, "instance": None}
        return {"state": "transitioning", "pid": None, "instance": None}


@dataclass(frozen=True)
class Health:
    reason: str
    pid: int | None = None
    instance: str | None = None
    observed: Unit | None = None


def _scan_journal(command, timeout):
    """Scan all matching entries with constant memory. Only fixed markers escape."""
    found = set()
    read_error = threading.Event()
    deadline = time.monotonic() + timeout
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env={"LANG": "C.UTF-8"}) as process:
        def scan():
            tail = b""
            try:
                while block := process.stdout.read1(_JOURNAL_CHUNK):
                    window = tail + block
                    found.update(marker for marker in _JOURNAL_MARKERS if marker in window)
                    tail = window[-_MARKER_OVERLAP:]
            except (OSError, ValueError):
                read_error.set()

        reader = threading.Thread(target=scan, name="secrets-journal-scan", daemon=True)
        reader.start()
        try:
            code = process.wait(timeout=max(0, deadline - time.monotonic()))
        except BaseException:
            process.kill()
            process.wait()
            raise
        finally:
            reader.join(timeout=max(0, deadline - time.monotonic()))
    if reader.is_alive():
        raise TimeoutError("unit health journal timed out")
    if code != 0 or read_error.is_set():
        raise OSError("unit health journal unavailable")
    return "\n".join(marker.decode("ascii") for marker in _JOURNAL_MARKERS if marker in found)


def health_command(argv, *, timeout=None):
    tool, verb = argv[:2]
    list_codex_units = tuple(argv) == _ACTIVE_CODEX_APP_UNITS
    if tool == "systemctl":
        if not list_codex_units and (argv[2] not in (BOT_UNIT, ADMIN_UNIT) or verb not in ("show", "stop", "start")):
            raise ValueError("unexpected systemd operation")
        command = ["/usr/bin/systemctl", *argv[1:]]
        if verb in ("stop", "start"):
            command.append("--job-mode=fail")
        if timeout is None:
            timeout = {"stop": STOP_TIMEOUT, "start": START_TIMEOUT, "show": SHOW_TIMEOUT,
                       "list-units": IPC_SHOW_TIMEOUT}[verb]
    elif tool == "journalctl" and verb == "-u" and argv[2] in (BOT_UNIT, ADMIN_UNIT):
        command = ["/usr/bin/journalctl", *argv[1:]]
        timeout = _JOURNAL_TIMEOUT if timeout is None else timeout
    else:
        raise ValueError("unexpected health operation")
    try:
        if tool == "journalctl":
            return _scan_journal(command, timeout)
        result = subprocess.run(command, check=True, capture_output=True, encoding="utf-8",
                                errors="replace", timeout=timeout, env={"LANG": "C.UTF-8"})
    except subprocess.TimeoutExpired:
        raise TimeoutError("unit query or transition timed out") from None
    except subprocess.SubprocessError:
        raise OSError("unit query or transition failed") from None
    if list_codex_units and result.stderr.strip():
        raise OSError("unit query did not return a clean list")
    return result.stdout


def codex_app_smoke_blocked(run=None):
    """Allow a smoke only after a successful, empty active-instance query."""
    run = health_command if run is None else run
    try:
        output = run(list(_ACTIVE_CODEX_APP_UNITS))
    except _PROCESS_ERRORS:
        return True
    return not isinstance(output, str) or bool(output.strip())


def unit_status(unit, run=health_command):
    if unit not in (BOT_UNIT, ADMIN_UNIT):
        raise ValueError("unexpected unit")
    output = run(["systemctl", "show", unit, "--all", *("--property=" + prop for prop in _UNIT_PROPERTIES)])
    props = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
    instance = props["InvocationID"]
    if instance in ("", "0" * 32):
        instance = None
    elif not _INVOCATION.fullmatch(instance):
        raise ValueError("invalid unit invocation")
    job = props["Job"]
    if job and (not job.isascii() or not job.isdecimal()):
        raise ValueError("invalid systemd job")
    return Unit(props["ActiveState"], props["SubState"], int(props["MainPID"]),
                int(props["NRestarts"]), instance, bool(int(job or "0")))


def bot_status(run=None, *, timeout=SHOW_TIMEOUT):
    if run is None:
        run = lambda argv: health_command(argv, timeout=timeout)
    try:
        return unit_status(BOT_UNIT, run).public()
    except _PROCESS_ERRORS:
        return {"state": "unknown", "pid": None, "instance": None}


def _noop(*args, **kwargs):
    pass


def restart_unit(unit, *, run=None, wait=None, now=None, phase=_noop, expected=None, recovery=None):
    """Only start after confirmed quiescence. An uncertain manager job is never replaced."""
    run = health_command if run is None else run
    wait = time.sleep if wait is None else wait
    now = (lambda: datetime.now(timezone.utc)) if now is None else now
    try:
        before = unit_status(unit, run)
        if expected is not None and (before.public()["state"] != "running" or before.instance != expected):
            return Health("changed")
        if before.pending:
            return Health("blocked")
        if recovery is not None and before != recovery:
            return Health("blocked")
        phase("stopping")
        run(["systemctl", "stop", unit])
        since = now().astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f UTC")
        stopped = unit_status(unit, run)
        if stopped.pending or stopped.pid != 0 or stopped.state not in ("inactive", "failed"):
            return Health("blocked")
        phase("starting")
        run(["systemctl", "start", unit])
        started = unit_status(unit, run)
        if not started.instance or started.pending:
            return Health("blocked")
        phase("health")
        wait(HEALTH_WAIT)
        after = unit_status(unit, run)
        if after.pending:
            return Health("blocked")
        # In the failure case the PID may already be gone. Use the original invocation
        # for reading its last lines, not the PID of an automatic or external restart.
        match = f"_SYSTEMD_INVOCATION_ID={started.instance}"
        selectors = [f"_PID={started.pid}", match] if started.pid > 0 else [match]
        journal = run(["journalctl", "-u", unit, "--since", since, *selectors, "--no-pager", "--output=cat"])
        if "RulesHalt" in journal:
            return Health("halt")
        if (after.state in ("inactive", "deactivating") or
                (after.instance and after.instance != started.instance and after.restarts <= started.restarts)):
            return Health("blocked")
        if (after.state == "active" and after.substate == "running" and after.pid > 0
                and after.pid == started.pid and after.pid != before.pid and after.instance == started.instance
                and 0 <= after.restarts <= started.restarts
                and not any(marker in journal for marker in _HEALTH_ERRORS)):
            return Health("ok", after.pid, after.instance, after)
        return Health("unhealthy", instance=after.instance, observed=after)
    except _PROCESS_ERRORS:
        return Health("blocked")


@dataclass(frozen=True)
class Prepared:
    value: object = field(repr=False)
    expires_at: str | None
    check: str


def expiry_for(name, expires_at):
    try:
        return parse_expiry(expires_at).isoformat() if expires_at is not None else None
    except ValueError:
        raise ConfigError(f"{name}: bad_format (expected --expires YYYY-MM-DD)") from None


class VerifyFailed(ConfigError):
    def __init__(self, check):
        super().__init__(check)
        self.check = check


def prepare(name, value, scope, expires_at, *, verify=None):
    expiry = expiry_for(name, expires_at)
    candidate = format_value(name, value, scope)
    return Prepared(candidate, expiry, verify(name, value) if verify else "skipped")


@dataclass(frozen=True)
class Outcome:
    code: str
    pid: int | None = None
    error_type: str | None = None
    interrupted: bool = False
    audit_failed: bool = False
    stored: bool = False
    check: str | None = None

    def result(self):
        effective = {"ok_restarted": "now", "saved_next_start": "next_start"}.get(self.code)
        return {"code": self.code, "unit_pid": self.pid, "effective": effective}


def _error_name(error):
    # Built-in/local exception kinds are useful in CLI diagnostics, but text from
    # upstreams, subprocess output, and exception reprs must never escape.
    return type(error).__name__


def _restart(unit, restart, phase, *, expected=None, recovery=None):
    try:
        result = restart(unit, phase=phase, expected=expected, recovery=recovery)
        return result, False
    except KeyboardInterrupt:
        return Health("unhealthy"), True
    except Exception:
        return Health("blocked"), False


def _codex_outcome(result):
    code = result.code
    if code == "ok":
        return Outcome("saved_next_start", stored=True, check="verified")
    if code == "verify_failed":
        return Outcome(code, check=result.check or "failed")
    if code == "previous_invalid":
        return Outcome(code, check=result.check)
    if code == "code_repro_busy":
        return Outcome(code)  # a live App Server session held the gate: nothing was changed
    if code == "recovery_required":
        return Outcome(code, error_type="CodexWriteUncertain")
    if code in ("bad_format", "no_previous"):
        return Outcome(code, error_type="bad_format" if code == "bad_format" else None)
    return Outcome("write_failed_rolled_back", error_type="CodexWriteError")


def rotate_codex(store, audit, codex, *, action, actor, value=None, progress=_noop, event_id=None,
                 profile=None, operation=None):
    """`codex-auth` for the socket worker. The token is verified and installed by a child that runs
    as codexapp (codex_auth.py), never as a file of `store`, so there is no snapshot to restore:
    the child changes nothing unless the new account passed. It never restarts the bot (the next
    App Server connection uses the account), and the audit/notice line is the same as any key's.
    Caller holds the store writer until this call (including audit) returns."""
    event_id = event_id or str(uuid4())
    outcome = None
    try:
        progress("validating")
        if profile is not None:
            progress("verifying")
            outcome = _codex_outcome(profile())
            if outcome.stored:
                outcome = replace(outcome, code=PROFILE_RESULTS[operation],
                                  check="skipped" if operation == "remove" else "verified")
        elif action == "set":
            try:
                validate_auth_json(value)
            except SecretError as error:
                outcome = Outcome("bad_format", error_type=error.kind)
        if outcome is None:
            # The child may swap the files before it answers: persist that boundary first.
            progress("verifying", may_have_changed=True, check="pending")
            outcome = _codex_outcome(codex.install(action, value))
            if outcome.stored:
                progress("saving", stored=True)
    except OSError as error:
        outcome = Outcome("write_failed_rolled_back", error_type=_error_name(error))
    try:
        progress("finalizing", result=outcome)
        store.audit(audit, action=action, name=CODEX_NAME, actor=actor,
                    source="cli" if actor.startswith("cli.") else "ui",
                    restart_result=_LEGACY_RESULTS.get(outcome.code, outcome.code),
                    error_type=outcome.error_type, event_id=event_id, outcome=outcome.code)
    except (OSError, KeyboardInterrupt) as error:
        # An account that already changed cannot be put back from here, so a lost audit line is
        # never reported as success: the job is latched as `recovery_required` (Jobs.finish).
        if isinstance(error, AuditError) and error.uncertain:
            return Outcome("recovery_required", audit_failed=True, check=outcome.check)
        return replace(outcome, audit_failed=True)
    return outcome


def rotate(store, audit, *, action, name, actor, source, restart=False, validate=_noop,
           run_restart=restart_unit, check_guard=_noop, make_candidate=None, progress=_noop, event_id=None,
           model=None, effort=None, initial_previous=None, write_gate=nullcontext, replace_previous=False):
    """Caller holds the store writer until this call (including audit) returns."""
    event_id = event_id or str(uuid4())
    unit = ADMIN_UNIT if name == "admin-password" else BOT_UNIT
    check = None
    length = None
    snapshot = None
    known_health = None
    outcome = None

    def restore():
        progress("restoring")
        try:
            store.restore(name, snapshot)
        except (Exception, KeyboardInterrupt) as error:
            return Outcome("rollback_failed", error_type=_error_name(error),
                           interrupted=isinstance(error, KeyboardInterrupt))
        progress("restoring", stored=False, restored=True)
        return None

    def commit(result):
        progress("finalizing", result=result)
        return store.audit(
            audit, action=action, name=name, actor=actor, source=source,
            length=length if source != "ui" else None,
            restart_result=_LEGACY_RESULTS.get(result.code, result.code),
            error_type=result.error_type, event_id=event_id, outcome=result.code,
            **({"model": model, "effort": effort} if name == CODEX_MODEL_NAME else {}),
        )

    try:
        progress("validating")
        if action == "set" or replace_previous:
            try:
                candidate = make_candidate(progress)
                length, check = candidate.value.length, candidate.check
            except SecretError as error:
                outcome = Outcome("bad_format", error_type=error.kind)
            except VerifyFailed as error:
                outcome = Outcome("verify_failed", check=error.check)
            except ConfigError:
                outcome = Outcome("verify_failed", check="failed")
        if outcome is None:
            with write_gate():
                guarded = check_guard()
                if name == CODEX_MODEL_NAME and action == "rollback" and guarded is not None:
                    model, effort = guarded
                progress("saving", may_have_changed=True, check=check)
                if action == "set" or replace_previous:
                    options = {} if initial_previous is None else {"initial_previous": initial_previous}
                    snapshot = store.set(name, candidate.value, actor=actor, source=source,
                                         expires_at=candidate.expires_at, **options)
                    del candidate
                else:
                    snapshot, length = store.rollback(name, actor=actor, source=source)
                progress("saving", stored=True)
    except VerifyFailed as error:
        outcome = Outcome("verify_failed", check=error.check)
    except RemoteError as error:
        outcome = Outcome(error.code)
    except SecretError as error:
        code = "rollback_failed" if error.kind == "rollback_failed" else "bad_format"
        if action == "rollback" and error.kind == "missing":
            code = "no_previous"
        outcome = Outcome(code, error_type=error.kind)
    except KeyboardInterrupt:
        outcome = (restore() if snapshot is not None else None) or Outcome("interrupted_no_change", interrupted=True)
    except OSError as error:
        outcome = (restore() if snapshot is not None else None) or Outcome("write_failed_rolled_back", error_type=_error_name(error))

    if outcome is None and restart:
        try:
            validate()
        except (Exception, KeyboardInterrupt) as error:
            outcome = restore() or Outcome("config_invalid_rolled_back", error_type=_error_name(error),
                                           interrupted=isinstance(error, KeyboardInterrupt))
        else:
            try:
                expected = check_guard(before_restart=True)
            except RemoteError as error:
                outcome = restore() or Outcome(error.code)
            except (Exception, KeyboardInterrupt) as error:
                outcome = restore() or Outcome("restart_interrupted", error_type=_error_name(error),
                                               interrupted=isinstance(error, KeyboardInterrupt))
            else:
                known_health, interrupted = _restart(unit, run_restart, progress, expected=expected)
                if known_health.pid:
                    outcome = Outcome("ok_restarted", pid=known_health.pid, stored=True)
                else:
                    outcome = restore()
                    if outcome is None:
                        if known_health.reason == "changed":
                            outcome = Outcome("bot_state_changed")
                        elif known_health.reason in ("blocked", "halt"):
                            outcome = Outcome("restart_interrupted")
                        else:
                            old, again = _restart(unit, run_restart, lambda phase: progress("rollback_" + phase),
                                                  recovery=known_health.observed)
                            if again or old.reason in ("blocked", "halt", "changed"):
                                outcome = Outcome("restart_interrupted", interrupted=interrupted or again,
                                                  error_type="KeyboardInterrupt" if again else None)
                            elif old.pid:
                                outcome = Outcome("restart_failed_rolled_back", pid=old.pid,
                                                  interrupted=interrupted)
                            else:
                                outcome = Outcome("rollback_restart_failed", interrupted=interrupted)
    if outcome is None:
        outcome = Outcome("model_staged" if name in WORKFLOWS else "saved_next_start", stored=True)
    outcome = replace(outcome, check=outcome.check or check)
    try:
        commit(outcome)
    except (OSError, KeyboardInterrupt) as error:
        if isinstance(error, AuditError) and error.uncertain:
            return Outcome("recovery_required", audit_failed=True, check=outcome.check)
        if not outcome.stored:
            return replace(outcome, audit_failed=True, interrupted=outcome.interrupted or isinstance(error, KeyboardInterrupt))
        # A definitely uncommitted success is not exposed as a green result.
        failed = restore()
        if failed is None and restart:
            old, interrupted = _restart(unit, run_restart, lambda phase: progress("rollback_" + phase),
                                        recovery=known_health.observed)
            if not old.pid:
                failed = Outcome("restart_interrupted" if interrupted or old.reason != "unhealthy"
                                 else "rollback_restart_failed", interrupted=interrupted)
        failed = replace(failed or Outcome("write_failed_rolled_back", error_type=_error_name(error)), check=check)
        try:
            commit(failed)
        except (OSError, KeyboardInterrupt):
            return replace(failed, audit_failed=True)
        return failed
    return outcome
