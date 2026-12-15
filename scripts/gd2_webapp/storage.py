"""Webapp-only storage envelope over the pinned D2 persistence library."""
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import sys

from PIL import Image, ImageChops
from contract import NAMES, cases, require, validate_record

ROOT = Path("/web")


def pixels(frames, record, refs):
    import integrity
    import pair
    pair.validate(frames, record["files"])
    for n in NAMES:
        integrity.check(frames[n], record["files"][n])
        with Image.open(io.BytesIO(frames[n]), formats=["PNG"]) as im, \
                Image.open(refs / record["scenario"] / n, formats=["PNG"]) as ref:
            require(im.size == ref.size)
            delta = ImageChops.difference(im.convert("RGB"), ref.convert("RGB"))
            # Only the reviewed one-level raster variation along tab and right edges.
            require(max(top for _, top in delta.getextrema()) <= 1)
            if delta.getbbox():
                changed = []
                for y in range(delta.height):
                    for x in range(delta.width):
                        if any(delta.getpixel((x, y))):
                            require(delta.size == (500, 880) and
                                    ((y in (248, 249) and 153 <= x <= 488) or
                                     (x in (492, 493) and 267 <= y <= 701)))
                            changed.append((x, y))
                            require(len(changed) <= 100)


def main():
    from actor_guard import guard
    guard(967)
    require(os.getuid() == 967 and os.getpid() == 1 and socket.gethostname().split(".")[0] == "gw-01")
    require([n for _, n in socket.if_nameindex()] == ["lo"] and not os.getenv("CREDENTIALS_DIRECTORY"))
    require(not any(Path(p).exists() for p in ("/ipc/evidence.sock", "/etc/agentfleet", "/home/startechai")))
    sys.path.insert(0, "/pkg")
    import store
    import vault
    require(len(sys.argv) in (3, 4, 5) and sys.argv[1] == "rehearse")
    action = sys.argv[2]
    require((action, len(sys.argv)) in (("preflight", 3), ("ingest", 4), ("verify", 4), ("render", 5)))
    roots = [store.BASE, store.TRACK / "fixtures"]
    for p in (store.TRACK, *roots):
        store.rootcheck(p, 967, 0o700)
        require(p.stat().st_dev == store.BASE.stat().st_dev)
    if action == "preflight":
        with vault.locked(store.BASE, "0"*32):
            store.capacity(roots, store.LIMITS[0])
        print(json.dumps(dict(mode="rehearse", actor="gd2store", ready=True)))
        return
    producer = store.runid(sys.argv[3])
    inv = store.runid(os.environ["INVOCATION_ID"])
    require(inv != producer)
    ctl = Path("/data/agentfleet/gd2-w4ip-ctl")
    store.rootcheck(ctl, 0, 0o710)
    require(ctl.stat().st_gid == os.getgid() and not os.access(ctl, os.W_OK))
    raw = store.readfile(ctl / (producer + ".json"), 0, 0o440, 65000)
    inputs = cases(ROOT)
    rec = validate_record(inputs, json.loads(raw), producer)
    require(rec["tag"] == inputs[rec["scenario"]]["reference"])
    source = store.PARENT / "mock" / producer
    frames = None
    if action == "ingest":
        require(not os.access(source, os.W_OK) and not os.access(store.BASE.parent, os.W_OK))
        frames = store.readframes(source, 966, True)
        pixels(frames, rec, ROOT / "reference")
    else:
        require((store.TRACK / (producer + ".json")).is_file())
    status, actual = store.persist(roots, roots[1], store.TRACK, rec, frames)
    pixels(actual, rec, ROOT / "reference")
    if action == "render":
        require(status == "VERIFIED" and sys.argv[4] in NAMES)
        sys.stdout.buffer.write(actual[sys.argv[4]])
        return
    files = {n: {"sha256": hashlib.sha256(v).hexdigest(), "size": len(v)} for n, v in actual.items()}
    print(json.dumps(dict(host="gw-01", run=producer, uid=os.getuid(), mode="rehearse", binding_sha=rec["binding_sha"],
                          invocation=inv, publication=False, action=action, hold="UNKNOWN", status=status, files=files)))


if __name__ == "__main__":
    main()
