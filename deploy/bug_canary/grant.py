"""Compose /etc/tg-triage/bug-grant.json for the Bug canary.

The dict mirrors editor_live.validate() exactly (keys, types, limits). `policy_sha` is bug_actor.digest() of
the policy file, the same function the actors use to check every ticket. The actors also demand
ticket["approval"] == policy["approval"] and ticket["approval"] == grant["id"] (bug_live.py, bug_actor.checked),
so the grant id IS policy["approval"]: a random id would make every ticket fail. Run with the canary venv:
  /opt/agentfleet/tg-bug/.venv/bin/python deploy/bug_canary/grant.py --policy ... --out ...
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

from tg_triage.bug_actor import POLICY, digest
from tg_triage.gd2_transport import _pairs

REPO = "PersonalProjectJob/telegram-agent"
REPO_ID = 1411467012
ACTION_KEYS = {"action", "target_ref", "subject_ref", "control_ref", "path"}
REF = re.compile(r"[A-Za-z0-9_-]{1,64}")
HEX64 = re.compile(r"[0-9a-f]{64}")


class GrantError(ValueError):
    pass


def need(ok, message):
    if not ok:
        raise GrantError(message)


def load_json(path, limit=1 << 20):
    data = Path(path).read_bytes()
    need(len(data) <= limit, "file too large: " + str(path))
    try:
        return json.loads(data, object_pairs_hook=_pairs)
    except ValueError:
        raise GrantError("not valid JSON: " + str(path)) from None


def check_actions(actions):
    need(type(actions) is list and 1 <= len(actions) <= 32, "actions: 1..32 entries")
    for item in actions:
        need(type(item) is dict and set(item) == ACTION_KEYS, "actions: keys must be " + ",".join(sorted(ACTION_KEYS)))
        need(item["action"] in ("select_tab", "filter_local"), "actions: action must be select_tab or filter_local")
        need(all(type(item[k]) is str and REF.fullmatch(item[k]) for k in ("target_ref", "subject_ref", "control_ref")),
             "actions: refs must match [A-Za-z0-9_-]{1,64}")
        path = item["path"]  # Same rule as bug_planner: a repo-relative Git file path.
        need(type(path) is str and 0 < len(path) <= 512 and not re.search(r"[\\:\x00-\x1f]", path)
             and not {"", ".", ".."}.intersection(path.split("/")),
             "actions: path must be a repo-relative file path (no leading slash, empty, . or .. segment, backslash, colon)")
    return actions


def build(policy, *, chat, ops, sender, actor, pins, actions, documents, hours, now=None):
    need(type(hours) is int and 1 <= hours <= 24, "hours: integer 1..24")
    need(all(type(n) is int for n in (chat, ops, sender)) and chat < 0 and ops < 0 < sender and chat != ops,
         "chat and ops must be distinct negative ids, sender positive")
    need(type(actor) is str and re.fullmatch(r"[a-zA-Z0-9-]{1,39}", actor), "actor: GitHub login, 1..39 of [a-zA-Z0-9-]")
    need(set(pins) == {"issue", "append"} and all(type(v) is str and HEX64.fullmatch(v) for v in pins.values()),
         "pins: issue and append, each 64 lowercase hex")
    need(type(documents) is list and len(documents) <= 32, "documents: at most 32 entries")
    need(type(policy) is dict and {"approval", "start", "end", "views"} <= set(policy)
         and type(policy["approval"]) is str and re.fullmatch(r"[0-9a-f]{32}", policy["approval"]),
         "policy: needs approval (32 hex), start, end, views")
    start = int(time.time() if now is None else now)
    end = start + hours * 3600
    need(type(policy["start"]) is int and type(policy["end"]) is int
         and policy["start"] <= start and end <= policy["end"],
         "policy window must contain the grant window (bug_actor.checked rejects tickets outside it)")
    return dict(id=policy["approval"], start=start, end=end, chat=chat, ops=ops, sender=sender,
                repo=REPO, repo_id=REPO_ID, actor=actor.lower(), pins=dict(pins),
                actions=check_actions(actions), documents=documents, policy_sha=digest(policy))


def write_atomic(path, value):
    path = Path(path)
    payload = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
    need(len(payload) <= 32768, "grant larger than editor_live accepts (32768 bytes)")
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".grant-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(name, 0o644)
        os.replace(name, path)
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--policy", type=Path, default=POLICY)
    p.add_argument("--chat", type=int, required=True)
    p.add_argument("--ops", type=int, required=True)
    p.add_argument("--sender", type=int, required=True)
    p.add_argument("--actor", required=True, help="GitHub login of the writer account")
    p.add_argument("--pins-issue", required=True)
    p.add_argument("--pins-append", required=True)
    p.add_argument("--actions", type=Path, required=True, help="JSON list of action options")
    p.add_argument("--documents", type=Path)
    p.add_argument("--hours", type=int, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        value = build(load_json(args.policy), chat=args.chat, ops=args.ops, sender=args.sender, actor=args.actor,
                      pins={"issue": args.pins_issue, "append": args.pins_append},
                      actions=load_json(args.actions), documents=load_json(args.documents) if args.documents else [],
                      hours=args.hours)
        write_atomic(args.out, value)
    except (GrantError, OSError) as error:
        print("FAIL: " + str(error), file=sys.stderr)
        return 2
    print(value["id"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
