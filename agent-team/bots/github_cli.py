"""What the programs of the five bots do on GitHub. One request as JSON on stdin, one answer as JSON on stdout.

The client, the reading of a pull request and the five proofs of a deployment are those of GĐ3 in tg_triage, used as they
are. A request names its project, see `use`. New here: a request says how things should be and may be repeated. After an answer that got lost the next request
looks at GitHub first, so there is nothing to remember and nothing is made twice.
"""
import base64
import hashlib
import json
import re
import sys

from tg_triage import delivery_flow as flow
from tg_triage.code_redact import REDACTED, contains_secret, is_denied
from tg_triage.delivery_github import GitHub, GitHubError
from tg_triage.delivery_worker import Refused, Worker
from tg_triage.issue_format import _quote, redact, redact_public_ticket_text, sanitize

LABEL = "source:agent-team"


def use(project):
    """GĐ3 keeps the facts of its one project in constants. A process here serves one request, so they are set once, to the
    project of that request. Returns what the client needs."""
    flow.REPO = project["repo"]
    flow.NEW_TEST = re.compile(project["kiem_thu_moi"])
    flow.WORKFLOW_ID, flow.WORKFLOW_PATH, flow.JOB_NAME = project["workflow_id"], project["workflow"], project["job"]
    flow.STEP_DEPLOY, flow.STEP_SMOKE = project["buoc_dua_len"], project["buoc_kiem"]
    return dict(api="https://api.github.com/repos/" + flow.REPO, version_url=project["phien_ban"])


class Reader:
    """The part of the GĐ3 worker that only reads GitHub and needs nothing but the client."""
    _main_tree, _head_of_main, _same_run = Worker._main_tree, Worker._head_of_main, Worker._same_run
    _pull_facts, _evidence = Worker._pull_facts, Worker._evidence

    def __init__(self, github, workflow_blob=None):
        self.github, self.workflow_blob = github, workflow_blob

    def gates(self):
        return {"workflow_blob": self.workflow_blob}


def blob_sha(text):
    data = text.encode()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def branch_of(number):
    return f"feature/{number}_agent-team"  # one branch for each ticket, whatever happens to it (MM-11, MM-15)


def marked(kind, value):
    """A mark nobody sees and no message can imitate: the source is only in it as a digest."""
    return f"<!-- agent-team:{kind}:{hashlib.sha256(value.encode()).hexdigest()} -->"


def mark(number):
    return f"Agent-Team: #{number}"


def shas(files):
    return {path: item["sha"] for path, item in files.items()}


def exactly(github, number, files):
    """The pull request changes these files to this content, and nothing else."""
    listed = github.pages(f"/pulls/{number}/files")
    return {item["filename"]: item.get("sha") for item in listed} == {path: blob_sha(text) for path, text in files.items()}


def check_files(files, scope, at_main):
    if not flow.within(files, scope):
        raise Refused("scope")
    for path, text in files.items():
        known = at_main.get(path)
        if is_denied(path) or "\\" in path or any(not part or part.startswith(".") for part in path.split("/")):
            raise Refused("path")
        if known is None and not flow.NEW_TEST.fullmatch(path) or known and known["mode"] not in ("100644", "100755"):
            raise Refused("path")
        if contains_secret(text):
            raise Refused("secret")


def deliver(github, ask):
    """The branch of the ticket is main plus the accepted files, and one open pull request brings it to main."""
    number, files, read = ask["number"], ask["files"], Reader(github)
    pull = github.get(f"/pulls/{ask['pr']}") if ask.get("pr") else None
    if pull and pull.get("merged"):
        return {"status": "merged", "commit": pull["merge_commit_sha"]}
    main = read._head_of_main()
    tree, at_main = read._main_tree(main)
    check_files(files, ask["scope"], at_main)
    reviewed = shas(read._main_tree(ask["main"])[1])
    moved = sorted(path for path in files if shas(at_main).get(path) != reviewed.get(path))
    if moved:
        return {"status": "main_changed", "files": moved}
    branch = branch_of(number)
    try:
        head = github.get("/git/ref/heads/" + branch)["object"]["sha"]
    except GitHubError as error:
        if error.status != 404:
            raise
        head = None
    newest = bool(head) and github.get(f"/compare/{main}...{head}").get("behind_by") == 0
    wanted = {**shas(at_main), **{path: blob_sha(text) for path, text in files.items()}}
    if not newest or shas(read._main_tree(head)[1]) != wanted:
        if head and mark(number) not in github.get("/git/commits/" + head).get("message", "") and head != ask.get("over"):
            return {"status": "foreign", "head": head}
        entries = [{"path": path, "mode": at_main.get(path, {}).get("mode", "100644"), "type": "blob", "sha": github.post(
            "/git/blobs", {"content": base64.b64encode(text.encode()).decode(), "encoding": "base64"})["sha"]}
            for path, text in sorted(files.items())]
        commit = github.post("/git/commits", {
            "message": f"{branch}\n\n{flow.quoted(ask['title'])}\n\nRefs #{number}\n{mark(number)}",
            "tree": github.post("/git/trees", {"base_tree": tree, "tree": entries})["sha"],
            "parents": [main] if not head else [head] if newest else [head, main]})["sha"]
        # Never forced. GitHub refuses it when somebody else moved the branch meanwhile.
        if head:
            github.patch("/git/refs/heads/" + branch, {"sha": commit, "force": False})
        else:
            github.post("/git/refs", {"ref": "refs/heads/" + branch, "sha": commit})
        head = commit
    if pull is None:
        found = [item for item in github.pages(f"/pulls?state=open&base=main&head={flow.REPO.split('/')[0]}:{branch}")
                 if (item["head"].get("repo") or {}).get("full_name") == flow.REPO]
        pull = found[0] if found else None
    text = {"title": f"{branch}: {flow.quoted(ask['title'])}"[:200], "body": flow.pr_body(number, ask["report"])}
    if pull is None:
        pull = github.post("/pulls", {**text, "head": branch, "base": "main"})
    elif pull.get("state") != "open" or any(pull.get(name) != value for name, value in text.items()):
        github.patch(f"/pulls/{pull['number']}", {**text, "state": "open"})
    return {"status": "done", "pr": pull["number"], "head": head}


