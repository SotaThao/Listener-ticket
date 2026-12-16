"""Lifecycle fence for the Listener's separately authorized Playwright sandbox.

The caller supplies immutable launch settings. No ticket, command output or PID
alone grants authority. Recovery only retires the old lease. It cannot submit.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import threading
import time

from . import editor_receipts as e
from .editor_publish import EditorHost, Process, _outside


@dataclass(frozen=True)
class Recovery:
    intent: str
    epoch: int
    state: str
    next_step: str


def _unit(name):
    e.need(type(name) is str and re.fullmatch(r"tg-editor-[a-f0-9]{32}\.service", name))
    return name


def _group(group, name):
    e.need(type(group) is str and group.startswith("/") and group.endswith("/" + _unit(name)))
    e.need(not set(group[1:].split("/")) & {"", ".", ".."})
    return Path("/sys/fs/cgroup") / group[1:]


def _restore(raw, key, digest):
    try:
        data = dict(raw)
        data["assets"] = tuple(e.Asset(**dict(item, source=tuple(item["source"]))) for item in data["assets"])
        data["labels"] = tuple(data["labels"])
        plan = e.Intent(**data)
        e.validate(plan)
        e.need(plan.intent == key and e.fingerprint(plan) == digest)
        return plan
    except (TypeError, ValueError, KeyError, IndexError):
        raise e.Hold() from None


class UserUnits:
    """One transient control group per writer or read-only inspection. No system unit access."""

    @staticmethod
    def _env():
        return {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
                "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}

    def _status(self, unit):
        cmd = ["/usr/bin/systemctl", "--user", "show", "--no-pager", _unit(unit),
               "-p", "Id,LoadState,ActiveState,SubState,MainPID,InvocationID,ControlGroup"]
        try:
            result = subprocess.run(cmd, text=True, capture_output=True, stdin=subprocess.DEVNULL,
                                    env=self._env(), timeout=4, check=True)
            fields = dict(line.split("=", 1) for line in result.stdout.splitlines())
            e.need(fields["Id"] == unit and len(fields) == 7)
            return fields
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            raise e.Hold() from None

    def launch(self, monitor, argv, timeout):
        name = _unit(monitor["unit"])
        cmd = ["/usr/bin/systemd-run", "--user", "--quiet", "--pipe", "--wait", "--collect",
               "--service-type=exec", "--unit=" + name, "-p", "KillMode=control-group",
               "-p", "RuntimeMaxSec=%ds" % timeout, "-p", "TimeoutStopSec=5s",
               "-p", "Restart=no", "-p", "NoNewPrivileges=yes", "-p", "UMask=0077",
               "--", "/usr/bin/python3", "-IB", str(Path(__file__).with_name("editor_unit.py")), *argv]
        return Process(cmd, env=self._env(), timeout=timeout)

    def identify(self, unit, packet):
        fields = self._status(unit)
        ident = packet["invocation"]
        e.need(type(ident) is str and re.fullmatch("[a-f0-9]{32}", ident))
        e.need(fields["LoadState"] == "loaded" and fields["ActiveState"] == "active"
               and fields["SubState"] == "running" and fields["InvocationID"] == ident
               and e.positive(packet["pid"]) and fields["MainPID"] == str(packet["pid"]))
        path = _group(fields["ControlGroup"], unit)
        e.need(str(packet["pid"]) in (path / "cgroup.procs").read_text().split())
        return dict(id=ident, group=fields["ControlGroup"])

    def gone(self, monitor):
        try:
            return self._gone(monitor)
        except (OSError, ValueError, KeyError, TypeError):
            raise e.Hold() from None

    def _gone(self, monitor):
        unit, old = monitor["unit"], monitor["invocation"]
        fields = self._status(unit)
        if old is not None:
            path = _group(old["group"], unit)
            e.need(re.fullmatch("[a-f0-9]{32}", old["id"]))
            e.need(fields["InvocationID"] in ("", old["id"]))
            try:
                events = dict(line.split() for line in (path / "cgroup.events").read_text().splitlines())
                if events.get("populated") != "0":
                    return False
            except FileNotFoundError:
                # A missing hierarchy or a permission error is not proof of exit.
                e.need((Path("/sys/fs/cgroup") / "cgroup.controllers").is_file())
                try:
                    path.stat()
                except FileNotFoundError:
                    pass
                else:
                    return False
        return (fields["LoadState"] == "not-found" and fields["ActiveState"] == "inactive"
                and fields["SubState"] == "dead" and fields["MainPID"] == "0"
                and not fields["ControlGroup"] and not fields["InvocationID"])


class SupervisedEditor(EditorHost):
    """Opt-in host. The fixed sandbox builder belongs to the installation, never the model."""

    def __init__(self, store, *, sandbox, **options):
        self.units = UserUnits()
        self._sandbox = sandbox
        self._lock = threading.Lock()
        self._owner = self._active = None
        with store.read_snapshot() as db:
            name = db.execute("PRAGMA database_list").fetchone()[2]
        e.need(name and Path(name).is_absolute())
        self._db = Path(name)
        self._file = self._db.with_name(self._db.name + ".editor.lock")
        super().__init__(store, factory=self._start, **options)

    @contextmanager
    def _exclusive(self):
        import fcntl
        e.need(self._lock.acquire(blocking=False))
        fd = None
        try:
            try:
                fd = os.open(self._file, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                lock, db = os.fstat(fd), self._db.stat()
                e.need(all(stat.S_ISREG(s.st_mode) and s.st_uid == os.getuid() and s.st_nlink == 1
                           and not s.st_mode & 0o077 for s in (lock, db)))
                e.need(os.path.samestat(lock, self._file.lstat()))
                boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
                e.need(re.fullmatch("[0-9a-f-]{36}", boot))
                self._owner = e.sha(e.compact([boot, os.getuid(), db.st_dev, db.st_ino,
                                               lock.st_dev, lock.st_ino, self.rehearsal]))
            except OSError:
                raise e.Hold() from None
            yield
        finally:
            self._owner = self._active = None
            if fd is not None:
                os.close(fd)
            self._lock.release()

    def _same_host(self, p):
        e.need((p.repo, p.repo_id, p.actor) == (self.repo, self.repo_id, self.actor)
               and p.visibility == "private")

    def _begin(self, p, reader):
        self._same_host(p)
        with self.ledger._edit(p, readonly=True) as (_, _, s):
            e.need(self._owner and self._active is None and s["rehearsal"] == self.rehearsal)
            old = s.get("monitor")
            if old:
                e.need(old["owner"] == self._owner)
        monitor = dict(owner=self._owner, unit="tg-editor-" + secrets.token_hex(16) + ".service",
                       epoch=s["epoch"] + 1, reader=reader, invocation=None,
                       plan=json.loads(e.compact(asdict(p))))
        lease = (self.ledger.claim_reader(p, monitor) if reader else
                 self.ledger.claim(p, monitor=monitor))
        self._active = (lease, monitor)
        return lease

    def _claim(self, p):
        return self._begin(p, False)

    def _start(self, p):
        lease, monitor = self._active
        e.need(self._owner == monitor["owner"] and monitor["invocation"] is None)
        # Only the editor type and verified numeric destination are passed to the builder.
        argv = self._sandbox(p.kind, p.issue, monitor["reader"])
        e.need(type(argv) is tuple and argv and argv[0] == "/opt/agentfleet/gd2/bin/bwrap"
               and all(type(x) is str and "\0" not in x for x in argv))
        e.need({"--unshare-pid", "--die-with-parent", "--clearenv", "--new-session", "--unshare-ipc"} <= set(argv))
        e.need(not self.rehearsal or "--unshare-net" in argv)
        timeout = 90 if monitor["reader"] else min(300, int(p.deadline - self.ledger.clock()))
        e.need(timeout > 0)
        process = self.units.launch(monitor, argv, timeout)
        try:
            invocation = self.units.identify(monitor["unit"], process.call("identity"))
            with self.ledger._edit(p) as (_, _, s):
                self.ledger._owns(s, lease)
                e.need(s["monitor"] == monitor and (monitor["reader"] or self.ledger.clock() < p.deadline))
                s["monitor"]["invocation"] = invocation
            monitor["invocation"] = invocation
            process.call("begin", invocation=invocation["id"])
            return process
        except Exception:
            process.close()
            raise e.Hold() from None

    def _retire(self, p, monitor):
        self._same_host(p)
        e.need(self._owner and monitor["owner"] == self._owner)
        # No SQLite transaction across a systemd wait. First require that the
        # *whole* unit is gone. Then compare its generation again under CAS.
        for _ in range(16):
            if self.units.gone(monitor):
                self.ledger.stopped(p, monitor["epoch"], confirmed=True, monitor=monitor)
                return
            time.sleep(.1)
        raise e.Hold()

    def _release(self, p, lease, confirmed):
        e.need(self._active and self._active[0] == lease)
        # The systemd group is authoritative even if the local pipe died.
        self._retire(p, self._active[1])
        self._active = None

    def _reconcile(self, pipeline, p, observe):
        lease = self._begin(p, True)
        try:
            # Commit the reader identity before taking the immutable QA snapshot.
            with _outside(pipeline):
                process = self._start(p)
            try:
                self.ledger.reconcile(p, observe=lambda req: observe(req, process), reader=lease)
            finally:
                with _outside(pipeline):
                    e.need(process.close() is True)
        finally:
            with _outside(pipeline):
                self._release(p, lease, None)

    def _restore_row(self, row):
        e.need(row and row["seal"] == self.ledger._seal(row))
        s = json.loads(row["data"])
        m = s.get("monitor")
        e.need(m and self._owner and m["owner"] == self._owner and m["epoch"] == s["epoch"]
               and s["rehearsal"] == self.rehearsal and type(m["reader"]) is bool)
        _unit(m["unit"])
        plan = _restore(m["plan"], row["intent"], row["plan"])
        self._same_host(plan)
        return plan, m

    def _recover(self):
        with self.store.read_snapshot() as db:
            self.ledger.audit(db)
            row = db.execute("SELECT * FROM editor_jobs WHERE slot=1").fetchone()
            if not row:
                return None
            plan, monitor = self._restore_row(row)
        self._retire(plan, monitor)
        s = self.ledger.status(plan)
        if s["phase"] == "planned":
            step = "revalidate" if self.ledger.clock() < plan.deadline else "expired"
        elif s["phase"] == "done" and s["media"] in ("verified", "none"):
            step = "recorded"
        else:
            step = "hold_file" if s["action"]["file"] is not None else "observe"
        return Recovery(plan.intent, s["epoch"], s["phase"], step)

    def recover(self):
        """Retire only a proved dead owner. Never open a browser at startup."""
        with self._exclusive():
            return self._recover()

    def send(self, pipeline, *args, **kwargs):
        with self._exclusive():
            with _outside(pipeline):
                self._recover()
            return super().send(pipeline, *args, **kwargs)

    def reconcile(self, pipeline, p, *, number, draft=None):
        with self._exclusive():
            with _outside(pipeline):
                self._recover()
            return super().reconcile(pipeline, p, number=number, draft=draft)

    def observe_post(self, pipeline, intent, *, number, draft=None):
        """Caller supplies a candidate, never a URL. Only a fresh observation can prove the post."""
        with self._exclusive():
            with _outside(pipeline):
                self._recover()
            with self.store.read_snapshot() as db:
                row = db.execute("SELECT * FROM editor_jobs WHERE intent=?", (intent,)).fetchone()
                plan, _ = self._restore_row(row)
            return super().reconcile(pipeline, plan, number=number, draft=draft)
