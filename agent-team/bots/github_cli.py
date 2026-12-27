"""What the programs of the five bots do on GitHub. One request as JSON on stdin, one answer as JSON on stdout.

The client, the reading of a pull request and the five proofs of a deployment are those of GĐ3 in tg_triage, used as they
are. A request names its project, see `use`. New here: a request says how things should be and may be repeated. After an answer that got lost the next request
looks at GitHub first, so there is nothing to remember and nothing is made twice.
"""
import base64
from contextlib import closing
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading

from tg_triage import delivery_flow as flow
from tg_triage.code_redact import REDACTED, contains_secret, is_denied
from tg_triage.delivery_github import GitHub, GitHubError
from tg_triage.delivery_worker import Refused, Worker
from tg_triage.issue_format import _quote, redact, redact_public_ticket_text, sanitize

LABEL = "source:agent-team"


class Stale(Exception):
    """The Owner stopped this operation or the queue moved on while GitHub was being read."""


def may_write(ask):
    # One read-only snapshot per write. Never hold a database transaction across a network request.
    guard = ask["guard"]
    with closing(sqlite3.connect(Path(guard["file"]).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if ask["op"] == "issue":
            channel, group = ask["source"].rsplit("/", 1)
            return db.execute("""
                SELECT 1 FROM kenh k JOIN tin_den t ON k.ma = t.kenh
                WHERE k.ma = ? AND k.du_an = ? AND k.bat = 1 AND t.nhom = ? AND t.trang_thai = 'tao'
                AND NOT EXISTS (SELECT 1 FROM tam_dung WHERE bot IN ('listener', 'tat-ca'))
            """, (channel, guard["project"], group)).fetchone()
        state = guard["state"]
        if state == "dang-giao" and ask["op"] != "deliver" or ask["op"] == "merge" and not guard["authorized"]:
            return False
        return db.execute("""
            SELECT 1 FROM ticket WHERE id = ? AND du_an = ? AND so = ? AND trang_thai = ? AND vao = ? AND luot = ?
            AND duyet = 1 AND uy_quyen = ? AND pr IS ?
            AND (trang_thai = 'cho-merge' OR (trang_thai = 'dang-giao' AND nguoi_giu IS NOT NULL))
            AND NOT EXISTS (SELECT 1 FROM tam_dung WHERE bot IN ('giao', 'tat-ca'))
        """, (guard["id"], guard["project"], ask["number"], state, guard["vao"], guard["luot"],
              guard["authorized"], ask.get("pr"))).fetchone()


class CheckedGitHub:
    """One command can write several times, including a PATCH during 'look'."""
    def __init__(self, client, ask):
        self.client, self.ask = client, ask

    def __getattr__(self, name):
        method = getattr(self.client, name)
        if name not in ("post", "patch", "put"):
            return method

        def write(path, body):
            if not may_write(self.ask):
                raise Stale
            return method(path, body)
        return write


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


def contents(tree):
    # A blob hash alone does not say whether the file is executable.
    return {path: (item["sha"], item["mode"]) for path, item in tree.items()}


def accepted(base, files):
    return {path: (blob_sha(text), base.get(path, {}).get("mode", "100644")) for path, text in files.items()}


def changed_on_main(read, ask, main, base):
    if main == ask["main"]:
        return []
    reviewed = contents(read._main_tree(ask["main"])[1])
    current = contents(base)
    return sorted(path for path in ask["files"] if current.get(path) != reviewed.get(path))


def exactly(github, number, files):
    """The pull request changes these files to this content, and nothing else."""
    listed = github.pages(f"/pulls/{number}/files")
    if any(item.get("previous_filename") or item.get("status") in ("removed", "renamed") for item in listed):
        return False
    return {item["filename"]: item.get("sha") for item in listed} == {path: blob_sha(text) for path, text in files.items()}


def merged_exactly(github, pull, files):
    """A manual merge can change both the PR and the result of resolving a conflict on main."""
    if not exactly(github, pull["number"], files):
        return False
    commit = pull["merge_commit_sha"]
    parents = github.get("/git/commits/" + commit)["parents"]
    if not parents or len(parents) > 2 or len(parents) == 2 and parents[1]["sha"] != pull["head"]["sha"]:
        return False
    # Only the changes relative to the first parent belong to this merge. Other work on main stays as it was.
    read = Reader(github)
    before = read._main_tree(parents[0]["sha"])[1]
    after = read._main_tree(commit)[1]
    return contents(after) == {**contents(before), **accepted(before, files)}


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


def public_notes(notes):
    # A stricter filter or a note in an older ticket must not prevent delivery forever.
    safe = [line for line in notes if not contains_secret(line)]
    public = [text for line in safe if (text := flow.quoted(public_text(line, 600)))]
    if len(public) > 30:
        public = public[:30] + [f"Còn {len(public) - 30} lưu ý, xem trong Admin."]
    if len(safe) != len(notes):
        public.append("Có lưu ý đã bị ẩn vì có thể chứa khóa hoặc token.")
    return "### Lưu ý\n" + "\n".join("- " + text for text in public) if public else ""


def section(body, kind, text):
    """Only replace an intact block we wrote. Even edits inside the markers belong to the reviewer."""
    end = f"<!-- /agent-team:{kind} -->"
    block = f"{marked(kind, text)}\n\n{text}\n\n{end}" if text else ""
    pattern = rf"(<!-- agent-team:{kind}:[0-9a-f]{{64}} -->)\r?\n\r?\n(.*?)\r?\n\r?\n{end}"
    for match in re.finditer(pattern, body, re.S):
        old = match[2].replace("\r\n", "\n")
        if match[1] == marked(kind, old):
            return body if old == text else body[:match.start()] + block + body[match.end():]
    if not text:
        return body
    # Legacy PRs have no markers. Adopt only an exact report or the known prefix of our notes after the patch hash.
    if kind == "report" and text in body:
        return body.replace(text, block, 1)
    if kind == "notes":
        legacy = re.search(r"Patch SHA256: [0-9a-f]{64}\n\n(### Lưu ý(?:\n- [^\n]*)+)", body)
        if legacy and (legacy[1] == text or text.startswith(legacy[1] + "\n")):
            return body[:legacy.start(1)] + block + body[legacy.end(1):]
    return body + ("\n\n" if body else "") + block


def ours(github, number):
    """Every pull request of the branch of a ticket, the newest first."""
    return [item for item in github.pages(f"/pulls?state=all&base=main&head={flow.REPO.split('/')[0]}:{branch_of(number)}")
            if (item["head"].get("repo") or {}).get("full_name") == flow.REPO]


def deliver(github, ask):
    """The branch of the ticket is main plus the accepted files, and one open pull request brings it to main."""
    number, files, read = ask["number"], ask["files"], Reader(github)
    report = dict(ask["report"])
    notes = report.pop("luu_y", [])
    if agent := report.get("agent"):
        report["agent"] = {**agent, "cause": public_text(agent["cause"]), "change": public_text(agent["change"]),
                           "checks": [{**check, "name": public_text(check["name"], 200)} for check in agent["checks"]]}
    body, title = flow.pr_body(number, report), flow.quoted(public_text(ask["title"], 200))
    pull = github.get(f"/pulls/{ask['pr']}") if ask.get("pr") else None
    if pull and pull.get("merged"):
        return {"status": "merged", "commit": pull["merge_commit_sha"]}
    if pull is None and "known" in ask:
        # Opened by us, merged by hand before we heard its number. It is the pull request of this fix, and may be going online.
        lost = next((item for item in ours(github, number) if (item.get("merged_at") or item.get("merged")) and item["number"] not in ask["known"]), None)
        if lost:
            return {"status": "done", "pr": lost["number"], "head": lost["head"]["sha"]}
    main = read._head_of_main()
    tree, at_main = read._main_tree(main)
    moved = changed_on_main(read, ask, main, at_main)
    if moved:
        return {"status": "main_changed", "files": moved}
    check_files(files, ask["scope"], at_main)
    branch = branch_of(number)
    try:
        head = github.get("/git/ref/heads/" + branch)["object"]["sha"]
    except GitHubError as error:
        if error.status != 404:
            raise
        head = None
    newest = bool(head) and github.get(f"/compare/{main}...{head}").get("behind_by") == 0
    wanted = {**contents(at_main), **accepted(at_main, files)}
    if not newest or contents(read._main_tree(head)[1]) != wanted:
        if head and mark(number) not in github.get("/git/commits/" + head).get("message", "").splitlines() and head != ask.get("over"):
            return {"status": "foreign", "head": head}
        entries = [{"path": path, "mode": at_main.get(path, {}).get("mode", "100644"), "type": "blob", "sha": github.post(
            "/git/blobs", {"content": base64.b64encode(text.encode()).decode(), "encoding": "base64"})["sha"]}
            for path, text in sorted(files.items())]
        commit = github.post("/git/commits", {
            "message": f"{branch}\n\n{title}\n\nRefs #{number}\n{mark(number)}",
            "tree": github.post("/git/trees", {"base_tree": tree, "tree": entries})["sha"],
            "parents": [main] if not head else [head] if newest else [head, main]})["sha"]
        # Never forced. GitHub refuses it when somebody else moved the branch meanwhile.
        if head:
            github.patch("/git/refs/heads/" + branch, {"sha": commit, "force": False})
        else:
            github.post("/git/refs", {"ref": "refs/heads/" + branch, "sha": commit})
        head = commit
    if pull is None:
        # Closed ones too: the answer to our own request may have got lost before somebody closed it. A merged one is over.
        found = [item for item in ours(github, number) if not (item.get("merged_at") or item.get("merged"))]
        pull = next((item for item in found if item.get("state") == "open"), found[0] if found else None)
    if pull:
        # Refresh after the branch writes: a reviewer may have edited the PR in the meantime.
        pull = github.get(f"/pulls/{pull['number']}")
        if pull.get("merged"):
            return {"status": "merged", "commit": pull["merge_commit_sha"]}
    original = (pull or {}).get("body") or ""
    updated = section(section(original, "notes", public_notes(notes)), "report", body) if original else section(
        section("", "report", body), "notes", public_notes(notes))
    if pull is None:
        pull = github.post("/pulls", {"title": f"{branch}: {title}"[:200], "body": updated, "head": branch, "base": "main"})
    else:
        changes = {"body": updated} if updated != original else {}
        if pull.get("state") != "open":
            changes["state"] = "open"
        if changes:
            github.patch(f"/pulls/{pull['number']}", changes)
    return {"status": "done", "pr": pull["number"], "head": head}


def deployment(github, commit, pinned):
    """The proofs that a commit of main is live. `pinned`: the workflow that has to have deployed it."""
    proofs, run = Reader(github, pinned)._evidence(commit)
    if proofs["version"] == "fail" and contained(github, commit) == "ahead":  # a later merge may be live already
        proofs["version"] = "pass"
    return {"deployed": flow.proof_status(proofs), "proofs": proofs}, run


def contained(github, commit):
    """How the version at the site goes on from this commit: "ahead" and "identical" contain it."""
    live = github.version()
    return live and github.get(f"/compare/{commit}...{live}").get("status")


def landing(github, ask):
    """Is a pull request, whatever became of its ticket, on its way online? Only reads."""
    pull = github.get(f"/pulls/{ask['pr']}")
    if pull.get("number") != ask["pr"]:
        raise Refused("pr")
    if not pull.get("merged"):
        return {"status": "open" if pull.get("state") == "open" else "closed"}
    commit = pull["merge_commit_sha"]
    found, run = deployment(github, commit, github.get(f"/contents/{flow.WORKFLOW_PATH}?ref={commit}").get("sha"))
    # Its own run failed, or GitHub does not list it any more. When the site has gone on from it, nothing of it is on its way.
    if found["deployed"] != "verified" and (run is None or run.get("status") == "completed"):
        if contained(github, commit) in (("ahead", "identical") if run is None else ("ahead",)):
            found["deployed"] = "verified"
    return {"status": "merged", "commit": commit, **found}


def look(github, ask):
    """What GitHub says about the pull request now, and after the merge about the deployment."""
    pull = github.get(f"/pulls/{ask['pr']}")
    if pull.get("number") != ask["pr"]:
        raise Refused("pr")
    head = pull["head"]["sha"]
    if pull.get("merged"):
        commit = pull["merge_commit_sha"]
        if not merged_exactly(github, pull, ask["files"]):
            return {"status": "merged", "commit": commit, "head": head, "deployed": "unverified",
                    "reasons": ["other_content"], "proofs": {"content": "fail"}}
        # The workflow that deployed must be the one that was there when the change was approved.
        pinned = github.get(f"/contents/{flow.WORKFLOW_PATH}?ref={ask['main']}").get("sha")
        return {"status": "merged", "commit": commit, "head": head, **deployment(github, commit, pinned)[0]}
    if pull.get("state") != "open":
        return {"status": "closed", "head": head}
    read = Reader(github)
    reasons, run, main = read._pull_facts(pull)
    if main:
        base = read._main_tree(main)[1]
        moved = changed_on_main(read, ask, main, base)
        if moved:
            return {"status": "main_changed", "files": moved, "reasons": ["main_changed"], "head": head}
    if pull.get("mergeable") is None:  # GitHub is still working it out
        reasons = ["mergeable_unknown" if reason == "not_mergeable" else reason for reason in reasons]
    elif pull.get("mergeable_state") == "unstable":
        reasons.append("other_check")  # one that GĐ3 does not know
    matches = exactly(github, ask["pr"], ask["files"])
    if main and matches:
        actual = contents(read._main_tree(head)[1])
        matches = all(actual.get(path) == state for path, state in accepted(base, ask["files"]).items())
    if not matches:
        reasons.append("other_content")
    elif notes := public_notes(ask["report"].get("luu_y", [])):
        # Only replace our list. Preserve the checks recorded at delivery and any edits by the reviewer.
        body = pull.get("body") or ""
        updated = section(body, "notes", notes)
        if updated != body:
            latest = github.get(f"/pulls/{ask['pr']}")
            body = latest.get("body") or ""
            updated = section(body, "notes", notes)
            if latest.get("state") == "open" and updated != body:
                github.patch(f"/pulls/{ask['pr']}", {"body": updated})
    answer = {"status": "open", "head": head, "main": main, "reasons": reasons, "conflict": pull.get("mergeable") is False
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
    # GitHub pins only the PR head in the merge request. Do not use a stale comparison after reading files and CI.
    if Reader(github)._head_of_main() != seen["main"]:
        return look(github, ask)
    github.put(f"/pulls/{ask['pr']}/merge", {"sha": ask["head"], "merge_method": "squash"})
    return look(github, ask)


# The way people write it in a chat, on top of what code_redact knows.
CODE = r"mật\s*khẩu|mat\s*khau|mk|pass(?:word|wd|code)?|pwd|otp|mã\s+(?:xác\s+(?:thực|minh|nhận)|đăng\s+nhập|kích\s+hoạt|bảo\s+mật)"
KEY = r"pin|token|secret|api[ _-]?key|khóa"
WHOSE = r"(?:\s+(?:mới|cũ|hiện\s+tại|tạm|tài\s+khoản|đăng\s+nhập|admin|wifi|của\s+\w+|này))*"
IS = r"(?:\s*[:=]|\s+(?:là|is)(?!\w))\s*"
# What does not look like a word: digits, also in groups, a digit or a sign in it, or a capital in the middle.
ODD = r"(?:\d(?:[ .-]?\d){3,}(?!\w)|(?=\S*(?:\d|[a-z][A-Z]|[@#$%^&*_]|\w!\w))\S{3,}[^\s.,;:!?])"
SAID = (
    re.compile(rf"(?i)(?<!\w)((?:(?:{CODE}){WHOSE}{IS}|(?:{KEY}){WHOSE}\s*[:=]\s*))\S+[^\n,;]*"),  # it may have spaces in it
    re.compile(rf"(?<!\w)((?i:{CODE})[^\n,;:.!?]{{0,60}}?(?i:{IS})){ODD}"),  # other words before "is"
    re.compile(rf"(?<!\w)((?i:{KEY})(?i:{WHOSE}{IS})){ODD}"),  # "khóa" is also what happens to an account
    re.compile(rf"(?<!\w)((?i:{CODE})(?i:{WHOSE})\s+){ODD}"),
    re.compile(rf"(?<![\w])(){ODD}(?=\s+(?i:là|is)\s+(?i:mã\s+)?(?i:{CODE})(?!\w))"),
)
SIGNED_IN = re.compile(r"(?i)(?<![\w+.-])(?:[a-z][\w+.-]*:)?//[^\s/]*@\S*|(?<!\S)\S*%40[^\s/]*:\S*@\S*")  # a name and a password in a link
MAIL_IN_LINK = re.compile(r"(?<![\w.+-])[\w.+-]+%40[\w.-]+\w")
LINK = re.compile(r"""(?:="[^"\n]*"|='[^'\n]*'|=“[^”\n]*”|\S)+""")  # up to the next space that is not inside a quoted value


def without_parameters(match):
    # Bare hosts and relative paths are common in chat. A sentence ending in "?" is not a URL.
    value = match[0]
    base, marker, rest = re.split(r"([?#])", value, maxsplit=1) if "?" in value or "#" in value else (value, "", "")
    if not base and re.fullmatch(r"[\d/#.,;:!)\]]+", rest):  # "#119/120" are two numbers
        return value
    if not rest or not ("/" in base or "." in base or re.search(r"[=&%/]", rest)):
        return value
    return base + rest[len(rest.rstrip(".,;:!)]}>\"'`")):]


def clean(text):
    text = LINK.sub(without_parameters, SIGNED_IN.sub("[liên kết đã ẩn]", text))
    for said in SAID:
        text = said.sub(lambda match: match[1] + REDACTED, text)
    # Whole links first: words put into one would cut it in two, and nobody would look at the rest of it.
    text = redact(MAIL_IN_LINK.sub("[email đã ẩn]", redact_public_ticket_text(text)))
    text = re.sub(r"(?i)(?<!\w)ftp://\S+", "[liên kết đã ẩn]", text)
    return re.sub(r"(?i)(?<!\w)www(?=\.)", lambda match: match[0] + "\u200b", text)


def public_text(text, limit=4000):
    """What an Agent or a person wrote, for a pull request that everybody may read. A line that may hold a key is left out."""
    lines = ["[đã ẩn]" if contains_secret(line) else clean(line) for line in str(text).splitlines()]
    return "\n".join(lines)[:limit]


def issues_page(github, page, size=100):
    """One page of issues, whoever wrote them. When it is too large to be read, the same range in smaller pages."""
    try:
        items = github.get(f"/issues?state=all&sort=created&direction=desc&per_page={size}&page={page}")
    except GitHubError as error:
        if error.status or size == 1:
            raise
        size //= 10
        return [item for part in range(10) for item in issues_page(github, (page - 1) * 10 + part + 1, size)]
    if not isinstance(items, list):  # not an empty page: nobody knows what is on it
        raise GitHubError(0)
    return items


def find(github, ask):
    """The issue made for a group of messages, if there is one. Its mark says which."""
    found = marked("tin", ask["source"])
    for page in itertools.count(1):  # to the very end: a page that cannot be read raises, and nothing is made
        try:
            items = issues_page(github, page)
        except GitHubError as error:
            if error.status != 422:
                raise
            raise GitHubError(0) from None  # only the list was refused, not the issue: it may be there, so look again
        for item in items:
            if found in (item.get("body") or "") and "pull_request" not in item:
                return {"status": "done", "number": item["number"]}
        if not items:
            return {"status": "missing"}


def issue(github, ask):
    """The issue for a group of messages. Asking again finds it instead of making another."""
    there = find(github, ask)
    if there["status"] == "done":
        return there
    title = redact(sanitize(clean(ask["title"]), inline=True, escape_html=False))[:200] or "Yêu cầu chưa có tiêu đề"
    quotes, size, texts = [], 0, [text for text in ask["messages"] if text.strip()]
    for text in texts:  # GitHub refuses a body of more than 65536 characters, and would refuse it for ever
        quote = _quote(clean(text), 4000)
        if (size := size + len(quote)) > 50000:
            quotes.append(f"Còn {len(texts) - len(quotes)} tin, xem trong Admin.")
            break
        quotes.append(quote)
    lines = ["### Nội dung người gửi", *(quotes or ["Chỉ có ảnh."]), *([f"Kèm {ask['pictures']} ảnh, xem trong Admin."] if ask.get("pictures") else []), marked("tin", ask["source"])]
    made = github.post("/issues", {"title": title, "body": "\n\n".join(lines), "labels": [LABEL]})
    return {"status": "done", "number": made["number"]}


ASKS = {"deliver": deliver, "look": look, "merge": merge, "issue": issue, "find": find, "landing": landing}


def answer(ask, github=None):
    try:
        operation = ASKS[ask["op"]]
        client = github or GitHub(ask["token"], **use(ask["project"]))
        if github is None or "guard" in ask:
            client = CheckedGitHub(client, ask)
        return operation(client, ask)
    except Stale:
        return {"status": "stale"}
    except GitHubError as error:
        return {"status": "error", "code": f"github_{error.status}"}
    except Refused as error:
        return {"status": "refused", "code": error.code}
    except Exception as error:  # a broken answer of any kind: not known, so look again
        return {"status": "error", "code": type(error).__name__}


def end_with_caller():
    """The pipe closes when the program that asked is gone. Its next start asks again, so nothing may be written here any more."""
    while os.read(0, 1024):
        pass
    os._exit(1)


def main():
    request = json.loads(sys.stdin.readline())
    threading.Thread(target=end_with_caller, daemon=True).start()
    json.dump(answer(request), sys.stdout)
    sys.stdout.flush()
    os._exit(0)  # the thread still waits for the pipe


if __name__ == "__main__":
    main()
