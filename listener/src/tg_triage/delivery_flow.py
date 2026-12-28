"""GĐ3 state machine and gate conditions. Pure functions: no I/O, no clock."""
import re

from .code_redact import contains_secret, is_denied

RID = 1498903305
REPO = "PersonalProjectJob/microbig"
GROUP = -1005964032909
# GitHub account the Agent opens Microbig tickets with; same value as review.ACTOR.
ACTOR = 265256106
WORKFLOW_ID = 460593277
WORKFLOW_PATH = ".github/workflows/prototype.yml"
JOB_NAME = "Verify prototype"
STEP_DEPLOY = "Deploy the tested site and protected Admin to Pages"
STEP_SMOKE = "Verify deployed commit, public routes, media and Admin authentication"
VERSION_URL = "https://microbig-prototype.pages.dev/prototype-version.txt"
SHA1 = re.compile("[0-9a-f]{40}")
SHA256 = re.compile("[0-9a-f]{64}")
PLACEHOLDER = "{mô tả}"
TEXT_LIMIT = 400
MIDDLE_LIMIT = 200
CANCEL_STATES = ("cancelling", "cancelled")
REPLY_ACTIONS = frozenset(("edit_draft", "approve_send", "verify_source", "self_replied", "skip"))
FINAL_STATES = frozenset(("replied", "self_replied", "skipped", "rejected", *CANCEL_STATES))
PROOFS = ("on_main", "run", "job", "pages_smoke", "version")

# Product 5.4: one primary action plus the secondary ones, per displayed state.
ACTIONS = {
    "tracking": ("execute", "stop_ticket"),
    "patch_pending": ("approve_patch", "rework", "reject_patch"),
    "pr_pending": ("create_pr", "link_pr", "edit_draft"),
    "pr_creating": (),
    "pr_unknown": ("recheck", "reconcile", "link_pr", "edit_draft"),
    "ci_wait": ("recheck", "stop_ticket", "link_pr", "edit_draft"),
    "pr_blocked": ("recheck", "rework", "reconcile", "stop_ticket", "link_pr", "edit_draft"),
    "approval_void": ("approve_head", "rework", "link_pr", "edit_draft"),
    "merge_wait": ("merge", "stop_ticket", "link_pr", "edit_draft"),
    "merge_queued": ("stop_ticket", "link_pr", "edit_draft"),
    "merging": ("recheck", "reconcile", "edit_draft"),
    "merge_unknown": ("recheck", "reconcile", "edit_draft"),
    "merge_hold": ("recheck", "stop_ticket", "edit_draft"),
    "deploy_wait": ("recheck", "stop_ticket", "link_pr", "edit_draft"),
    "deploy_unverified": ("recheck", "reconcile"),
    "content_wait": ("link_pr", "stop_ticket", "edit_draft"),
    "reply_wait": ("approve_send", "edit_draft", "skip", "self_replied", "stop_ticket", "link_pr"),
    "reply_queued": ("edit_draft", "stop_ticket"),
    "reply_held": ("verify_source", "self_replied", "skip"),
    "reply_unknown": ("reconcile",),
    "reply_hold_final": ("self_replied", "skip"),
    "replied": (),
    "self_replied": (),
    "skipped": (),
    "rejected": (),
}
# Product 5.3: with GĐ3 off or stopped only reading and reconciliation remain.
PASSIVE_ACTIONS = frozenset(("recheck", "reconcile"))


def cancel_reason(ticket):
    """A partial merge counts even when another PR has brought the ticket back to CI."""
    state = ticket["state"]
    if state in FINAL_STATES:
        return "finished"
    if ticket.get("release") or any(pr.get("merge_sha") or pr["state"] == "merged" for pr in ticket.get("pr", ())):
        return "merged"
    if state in ("deploy_wait", "deploy_unverified", "content_wait", "reply_wait", "reply_held", "reply_hold_final"):
        return "merged"
    if ticket.get("ops") or state not in ("tracking", "patch_pending", "pr_pending", "ci_wait", "pr_blocked",
                                          "approval_void", "merge_wait", "merge_queued", "merge_hold"):
        return "outcome_pending"
    return None


def actions(state, *, enabled, stopped, paused=False, needs_description=False):
    if state in CANCEL_STATES:
        return []
    if paused:
        result = ("resume_ticket",)
    else:
        result = ACTIONS.get(state, ())
    if not enabled or stopped:
        return [a for a in result if a in PASSIVE_ACTIONS]
    return [a for a in result if not (a == "approve_send" and needs_description)]


def step(state, report_state=""):
    """Product 5.4: GĐ1, GĐ2, proposal, patch, PR and CI, deploy, reply."""
    if state == "tracking":
        if report_state in ("waiting-gd2", "gd2-unclear"):
            return 2
        if report_state in ("executing", "stale", "execution-failed", "review-ready"):
            return 4
        return 3
    if state in ("patch_pending",):
        return 4
    if state in ("pr_pending", "pr_creating", "pr_unknown", "ci_wait", "pr_blocked", "approval_void",
                 "merge_wait", "merge_queued", "merging", "merge_unknown", "merge_hold"):
        return 5
    if state in ("deploy_wait", "deploy_unverified"):
        return 6
    return 7


