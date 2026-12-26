"""Authority gate shared by Admin, the delivery worker, the sender and review.py.

One lock file linearises revocation against the claim that precedes every
outward write.  Admin may only narrow authority (ledger counters, or a pending
block marker when the lock is busy).  Only the worker grants authority, in
policy/state.json.  Anything missing, damaged or uncertain closes the gate.
"""
from contextlib import contextmanager
import os
import secrets
import threading
import time

from . import delivery_files as files

COUNTERS = ("stop", "disable", "auto_merge_off", "auto_send_off", "ops_off")
TICKET_COUNTERS = ("ticket", "reply")
SWITCHES = ("auto_merge", "auto_send", "ops_alert")
_OFF = {"auto_merge": "auto_merge_off", "auto_send": "auto_send_off", "ops_alert": "ops_off"}
_LEDGER_KEYS = ("schema", "ledger_id", *COUNTERS, "tickets", "applied", "at", "actor")
_STATE_KEYS = ("schema", "store_id", "ledger_id", "generation", "enabled", "enabled_disable",
               "resumed_stop", "auto_merge", "auto_merge_off", "auto_send", "auto_send_off",
               "ops_alert", "ops_off")
_MARKER_KEYS = ("schema", "marker_id", "counter", "ticket", "command")
BLOCK_ALL = {"marker_id": None, "counter": "all", "ticket": None, "command": None}
_local = {}


def _local_lock(paths):
    # A slow revocation in one project must not delay the other project's stop.
    return _local.setdefault(paths.gate_lock.resolve(), threading.Lock())


class LockBusy(RuntimeError):
    """The shared lock could not be taken in time; nothing may be claimed."""


class RevokeFailed(RuntimeError):
    """Neither the ledger nor a block marker could be written."""


if os.name == "posix":
    import fcntl

    def _try(fd):
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _release(fd):
        fcntl.flock(fd, fcntl.LOCK_UN)
else:
    import msvcrt

    def _try(fd):
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _release(fd):
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


@contextmanager
def lock(paths, timeout=2.0):
    """Exclusive cross-process lock. Never held across a network call."""
    with file_lock(paths.gate_lock, timeout):
        yield


@contextmanager
def file_lock(path, timeout=0.0):
    deadline = time.monotonic() + timeout
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        raise LockBusy("gate lock unavailable") from None
    try:
        while True:
            try:
                _try(fd)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise LockBusy("gate lock busy") from None
                time.sleep(0.02)
        try:
            yield
        finally:
            _release(fd)
    finally:
        os.close(fd)


# --- ledger, state, markers -------------------------------------------------

def new_ledger(now=None):
    return dict(schema=1, ledger_id=secrets.token_hex(16), tickets={}, applied=[],
                at=int(now or time.time()), actor="", **{name: 0 for name in COUNTERS})


def _count(value):
    return type(value) is int and value >= 0


def read_ledger(paths):
    """The current ledger, or None when it is missing or cannot be trusted."""
    try:
        value = files.read_json(paths.ledger, 1 << 20, keys=_LEDGER_KEYS)
        if (not isinstance(value["ledger_id"], str) or len(value["ledger_id"]) != 32
                or not all(_count(value[name]) for name in COUNTERS)
                or not isinstance(value["applied"], list) or not isinstance(value["tickets"], dict)
                or not all(isinstance(v, dict) and set(v) == set(TICKET_COUNTERS)
                           and all(map(_count, v.values())) for v in value["tickets"].values())):
            return None
        return value
    except (OSError, ValueError, TypeError, KeyError):
        return None


def write_ledger(paths, ledger):
    files.write_json(paths.ledger, ledger, mode=0o640)


def read_state(paths):
    try:
        value = files.read_json(paths.state, 4096, keys=_STATE_KEYS)
        if not all(_count(value[k]) for k in ("enabled_disable", "resumed_stop", "auto_merge_off",
                                              "auto_send_off", "ops_off")):
            return None
        if not all(type(value[k]) is bool for k in ("enabled", *SWITCHES)):
            return None
        return value
    except (OSError, ValueError, TypeError, KeyError):
        return None


