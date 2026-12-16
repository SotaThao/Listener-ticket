"""One-shot, root-sealed, strictly offline Webapp rehearsal on gw-01."""
import base64
import json
import os
from pathlib import Path
import pwd
import shutil
import socket
import stat
import tempfile

import gd2_rehearse as base
from contract import KEYS, NAMES, PROTOCOL, approved, cases, digest, require, validate_record


class Actors(base.Actors):
    store_entry = "/web/storage.py"

    def __init__(self, lab, snapshot, disk):
        super().__init__(lab, snapshot, disk)
        for folder in ("web", "entries", "case"):
            base.folder(self.jail / folder, mode=0o755)
        # systemd may leave empty bind targets in RootDirectory. Copy the pristine
        # skeleton before the first unit, so no other role sees those paths.
        self.jails = {base.LISTENER: self.jail}
        for uid in (base.PLAY, base.STORE):
            self.jails[uid] = shutil.copytree(self.jail, lab / f"box-{uid}", symlinks=True)

    def start(self, uid, command, *, stage=None, action=""):
        unit, pid, inv = super().start(uid, command, stage=stage, action=action)
        status = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines()
                      if ":" in line)
        gid = pwd.getpwuid(uid).pw_gid
        require(list(map(int, status["Uid"].split())) == [uid] * 4)
        require(list(map(int, status["Gid"].split())) == [gid] * 4)
        require(int(status["NoNewPrivs"]) == 1 and not int(status["CapEff"], 16))
        groups = sorted(map(int, status["Groups"].split()))
        base.emit("credentials", uid=uid, gid=gid, groups=groups, invocation=inv, caps=False)
        return unit, pid, inv

    def props(self, uid, stage, action):
        values = super().props(uid, stage, action)
        values[values.index(f"RootDirectory={self.jail}")] = f"RootDirectory={self.jails[uid]}"
        values.extend(["CapabilityBoundingSet=", "AmbientCapabilities="])
        if uid == base.LISTENER:
            return values
        require(uid in (base.STORE, base.PLAY))
        shared = ["cases.json", "contract.py", "actor_guard.py"]
        if uid == base.PLAY:
            # The browser cannot see the reference images, lookup policy or SQLite.
            values.remove("Environment=D2_CASE=ten")
            values.extend([f"BindReadOnlyPaths={base.KIT}:/case",
                           f"BindReadOnlyPaths={self.snapshot}/entries:/entries"])
            shared.extend(("play.py", "capture.cjs", "server.cjs", "site"))
        else:
            shared.extend(("storage.py", "reference"))
        return values + [f"BindReadOnlyPaths={self.snapshot}/web/{n}:/web/{n}" for n in shared]


class Session(base.Session):
    def __init__(self, actors, root, inputs):
        super().__init__(actors, root)
        self.inputs = inputs

    def validate(self, binding):
        approved(self.inputs, binding)
        return binding

    def capture(self, b):
        actors = self.actors
        key = approved(self.inputs, b)
        cap = b["capture_id"]
        require(self.captures < len(KEYS) and KEYS[self.captures] == key)
        require(not (self.root / (cap + ".link")).exists())
        self.captures += 1
        stage = base.folder(actors.staging / cap, base.PLAY, pwd.getpwuid(base.PLAY).pw_gid)
        actors.store("preflight")
        unit, _, rid = actors.start(base.PLAY, ["/web/play.py", key], stage=stage, action="capture")
        link = self.begin(b, rid)
        actors.go(unit)
        buf = actors.finish(unit, 105)
        require(0 < len(buf) <= 32000)
        packet = json.loads(buf)
        record = validate_record(self.inputs, packet, rid)
        require(record["binding_sha"] == digest(b) and record["tag"] == self.inputs[key]["reference"])
        self.share_pair(stage, rid)
        base.immutable(actors.control / (rid + ".json"), packet, gid=pwd.getpwuid(base.STORE).pw_gid)
        base.emit("web-captured", producer=rid, uid=base.PLAY, key=key, sample=record["sample"],
                  binding_sha=record["binding_sha"], flow_sha=b["scenario"]["flow_sha"])
        return link, packet["capture"]

    def handle(self, request, phase, listener_inv):
        require(type(request) is dict and set(request) == {"protocol", "op", "binding", "name"})
        require(request["protocol"] == PROTOCOL)
        key = approved(self.inputs, request["binding"])
        require(key == KEYS[0] or phase == "resume")
        require(request["op"] != "capture" or (key == KEYS[0]) == (phase == "interrupt"))
        if request["op"] == "capture" and self.captures:
            prior = self.inputs[KEYS[self.captures-1]]["binding"]["capture_id"]
            require((self.root / (prior + ".verify")).exists())
        wire = {k: request[k] for k in ("binding", "name", "op")}
        out = super().handle(wire, phase, listener_inv)
        stamp = digest(out["binding"])
        if out["op"] == "read":
            out["payload"] = dict(name=request["name"], binding_sha=stamp, bytes=out["payload"])
        elif out["op"] != "stopped":
            require(out["payload"]["binding_sha"] == stamp)
        return dict(out, protocol=PROTOCOL)