# --- draft text ----------------------------------------------------------------

def split_frame(frame):
    head, separator, tail = frame.partition(PLACEHOLDER)
    if not separator or PLACEHOLDER in tail or not head.strip() or not tail.strip():
        raise ValueError("invalid frame")
    return head, tail


def description(frame, text):
    """The Owner-written part, or None when the text no longer follows the frame."""
    head, tail = split_frame(frame)
    if (not isinstance(text, str) or len(text) > TEXT_LIMIT or len(text) < len(head) + len(tail)
            or not text.startswith(head) or not text.endswith(tail)):
        return None
    return text[len(head):len(text) - len(tail)]


def needs_description(frame, text):
    return description(frame, text) in (None, PLACEHOLDER)


def check_text(frame, text):
    """Return None for an acceptable reply, otherwise why it is refused."""
    middle = description(frame, text)
    if middle is None:
        return "frame"
    if middle == PLACEHOLDER:
        return None
    if not middle.strip() or middle != middle.strip() or len(middle) > MIDDLE_LIMIT:
        return "empty_or_long"
    if re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069{}<>]", middle):
        return "characters"
    if re.search(r"(?i)https?:|www\.|@|\b[\w-]+\.(?:com|vn|net|org|io|dev|app|me)\b", middle):
        return "link_or_address"
    if re.search(r"[\\/]|\.\.|\b[\w-]+\.(?:tsx?|jsx?|py|css|html|json|sql|md)\b", middle):
        return "path"
    if contains_secret(middle) or re.search(r"[A-Za-z0-9_-]{24,}|\b[0-9a-f]{7,}\b", middle):
        return "token"
    return None


# --- pull request and CI --------------------------------------------------------

def changes_requested(reviews):
    """Latest verdict per reviewer; a later comment never clears a change request."""
    latest = {}
    for review in sorted(reviews, key=lambda r: r["id"]):
        if review.get("state") in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[(review.get("user") or {}).get("id")] = review["state"]
    return "CHANGES_REQUESTED" in latest.values()


def select_run(runs, pr):
    """The newest pull_request run bound to exactly this PR, head and base."""
    head = pr["head"]
    matching = [run for run in runs
                if run.get("event") == "pull_request" and run.get("path") == WORKFLOW_PATH
                and run.get("workflow_id") == WORKFLOW_ID
                and run.get("head_sha") == head["sha"] and run.get("head_branch") == head["ref"]
                and (run.get("head_repository") or {}).get("full_name") == REPO
                and any(p.get("number") == pr["number"] and (p.get("base") or {}).get("ref") == "main"
                        for p in run.get("pull_requests") or [])]
    return max(matching, key=lambda run: run.get("run_number", 0), default=None)


def pr_reasons(pr, expected_head=None):
    reasons = []
    if pr.get("state") != "open":
        reasons.append("pr_closed")
    if (pr.get("base") or {}).get("ref") != "main":
        reasons.append("wrong_base")
    if ((pr.get("head") or {}).get("repo") or {}).get("full_name") != REPO:
        reasons.append("fork")
    if expected_head and pr["head"]["sha"] != expected_head:
        reasons.append("head_changed")
    if pr.get("draft"):
        reasons.append("draft")
    if pr.get("mergeable") is not True or pr.get("mergeable_state") in ("dirty", "blocked", "draft", "unknown"):
        reasons.append("not_mergeable")
    return reasons


# What the Agent may try to repair by itself. Everything else on a pull request is the Owner's.
CI_FAILURES = frozenset(("ci_failed", "job_failed"))
LOG_LIMIT = 8000


def failed_step(jobs):
    """The first job that failed and the name of its failing step."""
    for job in jobs or []:
        if job.get("status") == "completed" and job.get("conclusion") not in ("success", "skipped", "neutral"):
            step = next((s.get("name") for s in job.get("steps") or [] if s.get("conclusion") == "failure"), None)
            return job, step or job.get("name")
    return None, None


