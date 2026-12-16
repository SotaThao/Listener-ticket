"""Validate the Owner's capture approval and matching planner actions without issuing new authority."""
import json
from pathlib import Path
import re
import time

ACTION_KEYS = {"action", "target_ref", "subject_ref", "control_ref", "path"}
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


class GrantError(ValueError):
    pass


def need(ok, message):
    if not ok:
        raise GrantError(message)


def load_json(path, limit=1 << 20):
    from tg_triage.gd2_transport import _pairs
    with Path(path).open("rb") as stream:
        data = stream.read(limit + 1)
    need(len(data) <= limit, "file too large: " + str(path))
    try:
        return json.loads(data, object_pairs_hook=_pairs)
    except ValueError:
        raise GrantError("not valid JSON: " + str(path)) from None


def check_actions(actions):
    need(type(actions) is list and 1 <= len(actions) <= 1024, "actions: 1..1024 entries")
    for item in actions:
        need(type(item) is dict and set(item) == ACTION_KEYS, "actions: keys must be " + ",".join(sorted(ACTION_KEYS)))
        need(item["action"] in ("select_tab", "filter_local"), "actions: action must be select_tab or filter_local")
        need(all(type(item[k]) is str and REF.fullmatch(item[k]) for k in ("target_ref", "subject_ref", "control_ref")),
             "actions: refs must match [A-Za-z0-9_-]{1,64}")
        path = item["path"]  # Same rule as bug_planner: a repo-relative Git file path.
        need(type(path) is str and 0 < len(path) <= 512 and not re.search(r"[\\:\x00-\x1f]", path)
             and not {"", ".", ".."}.intersection(path.split("/")),
             "actions: path must be a repo-relative file path (no leading slash, empty, . or .. segment, backslash, colon)")
        need(len({item[k] for k in ("target_ref", "subject_ref", "control_ref")}) == 3, "actions: refs must differ")
    return actions


def validate(policy, actions, *, now=None):
    fields = {"approval", "start", "end", "views"}
    need(type(policy) is dict and fields <= policy.keys() <= fields | {"max_jobs"},
         "policy: expected approval, start, end, views and optional max_jobs")
    need(type(policy["approval"]) is str and re.fullmatch(r"[0-9a-f]{32}", policy["approval"]),
         "approval must be 32 lowercase hex digits")
    need(type(policy["start"]) is int and type(policy["end"]) is int
         and policy["start"] <= (time.time() if now is None else now) < policy["end"],
         "capture approval outside its time window")
    jobs = policy.get("max_jobs", 1)
    need((type(jobs) is int and 1 <= jobs <= 100000) or jobs == "unlimited",
         "max_jobs must be an integer in 1..100000 or unlimited")
    views = policy["views"]
    need(type(views) is list and all(type(v) is dict and type(v.get("action")) is dict for v in views),
         "views must be a list with action objects")
    approved = [v["action"] for v in views]
    options = [{k: v for k, v in item.items() if k != "path"} for item in check_actions(actions)]
    need(len(approved) == len(options) and all(approved.count(o) == options.count(o) == 1 for o in options),
         "expected one unique view per planner action")
    # Match the actor's canonical digest, which rejects non-finite numbers.
    json.dumps([policy, actions], allow_nan=False)