def markers(paths):
    """Block markers not yet applied to the ledger. Unreadable input blocks everything."""
    result = []
    try:
        entries = sorted(entry.name for entry in os.scandir(paths.pending)
                         if entry.name.endswith(".json") and not entry.name.startswith("."))
    except OSError:
        return [BLOCK_ALL]
    for name in entries:
        try:
            value = files.read_json(paths.pending / name, 65536, keys=_MARKER_KEYS)
            if (value["counter"] not in COUNTERS + TICKET_COUNTERS
                    or (value["counter"] in TICKET_COUNTERS) != (type(value["ticket"]) is int)
                    or value["marker_id"] + ".json" != name):
                raise ValueError("marker")
            result.append(value)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError, KeyError):
            result.append(BLOCK_ALL)
    return result


def effective(state, ledger):
    """What is actually allowed right now; derived, never stored."""
    off = dict(enabled=False, stopped=False, **{name: False for name in SWITCHES})
    if state is None or ledger is None:
        return off
    matched = state["ledger_id"] == ledger["ledger_id"]
    enabled = matched and state["enabled"] and state["enabled_disable"] == ledger["disable"]
    result = dict(enabled=enabled, stopped=matched and ledger["stop"] > state["resumed_stop"])
    for name in SWITCHES:
        result[name] = enabled and state[name] and state[_OFF[name]] == ledger[_OFF[name]]
    return result


def ticket_counter(ledger, number, name="ticket"):
    return ledger["tickets"].get(str(number), {}).get(name, 0)


def vector(ledger, tickets=(), *, reply=None, auto_merge_off=None, auto_send_off=None, ops_off=None):
    """The counters a permit was granted against.

    tickets: every ticket the write affects. reply: the draft's reply counter for
    a send. The switch counters are set only for automatic writes.
    """
    return dict(ledger_id=ledger["ledger_id"], stop=ledger["stop"], disable=ledger["disable"],
                tickets={str(n): dict(ticket=ticket_counter(ledger, n), reply=reply) for n in tickets},
                auto_merge_off=auto_merge_off, auto_send_off=auto_send_off, ops_off=ops_off)


def valid_vector(value):
    return (isinstance(value, dict)
            and set(value) == {"ledger_id", "stop", "disable", "tickets", "auto_merge_off",
                               "auto_send_off", "ops_off"}
            and isinstance(value["ledger_id"], str) and _count(value["stop"]) and _count(value["disable"])
            and isinstance(value["tickets"], dict)
            and all(isinstance(v, dict) and set(v) == {"ticket", "reply"} and _count(v["ticket"])
                    and (v["reply"] is None or _count(v["reply"])) for v in value["tickets"].values())
            and all(value[k] is None or _count(value[k])
                    for k in ("auto_merge_off", "auto_send_off", "ops_off")))


def blocked_by(items, permit_vector):
    """True when any pending marker covers part of this permit."""
    for marker in items:
        counter = marker["counter"]
        if counter in ("all", "stop", "disable"):
            return True
        if counter in ("auto_merge_off", "auto_send_off", "ops_off"):
            if permit_vector.get(counter) is not None:
                return True
            continue
        entry = permit_vector["tickets"].get(str(marker["ticket"]))
        if entry is not None and (counter == "ticket" or entry["reply"] is not None):
            return True
    return False


def stale_reason(permit_vector, ledger, state):
    """None when the permit is still authorised, otherwise the receipt code."""
    if ledger is None or state is None or not valid_vector(permit_vector):
        return "revoked"
    if permit_vector["ledger_id"] != ledger["ledger_id"]:
        return "revoked"
    if permit_vector["stop"] != ledger["stop"] or ledger["stop"] > state["resumed_stop"]:
        return "stopped"
    now = effective(state, ledger)
    if permit_vector["disable"] != ledger["disable"] or not now["enabled"]:
        return "disabled"
    for switch, counter in _OFF.items():
        if permit_vector[counter] is not None and (
                permit_vector[counter] != ledger[counter] or not now[switch]):
            return "revoked"
    for number, entry in permit_vector["tickets"].items():
        if entry["ticket"] != ticket_counter(ledger, number):
            return "revoked"
        if entry["reply"] is not None and entry["reply"] != ticket_counter(ledger, number, "reply"):
            return "revoked"
    return None


def cancelled(paths, number):
    """A permanent stop also covers permissions granted after the original stop_ticket."""
    if not str(number).isdigit():
        return True
    try:
        (paths.revoke / f"{number}.cancel").lstat()
    except FileNotFoundError:
        return False
    return True