def look(github, ask):
    """What GitHub says about the pull request now, and after the merge about the deployment."""
    pull = github.get(f"/pulls/{ask['pr']}")
    if pull.get("number") != ask["pr"]:
        raise Refused("pr")
    head = pull["head"]["sha"]
    if pull.get("merged"):
        commit = pull["merge_commit_sha"]
        # The workflow that deployed must be the one that was there when the change was approved.
        pinned = github.get(f"/contents/{flow.WORKFLOW_PATH}?ref={ask['main']}").get("sha")
        proofs = Reader(github, pinned)._evidence(commit)[0]
        if proofs["version"] == "fail":  # a later merge may be live already, and it contains this one
            live = github.version()
            if live and github.get(f"/compare/{commit}...{live}").get("status") == "ahead":
                proofs["version"] = "pass"
        return {"status": "merged", "commit": commit, "head": head, "deployed": flow.proof_status(proofs), "proofs": proofs}
    if pull.get("state") != "open":
        return {"status": "closed", "head": head}
    reasons, run, _ = Reader(github)._pull_facts(pull)
    if pull.get("mergeable") is None:  # GitHub is still working it out
        reasons = ["mergeable_unknown" if reason == "not_mergeable" else reason for reason in reasons]
    elif pull.get("mergeable_state") == "unstable":
        reasons.append("other_check")  # one that GĐ3 does not know
    if not exactly(github, ask["pr"], ask["files"]):
        reasons.append("other_content")
    answer = {"status": "open", "head": head, "reasons": reasons, "conflict": pull.get("mergeable") is False
              and pull.get("mergeable_state") == "dirty"}
    if set(reasons) & flow.CI_FAILURES:
        job, step = flow.failed_step(github.pages(f"/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs", key="jobs"))
        answer.update(step=step or "", log=flow.log_excerpt(github.job_log(job["id"])) if job else "")
    return answer


def merge(github, ask):
    """Only what was just seen to be right: the same head, on the newest main, with every check passed."""
    seen = look(github, ask)
    if seen["status"] != "open" or seen["reasons"] or seen["head"] != ask["head"]:
        return seen
    github.put(f"/pulls/{ask['pr']}/merge", {"sha": ask["head"], "merge_method": "squash"})
    return look(github, ask)


# The way people write it in a chat, on top of what code_redact knows.
SPOKEN = re.compile(r"(?i)(?<!\w)((?:mật\s*khẩu|mat\s*khau|mk|pass(?:word|wd|code)?|pwd|pin|otp|token|secret|api[ _-]?key|khóa)"
                    r"\s*(?:(?:mới|của\s+\w+)\s*)?(?::|=|\blà\b|\bis\b)\s*)(\S+)")


def clean(text):
    return redact_public_ticket_text(SPOKEN.sub(lambda match: match[1] + REDACTED, text))


def issue(github, ask):
    """The issue for a group of messages. Its mark says which one, so asking again finds it instead of making another."""
    found = marked("tin", ask["source"])
    for item in github.get(f"/issues?state=all&labels={LABEL}&sort=created&direction=desc&per_page=100"):
        if found in (item.get("body") or "") and "pull_request" not in item:
            return {"status": "done", "number": item["number"]}
    title = redact(sanitize(clean(ask["title"]), inline=True, escape_html=False))[:200] or "Yêu cầu chưa có tiêu đề"
    quotes = [_quote(clean(text), 4000) for text in ask["messages"] if text.strip()]
    lines = ["### Nội dung người gửi", *(quotes or ["Chỉ có ảnh."]), *([f"Kèm {ask['pictures']} ảnh, xem trong Admin."] if ask.get("pictures") else []), found]
    made = github.post("/issues", {"title": title, "body": "\n\n".join(lines), "labels": [LABEL]})
    return {"status": "done", "number": made["number"]}


ASKS = {"deliver": deliver, "look": look, "merge": merge, "issue": issue}


def answer(ask, github=None):
    try:
        return ASKS[ask["op"]](github or GitHub(ask["token"], **use(ask["project"])), ask)
    except GitHubError as error:
        return {"status": "error", "code": f"github_{error.status}"}
    except Refused as error:
        return {"status": "refused", "code": error.code}
    except Exception as error:  # a broken answer of any kind: not known, so look again
        return {"status": "error", "code": type(error).__name__}


if __name__ == "__main__":
    json.dump(answer(json.load(sys.stdin)), sys.stdout)