def rehearse(snapshot):
    require(os.getuid() == 0 and socket.gethostname().split(".")[0] == "gw-01")
    require(os.path.ismount("/data") and base.DATA.resolve() == base.DATA)
    require(base.DATA.stat().st_uid == 0 and base.DATA.stat().st_mode & 0o022 == 0)
    for uid, user in base.USERS.items():
        require(pwd.getpwnam(user).pw_uid == uid)
    require(base.digest((base.D2 / "checksums").read_bytes()) == base.PINS)
    for path, pins in ((base.D2, "checksums"), (base.KIT, "pins.sha256")):
        require(path.resolve() == path and path.stat().st_uid == 0)
        base.invoke("/usr/bin/setpriv", "--reuid=gd2play", "--regid=gd2play", "--clear-groups",
                    "/usr/bin/sha256sum", "--check", "--status", pins, cwd=path)
    data = cases(snapshot / "web")
    require(data == cases(snapshot / "qa"))
    base.emit("pinned", mode="rehearse", host="gw-01", d2=base.PINS, protocol=PROTOCOL)
    with tempfile.TemporaryDirectory(dir="/run", prefix="gd2-web-") as tmp, \
            tempfile.TemporaryDirectory(dir=base.DATA, prefix="gd2-web-") as storage:
        lab, disk = Path(tmp), Path(storage)
        require(lab.stat().st_dev != disk.stat().st_dev)
        actors = Actors(lab, snapshot, disk)
        session = Session(actors, base.folder(disk / "links"), data)
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                path = actors.ipc / "evidence.sock"
                server.bind(str(path))
                os.chown(path, 0, pwd.getpwuid(base.LISTENER).pw_gid)
                path.chmod(0o660)
                server.listen(4)
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stranger:
                    stranger.connect(str(path))
                    conn, _ = server.accept()
                    with conn:
                        require(not session.authorized(conn, os.getpid()))
                        base.emit("wrong-uid", rejected=True, uid=base.peer(conn)[1])
                first = session.serve(server, "interrupt")
                second = session.serve(server, "resume")
                require(first["invocation"] != second["invocation"] and first["host_pid"] != second["host_pid"])
                require(session.lost and session.recovered and session.captures == second["verified"] == len(KEYS))
                require(len(session.reads) == 2*len(KEYS) and not list((actors.data / base.BASE).iterdir()))
                require(len(list(actors.track.glob("*.json"))) == len(KEYS) and not list(actors.track.glob("*.pending")))
                require(len(list(actors.dest.iterdir())) == len(KEYS))
                for key in KEYS:
                    b = data[key]["binding"]
                    rid = session.resolve(b)["producer"]
                    folder = actors.dest / rid
                    require(folder.lstat().st_uid == base.STORE and stat.S_ISDIR(folder.lstat().st_mode))
                    require({p.name for p in folder.iterdir()} == set(NAMES))
                    receipt = json.loads((actors.track / (rid + ".json")).read_bytes())
                    require(receipt["binding_sha"] == digest(b) and receipt["scenario"] == key)
                    require(receipt["schema"] == PROTOCOL and receipt["publication"] is False)
                    for name in NAMES:
                        raw = session.reads[b["capture_id"], name]
                        require(base.digest(raw) == receipt["files"][name]["sha256"])
                        base.emit("web-fixture", key=key, name=name, sha256=base.digest(raw),
                                  data=base64.b64encode(raw).decode())
                base.emit("audit", captures=len(KEYS), verified=len(KEYS), png=len(session.reads),
                          publication=False, pending=0, hold="UNKNOWN")
        finally:
            actors.stop_all()
    require(not lab.exists() and not disk.exists())
    base.emit("cleanup", status="OK")
