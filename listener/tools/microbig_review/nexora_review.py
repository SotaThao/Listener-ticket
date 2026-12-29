"""Read-only Nexora intake and the trusted side of the Agent queue."""
import base64
import datetime as dt
import json
import hashlib
import subprocess
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time

from tg_triage import admin_sources, delivery_files as files, delivery_gate as gate, delivery_intake, microbig_models
from tg_triage.code_redact import contains_secret
from tg_triage.config import load_database_path
from tg_triage.delivery_github import GitHub, GitHubError
from tg_triage.delivery_profiles import NEXORA, MICROBIG, profile
from tg_triage.nexora_intake import allowed, known

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import review
else:
    from . import review

P = profile(NEXORA)
BE = P.repository("be")
WEB = "https://github.com/" + BE.name
SHA = re.compile("[a-f0-9]{40}")
DIGEST = re.compile("[a-f0-9]{64}")
ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, GitHubError,
          gate.LockBusy, subprocess.SubprocessError)
CHECKS = {"fe":["install","typecheck","test","lint:tokens","build:staging"], "be":["restore","build"]}
WAIT = 7200  # one job runs at a time, so a job may stand behind a repair before its own time starts
LIMITS = {"fix":6000,"check":2100,"live":900}
UNUSABLE = "Agent không trả kết quả dùng được"
BASE_CHANGED = "Tệp đã duyệt vừa đổi trên master, cần phân tích lại"


class ChangedBase(ValueError):
    pass


class Later(ValueError):
    """Nothing is known to have changed. The next round looks again."""


def temporary(error):
    """GitHub, the lock or the mirror did not answer. That takes no right away and stops no work."""
    return (isinstance(error,(Later,gate.LockBusy,subprocess.TimeoutExpired))
            or isinstance(error,GitHubError) and error.status not in (404,410))


MISSING = "Thiếu dữ liệu kiểm chứng"


def need(value, reason=MISSING):
    if not value:
        raise ValueError(reason)


def save(path, doc, **kwargs):
    need(not path.parent.is_symlink())
    files.write_json(path, doc, mode=0o600, **kwargs)


def load(path, limit=131072):
    return json.loads(files.read_bytes(path, limit, mode=0o600))


def timestamp(value):
    parsed = dt.datetime.fromisoformat(value)
    need(parsed.tzinfo)
    return parsed.timestamp()


def source_rows(config, database, floor):
    # Preserve the Listener's cross-group uniqueness and exact issue URL checks.
    found = {}
    db = sqlite3.connect(Path(database).as_uri() + "?mode=ro", uri=True, timeout=.4)
    try:
        db.execute("BEGIN")
        for chat in config["groups"]:
            for n, message, root, _, created, received in db.execute(delivery_intake.SQL, (chat, floor, WEB)):
                kind, = db.execute("SELECT type FROM messages WHERE chat_id=? AND message_id=?", (chat, message)).fetchone()
                pending, = db.execute("SELECT COUNT(*) FROM followup_jobs WHERE root_key=? AND status IS NOT 'done'",
                                      (root,)).fetchone()
                need(n not in found)
                found[n] = dict(chat_id=chat, message_id=message, kind=kind, created_at=created,
                                received_at=received, followups_open=pending)
        return found
    finally:
        db.close()


def config_for(database):
    path = P.config / "profile.json"
    config = json.loads(files.read_bytes(path, 4096, mode=0o644))
    need(path.stat().st_uid == 0 and set(config) == {"actor","groups","ops_group"})
    groups = config["groups"]
    need(type(config["actor"]) is int and config["actor"] > 0 and type(groups) is list and groups
         and len(set(groups)) == len(groups) and all(type(x) is int and x < 0 for x in groups)
         and type(config["ops_group"]) is int and config["ops_group"] < 0 and config["ops_group"] not in groups)
    sources, ok = admin_sources.sources(database)
    need(ok and all(admin_sources.owner(sources,sources[0],g) is sources[0] for g in groups), "Nhóm đã đổi dự án")
    return config


def sentence(value):
    return type(value) is str and value.strip() and len(value) <= 1200 and not review.INVISIBLE.search(value)


