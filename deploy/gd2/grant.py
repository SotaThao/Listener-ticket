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


def check_dynamic(grant):
    """Install only signed-in Webapp scopes. The actor resolves and checks each selected route again."""
    fields = {"modules", "writes", "identities", "documentSha", "static", "seeded"}
    need(type(grant) is dict and fields <= grant.keys() <= fields | {"staff", "staff_business"}, "invalid dynamic fields")
    sha = re.compile(r"[0-9a-f]{64}")
    assets = grant["static"]
    need(type(assets) is dict and 1 <= len(assets) <= 4096 and all(
        re.fullmatch(r"https://nexoratouch\.com/assets/[A-Za-z0-9_][\w.-]{0,179}\.(js|css|woff2?)", url)
        and type(h) is str and sha.fullmatch(h) for url, h in assets.items())
        and type(grant["documentSha"]) is str and sha.fullmatch(grant["documentSha"]), "invalid Webapp pins")
    ids = grant["identities"]
    need(type(ids) is dict and set(ids) == {"userprofile/me", "merchant/business"}
         and all(type(v) is dict and set(v) == {"digest"} and type(v["digest"]) is str
                 and sha.fullmatch(v["digest"]) for v in ids.values()), "both owner and store pins required")
    if "staff_business" in grant:
        need("staff" in grant and grant["staff_business"] == ids["merchant/business"],
             "Staff must be bound to the approved owner business")
    if "staff" in grant:
        staff = grant["staff"]
        need(type(staff) is dict and set(staff) == {"userprofile/me", "staff/profile"}
             and all(type(v) is dict and set(v) == {"digest"} and type(v["digest"]) is str
                     and sha.fullmatch(v["digest"]) for v in staff.values()), "invalid staff pins")
        owner_digests = {v["digest"] for v in ids.values()}
        need(all(v["digest"] not in owner_digests for v in staff.values()), "staff pins must differ from owner")
    modules = grant["modules"]
    need(type(modules) is dict and 1 <= len(modules) <= 1024, "empty or oversized Webapp scope")
    for name, spec in modules.items():
        need(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", name)
             and type(spec) is dict and set(spec) == {"id", "routes", "api_endpoints"}
             and spec["id"] == name, "invalid Webapp module")
        for field in ("routes", "api_endpoints"):
            values = spec[field]
            need(type(values) is list and len(values) <= 1024 and all(
                type(v) is str and 1 <= len(v) <= 512 and not re.search(r"[\x00-\x1f\\]|//|\.\.", v)
                and (v.startswith("/") if field == "routes" else v.startswith("GET /api/v1/")
                     or v.startswith(("POST /api/v1/", "PUT /api/v1/"))) for v in values),
                "invalid Webapp path list")
    categories = "/api/v1/merchant/categories"
    transactions = "/api/v1/merchant/transaction-categories"
    allowed = {"pos-services-catalog": categories, "income-payout-categories": transactions}
    need(grant["seeded"] in ([], [transactions]), "invalid pre-existing dataset")
    need(type(grant["writes"]) is dict, "writes must be an explicit map")
    for name, item in grant["writes"].items():
        path = allowed.get(name)
        need(path and name in modules and item == {"path": path}
             and (path == categories or path in grant["seeded"])
             and all(verb + path + tail in modules[name]["api_endpoints"]
                     for verb, tail in (("GET ", ""), ("POST ", ""), ("PUT ", "/:id"))),
             "unsupported or incomplete QA data operation")


def validate(policy, actions, *, now=None):
    fields = {"approval", "start", "end", "views"}
    need(type(policy) is dict and fields <= policy.keys() <= fields | {"max_jobs", "dynamic"},
         "policy: expected approval, start, end, views and optional max_jobs or dynamic scope")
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
    if "dynamic" in policy:
        need(views == [] and actions == [], "remove fixed actions before enabling dynamic scope")
        check_dynamic(policy["dynamic"])
        options = []
    else:
        options = [{k: v for k, v in item.items() if k != "path"} for item in check_actions(actions)]
    need(len(approved) == len(options) and all(approved.count(o) == options.count(o) == 1 for o in options),
         "expected one unique view per planner action")
    # Match the actor's canonical digest, which rejects non-finite numbers.
    json.dumps([policy, actions], allow_nan=False)


