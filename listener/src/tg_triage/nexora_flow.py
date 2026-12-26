"""Nexora decisions shared by Admin and the worker. No network or storage."""
from .delivery_flow import SHA1, SHA256
from .delivery_profiles import MICROBIG, NEXORA, TARGETS, Profile
from .delivery_worker import POLICY_ACTIONS, valid_payload

MERGES = ("merge", "approve_external")
CELL_KEYS = ("repo", "target", "pr", "head_sha", "base_sha", "tree_sha", "staging_release_id")
COMMANDS = (*POLICY_ACTIONS, "execute", "stop_ticket", "resume_ticket", "edit_draft", "approve_send", "recheck")
CELL_STATES = ("draft", "merge_wait", "merging", "external_wait", "merged", "deploy_wait",
               "verified", "deploy_unverified", "merge_unknown", "approval_void")


def positive(n):
    return type(n) is int and 0 < n < 2**63


def validate_command(profile, action, ticket, payload):
    """Syntax only. Both consumers must also match the current view and authority."""
    project = profile.project if isinstance(profile, Profile) else profile
    if (not isinstance(action, str) or not isinstance(payload, dict)
            or not (ticket is None if action in POLICY_ACTIONS else positive(ticket))):
        return False
    if project == MICROBIG:
        return valid_payload(action, payload)
    if project != NEXORA:
        return False
    if action in MERGES:
        if set(payload) != set(CELL_KEYS):
            return False
        release = payload["staging_release_id"]
        return (payload["repo"] in ("be", "fe") and positive(payload["pr"])
                and payload["target"] in TARGETS
                and all(isinstance(payload[k], str) and SHA1.fullmatch(payload[k])
                        for k in ("head_sha", "base_sha", "tree_sha"))
                and (release is None if payload["target"] == "staging"
                     else isinstance(release, str) and bool(SHA256.fullmatch(release))))
    if action == "confirm_live":
        return (set(payload) == {"env", "release_id"} and payload["env"] in TARGETS
                and isinstance(payload["release_id"], str) and bool(SHA256.fullmatch(payload["release_id"])))
    return (action in COMMANDS and valid_payload(action, payload)
            and (action != "set_policy" or payload["key"] in ("enabled", "auto_send")))


def next_step(repos, states, live):
    """Missing drafts, including the second target, block even the first approval."""
    order = [(r, t) for t in TARGETS for r in ("be", "fe") if r in repos]
    if not order or set(order) != set(states) or any(s not in CELL_STATES for s in states.values()):
        return None
    for target in TARGETS:
        for cell in order:
            if cell[1] == target and states[cell] != "verified":
                return cell
        if live.get(target) != "fixed":
            return "live", target
    return "reply", "master"


def cell_actions(state, can_merge):
    if state != "merge_wait":
        return []
    return ["approve_external", "merge"] if can_merge is True else ["approve_external"]
