"""Cold restart of the isolated, two-job gw-01 rehearsal.

A trusted operator selects a private rehearsal directory. No live or service
entry point imports this module. Only an interrupted, durably acknowledged
first ingest is resumable. Missing proof keeps the existing SQLite reservation.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import socket
import stat
import time

import gd2_rehearse as d


class Hold(RuntimeError):
    """Leave the queue and the evidence intact for operator reconciliation."""


def check(ok, code):
    if not ok:
        raise Hold(code)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def directory(path, uid=0, mode=0o700, gid=None):
    item = path.lstat()
    expected = pwd.getpwuid(uid).pw_gid if gid is None else gid
    check(path.resolve(strict=True) == path and stat.S_ISDIR(item.st_mode)
          and item.st_uid == uid and item.st_gid == expected and stat.S_IMODE(item.st_mode) == mode,
          "unsafe-directory")
    return path


@contextmanager
def exclusive(disk):
    check(os.geteuid() == 0 and socket.gethostname().split(".")[0] == "gw-01"
          and os.path.ismount("/data") and d.DATA.resolve() == d.DATA
          and d.DATA.stat().st_uid == 0 and not d.DATA.stat().st_mode & 0o022, "gateway")
    check(disk.parent == d.DATA and re.fullmatch(r"gd2-restart-[a-z0-9_]{8}", disk.name)
          and disk.stat().st_dev == d.DATA.stat().st_dev, "wrong-workspace")
    fd = os.open(directory(disk), os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Hold("slot-in-use") from exc
        check(os.path.samestat(os.fstat(fd), disk.lstat()), "workspace-changed")
        yield fd
    finally:
        os.close(fd)


def attach(lab, snapshot, disk):
    """Rebuild only the disposable systemd root and IPC, then mount the old data."""
    directory(disk)
    # The original constructor creates an empty layout. Keep that layout on
    # tmpfs. No mkdir, permission changes or replacement on the recovered disk.
    a = d.Actors(lab, snapshot, d.folder(lab / "unused"))
    a.state = directory(disk / "state", d.LISTENER)
    a.mount = directory(disk / "data", mode=0o711)
    a.staging = directory(disk / "staging")
    a.data = directory(a.mount / "agentfleet", mode=0o711)
    a.track = directory(a.data / d.TRACK, d.STORE)
    a.dest = directory(a.track / "fixtures", d.STORE)
    a.control = directory(a.data / d.CTL, mode=0o710, gid=pwd.getpwuid(d.STORE).pw_gid)
    directory(a.data / d.BASE, d.STORE)
    directory(a.data / "gd2-w4ip-staging", mode=0o711)
    directory(a.data / d.STAGE)
    directory(a.data / d.KIT.name)
    directory(disk / "links")
    return a


def read_record(path, *, uid=0, mode=0o400):
    try:
        return _read_record(path, uid=uid, mode=mode)
    except FileNotFoundError:
        raise Hold("missing-record") from None
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        raise Hold("invalid-record") from None


def _read_record(path, *, uid, mode):
    check(path.resolve(strict=True) == path, "journal-link")
    fd = os.open(path, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        item = os.fstat(fd)
        check(stat.S_ISREG(item.st_mode) and item.st_uid == uid and item.st_nlink == 1
              and stat.S_IMODE(item.st_mode) == mode and 0 < item.st_size < 65000, "unsafe-record")
        raw = stream.read(65000)
        check(len(raw) == item.st_size and os.path.samestat(path.lstat(), item), "changed-record")
    value = json.loads(raw)
    check(type(value) is dict and raw == canonical(value) + (b"\n" if uid == d.STORE else b""),
          "noncanonical-record")
    return value


def fingerprint(snapshot):
    entries = {str(p.relative_to(snapshot)): d.digest(p.read_bytes())
               for p in snapshot.rglob("*.py")}
    return d.digest(canonical([d.PINS, entries]))


def stopped(identity):
    check(re.fullmatch(r"gd2-check-[0-9a-f]{20}\.service", identity["unit"]), "unknown-unit")
    for field in ("listener_pid", "supervisor_pid"):
        pid = identity[field]
        check(type(pid) is int and pid > 1, "invalid-pid")
        try:
            os.stat("/proc/" + str(pid))
        except FileNotFoundError:
            continue
        raise Hold("process-present")
    status = d.invoke("/usr/bin/systemctl", "show", "--no-pager", "-p", "MainPID",
                      "-p", "ActiveState", "-p", "SubState", "-p", "LoadState", identity["unit"])
    fields = dict(line.split("=", 1) for line in status.decode().splitlines())
    check(fields == {"MainPID": "0", "ActiveState": "inactive", "SubState": "dead",
                     "LoadState": "not-found"}, "unit-not-released")


def evidence(actors, links, binding, *, completed):
    cap = binding["capture_id"]
    expected = {"prior", cap + ".link", cap + ".ingest"}
    if completed:
        expected.add("committed")
    check({p.name for p in links.iterdir()} == expected, "unexpected-journal")
    link = read_record(links / (cap + ".link"))
    rid = d.native_id(link["producer"])
    check(link == {"binding": binding, "producer": rid}
          and d.validate_binding(link["binding"]) == binding, "wrong-binding")
    witness = read_record(links / (cap + ".ingest"))
    ingest = d.native_id(witness["invocation"])
    check(len({ingest, rid, cap}) == 3, "duplicate-id")
    check({p.name for p in actors.track.iterdir()} == {"fixtures", rid + ".json"}
          and {p.name for p in actors.dest.iterdir()} == {rid}, "unexpected-vault")
    meta = read_record(actors.control / (rid + ".json"), mode=0o440)
    vault = read_record(actors.track / (rid + ".json"), uid=d.STORE, mode=0o600)
    check(vault["run"] == meta["run"] == rid and vault["source"] == meta["mode"] == "rehearse"
          and vault["hold"] == "UNKNOWN" and vault["publication"] is False
          and meta["publication"] is False and meta["uid"] == d.PLAY and meta["case"] == "ten"
          and vault["files"] == meta["captures"] and set(vault["files"]) == set(d.NAMES), "vault")
    files = {name: {k: v[k] for k in ("size", "sha256")} for name, v in vault["files"].items()}
    manifest = {name: {k: v[k] for k in ("size", "sha256", "clip", "mask", "masks")}
                for name, v in vault["files"].items()}
    check(canonical(witness) == canonical(dict(
        host="gw-01", uid=d.STORE, invocation=ingest, run=rid, mode="rehearse",
        action="ingest", status="STORED", files=files, hold="UNKNOWN", publication=False)), "ingest")
    return dict(producer=rid, ingest=ingest, manifest=d.digest(canonical(manifest)),
                records=d.digest(canonical([link, witness, vault, meta]))), files


def inspect_queue(actors):
    unit, pid, inv = actors.start(d.LISTENER, ["/qa/listener.py", "probe"], action="probe")
    actors.go(unit)
    state = json.loads(actors.finish(unit, 20))
    check(state["uid"] == d.LISTENER and state["pid"] == 1 and state["phase"] == "probe"
          and state["held"] and state["busy"] == 1 and state["second"] == "queued"
          and state["sqlite"] == "ok" and state["v1_ready"] is False
          and state["transport_calls"] == 0, "not-held")
    d.emit("db-probe", invocation=inv, host_pid=pid, **{
        k: state[k] for k in ("uid", "held", "busy", "stage", "capture", "second",
                              "sqlite", "v1_ready", "transport_calls", "eligible")})
    return state


class JournalSession(d.Session):
    """Enforce exact transfer of one interrupted ingest to one new Listener."""

    def __init__(self, actors, root, lease):
        super().__init__(actors, root)
        self.lease = lease
        self.valid_until = None
        self.receipt = None

    def _locked(self):
        check(os.path.samestat(os.fstat(self.lease), self.root.parent.lstat()), "lease-lost")
        check(self.actors.state == self.root.parent / "state" and
              self.actors.mount == self.root.parent / "data", "workspace-mismatch")

    def _remember(self, b, listener):
        self._locked()
        info = d.unit_info(self.listener_unit)
        check(info["User"] == d.USERS[d.LISTENER] and info["InvocationID"] == listener
              and info["PrivatePIDs"] == info["PrivateNetwork"] == "yes"
              and int(info["MainPID"]) > 1, "previous-unit")
        check(b["job_id"] == "pos-1" and self.resolve(b) and self.captures == 1, "first-job")
        previous = dict(version=1, mode="rehearse", code=fingerprint(self.actors.snapshot),
                        boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                        disk=self.root.parent.name, inode=self.root.parent.stat().st_ino,
                        unit=self.listener_unit, listener=d.native_id(listener), listener_pid=int(info["MainPID"]),
                        supervisor_pid=os.getpid(), binding=b)
        d.immutable(self.root / "prior", previous)
        return previous

    def handle(self, request, phase, listener_inv):
        remember = (phase == "interrupt" and request.get("op") == "ingest" and not self.lost)
        if remember:
            check(set(request) == {"op", "binding", "name"} and request["name"] is None, "request")
            prior = self._remember(d.validate_binding(request["binding"]), listener_inv)
        if phase == "resume" and self.lost and not self.recovered:
            self._locked()
            check(self.valid_until is not None and time.time() < self.valid_until, "expired")
            if request.get("op") == "stopped":
                d.require(not self.stopped and request.get("name") == "ingest"
                          and d.validate_binding(request["binding"]) == self.pending
                          and set(request) == {"op", "binding", "name"}
                          and listener_inv != self.departed, "wrong successor")
                # Make the transfer single-use before acknowledging it. A
                # second crash during handover requires operator inspection.
                d.immutable(self.root / "claimed", dict(successor=d.native_id(listener_inv)))
        reply = super().handle(request, phase, listener_inv)
        if remember:
            check(set(self.actors.active) == {self.listener_unit}, "store-not-finished")
            proof, _ = evidence(self.actors, self.root, prior["binding"], completed=False)
            check(reply["payload"]["invocation"] == proof["ingest"], "wrong-ingest")
            d.immutable(self.root / "committed", dict(prior=d.digest(canonical(prior)), **proof))
            d.emit("sealed", producer=proof["producer"], ingest=proof["ingest"])
        elif phase == "resume" and reply["op"] == "ingest" and reply["binding"] == self.pending:
            check(self.receipt == canonical(reply["payload"]), "replay-mismatch")
        return reply

    def restore(self):
        """Read trusted prior records and independently check actual bytes before release."""
        self._locked()
        try:
            self._restore()
        except (KeyError, ValueError, TypeError, OverflowError):
            # Malformed fields or rejected native identifiers cannot authorize
            # a transfer. Do not catch system or service failures here.
            raise Hold("invalid-record") from None

    def _restore(self):
        check(not self.actors.active and not self.lost and not self.captures, "session-in-use")
        prior = read_record(self.root / "prior")
        check(prior["version"] == 1 and prior["mode"] == "rehearse"
              and prior["disk"] == self.root.parent.name and prior["inode"] == self.root.parent.stat().st_ino
              and prior["code"] == fingerprint(self.actors.snapshot)
              and prior["boot"] == Path("/proc/sys/kernel/random/boot_id").read_text().strip(), "different-run")
        stopped(prior)
        old = d.native_id(prior["listener"])
        binding = d.validate_binding(prior["binding"])
        check(binding["job_id"] == "pos-1", "not-first")
        check(not (self.root / "claimed").exists(), "already-claimed")
        check((self.root / "committed").is_file(), "missing-commit")
        sealed = read_record(self.root / "committed")
        proof, files = evidence(self.actors, self.root, binding, completed=True)
        check(canonical(sealed) == canonical(dict(prior=d.digest(canonical(prior)), **proof)),
              "checkpoint-mismatch")
        # The root supervisor never opens an untrusted SQLite database.
        queue = inspect_queue(self.actors)
        check(queue["binding_sha"] == d.digest(canonical(binding))
              and queue["manifest_sha"] == proof["manifest"] and queue["busy"] == 1
              and queue["eligible"] is True and queue["stage"] == "staged"
              and queue["capture"] == binding["capture_id"] and queue["v1_ready"] is False,
              "queue-mismatch")
        deadline = queue["expires"]
        check(type(deadline) in (float, int) and time.time() < deadline <= time.time() + 300, "deadline")
        # No recovery ingest. Run D2 verification under the independent UID.
        result = self.actors.store("verify", proof["producer"])
        check(result["status"] == "VERIFIED" and result["invocation"] != proof["ingest"]
              and canonical(result["files"]) == canonical(files), "readback-mismatch")
        self.receipt = canonical(read_record(self.root / (binding["capture_id"] + ".ingest")))
        check(not self.actors.active and time.time() < deadline, "not-stopped-or-expired")
        self.valid_until = deadline
        self.departed = old
        self.pending = binding.copy()
        self.lost = True
        self.captures = 1
        d.emit("restored", producer=proof["producer"], original=proof["ingest"],
               previous=old, verification=result["invocation"])
