"""One fixed, offline Webapp UI capture in gd2play's private mount namespace."""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

from contract import KEYS, NAMES, PROTOCOL, cases, digest, require, sample_id, validate_record

ROOT = Path("/web")
STAGE = Path("/data/agentfleet/gd2-w4ip-staging/mock")


def capture(entry, work):
    b, spec = entry["binding"], entry["spec"]
    info = b["scenario"]
    require(hashlib.sha256((Path("/entries") / (info["key"] + ".flow.json")).read_bytes()).hexdigest()
            == spec["flow_sha"])
    env = dict(PATH="/usr/bin:/bin", HOME="/tmp/home", LANG="C.UTF-8", TZ="Asia/Ho_Chi_Minh",
               PLAYWRIGHT_BROWSERS_PATH="/case/browsers")
    Path(env["HOME"]).mkdir(mode=0o700, exist_ok=True)
    marker = Path("/tmp/ready")
    require(not marker.exists())
    with subprocess.Popen(["/case/node", "/web/server.cjs"], cwd="/tmp", env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as server:
        try:
            for _ in range(150):
                require(server.poll() is None)
                if marker.is_file():
                    break
                time.sleep(0.04)
            require(marker.is_file())
            child = subprocess.run(["/case/node", "/web/capture.cjs"], input=json.dumps({"scenario": info}),
                                   env=env, cwd=work, capture_output=True, text=True, timeout=65)
            require(child.returncode == 0 and server.poll() is None and len(child.stdout) <= 32000)
            value = json.loads(child.stdout)
        finally:
            server.terminate()
            try:
                server.wait(timeout=3)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=3)
    require(value["key"] == info["key"] and value["flow_sha"] == info["flow_sha"] and value["actor"] == info["actor"])
    return value


def packet(data, key, producer, work, value, uid):
    b, files = data[key]["binding"], value["files"]
    require({f.name for f in work.iterdir()} == set(NAMES))
    hashes = {}
    for name in NAMES:
        p = work / name
        require(p.is_file() and not p.is_symlink() and 0 < p.stat().st_size == files[name]["size"] < 240000)
        hashes[name] = hashlib.sha256(p.read_bytes()).hexdigest()
        require(hashes[name] == files[name]["sha256"])
    steps, replies = value["steps"], value["replies"]
    observed = dict(steps=steps, replies=replies, sha256=hashes, sample_id=sample_id(b, hashes, steps, replies))
    report = dict(host="gw-01", uid=uid, mode="rehearse", publication=False, run=producer,
                  binding_sha=digest(b), result="STAGED", stage="finish", child_exit=0,
                  flowVerified=True, paired=True, trace=False, persistent_profile=False,
                  captures=files, observation=observed)
    proof = dict(protocol=PROTOCOL, binding=b, capture=report, requests=value["requests"])
    validate_record(data, proof, producer)
    return proof


def main():
    from actor_guard import guard
    guard(966)
    require(len(sys.argv) == 2 and sys.argv[1] in KEYS)
    require(os.getuid() == 966 and os.getpid() == 1 and socket.gethostname().split(".")[0] == "gw-01")
    require([n for _, n in socket.if_nameindex()] == ["lo"] and not os.getenv("CREDENTIALS_DIRECTORY"))
    require(not any(Path(p).exists() for p in ("/state/queue.sqlite", "/etc/agentfleet", "/home/startechai")))
    data = cases(ROOT)
    key = sys.argv[1]
    producer = os.environ["INVOCATION_ID"]
    import re
    require(re.fullmatch("[0-9a-f]{32}", producer) and STAGE.stat().st_uid == os.getuid())
    require(not list(STAGE.iterdir()))
    work = STAGE / producer
    work.mkdir(mode=0o700)
    value = capture(data[key], work)
    print(json.dumps(packet(data, key, producer, work, value, os.getuid())), flush=True)


if __name__ == "__main__":
    main()