def scope_of(plan):
    need(set(plan) == {"status","summary","findings","proposed","checks","questions","options"}
         and plan["status"] == "ready" and sentence(plan["summary"]) and not plan["questions"]
         and plan["checks"] and plan["proposed"] and not contains_secret(json.dumps(plan, ensure_ascii=False)))
    for key in ("checks","proposed","questions","options"):
        need(type(plan[key]) is list and len(plan[key]) <= (4 if key == "options" else 12) and all(map(sentence,plan[key])))
    need(type(plan["findings"]) is list and 1 <= len(plan["findings"]) <= 6)
    scope = {}
    for f in plan["findings"]:
        repo, path = f["repo"], f["path"]
        need(set(f) == {"repo","path","observation"} and sentence(f["observation"]) and allowed(repo,path)
             and path not in scope.setdefault(repo,[]), "Tệp ngoài phạm vi cho phép")
        scope[repo].append(path)
    return {k:sorted(v) for k,v in scope.items()}


class Review:
    def __init__(self, state, folders, paths, github, settings, clock=time.time):
        self.state, self.folders, self.paths = state, folders, paths
        self.gh, self.settings, self.clock = github, settings, clock
        self.jobs = state / "jobs"
        self.start = state / "start.json"
        self.read_at = None

    def identity(self, repo):
        info = self.gh[repo.key].get("")
        need(info["id"] == repo.id and info["full_name"] == repo.name and info["archived"] is False, "Sai kho mã")

    def mirror(self, key):
        return Path("/data/repos") / P.repository(key).name.split("/")[1] / ".git"

    def check_base(self, key, base, paths):
        ref = self.gh[key].get("/git/ref/heads/master")["object"]
        tip = ref["sha"]
        need(SHA.fullmatch(base) and ref["type"] == "commit" and SHA.fullmatch(tip))
        if base == tip:
            return
        # R1 allows unrelated pushes. Diff exact paths at both ends, including names with brackets.
        commands = [["merge-base","--is-ancestor",base,tip]]
        if paths:
            commands.append(["diff","--quiet","--no-ext-diff","--no-textconv","--no-renames",base,tip,"--",*paths])
        for args in commands:
            code = subprocess.run(["/usr/bin/git","--git-dir",self.mirror(key),"--literal-pathspecs",*args],
                                  env={"GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":os.devnull,
                                       "GIT_NO_REPLACE_OBJECTS":"1","GIT_NO_LAZY_FETCH":"1"},
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10).returncode
            if code == 1:
                raise ChangedBase(BASE_CHANGED)
            if code:
                raise Later("Bản master chưa đồng bộ")

    def mark(self, config):
        m = load(self.start,4096)
        need(set(m) == {"project_id","repo","generation","groups","floor","enabled_at"}
             and m["project_id"] == NEXORA and m["repo"] == BE.id and m["groups"] == config["groups"]
             and re.fullmatch("[a-f0-9]{32}",m["generation"]) and type(m["floor"]) is int and m["floor"] > 0
             and type(m["enabled_at"]) is int and 0 < m["enabled_at"] <= self.clock(), "Mốc nguồn đã đổi")
        return m

    def init(self, config):
        if self.start.exists():
            return self.mark(config)
        need(not any(self.state.glob("issue-*.json")), "Thiếu mốc của phiên cũ")
        for repo in P.repositories:
            self.identity(repo)
        newest = self.gh["be"].get("/issues?state=all&sort=created&direction=desc&per_page=100")
        need(newest and all(i["repository_url"] == BE.api and type(i["number"]) is int and i["number"] > 0 for i in newest))
        save(self.start,dict(project_id=NEXORA, repo=BE.id, generation=secrets.token_hex(16), groups=config["groups"],
                             floor=max(i["number"] for i in newest), enabled_at=int(self.clock())), exclusive=True)
        return self.mark(config)

    def original(self, repo, base, path):
        # Walk only the approved path. The recursive tree of the entire FE can be truncated.
        api = self.gh[repo]
        tree = api.get("/git/commits/"+base)["tree"]["sha"]
        for segment in path.split("/"):
            need(SHA.fullmatch(tree))
            listing = api.get("/git/trees/"+tree)
            need(listing["sha"] == tree and listing["truncated"] is False)
            entry, = [f for f in listing["tree"] if f["path"] == segment]
            tree = entry["sha"]
        need(entry["mode"] == "100644" and entry["type"] == "blob" and entry["size"] <= 120000 and SHA.fullmatch(tree))
        blob = api.get("/git/blobs/"+tree)
        need(blob["encoding"] == "base64" and blob["sha"] == tree)
        raw = base64.b64decode(blob["content"])
        need(len(raw) == entry["size"] and b"\0" not in raw and not contains_secret(raw.decode())
             and hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest() == tree)
        return raw.decode()

    def issue(self, n, row, actor, since):
        issue = self.gh["be"].get(f"/issues/{n}")
        labels = {x["name"].casefold() for x in issue["labels"]}  # the repository has its own "Bug"
        need(issue["number"] == n and type(issue["id"]) is int and issue["id"] > 0
             and issue["html_url"] == f"{WEB}/issues/{n}" and issue["repository_url"] == BE.api
             and issue["user"]["id"] == actor and "pull_request" not in issue and timestamp(issue["created_at"]) > since
             and issue["state"] == "open" and "needs-human" not in labels and row["kind"] in review.TYPES
             and {"source:telegram",row["kind"]} <= labels and issue["body"].splitlines()[0]
             == f"<!-- tg:{row['chat_id']}:{row['message_id']} -->", "Phiếu chưa đủ điều kiện")
        return issue

    def answers(self, n):
        try:
            return load(self.state / f"answers/{n}.json",65536)
        except FileNotFoundError:
            return dict(number=n,items=[])

    def attempt(self, n):
        """Has the latest analysis come to its end? One the Owner asked for makes a new report, even if it says the same."""
        asked = self.answers(n)
        folders = [self.folders / kind / f"ticket-{n}/logs/progress.json" for kind in ("bug","task","feedback")]
        try:
            path, = [x for x in folders if x.is_file()]
            progress = json.loads(files.read_bytes(path,2 << 20,mode=0o640))
            ended = progress["status"] in ("failed","done","published") and progress.get("started_at",0) >= asked.get("asked",0)
        except ERRORS:
            ended = False
        return ended, asked.get("refresh")

    def proposal(self, doc, issue):
        n = doc["number"]
        folders = [self.folders / kind / f"ticket-{n}" for kind in ("bug","task","feedback")]
        folder, = [x for x in folders if (x/"TASK.md").is_file()]
        task = files.read_bytes(folder/"TASK.md",4096,mode=0o644).decode()
        header = re.match(rf"# {re.escape(BE.name)} · {folder.parent.name} · #{n} · v(\d+)\n",task)
        rev, = re.findall(r"<!-- ([a-f0-9]{64}) -->",task)
        answer = self.answers(n)
        if answer["items"] or answer.get("refresh"):
            values = json.dumps([answer.get("refresh",""),answer["items"]], ensure_ascii=False, separators=(",",":"))
            rev = files.digest(rev+values)
        progress = json.loads(files.read_bytes(folder/"logs/progress.json",2 << 20,mode=0o640))
        pub = progress["publish"]
        need(header and pub["task_sha"] == files.digest(task) and progress["revision"] == int(header[1]) and progress["issue_number"] == n
             and progress["ticket_ref"] == f"{BE.name}#{n}" and progress.get("answers",0) == len(answer["items"])
             and progress["status"] == "published" and pub["published"] is True and pub["issueNumber"] == n
             and pub["revSha"] == rev and pub["body_sha"] == files.digest(issue["body"])
             and issue["body"].count("<!-- gd2-native-rev:") == 1
             and f"<!-- gd2-native-result:start -->\n<!-- gd2-native-rev:{rev} -->\n" in issue["body"]
             and issue["body"].count("<!-- gd2-native-result:end -->") == 1, "Thiếu biên nhận đăng báo cáo")
        if progress.get("plan_problem") == BASE_CHANGED:
            raise ChangedBase(BASE_CHANGED)
        raw = files.read_bytes(folder/"plan-meta.json",4096,mode=0o600)
        meta = json.loads(raw)
        plan = files.read_bytes(folder/"PLAN.json",65536,mode=0o644)
        result = files.read_bytes(folder/"RESULT.md",1 << 20,mode=0o644)
        need(set(meta) == {"rev_sha","result_sha","plan_sha","bases"} and meta["rev_sha"] == rev
             and meta["plan_sha"] == files.digest(plan) and meta["result_sha"] == files.digest(result)
             and result.strip() and not contains_secret(result.decode()) and set(meta["bases"]) == {"be","fe"})
        value = json.loads(plan)
        scope = scope_of(value)
        for repo in P.repositories:
            base = meta["bases"][repo.key]
            self.identity(repo)
            self.check_base(repo.key,base,scope.get(repo.key,[]))
            for path in scope.get(repo.key,[]):
                self.original(repo.key,base,path)
        doc.update(plan=value,bases=meta["bases"],rev_sha=rev,plan_meta_sha=files.digest(raw),state="awaiting-approval")

    def enabled(self):
        try:
            switch = load(self.state/"decisions/gd3-enabled.json",4096)
            return (set(switch) == {"on","actor","at"} and switch["on"] is True
                    and re.fullmatch(r"admin-ui\.[0-9a-f]{12}",switch["actor"])
                    and type(switch["at"]) is int and 0 < switch["at"] <= self.clock())
        except ERRORS:
            return False

    def request(self, kind, n, revision):
        if self.read_at is not None and not 0 <= self.clock()-self.read_at <= 180:
            raise Later("Nguồn đã cũ")
        fields = {"schema","number","store_id","vector","at"}
        fields.update({"execute":{"report_revision"}, "live":{"report_revision","env","release_id","versions","request_id"},
                       "check":{"request_id","repo","target","head_sha","base_sha","tree_sha"}}[kind])
        req = files.read_json(self.paths.fixes/f"{kind}-{n}.json",16384,keys=fields)
        need(type(req["number"]) is int and req["number"] == n and type(req["at"]) is int
             and 0 < req["at"] <= self.clock() and req.get("report_revision",revision) == revision
             and gate.valid_vector(req["vector"]) and set(req["vector"]["tickets"]) == {str(n)})
        state = gate.read_state(self.paths)
        need(state and state["store_id"] == req["store_id"] and state["generation"] == load(self.start)["generation"]
             and gate.check(self.paths,req["vector"]) is None
             and not (self.state/f"decisions/{n}.cancel.json").exists(), "Quyền đã bị thu hồi")
        return req

    def begin(self, doc, dest, revision):
        n = doc["number"]
        if not self.enabled() or not self.jobs.is_dir():
            return
        with gate.lock(self.paths):
            req = self.request("execute",n,revision)
            need(0 <= self.clock()-req["at"] <= 900)
            key = f"{n}-fix-{secrets.token_hex(8)}"
            job = dict(schema=1,id=key,kind="fix",number=n,at=int(self.clock()),report_revision=revision,
                       bases=doc["bases"],scope=scope_of(doc["plan"]),plan=doc["plan"],**doc["models"]["execution"])
            doc.update(state="executing",job=key,decision=dict(action="approve",revision=revision))
            save(dest,doc)
            save(self.jobs/(key+".permit"),req,exclusive=True)
            save(self.jobs/(key+".json"),job,exclusive=True)

    def stop(self, key):
        need(re.fullmatch(r"[1-9]\d*-(fix|live|check)-[a-f0-9]{16}",key))
        (self.jobs/(key+".cancel")).touch(exist_ok=True)

    def process(self, n, row, config, mark):
        try:
            self.advance(n,row,config,mark)
        except ERRORS as error:
            if temporary(error):
                self.overdue(self.state/f"issue-{n}.json",n)
            raise

    def overdue(self, dest, n):
        """An outage keeps work alive, but not beyond its own time, and a repair that failed needs nothing from outside."""
        doc = load(dest) if dest.exists() else {}
        if doc.get("state") != "executing":
            return
        try:
            answer = self.result(doc["job"],"fix",n)
            if answer and answer["state"] != "done":
                self.end_fix(doc,dest)
        except ERRORS as error:
            if not temporary(error):
                self.stop(doc["job"])
                save(dest,dict(doc,state="stale"))

    def advance(self, n, row, config, mark):
        dest = self.state/f"issue-{n}.json"
        old = load(dest) if dest.exists() else {}
        if old.get("state") == "review-ready":
            for kind in ("check","live"):
                self.followup(kind,old,dest)
            return
        if old.get("state") == "rejected":
            return
        if old.get("state") in ("stale","execution-failed"):
            decision = review.decision_for(dest,n,self.state)
            if not decision or decision["action"] not in ("refresh","answer"):
                return
            self.revise(n,decision)
            save(dest,dict(old,state="waiting-gd2"))
            return
        try:
            issue = self.issue(n,row,config["actor"],mark["enabled_at"])
        except ERRORS as error:
            if temporary(error):
                raise
            if old.get("state") == "executing":
                self.stop(old["job"])
                save(dest,dict(old,state="stale"))
            elif old.get("state") == "awaiting-approval":
                save(dest,dict(old,state="held"))
            raise
        doc = dict(project_id=NEXORA,number=n,issue_id=issue["id"],chat_id=row["chat_id"],message=row["message_id"],
                   state="gd2-unclear",title=review.clean(issue["title"][:240]), ticket_digest=review.ticket_digest(issue),
                   models=microbig_models.settings(self.settings)["selected"],rev_sha=None,plan_meta_sha=None,bases={},
                   plan=dict(summary="Cần làm rõ",findings=[],checks=[],questions=["Cần phân tích lại phiếu."],
                             proposed=[],options=[]))
        try:
            self.proposal(doc,issue)
        except ChangedBase:
            doc["plan"]["questions"] = [BASE_CHANGED]
        except ERRORS as error:
            if temporary(error):
                raise
        if doc["state"] == "gd2-unclear":
            ended, doc["attempt"] = self.attempt(n)
            if not ended:
                doc["state"] = "waiting-gd2"
        if old.get("state") == "executing":
            key = old["job"]
            try:
                need({**doc,"state":"executing","job":key,"decision":old["decision"]} == old)
                with gate.lock(self.paths):
                    req = self.request("execute",n,old["decision"]["revision"])
                    need(req == load(self.jobs/(key+".permit")))
                    need((self.jobs/(key+".started")).exists() or self.clock()-req["at"] <= WAIT)
                self.end_fix(old,dest)
            except ERRORS as error:
                if temporary(error):
                    raise
                self.stop(key)
                if isinstance(error,ChangedBase) or doc["plan"]["questions"] == [BASE_CHANGED]:
                    old["plan"]["questions"] = [BASE_CHANGED]
                save(dest,dict(old,state="stale"))
            return
        if old != doc:
            save(dest,doc)
            return
        decision = review.decision_for(dest,n,self.state)
        if not decision:
            return
        action, revision = decision["action"], decision["revision"]
        if action in ("answer","refresh"):
            self.revise(n,decision)
        elif action == "reject":
            save(dest,dict(doc,state="rejected",decision=dict(action=action,revision=revision)))
        elif action == "approve" and doc["state"] == "awaiting-approval":
            self.begin(doc,dest,revision)

    def revise(self, n, decision):
        answers = self.answers(n)
        revision = decision["revision"]
        if answers.get("refresh") == revision:
            return
        answers.update(refresh=revision,asked=int(self.clock()))
        if decision["action"] == "answer":
            need(not contains_secret(decision["note"]))
            answers["items"].append(dict(revision=revision,at=decision["at"],note=decision["note"][:2000]))
        path = self.state/f"answers/{n}.json"
        path.parent.mkdir(mode=0o700,exist_ok=True)
        need(len(files.canonical(answers)) < 65536)
        save(path,answers)

    def tick(self, config, rows, read_at=None):
        self.read_at = self.clock() if read_at is None else read_at
        need(0 <= self.clock()-self.read_at <= 180, "Nguồn đã cũ")
        mark = self.mark(config)
        eligible = set()
        for n,row in rows.items():
            if n <= mark["floor"] or row["chat_id"] not in config["groups"] or row["followups_open"] != 0:
                continue
            try:
                if min(timestamp(row["received_at"]),timestamp(row["created_at"])) <= mark["enabled_at"]:
                    continue
                eligible.add(n)
                self.process(n,row,config,mark)
            except ERRORS:
                print(f"Phiếu {n} chưa đủ dữ liệu hoặc quyền xử lý.",file=sys.stderr)
        for path in self.jobs.glob("*.json"):
            if (re.fullmatch(r"[1-9]\d*-(fix|live|check)-[a-f0-9]{16}",path.stem)
                    and int(path.stem.split("-")[0]) not in eligible and not path.with_suffix(".result").exists()):
                self.stop(path.stem)

    def result(self, key, kind, n):
        need(re.fullmatch(f"{n}-{kind}-[a-f0-9]{{16}}",key))
        job = load(self.jobs/(key+".json"))
        path, started = self.jobs/(key+".result"), self.jobs/(key+".started")
        since, limit = (started.stat().st_mtime,LIMITS[kind]) if started.exists() else (job["at"],WAIT)
        need(not (self.jobs/(key+".cancel")).exists() and job["id"] == key and job["number"] == n
             and job["kind"] == kind and -1 <= self.clock()-since <= limit, "Agent không trả kết quả kịp giờ")
        if not path.exists():
            return None
        files.read_bytes(started,256,mode=0o600)
        answer = load(path,2 << 20)
        required = {"schema","id","kind","number","state","code","reason","result"}
        need(required <= set(answer) <= required | {"files","checks","evidence","unproved"} and answer["schema"] == 1
             and answer["id"] == key and answer["number"] == n and answer["kind"] == kind)
        return answer

    def evidence(self, answer, names):
        evidence = answer["evidence"]
        need(set(evidence) == set(names))
        for name in names:
            data = files.read_bytes(self.jobs/(answer["id"]+"-"+name),8 << 20,mode=0o600)
            need(data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 1000 and files.digest(data) == evidence[name])
        need(len(set(evidence.values())) == len(names))
        return evidence

    def checks(self, answer, repo):
        checks = answer["checks"][repo]
        need([x["name"] for x in checks] == CHECKS[repo] and all(set(x)-{"known"} == {"name","ok","seconds"}
             and x["ok"] is True and type(x["seconds"]) is int and 0 <= x["seconds"] <= 1800
             and known(x) for x in checks))
        return checks

    def end_fix(self, doc, dest):
        n, key = doc["number"], doc["job"]
        answer = self.result(key,"fix",n)
        if answer is None:
            return
        if answer["state"] != "done":
            note = {"base":BASE_CHANGED,"needs_scope":"Cần duyệt lại phạm vi tệp."}.get(
                answer["code"],answer["reason"] if sentence(answer["reason"]) and not contains_secret(answer["reason"])
                               else "Chưa kiểm được bản sửa.")
            save(dest,dict(doc,state="stale" if answer["code"] in ("base","needs_scope") else "execution-failed",
                           plan=dict(doc["plan"],questions=[note])))
            return
        scope, result = scope_of(doc["plan"]), answer["result"]
        need(set(result) == {"status","reason","paths","cause","change","page","steps","reply"}
             and result["status"] == "fixed" and all(sentence(result[k]) for k in ("cause","change","page"))
             and type(result["steps"]) is list and 1 <= len(result["steps"]) <= 12 and all(map(sentence,result["steps"]))
             and not contains_secret(json.dumps(result,ensure_ascii=False))
             and set(answer["files"]) == set(answer["checks"]) == set(scope))
        # GĐ2 has seen the fault on the site. Where it cannot be shown here, the staging site is where the fix is proved.
        unproved = answer.get("unproved")
        need("unproved" not in answer or sentence(unproved) and not contains_secret(unproved))
        evidence = self.evidence(answer,["before.png","after.png"] if unproved is None else [])
        patches, raw = {}, {}
        for repo, paths in scope.items():
            changed = answer["files"][repo]
            need(type(changed) is dict and changed and set(changed) <= set(paths))
            base = doc["bases"][repo]
            originals = {p:self.original(repo,base,p) for p in changed}
            for text in changed.values():
                need(not review.INVISIBLE.search(text) and not re.search(r"[\u200b-\u200f\ufeff]",text))
                if repo == "be":
                    need(not re.search(r"\b(?:Migrate(?:Async)?|EnsureCreated|EnsureDeleted|MigrationBuilder|"
                                       r"ExecuteSql\w*|CreateTable|AlterTable|DropTable|AddColumn|DropColumn)\b", text, re.I))
            patch = review.make_patch(originals,changed)
            review.verify_patch(originals,changed,patch)
            raw[repo] = patch
            patches[repo] = dict(base_sha=base,patch_sha=files.digest(patch),changed=sorted(changed),
                                 checks=self.checks(answer,repo))
        agent = {k:result[k] for k in ("cause","change","page","steps")}
        agent["evidence"] = evidence
        if unproved is not None:
            agent.update(reproduced=False,reason=unproved[:400])
        try:
            doc["reply"] = review.reply_text(result["reply"])
        except ValueError:
            pass
        for repo, paths in scope.items():
            self.check_base(repo,doc["bases"][repo],paths)
        with gate.lock(self.paths):
            need(self.request("execute",n,doc["decision"]["revision"]) == load(self.jobs/(key+".permit")))
            for repo, data in raw.items():
                files.write_bytes(self.state/f"issue-{n}-{repo}.patch",data,mode=0o600)
            save(dest,dict(doc,state="review-ready",patches=patches,agent=agent))

    def followup(self, kind, doc, dest):
        n = doc["number"]
        revision = files.digest(files.read_bytes(dest,131072))
        out = self.state/f"{kind}-{n}.json"
        record = self.jobs/f"{n}-{kind}.active"
        active = load(record) if record.exists() else {}
        key = active.get("job")
        try:
            with gate.lock(self.paths):
                req = self.request(kind,n,revision)
                need(re.fullmatch(r"[a-f0-9]{32}",req["request_id"]))
                if kind == "live":
                    need(req["env"] in ("staging","master") and DIGEST.fullmatch(req["release_id"])
                         and set(req["versions"]) == set(doc["patches"]) and all(map(SHA.fullmatch,req["versions"].values())))
                else:
                    need(req["repo"] in doc["patches"] and req["target"] in ("staging","master")
                         and all(SHA.fullmatch(req[k]) for k in ("head_sha","base_sha","tree_sha")))
                # Cut off between these writes, the request has no job yet and starts over.
                if active.get("request_id") != req["request_id"] or not (self.jobs/(key+".json")).exists():
                    if key:
                        self.stop(key)
                    key = f"{n}-{kind}-{secrets.token_hex(8)}"
                    job = dict(schema=1,id=key,number=n,kind=kind,at=int(self.clock()),report_revision=revision,
                               bases=doc["bases"],scope=scope_of(doc["plan"]),plan=doc["plan"],
                               live=req,**doc["models"]["execution"])
                    save(record,dict(request_id=req["request_id"],job=key))
                    save(self.jobs/(key+".permit"),req,exclusive=True)
                    save(self.jobs/(key+".json"),job,exclusive=True)
                    return
                if out.exists() and load(out)["request_id"] == req["request_id"]:
                    return
                need(req == load(self.jobs/(key+".permit")))
        except ERRORS as error:
            if temporary(error):
                return
            if key and not (self.jobs/(key+".result")).exists():
                self.stop(key)
            return
        # From here on the request stands, so it always gets an answer: package B waits for one.
        try:
            answer = self.result(key,kind,n)
            if answer is None:
                return
            response = self.answer(kind,doc,req,key,answer)
        except ERRORS as error:
            self.stop(key)
            reason = str(error) if type(error) is ValueError and str(error) != MISSING and sentence(str(error)) else UNUSABLE
            response = self.answer(kind,doc,req,key,dict(state="failed",reason=reason))
        try:
            with gate.lock(self.paths):
                need(self.request(kind,n,revision) == req)
                save(out,response)
        except ERRORS:
            pass

    def answer(self, kind, doc, req, key, answer):
        ok = answer["state"] == "done"
        need(ok or sentence(answer["reason"]))
        if kind == "check":
            return dict(req,state="done" if ok else "failed",checks=self.checks(answer,req["repo"]) if ok else [],
                        reason="" if ok else answer["reason"][:400])
        result = answer["result"] if ok else dict(status="unsure",note=answer["reason"])
        need(result["status"] in ("fixed","still","unsure") and sentence(result["note"]) and not contains_secret(result["note"]))
        evidence = {} if result["status"] == "unsure" else self.evidence(answer,["live.png"])
        return dict(schema=1,number=doc["number"],request_id=req["request_id"],env=req["env"],release_id=req["release_id"],
                    state="done" if ok else "failed",verdict=result["status"],note=result["note"][:400],
                    evidence=dict(evidence,job=key),at=int(self.clock()))


