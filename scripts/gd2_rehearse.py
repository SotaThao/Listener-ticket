"""One-shot gw-01 D2 rehearsal supervisor, run from an operator-sealed snapshot.

There are no configurable commands, destinations, accounts or live modes. Only
the freshly started Listener PID can use the socket. A private systemd root
exposes the rehearsal data mount to D2 and only the queue and socket to Listener.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import select
import socket
import stat
import subprocess
import tempfile
import time

from gd2_transport import (NAMES, OPS, REQUEST, RESPONSE, peer, read_frame,
                           send_frame, validate_binding)

PLAY, STORE, LISTENER = 966, 967, 994
USERS = {PLAY: "gd2play", STORE: "gd2store", LISTENER: "tglistener"}
KIT = Path("/data/agentfleet/gd2-offline-261213-evfsi")
D2 = Path("/data/agentfleet/gd2-evidence-w4ip-f23fd1f7e673")
PINS = "f23fd1f7e673e6d8bb346ce75ecf097c3976c23041576d090fcd423323140833"
DEPS = "/opt/agentfleet/listener/.venv/lib/python3.14/site-packages"
DATA = Path("/data/agentfleet")
STAGE = "gd2-w4ip-staging/mock"
TRACK = "gd2-w4ip-receipts"
CTL = "gd2-w4ip-ctl"
BASE = "gd2-evidence"
# No browser, storage or Listener code runs before the parent records the unit ID.
BARRIER = """
import os, socket, sys
if ([n for _,n in socket.if_nameindex()] != ['lo'] or os.getenv('CREDENTIALS_DIRECTORY')
        or any(os.path.exists(p) for p in ('/etc/agentfleet','/home/startechai','/var/lib/agentfleet'))):
    sys.exit(73)
print('READY',os.getpid(),os.getuid(),os.environ['INVOCATION_ID'],flush=True)
if sys.stdin.buffer.readline(8) != b'GO\\n':
    sys.exit(74)
