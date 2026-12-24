"""Fake GitHub, fake Telegram and an isolated GĐ3 installation in a temporary directory.

Nothing here opens a network connection.  Every outward call is recorded so a
test can count writes.
"""
import asyncio
import base64
from datetime import datetime, timezone
import difflib
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
from types import SimpleNamespace

from tg_triage import delivery_files as files
from tg_triage import delivery_flow as flow
from tg_triage import delivery_intake as intake
from tg_triage.delivery_admin import DeliveryAdmin
from tg_triage.delivery_github import GitHubError
from tg_triage.delivery_send import Sender
from tg_triage.delivery_worker import Worker, issue_digest
from tg_triage.store import Store

GEN = "ac9e9f70348e4c04bd11cca287804e3b"
OPS_GROUP = -100777
ACTOR = "admin-ui.0123456789ab"
FILE_A, FILE_B = "src/app.js", "src/other.js"


def sha1(*parts):
    return hashlib.sha1("\x00".join(map(str, parts)).encode()).hexdigest()


class Clock:
    def __init__(self, start=1_900_000_000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds

    def iso(self):
        return datetime.fromtimestamp(self.now, timezone.utc).isoformat()


class FakeGitHub:
    def __init__(self, clock):
        self.clock = clock
        self.calls, self.failures = [], []
        self.blobs, self.trees, self.commits = {}, {}, {}
        self.refs, self.pulls, self.pr_files, self.reviews = {}, {}, {}, {}
        self.runs, self.jobs, self.issues, self.logs = [], {}, {}, {}
        # Set by a test: GitHub keeps naming the old head of a pull request after its branch moved.
        self.lag = False
        self.site = None
        self.serial = 0
        workflow = self.blob(b"name: prototype\n")
        self.workflow_blob = workflow
        files_now = {FILE_A: self.blob(b"const a = 1;\nconst b = 2;\n"), FILE_B: self.blob(b"const c = 3;\n"),
                     flow.WORKFLOW_PATH: workflow}
        self.refs["main"] = self.commit(self.tree(files_now), [])
        self.site = self.refs["main"]

    # --- objects ---------------------------------------------------------------

    def blob(self, data):
        key = sha1("blob", data)
        self.blobs[key] = data
        return key

    def tree(self, entries):
        key = sha1("tree", sorted(entries.items()))
        self.trees[key] = dict(entries)
        return key

    def commit(self, tree, parents):
        self.serial += 1
        key = sha1("commit", tree, parents, self.serial)
        self.commits[key] = dict(tree=tree, parents=list(parents))
        return key

    def resolve(self, name):
        return self.refs.get(name, name)

    def files_at(self, commit):
        return self.trees[self.commits[self.resolve(commit)]["tree"]]

    def push_main(self, changes):
        """A commit on main made by someone else."""
        entries = dict(self.files_at("main"))
        for path, data in changes.items():
            entries[path] = self.blob(data)
        self.refs["main"] = self.commit(self.tree(entries), [self.refs["main"]])
        return self.refs["main"]

    def ancestors(self, commit):
        seen, todo = set(), [self.resolve(commit)]
        while todo:
            key = todo.pop()
            if key not in seen:
                seen.add(key)
                todo.extend(self.commits[key]["parents"])
        return seen

    def add_issue(self, number, title="Lỗi hiển thị", body="Nội dung", state="open", labels=()):
        self.issues[number] = dict(number=number, id=900000 + number, title=title, body=body, state=state,
                                   labels=[{"name": n} for n in labels], user=dict(id=flow.ACTOR))
        return self.issues[number]

    def add_pull(self, number, branch, head, base_ref="main", repo=flow.REPO, state="open"):
        base = self.refs["main"]
        self.pulls[number] = dict(number=number, state=state, draft=False, merged=False, mergeable=True,
                                  mergeable_state="clean", merge_commit_sha=None, merged_at=None,
                                  head=dict(sha=head, ref=branch, repo=dict(full_name=repo)),
                                  base=dict(ref=base_ref, sha=base))
        self.compare_files(number, base)
        self.reviews[number] = []
        return self.pulls[number]

    def compare_files(self, number, base):
        before, after = self.files_at(base), self.files_at(self.pulls[number]["head"]["sha"])
        self.pr_files[number] = [dict(filename=p) for p in sorted(set(before) | set(after))
                                 if before.get(p) != after.get(p)]

    # --- CI and deployment -------------------------------------------------------

    def run(self, event, head, branch, *, conclusion="success", status="completed", pulls=(), steps=None,
            attempt=1, run_id=None, job_conclusion=None, failed_step=None, log=None):
        run_id = run_id or len(self.runs) + 1
        self.runs = [r for r in self.runs if r["id"] != run_id]
        self.runs.append(dict(id=run_id, run_number=run_id, run_attempt=attempt, event=event, head_sha=head,
                              head_branch=branch, status=status,
                              conclusion=conclusion if status == "completed" else None,
                              path=flow.WORKFLOW_PATH, workflow_id=flow.WORKFLOW_ID,
                              head_repository=dict(full_name=flow.REPO),
                              pull_requests=[dict(number=n, base=dict(ref="main")) for n in pulls]))
        if steps is None:
            steps = "skipped" if event == "pull_request" else "success"
        names = (flow.STEP_DEPLOY, flow.STEP_SMOKE)
        self.jobs[run_id, attempt] = [dict(name=flow.JOB_NAME, status=status,
                                           conclusion=job_conclusion or (conclusion if status == "completed" else None),
                                           steps=[dict(name=n, conclusion=steps) for n in names])]
        if failed_step:
            job, = self.jobs[run_id, attempt]
            job.update(id=9000 + run_id, steps=[dict(name=failed_step, conclusion="failure"), *job["steps"]])
            self.logs[job["id"]] = log or ""
        return run_id

    def ci(self, number, **options):
        pr = self.pulls[number]
        return self.run("pull_request", pr["head"]["sha"], pr["head"]["ref"], pulls=[number], **options)

    def deploy(self, commit, *, site=True, **options):
        run_id = self.run("push", commit, "main", **options)
        if site:
            self.site = commit
        return run_id

    # --- the client interface ------------------------------------------------------

    def fail(self, method, pattern, *, status=0, applied=False, times=1):
        """Fail matching calls; applied=True performs the write first (lost response)."""
        self.failures.append(dict(method=method, pattern=pattern, status=status, applied=applied, times=times))

    def _enter(self, method, path):
        self.calls.append((method, path))
        for failure in self.failures:
            if failure["times"] and failure["method"] == method and re.search(failure["pattern"], path):
                failure["times"] -= 1
                return failure
        return None

    def _raise(self, failure):
        raise GitHubError(failure["status"], applied_possible=failure["status"] not in (401, 403, 404, 405, 409, 422))

    def writes(self, pattern=""):
        return [(m, p) for m, p in self.calls if m in ("POST", "PUT", "PATCH") and re.search(pattern, p)]

    def get(self, path):
        failure = self._enter("GET", path)
        if failure:
            self._raise(failure)
        if path == "":
            return dict(id=flow.RID, full_name=flow.REPO)
        if match := re.fullmatch(r"/actions/runs/(\d+)", path):
            return next(dict(r) for r in self.runs if r["id"] == int(match[1]))
        if path == f"/actions/workflows/{flow.WORKFLOW_ID}":
            return dict(path=flow.WORKFLOW_PATH, state="active")
        if path == f"/contents/{flow.WORKFLOW_PATH}?ref=main":
            return dict(sha=self.files_at("main")[flow.WORKFLOW_PATH])
        if path == "/branches/main":
            return dict(protected=False)
        if path.startswith("/issues?"):
            return [dict(number=max(self.issues, default=0))]
        if match := re.fullmatch(r"/issues/(\d+)", path):
            if int(match[1]) not in self.issues:
                raise GitHubError(404, applied_possible=False)
            return dict(self.issues[int(match[1])])
        if match := re.fullmatch(r"/git/ref/heads/(.+)", path):
            if match[1] not in self.refs:
                raise GitHubError(404, applied_possible=False)
            return dict(object=dict(sha=self.refs[match[1]]))
        if match := re.fullmatch(r"/git/commits/([0-9a-f]{40})", path):
            commit = self.commits[match[1]]
            return dict(sha=match[1], tree=dict(sha=commit["tree"]), parents=[dict(sha=p) for p in commit["parents"]])
        if match := re.fullmatch(r"/git/trees/([0-9a-f]{40})\?recursive=1", path):
            return dict(truncated=False, tree=[dict(path=p, type="blob", sha=s, mode="100644")
                                               for p, s in self.trees[match[1]].items()])
        if match := re.fullmatch(r"/git/blobs/([0-9a-f]{40})", path):
            return dict(encoding="base64", content=base64.b64encode(self.blobs[match[1]]).decode())
        if match := re.fullmatch(r"/pulls/(\d+)", path):
            if int(match[1]) not in self.pulls:
                raise GitHubError(404, applied_possible=False)
            return json.loads(json.dumps(self.pulls[int(match[1])]))
        if path.startswith("/pulls?"):
            branch = re.search(r"head=[^:]+:([^&]+)", path)[1]
            return [json.loads(json.dumps(p)) for p in self.pulls.values() if p["head"]["ref"] == branch]
        if match := re.fullmatch(r"/compare/(.+)\.\.\.(.+)", path):
            left, right = self.resolve(match[1]), self.resolve(match[2])
            behind = len(self.ancestors(left) - self.ancestors(right))
            ahead = len(self.ancestors(right) - self.ancestors(left))
            status = ("identical" if not behind and not ahead else "ahead" if not behind
                      else "behind" if not ahead else "diverged")
            return dict(status=status, behind_by=behind, ahead_by=ahead, base_commit=dict(sha=left))
        if match := re.fullmatch(r"/contents/(.+)\?ref=([0-9a-f]{40})", path):
            return dict(sha=self.files_at(match[2]).get(match[1]))
        raise AssertionError("unexpected GET " + path)

    def pages(self, path, key=None):
        failure = self._enter("GET", path)
        if failure:
            self._raise(failure)
        if path.startswith("/pulls?"):
            branch = re.search(r"head=[^:]+:([^&]+)", path)[1]
            return [json.loads(json.dumps(p)) for p in self.pulls.values() if p["head"]["ref"] == branch]
        if match := re.fullmatch(r"/pulls/(\d+)/files", path):
            return list(self.pr_files[int(match[1])])
        if match := re.fullmatch(r"/pulls/(\d+)/reviews", path):
            return list(self.reviews[int(match[1])])
        if match := re.fullmatch(r"/actions/workflows/\d+/runs\?head_sha=([0-9a-f]{40})&event=(\w+)", path):
            return [dict(r) for r in self.runs if r["head_sha"] == match[1] and r["event"] == match[2]]
        if match := re.fullmatch(r"/actions/runs/(\d+)/attempts/(\d+)/jobs", path):
            return list(self.jobs.get((int(match[1]), int(match[2])), []))
        raise AssertionError("unexpected list " + path)

    def post(self, path, body):
        failure = self._enter("POST", path)
        if failure and not failure["applied"]:
            self._raise(failure)
        if path == "/git/blobs":
            result = dict(sha=self.blob(base64.b64decode(body["content"])))
        elif path == "/git/trees":
            entries = dict(self.trees[body["base_tree"]])
            entries.update({e["path"]: e["sha"] for e in body["tree"]})
            # As on GitHub, an entry without a sha removes the file.
            result = dict(sha=self.tree({p: s for p, s in entries.items() if s}))
        elif path == "/git/commits":
            result = dict(sha=self.commit(body["tree"], body["parents"]))
        elif path == "/git/refs":
            name = body["ref"].removeprefix("refs/heads/")
            if name in self.refs:
                raise GitHubError(422, applied_possible=False)
            self.refs[name] = body["sha"]
            result = dict(ref=body["ref"])
        elif path == "/pulls":
            if any(p["head"]["ref"] == body["head"] and p["state"] == "open" for p in self.pulls.values()):
                raise GitHubError(422, applied_possible=False)
            number = 500 + len(self.pulls)
            self.add_pull(number, body["head"], self.refs[body["head"]])
            self.pulls[number].update(title=body["title"], body=body["body"])
            result = dict(number=number)
        else:
            raise AssertionError("unexpected POST " + path)
        if failure:
            self._raise(failure)
        return result

    def patch(self, path, body):
        """Move a branch, forward only."""
        failure = self._enter("PATCH", path)
        if failure and not failure["applied"]:
            self._raise(failure)
        name = re.fullmatch(r"/git/refs/heads/(.+)", path)[1]
        assert body["force"] is False, "a branch is never forced"
        if name not in self.refs or self.refs[name] not in self.ancestors(body["sha"]):
            raise GitHubError(422, applied_possible=False)
        self.refs[name] = body["sha"]
        if not self.lag:
            self.catch_up(name)
        if failure:
            self._raise(failure)
        return dict(object=dict(sha=body["sha"]))

    def catch_up(self, branch):
        for number, pull in self.pulls.items():
            if pull["head"]["ref"] == branch and pull["state"] == "open":
                base = self.pr_base(number)
                pull["head"]["sha"] = self.refs[branch]
                self.compare_files(number, base)

    def job_log(self, job_id):
        failure = self._enter("GET", f"/actions/jobs/{job_id}/logs")
        if failure:
            self._raise(failure)
        return self.logs[job_id]

    def put(self, path, body):
        failure = self._enter("PUT", path)
        if failure and not failure["applied"]:
            self._raise(failure)
        number = int(re.fullmatch(r"/pulls/(\d+)/merge", path)[1])
        pr = self.pulls[number]
        if pr["merged"]:
            raise GitHubError(405, applied_possible=False)
        if body["sha"] != pr["head"]["sha"]:
            raise GitHubError(409, applied_possible=False)
        result = self.merge(number)
        if failure:
            self._raise(failure)
        return dict(sha=result, merged=True)

    def merge(self, number, method="squash"):
        """Squash merge, or the merge commit GitHub makes when the Owner presses "Merge pull request"."""
        pr = self.pulls[number]
        head, main = pr["head"]["sha"], self.refs["main"]
        base = self.files_at(self.pr_base(number))
        entries = dict(self.files_at(main))
        for path, blob in self.files_at(head).items():
            if base.get(path) != blob:
                entries[path] = blob
        commit = self.commit(self.tree(entries), [main] if method == "squash" else [main, head])
        self.refs["main"] = commit
        pr.update(merged=True, state="closed", merge_commit_sha=commit, merged_at=self.clock.iso())
        return commit

    def pr_base(self, number):
        """The newest commit shared by the head and main."""
        head = self.pulls[number]["head"]["sha"]
        shared = self.ancestors(head) & self.ancestors("main")
        return max(shared, key=lambda c: len(self.ancestors(c)))

    def version(self):
        self.calls.append(("GET", "version"))
        return self.site


class Chat:
    pass


class Channel:
    megagroup = True


class FloodWaitError(Exception):
    seconds = 120


class ChatWriteForbiddenError(Exception):
    pass


class FakeTelegram:
    def __init__(self):
        self.messages, self.sent, self.send_error, self.entity = {}, [], None, Channel()
        self.reads = 0
        self.lose_reply = False

    def add(self, chat, message_id, text, topic=None):
        header = None if topic is None else SimpleNamespace(forum_topic=True, reply_to_top_id=topic,
                                                            reply_to_msg_id=topic)
        self.messages[chat, message_id] = SimpleNamespace(id=message_id, raw_text=text, edit_date=None, photo=None,
                                                          document=None, reply_to=header)

    async def get_entity(self, chat):
        self.current = chat
        return self.entity

    async def get_messages(self, entity, ids):
        self.reads += 1
        return self.messages.get((self.current, ids))

    async def send_message(self, entity, text, *, reply_to, parse_mode, link_preview):
        self.sent.append(dict(chat=self.current, text=text, reply_to=reply_to, parse_mode=parse_mode,
                              link_preview=link_preview))
        if self.send_error:
            raise self.send_error
        return SimpleNamespace(id=7000 + len(self.sent), reply_to=SimpleNamespace(
            reply_to_msg_id=None if self.lose_reply else reply_to))


def gd2_folder(folders, number, plan, *, version=1, status="published", kind="bug"):
    """What GĐ2 leaves for a ticket: its version, its progress and, once it is done, its report."""
    folder = folders / kind / f"ticket-{number}"
    (folder / "logs").mkdir(parents=True, exist_ok=True)
    (folder / "TASK.md").write_text(f"# {flow.REPO} · {kind} · #{number} · v{version}\n\n", encoding="utf-8", newline="\n")
    Install.write(folder / "logs" / "progress.json", dict(issue_number=number, revision=version, status=status))
    if plan is not None:
        Install.write(folder / "PLAN.json", plan)


def agent_jobs(state, kind="fix"):
    return [json.loads(p.read_bytes()) for p in sorted((state / "jobs").glob(f"*-{kind}-*.json"))]


def agent_answer(state, job, outcome="done", **values):
    """The result file of microbig-gd3.mjs."""
    Install.write(state / "jobs" / f"{job['id']}.result", dict(
        dict(schema=1, id=job["id"], number=job["number"], kind=job["kind"], state=outcome, code="", reason=""), **values))


def agent_fix(state, job, changes, reply="", **values):
    said = dict(status="fixed", cause="Sai phép tính", change="Đổi phép tính", page="/san-pham", steps=["Mở trang"], reply=reply)
    images = {name + ".png": f"https://github.com/user-attachments/assets/{n:08d}-0000-0000-0000-000000000000"
              for n, name in enumerate(("before", "after"))}
    agent_answer(state, job, **dict(dict(files=changes, result=said, evidence=["before.png", "after.png"], images=images,
                                         checks=[dict(name="lint", ok=True, seconds=9)]), **values))


class Install:
    """One isolated GĐ3 installation: intake, Admin, worker and sender over fake services."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="tg-delivery-test-")
        root = Path(self.tmp)
        self.clock = Clock()
        self.paths = files.Paths(root / "delivery").create()
        self.review = root / "review"
        (self.review / "decisions").mkdir(parents=True)
        self.routes = root / "project-routes.json"
        self.legacy = root / "triage.sqlite3"
        self.journal = root / "delivery-send.sqlite3"
        self.github = FakeGitHub(self.clock)
        self.telegram = FakeTelegram()
        self.gates = dict(github_write=True, github_merge=True, workflow_blob=self.github.workflow_blob)
        self.route = dict(id=flow.RID, repo=flow.REPO, groups=[flow.GROUP], mode="live", token="fake",
                          generation=GEN, ops_chat_id=OPS_GROUP)
        self.write_route()
        self.write(self.review / "start.json", dict(repo=flow.RID, group=flow.GROUP, generation=GEN, floor=100))
        self.listener = Store(str(self.legacy))
        self.admin = DeliveryAdmin(self.paths, decisions=self.review / "decisions", telegram_send=True,
                                   clock=self.clock, lock_timeout=0.2)
        self.worker = self.new_worker()
        self.sender = self.new_sender()

    def new_worker(self):
        return Worker(self.paths, self.github, gates=lambda: dict(self.gates), clock=self.clock,
                      monotonic=self.clock)

    def new_sender(self, send_enabled=True):
        return Sender(self.telegram, paths=self.paths, journal=self.journal, routes=self.routes,
                      send_enabled=send_enabled, version_reader=lambda: self.github.site, clock=self.clock,
                      monotonic=self.clock)

    def close(self):
        self.sender.close()
        self.listener.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def write(path, value):
        data = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        path.write_bytes(data)
        path.chmod(0o600)

    def write_route(self, **changes):
        self.route.update(changes)
        self.write(self.routes, dict(version=1, projects=[self.route]))

    # --- GĐ1 and Agent facts ------------------------------------------------------

    def gd1_ticket(self, number, *, message_id=None, topic=None, text="Ảnh bị lệch trên điện thoại"):
        message_id = message_id or number * 10
        stamp = self.clock.iso()
        url = f"{intake.WEB}/issues/{number}"
        case, group, root = f"case-{number}", f"group-{number}", f"root-{number}"
        db = self.listener.connection
        db.execute("INSERT INTO messages(chat_id,message_id,received_at,sender_name,text,tier,decision,"
                   "issue_number,issue_url,github_called_at,case_key,group_key) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (flow.GROUP, message_id, stamp, "x", text, "live", "issue", number, url, stamp, case, group))
        db.execute("INSERT INTO cases(case_key,chat_id,first_message_id,status,created_at,last_message_at,"
                   "issue_number,issue_url) VALUES(?,?,?,?,?,?,?,?)",
                   (case, flow.GROUP, message_id, "done", stamp, stamp, number, url))
        db.execute("INSERT INTO groups(group_key,case_key,chat_id,first_message_id,message_count,status,decision,"
                   "issue_number,issue_url,github_called_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   (group, case, flow.GROUP, message_id, 1, "done", "issue", number, url, stamp, stamp))
        db.execute("INSERT INTO followup_roots(root_key,chat_id,source_message_id,group_key,case_key,issue_number)"
                   " VALUES(?,?,?,?,?,?)", (root, flow.GROUP, message_id, group, case, number))
        db.commit()
        self.telegram.add(flow.GROUP, message_id, text, topic)
        return message_id

    def report(self, number, changes=None, *, state="review-ready", **extra):
        """An Agent report; review-ready carries a real unified patch against fake main."""
        issue = self.github.issues.get(number) or self.github.add_issue(number)
        doc = dict(number=number, message=number * 10, issue_id=issue["id"], state=state,
                   title=issue["title"], ticket_digest=issue_digest(issue))
        doc.update(extra)
        if state == "review-ready":
            changes = changes or {FILE_A: "const a = 10;\nconst b = 2;\n"}
            pieces = []
            for path, new in sorted(changes.items()):
                old = self.github.blobs[self.github.files_at("main")[path]].decode()
                pieces.extend(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                                   fromfile="a/" + path, tofile="b/" + path))
            patch = "".join(pieces).encode()
            assert patch, "the fake patch must change something"
            self.write(self.review / f"issue-{number}.patch", patch)
            doc.update(main=self.github.refs["main"], patch_sha=files.digest(patch), changed=sorted(changes))
        self.write(self.review / f"issue-{number}.json", doc)
        return doc

    # --- driving the processes --------------------------------------------------

    def intake(self):
        return intake.run(self.paths, review_state=self.review, source_db=self.legacy, routes=self.routes,
                          now=self.clock())

    def cycle(self, count=1):
        for _ in range(count):
            self.intake()
            self.worker.tick()

    def send(self):
        asyncio.run(self.sender.tick())

    def overview(self):
        return self.admin.overview()["overview"]

    def view(self, number):
        return self.admin.ticket(number)

    def state(self, number):
        value = self.view(number)
        return value and value["state"]

    def body(self, action, ticket=None, payload=None, revision=None):
        if revision is None:
            revision = (self.overview()["policy"]["revision"] if ticket is None and self.overview()
                        else (self.view(ticket) or {}).get("revision", 0) if ticket else 0)
        return dict(action=action, ticket=ticket, revision=revision, payload=payload or {})

    def command(self, action, ticket=None, payload=None, revision=None, *, tick=True, expect=202):
        status, result = self.admin.command(self.body(action, ticket, payload, revision), ACTOR)
        assert status == expect, (action, status, result, ticket and self.view(ticket))
        if tick and status == 202:
            self.cycle()
        return result

    def last(self, number):
        return self.view(number)["last_command"]

    def enable(self):
        self.cycle()
        self.command("set_policy", payload=dict(key="enabled", value=True))
        assert self.overview()["policy"]["enabled"], self.overview()
        self.clock.advance(5)

    def switch(self, key, value=True):
        self.command("set_policy", payload=dict(key=key, value=value))

    # --- common journeys ----------------------------------------------------------

    def new_ticket(self, number=101, changes=None, **source):
        self.github.add_issue(number)
        self.gd1_ticket(number, **source)
        self.report(number, changes)
        self.cycle()
        return number

    def approve_patch(self, number):
        report = self.view(number)["report"]
        self.command("approve_patch", number, dict(report_revision=report["revision"],
                                                   patch_sha=report["patch_sha"], main=report["main"]))

    def create_pr(self, number):
        self.command("create_pr", number, dict(patch_sha=self.view(number)["report"]["patch_sha"]))

    def merge_payload(self, number, index=0):
        pr = self.view(number)["pr"][index]
        return dict(pr=pr["number"], head_sha=pr["head_sha"], base_sha=pr["base_sha"],
                    tickets=[dict(number=t["number"], revision=t["revision"]) for t in pr["tickets"]])

    def to_merge_wait(self, number=101, changes=None, **source):
        self.new_ticket(number, changes, **source)
        self.approve_patch(number)
        self.create_pr(number)
        self.github.ci(self.view(number)["pr"][0]["number"])
        self.cycle()
        assert self.state(number) == "merge_wait", self.view(number)
        return number

    def to_deploy_wait(self, number=101, **source):
        self.to_merge_wait(number, **source)
        self.command("merge", number, self.merge_payload(number))
        assert self.state(number) == "deploy_wait", self.view(number)
        return number

    def to_reply_wait(self, number=101, **source):
        self.to_deploy_wait(number, **source)
        self.github.deploy(self.view(number)["pr"][0]["merge_sha"])
        self.cycle()
        assert self.state(number) == "reply_wait", self.view(number)
        self.send()
        self.cycle()
        assert self.view(number)["source"]["code"] == "ok", self.view(number)
        return number

    def describe(self, number, middle="phần hiển thị ảnh trên điện thoại"):
        draft = self.view(number)["draft"]
        frame = "Em đã cập nhật {mô tả} và kiểm tra trên website. Anh/Chị xem lại giúp Em nhé."
        text = frame.replace("{mô tả}", middle)
        self.command("edit_draft", number, dict(draft_revision=draft["revision"], text=text))
        return text

    def send_payload(self, number):
        view = self.view(number)
        return dict(draft_revision=view["draft"]["revision"], draft_sha=view["draft"]["draft_sha"],
                    source_sha=view["source"]["source_sha"])

    def approve_send(self, number):
        self.command("approve_send", number, self.send_payload(number))

    def outbox(self, kind="send"):
        found = []
        for name in files.names(self.paths.outbox):
            permit = files.read_json(self.paths.outbox / name)
            if permit["kind"] == kind:
                found.append(permit)
        return found

    def receipt(self, outbox_id):
        return files.read_json(self.paths.receipts / f"{outbox_id}.json")