def log_excerpt(text):
    """The lines leading to the first error of a job log, without timestamps, colours or control characters."""
    lines = [re.sub(r"\x1b\[[0-9;]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "",
                    re.sub(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ", "", line)) for line in text.splitlines()]
    end = next((i for i, line in enumerate(lines) if line.startswith("##[error]")), len(lines) - 1)
    return "\n".join(lines[max(0, end - 160):end + 1])[-LOG_LIMIT:]


def ci_reasons(run, jobs):
    """jobs: the jobs of the run's current attempt, or None when unread."""
    if run is None:
        return ["ci_missing"]
    if run.get("status") != "completed":
        return ["ci_running"]
    if run.get("conclusion") != "success":
        return ["ci_failed"]
    job = [j for j in jobs or [] if j.get("name") == JOB_NAME]
    if len(job) != 1 or job[0].get("conclusion") != "success" or job[0].get("status") != "completed":
        return ["job_failed"]
    return []


# --- deployment -----------------------------------------------------------------

def select_push_run(runs, sha):
    matching = [run for run in runs
                if run.get("event") == "push" and run.get("path") == WORKFLOW_PATH
                and run.get("head_branch") == "main" and run.get("head_sha") == sha
                and run.get("workflow_id") == WORKFLOW_ID]
    return max(matching, key=lambda run: run.get("run_number", 0), default=None)


def proofs(sha, *, compare_status, run, jobs, version, workflow_matches):
    """The five deployment proofs for one merge commit: pass, fail or wait."""
    result = dict.fromkeys(PROOFS, "wait")
    result["on_main"] = ("pass" if compare_status in ("identical", "ahead")
                         else "wait" if compare_status is None else "fail")
    done = run is not None and run.get("status") == "completed"
    if done:
        result["run"] = "pass" if run.get("conclusion") == "success" else "fail"
    job = [j for j in jobs or [] if j.get("name") == JOB_NAME]
    if len(job) == 1 and job[0].get("status") == "completed":
        result["job"] = "pass" if job[0].get("conclusion") == "success" else "fail"
        steps = {s.get("name"): s.get("conclusion") for s in job[0].get("steps") or []}
        result["pages_smoke"] = ("pass" if steps.get(STEP_DEPLOY) == steps.get(STEP_SMOKE) == "success"
                                 else "fail")
    elif done:
        result["job"] = result["pages_smoke"] = "fail"
    if workflow_matches is False:
        result["pages_smoke"] = "fail"
    elif workflow_matches is None:
        result["pages_smoke"] = "wait" if result["pages_smoke"] == "pass" else result["pages_smoke"]
    if version == sha:
        result["version"] = "pass"
    elif version is not None and done:
        result["version"] = "fail"
    return result


def proof_status(values):
    if all(v == "pass" for v in values.values()):
        return "verified"
    if any(v == "fail" for v in values.values()):
        return "unverified"
    return "waiting"


# --- what the Agent delivers ------------------------------------------------------

NEW_TEST = re.compile(r"tests-unit/[A-Za-z0-9_.-]{1,80}\.test\.mjs")
ASSET = re.compile(r"https://github\.com/user-attachments/assets/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def file_summary(source, paths):
    """Exact relative names for the board. Never shorten a path into a different one."""
    items = []
    for repo, path in paths:
        if (not isinstance(path, str) or not path.strip() or len(path) > 250 or is_denied(path)
                or len(path.encode()) > 250 or contains_secret(path)):
            continue
        item = dict(repo=repo, path=path)
        if item not in items:
            items.append(item)
            if len(items) == 12:
                break
    return dict(source=source, paths=items) if items else None


def within(changed, scope):
    """Files the Owner approved, plus test files. That such a test is new is checked against main."""
    return bool(set(changed) & set(scope)) and all(p in scope or NEW_TEST.fullmatch(p) for p in changed)


def quoted(text):
    """Agent text for GitHub: it mentions nobody, closes nothing and brings no markup of its own."""
    text = re.sub(r"[<>`]", "", " ".join(str(text).split()))
    text = re.sub(r"!?\[|\]\(", " ", text)
    return re.sub(r"(?i)https?://\S+", "", re.sub(r"([@#])(?=\w)", "\\1\u200b", text)).strip()


def pr_body(number, report):
    lines = [f"Refs #{number}", ""]
    agent = report.get("agent")
    if agent:
        for title, key in (("Nguyên nhân", "cause"), ("Đã sửa", "change")):
            if quoted(agent[key]):
                lines += [f"### {title}", quoted(agent[key]), ""]
        if len(agent["images"]) == 2:
            lines += ["### Trước và sau", "| Trước khi sửa | Sau khi sửa |", "|---|---|",
                      f"| ![Trước]({agent['images']['before.png']}) | ![Sau]({agent['images']['after.png']}) |", ""]
        else:
            lines += ["### Trước và sau", "Ảnh xem trên Admin.", ""]
        lines += ["### Đã kiểm tra", *[f"- {'✅' if c['ok'] else '❌'} {quoted(c['name'])} ({c['seconds']} giây)"
                                      for c in agent["checks"]], ""]
    return "\n".join(lines + ["Tệp thay đổi:", *[f"- `{p}`" for p in report["changed"]], "",
                              f"Patch SHA256: {report['patch_sha']}"])


# --- shared pull requests --------------------------------------------------------

def linkable(pr_files, scope):
    return bool(set(pr_files) & set(scope))


def uncovered(pr_files, scopes):
    covered = set().union(*scopes) if scopes else set()
    return sorted(set(pr_files) - covered)
