"""Nonprivileged actors for the sealed, network-isolated gw-01 rehearsal."""
import base64
import hashlib
import json
import os
from pathlib import Path
import time
import sqlite3
import subprocess
import sys

from actor_guard import guard


def check(ok):
    if not ok:
        raise ValueError("invalid drill")


def answer(**data):
    print(json.dumps(data, ensure_ascii=True, separators=(",", ":")), flush=True)


def listener(arg):
    from scenario_drill import Queue
    cases = json.loads(Path("/qa/cases.json").read_text())
    check(type(arg["batch"]) is int and 0 <= arg["batch"] < 3)
    bindings = [r["binding"] for r in cases[arg["batch"]]]
    path = "/state/queue%d.db" % arg["batch"]
    db = Queue(sqlite3.connect(path))
    other = Queue(sqlite3.connect(path))
    if not db.rows():
        for record in bindings:
            db.add(record)
    mode = arg["mode"]
    if mode == "claim":
        lease = db.claim()
        check(lease and other.claim() is None)
    elif mode == "resume":
        old = arg["lease"]
        check(other.recover(stopped_epoch=old["epoch"]) == "RESUME")
        lease = other.claim()
        check(lease["epoch"] != old["epoch"] and dict(lease, epoch=old["epoch"]) == old)
        try:
            db.begin(old)
        except ValueError:
            pass
        else:
            raise ValueError("old lease accepted")
    elif mode == "advance":
        lease = arg["lease"]
        check(lease["binding"] == bindings[lease["id"]-1])
        check(lease["stage"] == arg["proof"]["origin"])
        db.advance(lease, lease["stage"], arg["proof"], sample=arg.get("sample"))
    elif mode == "begin":
        lease = arg["lease"]
        check(lease["binding"] == bindings[lease["id"]-1])
        db.begin(lease)
    else:
        raise ValueError("operation")
    check(not db.db.in_transaction and not other.db.in_transaction)
    if lease["stage"] != "done":
        check(other.claim() is None)
    result = None
    if lease["stage"] == "done":
        result = other.result(lease)
    answer(lease=lease, result=result, states=[(r["id"], r["state"], r["stage"]) for r in db.rows()])
    if arg.get("interrupt"):
        # Abrupt test-process loss, no Python finalizers or further API calls.
        time.sleep(0.18)
        os._exit(82)


def play(arg):
    sys.path.insert(0, "/pkg")
    import pair
    run = pair.runid(os.environ["INVOCATION_ID"])
    where = Path("/data/agentfleet/gd2-w4ip-staging/mock") / run
    where.mkdir(mode=0o700)
    env = dict(PATH="/usr/bin:/bin", HOME="/tmp/home", LANG="C.UTF-8", TZ="Asia/Ho_Chi_Minh",
               PLAYWRIGHT_BROWSERS_PATH="/case/browsers")
    Path(env["HOME"]).mkdir(mode=0o700)
    child = subprocess.run(["/case/node", "/web/drill.cjs"], cwd=where, env=env, capture_output=True,
                           text=True, input=json.dumps(arg), timeout=56)
    check(child.returncode == 0 and len(child.stdout) < 8000)
    out = json.loads(child.stdout)
    if out["status"] == "CAPTURED":
        pair.validate({n: (where / n).read_bytes() for n in pair.NAMES}, out["files"])
    answer(**out)


def storage(arg):
    sys.path.insert(0, "/pkg")
    import store
    import vault
    roots = [store.BASE, store.TRACK / "fixtures"]
    for path in (store.TRACK, *roots):
        store.rootcheck(path, 967, 0o700)
    if arg["op"] == "preflight":
        with vault.locked(store.BASE, "0"*32):
            store.capacity(roots, store.LIMITS[0])
        answer(ready=True)
        return
    rid = store.runid(arg["run"])
    ctl = Path("/data/agentfleet/gd2-w4ip-ctl")
    store.rootcheck(ctl, 0, 0o710)
    rec = json.loads(store.readfile(ctl / (rid+".json"), 0, 0o440, 65000))
    check(rec["run"] == rid and rec["source"] == "rehearsal" and rec["publication"] is False)
    frames = None
    if arg["op"] == "ingest":
        frames = store.readframes(store.PARENT / "mock" / rid, 966, True)
    else:
        check(arg["op"] == "verify" and (store.TRACK / (rid+".json")).is_file())
    status, actual = store.persist(roots, roots[1], store.TRACK, rec, frames)
    images = {} if frames else {n: base64.b64encode(image).decode() for n, image in actual.items()}
    answer(status=status, rec=rec, hashes=[hashlib.sha256(actual[n]).hexdigest() for n in store.NAMES], images=images)


if __name__ == "__main__":
    uid = os.getuid()
    guard(uid, listener_socket=False)
    {994: listener, 966: play, 967: storage}[uid](json.loads(sys.argv[1]))