def check(paths, permit_vector):
    """One reading of ledger, state and markers. Call under the lock before claiming."""
    if not valid_vector(permit_vector):
        return "revoked"
    if any(cancelled(paths, n) for n in permit_vector["tickets"]) or blocked_by(markers(paths), permit_vector):
        return "revoked"
    return stale_reason(permit_vector, read_ledger(paths), read_state(paths))


# --- Admin side: revocation ---------------------------------------------------

def _bump(ledger, counter, number):
    if counter in TICKET_COUNTERS:
        entry = ledger["tickets"].setdefault(str(number), {name: 0 for name in TICKET_COUNTERS})
        entry[counter] += 1
    else:
        ledger[counter] += 1


def _usable_ledger(paths, now):
    # Only called while holding the lock: a lost ledger invalidates every old permit.
    ledger = read_ledger(paths)
    if ledger is None:
        ledger = new_ledger(now)
        write_ledger(paths, ledger)
    return ledger


def apply_pending(paths, on_applied, *, now=None):
    """Apply block markers to the ledger. Requires the lock. Returns the ledger.

    The counter and the marker id are written together, so a crash cannot count a
    marker twice; the marker is removed only after its command is published.
    """
    ledger = _usable_ledger(paths, now)
    present = [m for m in markers(paths) if m["marker_id"]]
    live = {m["marker_id"] for m in present}
    ledger["applied"] = [i for i in ledger["applied"] if i in live]
    for marker in present:
        if marker["marker_id"] not in ledger["applied"]:
            _bump(ledger, marker["counter"], marker["ticket"])
            ledger["applied"].append(marker["marker_id"])
            write_ledger(paths, ledger)
        on_applied(marker["command"], ledger)
        (paths.pending / (marker["marker_id"] + ".json")).unlink(missing_ok=True)
        files.fsync_dir(paths.pending)
    return ledger


def revoke(paths, counter, number, command, on_applied, *, timeout=2.0, now=None):
    """Narrow authority for one Admin command.

    Returns ("confirmed", inflight) once the counter is in the ledger, or
    ("pending", inflight) after leaving a block marker because the lock was busy.
    inflight lists claims without a result; under the lock it is complete.
    """
    scope = number if counter in TICKET_COUNTERS else None
    with _local_lock(paths):
        try:
            with lock(paths, timeout):
                ledger = apply_pending(paths, on_applied, now=now)
                _bump(ledger, counter, number)
                ledger.update(at=int(now or time.time()), actor=command["actor"])
                write_ledger(paths, ledger)
                on_applied(command, ledger)
                return "confirmed", unfinished_claims(paths, ticket=scope)
        except (LockBusy, OSError):
            pass
        marker_id = secrets.token_hex(16)
        try:
            files.write_json(paths.pending / (marker_id + ".json"),
                             dict(schema=1, marker_id=marker_id, counter=counter,
                                  ticket=number if counter in TICKET_COUNTERS else None,
                                  command=command), exclusive=True)
        except OSError:
            raise RevokeFailed("block marker not written") from None
        return "pending", unfinished_claims(paths, ticket=scope)


def snapshot_for_grant(paths, on_applied, actor, *, timeout=2.0, now=None):
    """The ledger a granting command is accepted against; applies markers first."""
    with _local_lock(paths), lock(paths, timeout):
        return apply_pending(paths, on_applied, now=now)


def settle(paths, on_applied, *, timeout=0.2, now=None):
    """Background retry for leftover markers. True when none remain."""
    if not markers(paths):
        return True
    try:
        with _local_lock(paths), lock(paths, timeout):
            apply_pending(paths, on_applied, now=now)
    except (LockBusy, OSError):
        return False
    return not markers(paths)


def unfinished_claims(paths, *, ticket=None):
    """Claims with no result yet: those requests are, or may be, already outside."""
    found = []
    for folder, result in ((paths.claims, "{}.result.json"), (paths.receipts, "{}.json")):
        for name in files.names(folder):
            if folder == paths.claims:
                if name.endswith(".result.json"):
                    continue
                key = name[:-5]
            else:
                if not name.endswith(".claim.json"):
                    continue
                key = name[:-11]
            if (folder / result.format(key)).exists():
                continue
            try:
                claim = files.read_json(folder / name, 8192)
                tickets = claim.get("tickets") or [claim.get("ticket")]
                if ticket is None or ticket in tickets:
                    found.append(dict(kind=str(claim.get("kind")), ticket=tickets[0]))
            except (OSError, ValueError):
                found.append(dict(kind="unknown", ticket=ticket))
    return found