os.execv(sys.argv[1],sys.argv[1:])
"""


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def emit(event, **fields):
    print(json.dumps(dict(event=event, **fields), sort_keys=True), flush=True)


def native_id(value):
    require(type(value) is str and re.fullmatch("[0-9a-f]{32}", value), "invocation")
    return value


def digest(data):
    return hashlib.sha256(data).hexdigest()


def folder(path, owner=0, group=0, mode=0o700):
    path.mkdir(mode=0o700)
    os.chown(path, owner, group)
    path.chmod(mode)
    return path


def invoke(*args, **kwargs):
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                          check=True, timeout=15, **kwargs).stdout


def immutable(path, obj, *, gid=0):
    buf = json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400)
    with os.fdopen(fd, "wb") as out:
        os.fchown(fd, 0, gid)
        os.fchmod(fd, 0o440 if gid else 0o400)
        out.write(buf)
        out.flush()
        os.fsync(fd)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def unit_info(unit):
    fields = invoke("/usr/bin/systemctl", "show", "--no-pager", "-p", "MainPID", "-p",
                    "InvocationID", "-p", "User", "-p", "PrivateNetwork", "-p", "PrivatePIDs", unit)
    return dict(line.split("=", 1) for line in fields.decode().splitlines())


class Actors:
    """Fixed actor identities, a minimal temporary root, and no service installation."""

    def __init__(self, lab, snapshot, disk):
        self.lab, self.snapshot = lab, snapshot
        self.jail = folder(lab / "box", mode=0o755)
        for name in ("bin", "sbin", "lib", "lib64"):
            (self.jail / name).symlink_to("usr/" + name)
        for name in ("etc", "usr", "dev", "sys", "tmp", "proc", "run", "data", "state", "ipc",
                     "pkg", "listener", "pkgs", "config", "qa"):
            folder(self.jail / name, mode=0o755)
        self.ipc = folder(lab / "ipc", group=pwd.getpwuid(LISTENER).pw_gid, mode=0o710)
        self.state = folder(disk / "state", LISTENER, pwd.getpwuid(LISTENER).pw_gid)
        self.mount = folder(disk / "data", mode=0o711)
        self.staging = folder(disk / "staging")
        self.data = folder(self.mount / "agentfleet", mode=0o711)
        self.track = folder(self.data / TRACK, STORE, pwd.getpwuid(STORE).pw_gid)
        self.dest = folder(self.track / "fixtures", STORE, pwd.getpwuid(STORE).pw_gid)
        self.control = folder(self.data / CTL, group=pwd.getpwuid(STORE).pw_gid, mode=0o710)
        folder(self.data / BASE, STORE, pwd.getpwuid(STORE).pw_gid)
        folder(self.data / "gd2-w4ip-staging", mode=0o711)
        folder(self.data / STAGE, mode=0o700)
        folder(self.data / KIT.name, mode=0o700)
        self.active = {}
        self.identities = set()

    def props(self, uid, stage, action):
        ro = ["/usr", "/etc/hosts", "/etc/nsswitch.conf", "/etc/ld.so.cache",
              "/etc/fonts", "/etc/localtime"]
        binds, writable = [], []
        if uid == LISTENER:
            ro += [f"{self.snapshot}/{n}:/{n}" for n in ("listener", "config", "qa")]
            ro += [f"{DEPS}:/pkgs", f"{self.ipc}:/ipc"]
            binds += [f"{self.state}:/state"]
            writable += ["/state"]
        else:
            ro += [f"{D2}:/pkg"]
            binds += [f"{self.mount}:/data"]
            if uid == PLAY:
                ro += [str(KIT)]
                binds += [f"{stage}:{DATA / STAGE}"]
                writable += [str(DATA / STAGE)]
            elif action == "ingest":
                ro += [f"{stage}:{DATA / STAGE}"]
                writable += [str(DATA / TRACK), str(DATA / BASE)]
        values = ["RootDirectory=" + str(self.jail), "MountAPIVFS=yes", "PrivateNetwork=yes", "PrivatePIDs=yes",
                  "ProtectSystem=strict", "PrivateDevices=yes", "PrivateTmp=yes",
                  "RestrictSUIDSGID=yes", "NoNewPrivileges=yes", "UMask=0077", "LimitCORE=0",
                  "MemoryMax=1900M", "MemorySwapMax=0", "TasksMax=220", "Restart=no",
                  "KillMode=control-group", "TimeoutStopSec=4", "ProtectProc=invisible",
                  "RuntimeMaxSec=" + str({PLAY: 95, STORE: 30, LISTENER: 280}[uid])]
        if uid == PLAY:
            values.append("Environment=D2_CASE=ten")
        return values + ["BindReadOnlyPaths=" + p for p in ro] + [
            "BindPaths=" + p for p in binds] + ["ReadWritePaths=+" + p for p in writable]

    def start(self, uid, command, *, stage=None, action=""):
        unit = "gd2-check-" + secrets.token_hex(10) + ".service"
        cmd = ["/usr/bin/systemd-run", "--quiet", "--no-ask-password", "--pipe", "--wait",
               "--collect", "--service-type=exec", "--uid=" + USERS[uid], "--unit=" + unit]
        for prop in self.props(uid, stage, action):
            cmd.extend(["-p", prop])
        cmd.extend(["/usr/bin/python3", "-IB", "-c", BARRIER, "/usr/bin/python3", "-BEs", *command])
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, bufsize=0)
        self.active[unit] = proc
        require(select.select([proc.stdout], [], [], 14)[0], "barrier timeout")
        ready = proc.stdout.readline(180).decode("ascii").strip().split()
        if len(ready) != 4 or ready[0] != "READY":
            code = proc.wait(timeout=6)
            emit("barrier-failure", unit=unit, uid=uid, code=code, diagnostic=proc.stderr.read(360).decode(errors="replace"))
            raise ValueError("actor startup")
        inner_pid, actual = int(ready[1]), native_id(ready[3])
        info = unit_info(unit)
        pid = int(info["MainPID"])
        # Kernel peer credentials at the supervisor use the host PID. Each
        # actor must actually be PID 1 in a distinct nested PID namespace.
        require(pid > 1 and inner_pid == 1 and info["PrivatePIDs"] == "yes", "private PID")
        status = Path("/proc", str(pid), "status").read_text()
        ns = next(line for line in status.splitlines() if line.startswith("NSpid:"))
        require(ns.split()[1:] == [str(pid), "1"] and info["User"] == USERS[uid]
                and int(ready[2]) == uid and info["InvocationID"] == actual
                and info["PrivateNetwork"] == "yes" and actual not in self.identities, "actor identity")
        self.identities.add(actual)
        emit("ready", uid=uid, invocation=actual, pid=pid, private_network=True, private_pid=True, op=action)
        return unit, pid, actual

    def go(self, unit):
        proc = self.active[unit]
        proc.stdin.write(b"GO\n")
        proc.stdin.close()
        proc.stdin = None
        return proc

    def finish(self, unit, timeout):
        proc = self.active[unit]
        out, err = proc.communicate(timeout=timeout)
        del self.active[unit]
        if proc.returncode:
            # Fixed status codes only, never print the raw streams.
            flags = re.findall(rb"(?m)^(?:STOP|BLOCKED) ([A-Za-z0-9_ ]{1,68})$", err + b"\n" + out)
            flags += re.findall(rb'"reason": "([A-Za-z0-9_]{1,60})"', out)
            emit("child-error", unit=unit, code=proc.returncode, error_hash=digest(err),
                 codes=[b.decode("ascii") for b in flags[:3]],
                 frames=re.findall(r'File "(?:/[^"]*/)?([a-zA-Z_0-9.]+)", line ([0-9]+)', err.decode(errors="replace"))[-6:],
                 output_hash=digest(out))
            raise RuntimeError("actor failure")
        return out

    def stop_all(self):
        for unit, proc in tuple(self.active.items()):
            if proc.poll() is None:
                subprocess.run(["/usr/bin/systemctl", "stop", unit], stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=16)
            proc.communicate(timeout=12)
            del self.active[unit]

    store_entry = "/pkg/store.py"

    def store(self, action, rid=None, stage=None, name=None):
        require(action in ("preflight", "ingest", "verify", "render"), "action")
        args = [self.store_entry, "rehearse", action]
        if action != "preflight":
            args.append(native_id(rid))
        if action == "render":
            require(name in NAMES, "image")
            args.append(name)
        unit, _, invocation = self.start(STORE, args, action=action, stage=stage)
        self.go(unit)
        out = self.finish(unit, 40)
        if action == "render":
            require(out.startswith(b"\x89PNG\r\n\x1a\n") and len(out) < 240000, "png")
            return out
        result = json.loads(out)
        if action == "preflight":
            require(result["ready"] is True and result["mode"] == "rehearse"
                    and result["actor"] == "gd2store", "capacity")
        else:
            require(result["invocation"] == invocation and result["action"] == action
                    and result["uid"] == STORE and result["run"] == rid
                    and result["hold"] == "UNKNOWN" and result["publication"] is False
                    and result["mode"] == "rehearse", "storage receipt")
        return result


class Session:
    """The peer never supplies a filesystem path, an executable or a native ID."""

    validate = staticmethod(validate_binding)

    def __init__(self, actors, root):
        self.actors = actors
        self.root = root
        self.captures = 0
        self.lost = False
        self.reads = {}
        self.pending = None
        self.stopped = False
        self.departed = None
        self.recovered = False

    def begin(self, binding, producer):
        b = self.validate(binding)
        link = dict(binding=b.copy(), producer=native_id(producer))
        immutable(self.root / (b["capture_id"] + ".link"), link)
        emit("bound-before-capture", capture=b["capture_id"], producer=producer, job=b["job_id"])
        return link

    def resolve(self, binding):
        b = self.validate(binding)
        path = self.root / (b["capture_id"] + ".link")
        require(path.is_file() and path.lstat().st_uid == 0
                and stat.S_IMODE(path.lstat().st_mode) == 0o400, "link")
        link = json.loads(path.read_bytes())
        require(self.validate(link["binding"]) == b, "wrong binding")
        native_id(link["producer"])
        return link

    def capture(self, b):
        actors = self.actors
        cap = b["capture_id"]
        require(self.captures < 2 and not (self.root / (cap + ".link")).exists(), "duplicate")
        self.captures += 1
        stage = folder(actors.staging / cap, PLAY, pwd.getpwuid(PLAY).pw_gid)
        actors.store("preflight")
        unit, _, rid = actors.start(PLAY, ["/pkg/broker.py", "rehearse"], stage=stage, action="capture")
        link = self.begin(b, rid)
        actors.go(unit)
        rows = actors.finish(unit, 105).decode().splitlines()
        require(len(rows) == 2 and re.fullmatch(
            "supervisor rehearse gw-01 966 " + rid + " child [0-9]+", rows[0]), "play invocation")
        report = json.loads(rows[1])
        require(report["run"] == rid and report["uid"] == PLAY and report["result"] == "STAGED"
                and report["host"] == "gw-01" and report["case"] == "ten" and report["mode"] == "rehearse"
                and report["publication"] is False and set(report["captures"]) == set(NAMES), "play receipt")
        self.share_pair(stage, rid)
        immutable(actors.control / (rid + ".json"), report, gid=pwd.getpwuid(STORE).pw_gid)
        emit("captured", producer=rid, uid=PLAY, paired=report["paired"], samples=report["samples"],
             elapsed=report["elapsed"], masks=[len(report["captures"][n]["masks"]) for n in NAMES])
        return link, report

    @staticmethod
    def share_pair(stage, rid):
        source = stage / rid
        require(stage.lstat().st_uid == PLAY and stat.S_ISDIR(source.lstat().st_mode)
                and source.lstat().st_uid == PLAY and set(p.name for p in source.iterdir()) == set(NAMES),
                "unexpected capture layout")
        # The producer unit has exited. Grant the store read-only access only to its pair.
        for name in NAMES:
            p = source / name
            meta = p.lstat()
            require(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and meta.st_uid == PLAY
                    and 0 < meta.st_size < 240000, "image ownership")
            p.chmod(0o400)
            invoke("/usr/bin/setfacl", "-m", "u:gd2store:r--", str(p))
        source.chmod(0o500)
        invoke("/usr/bin/setfacl", "-m", "u:gd2store:r-x", str(source))
        invoke("/usr/bin/setfacl", "-m", "u:gd2store:--x", str(stage))

    def handle(self, request, phase, listener_inv):
        require(set(request) == {"op", "binding", "name"}, "fields")
        b = self.validate(request["binding"])
        op, name = request["op"], request["name"]
        require((op in OPS and name is None) or (op == "read" and name in NAMES)
                or (op == "stopped" and name in OPS), "command")
        cap = b["capture_id"]
        if self.lost and not self.recovered:
            require(phase == "resume" and self.departed and self.departed != listener_inv
                    and self.pending == b, "successor required")
            require((op, name) == (("ingest", None) if self.stopped else ("stopped", "ingest")),
                    "recovery order")
        if op == "capture":
            link, payload = self.capture(b)
        else:
            link = self.resolve(b)
            rid = link["producer"]
            require(not any(u for u in self.actors.active if u != self.listener_unit), "D2 still active")
            if op == "stopped":
                # Issued only to the successor process and only for the last
                # completed, deliberately disconnected operation in this rehearsal.
                require(self.lost and not self.stopped and not self.recovered, "no stop proof")
                self.stopped = True
                payload = {"stopped": name}
                emit("confirmed-stopped", op=name, producer=rid)
            elif op == "read":
                require((self.root / (cap + ".verify")).exists(), "verify required")
                data = self.actors.store("render", rid, name=name)
                expected = json.loads((self.root / (cap + ".verify")).read_bytes())["files"][name]
                require(expected == dict(sha256=digest(data), size=len(data)), "readback")
                self.reads[cap, name] = data
                emit("render", producer=rid, name=name, sha256=digest(data), size=len(data))
                payload = base64.b64encode(data).decode("ascii")
            else:
                require((self.actors.control / (rid + ".json")).exists(), "producer required")
                if op == "verify":
                    require((self.root / (cap + ".ingest")).exists(), "ingest required")
                witness = self.root / (cap + "." + op)
                if witness.exists():
                    require(self.stopped and not self.recovered and op == "ingest", "no replay")
                    payload = json.loads(witness.read_bytes())
                    require(payload["run"] == rid and payload["action"] == op, "witness")
                    self.recovered = True
                    emit("replay-witness", op=op, producer=rid, invocation=payload["invocation"])
                else:
                    require(not self.lost or self.recovered, "missing witness")
                    payload = self.actors.store(op, rid, self.actors.staging / cap)
                    allowed = ("STORED", "RECOVERED", "REPLAY") if op == "ingest" else ("VERIFIED",)
                    require(payload["status"] in allowed, "state")
                    immutable(witness, payload)
                    emit("store", op=op, producer=rid, invocation=payload["invocation"],
                         uid=STORE, status=payload["status"], hold=payload["hold"])
        return dict(op=op, binding=link["binding"], producer=link["producer"], payload=payload)

    @staticmethod
    def authorized(conn, pid):
        return peer(conn)[:2] == (pid, LISTENER)

    def serve(self, sock, phase):
        actors = self.actors
        require((phase == "interrupt" and not self.lost and self.departed is None)
                or (phase == "resume" and self.lost and self.departed is not None), "phase")
        unit, pid, listener_inv = actors.start(LISTENER, ["/qa/listener.py", phase], action=phase)
        self.listener_unit = unit
        proc = actors.go(unit)
        remaining = 30
        while proc.poll() is None:
            if not select.select([sock], [], [], 0.2)[0]:
                continue
            conn, _ = sock.accept()
            with conn:
                if not self.authorized(conn, pid):
                    emit("peer-rejected")
                    continue
                remaining -= 1
                require(remaining >= 0, "request limit")
                try:
                    request = read_frame(conn, REQUEST, deadline=time.monotonic() + 4)
                    response = self.handle(request, phase, listener_inv)
                except ValueError as exc:
                    if len(actors.active) != 1:
                        raise
                    emit("denied", reason=type(exc).__name__)
                    response = {"error": "DENIED"}
                if phase == "interrupt" and response.get("op") == "ingest" and not self.lost:
                    self.lost = True
                    self.pending = response["binding"].copy()
                    emit("drop-after-commit", producer=response["producer"])
                    continue
                send_frame(conn, response, RESPONSE, deadline=time.monotonic() + 5)
        result = json.loads(actors.finish(unit, 10))
        require(result["phase"] == phase and result["uid"] == LISTENER, "listener proof")
        require(result["pid"] == 1, "namespace proof")
        if phase == "interrupt":
            self.departed = listener_inv
        result.update(host_pid=pid, invocation=listener_inv)
        emit("listener", **result)
        return result


def rehearse(snapshot):
    """Start two Listener processes in sequence to force a real SQLite restart."""
    require(os.getuid() == 0 and socket.gethostname().split(".")[0] == "gw-01", "host")
    require(os.path.ismount("/data") and DATA.resolve() == DATA
            and DATA.stat().st_uid == 0 and DATA.stat().st_mode & 0o022 == 0, "data")
    for uid, user in USERS.items():
        require(pwd.getpwnam(user).pw_uid == uid, "service identity")
    require(digest((D2 / "checksums").read_bytes()) == PINS, "D2 version")
    for path, pins in ((D2, "checksums"), (KIT, "pins.sha256")):
        require(path.resolve() == path and path.stat().st_uid == 0, "package root")
        invoke("/usr/bin/setpriv", "--reuid=gd2play", "--regid=gd2play", "--clear-groups",
               "/usr/bin/sha256sum", "--check", "--status", pins, cwd=path)
    emit("pinned", d2=PINS, mode="rehearse", host="gw-01")
    with tempfile.TemporaryDirectory(dir="/run", prefix="gd2-bridge-") as tmp, \
            tempfile.TemporaryDirectory(dir=DATA, prefix="gd2-bridge-") as storage:
        lab, disk = Path(tmp), Path(storage)
        require(lab.stat().st_dev != disk.stat().st_dev, "private data mount")
        actors = Actors(lab, snapshot, disk)
        session = Session(actors, folder(disk / "links"))
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                path = actors.ipc / "evidence.sock"
                server.bind(str(path))
                os.chown(path, 0, pwd.getpwuid(LISTENER).pw_gid)
                path.chmod(0o660)
                server.listen(4)
                # A genuine second UID must be denied before reading any frame.
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stranger:
                    stranger.connect(str(path))
                    conn, _ = server.accept()
                    with conn:
                        require(not session.authorized(conn, os.getpid()), "negative peer")
                        emit("wrong-uid", rejected=True, uid=peer(conn)[1])
                first = session.serve(server, "interrupt")
                second = session.serve(server, "resume")
                require(first["invocation"] != second["invocation"] and session.captures == 2 and session.lost
                        and session.recovered and second["verified"] == 2 and len(session.reads) == 4,
                        "integration result")
                roots = list(actors.dest.iterdir())
                require(len(roots) == 2 and len(list(actors.track.glob("*.json"))) == 2
                        and not list(actors.track.glob("*.pending"))
                        and not list((actors.data / BASE).iterdir()), "storage count")
                for root in roots:
                    native_id(root.name)
                    require(root.lstat().st_uid == STORE and stat.S_ISDIR(root.lstat().st_mode)
                            and {p.name for p in root.iterdir()} == set(NAMES), "owner or files")
                cap = next(iter(session.reads))[0]
                for name in NAMES:
                    buf = session.reads[cap, name]
                    require(all(v == buf for (_, n), v in session.reads.items() if n == name), "fixture")
                    emit("masked-fixture", name=name, sha256=digest(buf), data=base64.b64encode(buf).decode())
                emit("audit", captures=2, verified=2, png=4, pending=0, publication=False,
                     reauthenticated=False, hold="UNKNOWN")
        finally:
            actors.stop_all()
    require(not lab.exists() and not disk.exists(), "temporary root cleanup")
    emit("cleanup", status="OK")