def authorized(paths, state, key, clock=time.time):
    match = re.fullmatch(r"([1-9]\d*)-(fix|live|check)-[a-f0-9]{16}",key)
    need(match)
    n, kind = int(match[1]), match[2]
    app = Review(state,None,paths,None,None,clock)
    with gate.lock(paths):
        job = load(app.jobs/(key+".json"))
        raw = files.read_bytes(state/f"issue-{n}.json",131072,mode=0o600)
        report = json.loads(raw)
        need(job["id"] == key and job["kind"] == kind and job["number"] == report["number"] == n
             and job["scope"] == scope_of(report["plan"]) and job["plan"] == report["plan"]
             and job["bases"] == report["bases"] and report["project_id"] == NEXORA
             and report["models"]["execution"] == dict(model=job["model"],effort=job["effort"])
             and not (app.jobs/(key+".cancel")).exists())
        req = app.request("execute" if kind == "fix" else kind,n,job["report_revision"])
        need(req == load(app.jobs/(key+".permit")))
        if kind == "fix":
            need((app.jobs/(key+".started")).exists() or clock()-req["at"] <= WAIT)
            need(report["state"] == "executing" and report.pop("job") == key
                 and report.pop("decision") == dict(action="approve",revision=job["report_revision"]))
            report["state"] = "awaiting-approval"
            need(files.digest(files.canonical(report)+b"\n") == job["report_revision"])
        else:
            need(report["state"] == "review-ready" and files.digest(raw) == job["report_revision"]
                 and job["live"] == req and load(app.jobs/f"{n}-{kind}.active")["job"] == key)


def main():
    paths = files.Paths(P.delivery)
    if len(sys.argv) == 3 and sys.argv[1] == "permit":
        authorized(paths,P.reports,sys.argv[2])
        return
    need(sys.argv[1:] in (["init"],["tick"]))
    if sys.argv[1] == "tick" and not (P.reports/"start.json").exists():
        return
    database = Path(load_database_path("/etc/tg-triage/listener.toml"))
    config = config_for(database)
    token = (Path(os.environ["CREDENTIALS_DIRECTORY"])/"github-read").read_text().strip()
    need(token)
    github = {repo.key:GitHub(token,api=repo.api) for repo in P.repositories}
    app = Review(P.reports,Path("/data/agentfleet/gd2"),paths,github,profile(MICROBIG).reports)
    if sys.argv[1] == "init":
        app.init(config)
    else:
        mark = app.mark(config)
        read_at = time.time()
        app.tick(config,source_rows(config,database,mark["floor"]),read_at)


if __name__ == "__main__":
    try:
        main()
    except gate.LockBusy:
        sys.exit(75)  # the Agent asks again instead of dropping its work
    except (*ERRORS, sqlite3.Error):
        sys.exit("Không xác nhận được nguồn, phiên hoặc quyền Nexora.")
