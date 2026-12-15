"""Sealed Webapp rehearsal, tagged independently of the POS protocol."""
import hashlib
import json
from pathlib import Path
import re

PROTOCOL = "gd2-webapp-rehearsal/1"
KEYS = ("T01-01", "T01-02", "T02-01", "T02-02", "T04-01")
NAMES = ("01-before.png", "02-after.png")


def require(ok):
    if not ok:
        raise ValueError("invalid Webapp trial proof")


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False).encode()


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def cases(root):
    data = json.loads((Path(root) / "cases.json").read_bytes())
    require(type(data) is dict and set(data) == set(KEYS))
    for k in ("capture_id", "runtime_id", "job_id", "run_id", "token"):
        require(len({data[key]["binding"][k] for key in KEYS}) == len(KEYS))
    for key in KEYS:
        entry = data[key]
        require(type(entry) is dict and set(entry) == {"spec", "binding", "deadline", "reference"})
        require(entry["reference"] in ("expected", "stale"))
        b, spec = entry["binding"], entry["spec"]
        s = b["scenario"]
        require(type(b["attempt"]) is int and b["attempt"] == 1 and b["mode"] == "rehearse")
        require(b["input_sha"] == s["fe_sha"] and s["key"] == s["fixture"] == key)
        require(s["version"] == "booking-selftest/1" and digest(spec) == s["template_sha"])
        require(b["stage"] == spec["module_id"] == s["module_id"])
        expected = (("public-booking", "public", "/b/demo") if key.startswith("T01")
                    else ("staff-work-orders-calendar", "staff", "/staff/calendar"))
        require((s["module_id"], s["actor"], s["route"]) == expected)
        require(all(spec[k] == s[k] for k in ("actor", "route", "action", "flow_sha")))
        require(all(re.fullmatch("[0-9a-f]{32}", b[k]) for k in ("capture_id", "runtime_id", "token")))
    return data


def approved(data, binding):
    require(type(binding) is dict and type(binding.get("scenario")) is dict)
    key = binding["scenario"].get("key")
    require(type(key) is str and key in KEYS)
    require(canonical(binding) == canonical(data[key]["binding"]))
    return key


def sample_id(binding, hashes, steps, replies):
    return digest([binding, [["before", hashes[NAMES[0]]], ["after", hashes[NAMES[1]]]], steps, replies])


def checked_steps(spec, observation, binding, hashes):
    require(type(observation) is dict and set(observation) == {"sha256", "steps", "replies", "sample_id"})
    require(set(hashes) == set(NAMES) and observation["sha256"] == hashes and len(set(hashes.values())) == 2)
    steps, replies = observation["steps"], observation["replies"]
    require(type(steps) is list and len(steps) == len(spec["steps"]) > 0)
    require(type(replies) is list and replies == spec["replies"])
    result = "expected"
    for i, (rule, sample) in enumerate(zip(spec["steps"], steps, strict=True)):
        require(type(sample) is dict and set(sample) == {"action", "scope", "state", "complete", "stable"})
        require(sample["complete"] is True and sample["stable"] is True)
        require([sample["action"], sample["scope"]] == rule[:2])
        if sample["state"] != rule[2]:
            require(i == len(steps) - 1 and sample["state"] == spec["stale"])
            result = "stale"
    require(observation["sample_id"] == sample_id(binding, hashes, steps, replies))
    return result


def validate_record(data, packet, producer):
    require(type(packet) is dict and set(packet) == {"protocol", "binding", "capture", "requests"})
    require(packet["protocol"] == PROTOCOL)
    b, report = packet["binding"], packet["capture"]
    key = approved(data, b)
    spec = data[key]["spec"]
    require(type(report) is dict and set(report) == {
        "host", "uid", "mode", "publication", "run", "binding_sha", "result", "stage", "child_exit",
        "flowVerified", "paired", "trace", "persistent_profile", "captures", "observation"})
    require(report["host"] == "gw-01" and type(report["uid"]) is int and report["uid"] == 966)
    require(report["run"] == producer and re.fullmatch("[0-9a-f]{32}", producer))
    require(producer not in (b["capture_id"], b["runtime_id"], b["token"]))
    require(report["mode"] == "rehearse" and report["binding_sha"] == digest(b))
    require(report["result"] == "STAGED" and report["stage"] == "finish")
    require(type(report["child_exit"]) is int and report["child_exit"] == 0)
    require(report["flowVerified"] is True and report["paired"] is True)
    require(all(report[k] is False for k in ("trace", "persistent_profile", "publication")))
    requests = [s[1] for s in spec["steps"]] if spec["actor"] == "staff" else []
    require(packet["requests"] == requests)
    files = report["captures"]
    require(type(files) is dict and set(files) == set(NAMES))
    w, h = (375, 812) if spec["actor"] == "public" else (500, 880)
    masks = [[0, 0, w, 20], [0, h-30, w, h], [0, 20, 8, h-30]]
    for meta in files.values():
        require(set(meta) == {"size", "sha256", "clip", "mask", "masks"})
        require(canonical(meta["clip"]) == canonical(dict(x=0, y=0, width=w, height=h)))
        require(canonical(meta["masks"]) == canonical(masks) and canonical(meta["mask"]) == canonical(masks[0]))
        require(type(meta["size"]) is int and 0 < meta["size"] < 240000)
        require(type(meta["sha256"]) is str and re.fullmatch("[0-9a-f]{64}", meta["sha256"]))
    hashes = {n: files[n]["sha256"] for n in NAMES}
    tag = checked_steps(spec, report["observation"], b, hashes)
    return dict(schema=PROTOCOL, run=producer, source="rehearse", binding_sha=digest(b), scenario=key,
                files=files, sample=report["observation"]["sample_id"], tag=tag,
                publication=False, hold="UNKNOWN")
