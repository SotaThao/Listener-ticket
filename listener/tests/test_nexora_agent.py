"""The two handoffs around an untrusted Agent, without any external service."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from tg_triage import delivery_files as files, delivery_gate as gate
from tg_triage.delivery_github import GitHubError
from tg_triage.delivery_profiles import profile, NEXORA
from tg_triage.nexora_intake import allowed
from tools.microbig_review import nexora_review as nx

P = profile(NEXORA)
BE = P.repository("be")
BASES = {"be": "b"*40, "fe": "f"*40}
REV = "a"*64
CONFIG = dict(groups=[-10], ops_group=-11, actor=42)
PLAN = dict(status="ready", summary="Thiếu bộ lọc", findings=[
    dict(repo="fe", path="src/x.ts", observation="Sai giá trị")],
    proposed=["Khôi phục"], checks=["Tải lại"], questions=[], options=[])
ROW = dict(chat_id=-10, message_id=7, received_at="2026-01-01T00:00:01Z",
           created_at="2026-01-01T00:00:02Z", kind="bug", followups_open=0)
T = 1767225600


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    files.write_bytes(path, value if isinstance(value, bytes) else files.canonical(value), mode=0o600)


class Review(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / "review"
        self.state.mkdir()
        self.dest = self.state / "issue-5.json"
        self.jobs = self.state / "jobs"
        self.jobs.mkdir()
        self.ticket = self.root / "gd2/bug/ticket-5"
        self.paths = files.Paths(self.root / "delivery").create()
        self.now = T
        self.gh = {repo.key: Mock() for repo in P.repositories}
        self.app = nx.Review(self.state, self.root / "gd2", self.paths, self.gh, self.root / "models", lambda: self.now)
        body = f"<!-- tg:-10:7 -->\n\n<!-- gd2-native-result:start -->\n<!-- gd2-native-rev:{REV} -->\nOK\n<!-- gd2-native-result:end -->\n"
        self.issue = dict(id=200, number=5, repository_url=BE.api, html_url="https://github.com/"+BE.name+"/issues/5",
                          title="Bộ lọc", state="open", created_at=ROW["created_at"], user=dict(id=42),
                          labels=[dict(name=x) for x in ["bug","source:telegram","triage"]], body=body)
        self.tips = BASES.copy()
        self.api = {"/issues/5":self.issue, "/issues?state=all&sort=created&direction=desc&per_page=100":
                    [dict(number=4,repository_url=BE.api)]}
        for repo in P.repositories:
            def get(path, r=repo):
                if path == "":
                    return dict(id=r.id, full_name=r.name, archived=False)
                if path == "/git/ref/heads/master":
                    return dict(object=dict(type="commit",sha=self.tips[r.key]))
                return self.api[path]
            self.gh[repo.key].get.side_effect = get
        self.app.init(CONFIG)
        self.now += 5
        self.progress = dict(status="published", revision=1, issue_number=5, ticket_ref=BE.name+"#5",
                             publish=dict(published=True, revSha=REV, issueNumber=5, body_sha=files.digest(body)))
        self.task = self.ticket / "TASK.md"
        put(self.task, f"# {BE.name} · bug · #5 · v1\n\n<!-- {REV} -->\n".encode())
        self.progress["publish"]["task_sha"] = files.digest(self.task.read_bytes())
        put(self.ticket / "logs/progress.json", self.progress)
        put(self.ticket / "RESULT.md", b"OK")
        self.plan(PLAN)
        self.app.original = Mock(return_value="const x = 1;\n")

    def plan(self, value):
        put(self.ticket / "PLAN.json", value)
        put(self.ticket / "plan-meta.json", dict(rev_sha=REV, bases=BASES,
            plan_sha=files.digest((self.ticket / "PLAN.json").read_bytes()), result_sha=files.digest(b"OK")))

    def tick(self, row=ROW):
        self.app.tick(CONFIG, {5:row, 4:row})
        self.assertFalse((self.state / "issue-4.json").exists())
        return json.loads(self.dest.read_bytes()) if self.dest.exists() else {}

    def approve(self, action="approve"):
        revision = files.digest(self.dest.read_bytes())
        put(self.state / f"decisions/5-{revision}.json",dict(number=5, revision=revision, action=action,
            actor="admin-ui."+"a"*12, at=self.now))
        return revision

    def grant(self, revision):
        self.ledger = gate.new_ledger()
        gate.write_ledger(self.paths, self.ledger)
        self.store = "9"*32
        mark = json.loads((self.state / "start.json").read_bytes())
        files.write_json(self.paths.state,dict(schema=1, store_id=self.store, ledger_id=self.ledger["ledger_id"],
            generation=mark["generation"], enabled=True, enabled_disable=0, resumed_stop=0, auto_merge=False,
            auto_merge_off=0, auto_send=False, auto_send_off=0, ops_alert=False, ops_off=0))
        self.granted = dict(schema=1, number=5, report_revision=revision, store_id=self.store,
                            vector=gate.vector(self.ledger,[5]), at=self.now)
        put(self.paths.fixes/"execute-5.json",self.granted)
        put(self.state/"decisions/gd3-enabled.json",dict(on=True, actor="admin-ui."+"a"*12,at=self.now))

    def test_start_once_no_old_or_unready_source(self):
        mark = (self.state/"start.json").read_bytes()
        self.app.init(CONFIG)
        self.assertEqual(mark, (self.state/"start.json").read_bytes())
        self.assertRegex(json.loads(mark)["generation"],"^[a-f0-9]{32}$")
        for row in (dict(ROW, chat_id=-11), dict(ROW, followups_open=1), dict(ROW, received_at="2026-01-01T00:00:00Z")):
            self.assertFalse(self.tick(row))
        with self.assertRaises(ValueError):
            self.app.tick(dict(CONFIG,groups=[-12]),{5:ROW})
        self.assertFalse(self.dest.exists())

    def history(self):
        repo = self.root/"mirror"
        repo.mkdir()
        def git(*args):
            return subprocess.check_output(["git","-c","user.name=test","-c","user.email=test@localhost",
                                            *args],cwd=repo,text=True).strip()
        git("init","-q")
        def commit(path,text,parents=()):
            put(repo/path,text)
            git("add",".")
            return git("commit-tree",git("write-tree"),*parents,"-m","snapshot")
        base = commit("src/x.ts",b"const x = 1;\n")
        self.app.mirror = lambda repo_key: repo/".git"
        meta = load_json(self.ticket/"plan-meta.json")
        meta["bases"]["fe"] = self.tips["fe"] = base
        put(self.ticket/"plan-meta.json",meta)
        return base,commit

    def test_r1_unrelated_master_pushes_keep_approval_and_patch_parent(self):
        base, commit = self.history()
        doc = self.tick()
        self.tips["fe"] = commit("src/other.ts",b"new",["-p",base])
        self.assertEqual(self.tick(),doc)
        result = self.run_fix()
        self.assertEqual(result["state"],"review-ready")
        self.assertEqual(result["patches"]["fe"]["base_sha"],base)

    def test_r1_changed_during_analysis_is_explained_even_without_a_receipt_for_the_plan(self):
        (self.ticket/"plan-meta.json").unlink()
        reason = "Tệp đã duyệt vừa đổi trên master, cần phân tích lại"
        put(self.ticket/"logs/progress.json",dict(self.progress,plan_problem=reason))
        self.assertIn(reason,self.tick()["plan"]["questions"])

    def test_r1_recheck_after_patch_verification_precedes_publication(self):
        base, commit = self.history()
        tip = commit("src/x.ts",b"changed",["-p",base])
        def late(answer):
            original = self.app.original
            def read_original(*args):
                if original.call_count >= 1:
                    self.tips["fe"] = tip
                return original(*args)
            original.reset_mock()
            self.app.original = read_original
        result = self.run_fix(late)
        self.assertEqual(result["state"],"stale")
        self.assertFalse(list(self.state.glob("*.patch")))

    def test_r1_changed_file_after_start_and_rewritten_history_close_approval(self):
        base, commit = self.history()
        self.tips["fe"] = commit("src/other.ts",b"new")
        self.assertNotEqual(self.tick()["state"],"awaiting-approval")
        self.tips["fe"] = base
        def during(answer):
            self.tips["fe"] = commit("src/x.ts",b"changed",["-p",base])
        result = self.run_fix(during)
        self.assertNotEqual(result["state"],"review-ready")
        self.assertIn("Tệp đã duyệt vừa đổi trên master, cần phân tích lại",result["plan"]["questions"])
        self.assertFalse(list(self.state.glob("*.patch")))

    def test_native_progress_may_be_group_readable_but_never_group_writable(self):
        progress = self.ticket/"logs/progress.json"
        progress.chmod(0o640)
        self.assertEqual(self.tick()["state"],"awaiting-approval")
        progress.chmod(0o660)
        self.assertNotEqual(self.tick()["state"],"awaiting-approval")

    def test_a_queued_but_expired_grant_cannot_start(self):
        self.tick()
        self.grant(self.approve())
        key = self.tick()["job"]
        self.now += 7201
        self.assertNotEqual(self.tick()["state"],"executing")
        self.assertTrue((self.jobs/(key+".cancel")).is_file())

    def test_receipt_bound_to_exact_bytes_answers_and_bases(self):
        self.assertEqual(self.tick()["state"],"awaiting-approval")
        for path, bad in [
            (self.ticket/"PLAN.json", b"{}"), (self.ticket/"RESULT.md", b"other"),
            (self.task, self.task.read_bytes().replace(REV.encode(), b"0"*64)),
            (self.task, self.task.read_bytes()+b"changed"),
            (self.ticket/"logs/progress.json", dict(self.progress,status="done",publish=dict(reason="already_published"))),
            (self.ticket/"logs/progress.json", dict(self.progress,answers=1))]:
            old = path.read_bytes()
            put(path,bad)
            self.assertNotEqual(self.tick()["state"],"awaiting-approval")
            put(path,old)
        self.issue["body"] += "changed"
        self.assertNotEqual(self.tick()["state"],"awaiting-approval")

    def test_nothing_starts_or_stops_while_the_mirror_or_github_lags(self):
        doc = self.tick()
        self.tips["fe"] = "1"*40  # pushed a moment ago, the mirror does not have it yet
        self.assertEqual(self.tick(),doc)
        self.grant(self.approve())
        self.assertEqual(self.tick(),doc)
        self.assertFalse(list(self.jobs.iterdir()))
        self.tips.update(BASES)
        doc = self.tick()
        self.assertEqual(doc["state"],"executing")
        read = self.gh["be"].get.side_effect
        def lost(path):
            raise GitHubError(503)
        self.gh["be"].get.side_effect = lost
        self.assertEqual(self.tick(),doc)
        self.gh["be"].get.side_effect = read
        self.tips["fe"] = "1"*40
        self.assertEqual(self.tick(),doc)
        self.tips.update(BASES)
        with patch.object(nx.gate,"check",side_effect=gate.LockBusy):
            self.assertEqual(self.tick(),doc)
        self.assertEqual(self.tick(),doc)
        self.assertFalse(list(self.jobs.glob("*.cancel")))
        def gone(path):
            raise GitHubError(404)
        self.gh["be"].get.side_effect = gone
        self.assertEqual(self.tick()["state"],"stale")
        self.assertTrue(list(self.jobs.glob("*.cancel")))

    def test_an_outage_does_not_hide_a_failed_or_overdue_repair(self):
        def lost(path):
            raise GitHubError(503)
        def outage(answer):
            self.gh["be"].get.side_effect = lost
        def failed(answer):
            outage(answer)
            for k in ("files","checks","evidence"):
                del answer[k]
            answer.update(state="failed",code="checks",reason="fe · test không đạt",result=None)
        self.assertEqual(self.run_fix(failed)["state"],"execution-failed")
        self.setUp()
        self.assertEqual(self.run_fix(outage)["state"],"executing")
        self.now += 6100
        self.assertEqual(self.tick()["state"],"stale")
        self.assertTrue(list(self.jobs.glob("*.cancel")))

    def test_a_repeated_analysis_that_fails_again_can_be_repeated(self):
        (self.ticket/"plan-meta.json").unlink()
        first = self.tick()
        self.assertEqual(first["state"],"gd2-unclear")
        seen = {self.approve("refresh")}
        for status in ("failed","published"):
            self.tick()
            self.assertEqual(self.tick()["state"],"waiting-gd2")
            for old in (dict(status=status,started_at=self.now-60),dict(status="running",started_at=self.now),
                        dict(status="queued",started_at=self.now)):
                put(self.ticket/"logs/progress.json",dict(self.progress,**old))
                self.assertEqual(self.tick()["state"],"waiting-gd2",old)
            put(self.ticket/"logs/progress.json",dict(self.progress,status=status,started_at=self.now))
            again = self.tick()
            self.assertEqual(again["state"],"gd2-unclear")
            self.assertEqual(self.tick(),again)
            self.now += 60
            revision = self.approve("refresh")
            self.assertNotIn(revision,seen)
            seen.add(revision)

    def test_issue_must_be_open_matching_and_eligible(self):
        for bad in [dict(state="closed"),dict(user=dict(id=41)),dict(labels=[dict(name="needs-human")]),
                    dict(created_at="2025-01-01T00:00:00Z"),dict(repository_url="wrong"),dict(html_url="wrong")]:
            old = self.issue.copy()
            self.issue.update(bad)
            self.assertNotEqual(self.tick().get("state"),"awaiting-approval")
            self.issue.update(old)

    def test_forbidden_paths_and_reanalysis(self):
        for path in ["backend/x/Migrations/Fix.cs","backend/XModelSnapshot.cs","backend/appsettings.cs",
                     "backend/Dockerfile.cs","backend/x.sql.cs","backend/../x.cs","backend/tests/Seed.cs","src/x.ts"]:
            self.plan(dict(PLAN,findings=[dict(repo="be",path=path,observation="x")]))
            self.assertEqual(self.tick()["state"],"gd2-unclear",path)
        (self.ticket/"plan-meta.json").unlink()
        self.assertEqual(self.tick()["state"],"gd2-unclear")
        revision = self.approve("refresh")
        self.tick()
        self.assertEqual(json.loads((self.state/"answers/5.json").read_bytes())["refresh"],revision)
        self.assertFalse(list(self.jobs.iterdir()))

    def test_no_job_without_matching_permission_and_switch(self):
        self.tick()
        revision = self.approve()
        self.tick()
        self.assertFalse(list(self.jobs.iterdir()))
        self.grant("0"*64)
        self.tick()
        self.assertFalse(list(self.jobs.iterdir()))
        self.grant(revision)
        switch = self.state/"decisions/gd3-enabled.json"
        switch.unlink()
        self.tick()
        self.assertFalse(list(self.jobs.iterdir()))
        put(switch,dict(on=1,actor="x",at=self.now))
        self.tick()
        self.assertFalse(list(self.jobs.iterdir()))
        self.grant(revision)
        self.assertEqual(self.tick()["state"],"executing")
        self.tick()
        job, = self.jobs.glob("*.json")
        self.assertEqual(json.loads(job.read_bytes())["scope"],{"fe":["src/x.ts"]})
        self.ledger["stop"] += 1
        gate.write_ledger(self.paths,self.ledger)
        self.tick()
        self.assertTrue(job.with_suffix(".cancel").exists())
        self.assertFalse(list(self.state.glob("*.patch")))

    def test_wrong_owner_decision_or_ticket_after_queue_stops_the_job(self):
        self.tick()
        revision = self.approve()
        self.grant(revision)
        key = self.tick()["job"]
        self.issue["state"] = "closed"
        self.assertNotEqual(self.tick()["state"],"executing")
        self.assertTrue((self.jobs/(key+".cancel")).is_file())

    def test_approval_must_be_bound_to_queue_bytes(self):
        self.tick()
        self.grant(self.approve())
        job = self.tick()["job"]
        path = self.jobs/(job+".json")
        nx.authorized(self.paths,self.state,job,self.app.clock)
        put(path,dict(load_json(path),scope={"fe":["src/new.ts"]}))
        with self.assertRaises(ValueError):
            nx.authorized(self.paths,self.state,job,self.app.clock)

    def test_scope_failure_requires_another_analysis(self):
        def stop(answer):
            answer.update(state="stopped",code="needs_scope")
        doc = self.run_fix(stop)
        self.assertEqual(doc["state"],"stale")
        revision = self.approve("refresh")
        self.tick()
        self.assertEqual(load_json(self.state/"answers/5.json")["refresh"],revision)
        self.assertFalse(list(self.state.glob("*.patch")))

    def test_wrong_generation_or_stale_read_never_queues(self):
        self.tick()
        self.grant(self.approve())
        files.write_json(self.paths.state,dict(gate.read_state(self.paths),generation="0"*32))
        self.tick()
        self.assertFalse(list(self.jobs.iterdir()))
        self.assertRaises(ValueError,self.app.tick,CONFIG,{5:ROW},self.now-181)

    def test_both_languages_accept_the_same_paths(self):
        names = ["Service/X","Latest","DeploymentService","app/[id]/index","(shop)/page","Pay/PayTests","Pay/PayTest","X.Tests/Demo","tests/X",
                 "Migrations/X","XModelSnapshot","ci/x","infra","docker-x","x.sql","settings","a b","../x",".env","a//x","bin/x","_layout","-x","é"]
        paths = [(r,(f"backend/{n}.cs" if r == "be" else f"src/{n}.tsx")) for r in ("be","fe") for n in names]
        code = "import {allowed} from './gd2-native/nexora.mjs'; console.log(JSON.stringify(JSON.parse(process.argv[1]).map(p=>allowed(...p))))"
        node = json.loads(subprocess.check_output(["node","--input-type=module","-e",code,json.dumps(paths)]))
        self.assertEqual([(p,allowed(*p)) for p in paths],[(p,ok) for p,ok in zip(paths,node)])
        self.assertTrue(allowed("fe","src/app/[id]/index.tsx") and allowed("fe","src/(shop)/page.tsx") and allowed("be","backend/Latest.cs"))
        self.assertFalse(allowed("be","backend/Pay/PayTests.cs") or allowed("xx","src/x.ts"))

    def test_nodes_and_profile_agree(self):
        code = "import {REPOS,STATE,WORK} from './gd2-native/nexora.mjs'; console.log(JSON.stringify([REPOS,STATE,WORK]))"
        repos, state, work = json.loads(subprocess.check_output(["node","--input-type=module","-e",code]))
        self.assertEqual((state,work),(str(P.reports),str(P.work)))
        self.assertEqual(repos,{r.key:dict(name=r.name,id=r.id,**dict(r.sites)) for r in P.repositories})

    def test_source_requires_unique_root_across_groups(self):
        db = self.root / "db"
        with sqlite3.connect(db) as conn:
            conn.executescript(f"""
                CREATE TABLE followup_roots(root_key,chat_id,source_message_id,group_key,case_key,issue_number);
                CREATE TABLE messages(chat_id,message_id,type,issue_number,issue_url,case_key,group_key,decision,github_called_at,received_at,text);
                CREATE TABLE cases(chat_id,case_key,issue_number,issue_url,status);
                CREATE TABLE groups(chat_id,case_key,group_key,issue_number,issue_url,status,decision,github_called_at);
                CREATE TABLE followup_jobs(root_key,status);
                INSERT INTO followup_roots VALUES(1,-10,7,1,1,5);
                INSERT INTO messages VALUES(-10,7,'bug',5,'{self.issue["html_url"]}',1,1,'issue','{ROW["created_at"]}','{ROW["received_at"]}','x');
                INSERT INTO cases VALUES(-10,1,5,'{self.issue["html_url"]}','done');
                INSERT INTO groups VALUES(-10,1,1,5,'{self.issue["html_url"]}','done','issue',1);
            """)
            self.assertEqual(nx.source_rows(CONFIG,db,4)[5]["chat_id"],-10)
            conn.execute("INSERT INTO followup_roots VALUES(2,-20,8,2,2,5)")
            conn.commit()
            self.assertEqual(nx.source_rows(CONFIG,db,4),{})

    def begin(self, job, at=None):
        path = self.jobs/(job+".started")
        put(path,b"")
        os.utime(path,(at or self.now,)*2)

    def run_fix(self, bad=None):
        self.tick()
        revision = self.approve()
        self.grant(revision)
        job = self.tick()["job"]
        self.begin(job)
        result = dict(status="fixed",reason="",paths=[],cause="Sai giá trị",change="Sửa bộ lọc",
                      page="/",steps=["Tải lại"],reply="Đã sửa bộ lọc")
        evidence = {}
        for name in ("before.png","after.png"):
            content = b"\x89PNG\r\n\x1a\n"+name.encode()*150
            put(self.jobs/(job+"-"+name),content)
            evidence[name] = files.digest(content)
        answer = dict(schema=1,id=job,kind="fix",number=5,state="done",code="",reason="",result=result,
                      files={"fe":{"src/x.ts":"const x = 2;\n"}},evidence=evidence,
                      checks={"fe":[dict(name=x,ok=True,seconds=1) for x in
                                    ["install","typecheck","test","lint:tokens","build:staging"]]})
        if bad:
            bad(answer)
        put(self.jobs/(job+".result"),answer)
        return self.tick()

    def test_known_faults_of_the_source_travel_with_the_patch_and_a_reason_reaches_the_owner(self):
        doc = self.run_fix(lambda a: a["checks"]["fe"][1].update(known=14))
        self.assertEqual((doc["state"],doc["patches"]["fe"]["checks"][1]["known"]),("review-ready",14))

    def test_the_reason_of_a_failed_check_reaches_the_owner(self):
        for reason, shown in (("fe · typecheck thêm lỗi: src/x.ts TS2322","TS2322"),("ghp_"+"x"*36,"Chưa kiểm được")):
            with self.subTest(shown):
                self.setUp()
                def fail(a):
                    for k in ("files","checks","evidence"):
                        del a[k]
                    a.update(state="failed",code="checks",reason=reason,result=None)
                doc = self.run_fix(fail)
                self.assertEqual(doc["state"],"execution-failed")
                self.assertIn(shown,doc["plan"]["questions"][0])

    def test_only_verified_patch_reaches_review(self):
        doc = self.run_fix()
        self.assertEqual(doc["state"],"review-ready",doc)
        patch = (self.state/"issue-5-fe.patch").read_bytes()
        self.assertEqual(doc["patches"]["fe"]["patch_sha"],files.digest(patch))
        self.assertIn(b"+const x = 2;",patch)
        self.assertEqual(self.tick(),doc)

    def test_a_fix_without_reproduction_says_so_and_carries_no_pictures(self):
        def unproved(answer):
            answer.update(unproved="Chưa có phiên đăng nhập cho vai này.",evidence={})
        doc = self.run_fix(unproved)
        self.assertEqual(doc["state"],"review-ready")
        self.assertEqual((doc["agent"]["reproduced"],doc["agent"]["evidence"]),(False,{}))
        self.assertIn("phiên",doc["agent"]["reason"])
        for change in (dict(unproved="",evidence={}),dict(unproved="x"),dict(evidence={})):
            with self.subTest(change=change):
                self.setUp()
                self.assertNotEqual(self.run_fix(lambda answer:answer.update(change))["state"],"review-ready")

    def test_a_queued_job_may_wait_and_its_time_counts_from_the_start(self):
        def late(answer):
            self.now += 5000
            self.begin(answer["id"])
            self.now += 5900
        self.assertEqual(self.run_fix(late)["state"],"review-ready")

    def test_a_finished_report_stays_the_same_whatever_the_team_does(self):
        self.run_fix()
        raw = self.dest.read_bytes()
        self.tips["fe"] = "9"*40
        for change in (dict(state="closed"),dict(title="Khác",labels=[]),dict(body="đã sửa tay"),dict(user=dict(id=1))):
            self.issue.update(change)
            self.tick()
            self.assertEqual(self.dest.read_bytes(),raw)
        self.gh["be"].get.side_effect = ValueError
        self.tick()
        self.assertEqual(self.dest.read_bytes(),raw)

    def ask(self, kind, request_id):
        req = dict(self.granted,request_id=request_id,at=self.now)
        if kind == "live":
            req.update(report_revision=files.digest(self.dest.read_bytes()),release_id="e"*64,env="staging",versions={"fe":"7"*40})
        else:
            del req["report_revision"]
            req.update(repo="fe",target="master",head_sha="9"*40,base_sha="2"*40,tree_sha="3"*40)
        put(self.paths.fixes/f"{kind}-5.json",req)
        self.tick()
        return load_json(self.jobs/f"5-{kind}.active")["job"]

    def test_every_standing_request_gets_an_answer(self):
        self.run_fix()
        failed = lambda job, kind: put(self.jobs/(job+".result"),dict(schema=1,id=job,kind=kind,number=5,state="failed",
                                                                       code="checks",reason="fe · test không đạt",result=None))
        def lost(job, kind):
            self.begin(job)
            self.now += 2200
        def never(job, kind):
            self.now += 7201
        def broken(job, kind):
            self.begin(job)
            put(self.jobs/(job+".result"),b"{}")
        def cancelled(job, kind):
            self.app.stop(job)
        def refused(job, kind):
            self.begin(job)
            failed(job,kind)
        for i, (kind, happens, words) in enumerate((k, h, w) for k in ("live","check") for h, w in (
                (lost,"kịp giờ"),(never,"kịp giờ"),(broken,"không trả"),(cancelled,"không trả"),(refused,"fe · test"))):
            with self.subTest(kind=kind,happens=happens.__name__):
                job = self.ask(kind,f"{i:032x}")
                self.tick()
                out = self.state/f"{kind}-5.json"
                self.assertFalse(out.exists() and load_json(out)["request_id"] == f"{i:032x}")
                happens(job,kind)
                self.tick()
                answer = load_json(out)
                self.assertEqual((answer["request_id"],answer["state"]),(f"{i:032x}","failed"))
                self.assertIn(words,(answer["note"] if kind == "live" else answer["reason"]).replace("Agent không trả","không trả"))
                self.assertNotEqual(self.ask(kind,f"{i+100:032x}"),job)

    def test_a_request_cut_off_before_its_job_was_written_starts_over(self):
        self.run_fix()
        for i, (kind, last) in enumerate((k,s) for k in ("live","check") for s in (".permit",".json")):
            with self.subTest(kind=kind,last=last):
                job = self.ask(kind,f"{i:032x}")
                for suffix in (".permit",".json")[(last == ".json"):]:
                    (self.jobs/(job+suffix)).unlink()
                self.tick()
                new = load_json(self.jobs/f"5-{kind}.active")["job"]
                self.assertNotEqual(new,job)
                self.assertTrue((self.jobs/(new+".json")).exists() and (self.jobs/(new+".permit")).exists())
                self.tick()
                self.assertEqual(load_json(self.jobs/f"5-{kind}.active")["job"],new)

    def test_missing_check_or_changed_path_never_reaches_patch(self):
        for change in (lambda a:a["checks"]["fe"].pop(),lambda a:a["files"]["fe"].update({"src/y.ts":"x"}),
                       lambda a:a["evidence"].pop("after.png"),lambda a:a.update(number=4),
                       lambda a:a["checks"]["fe"][0].update(ok=1)):
            with self.subTest(case=change):
                self.setUp()
                self.assertNotEqual(self.run_fix(change)["state"],"review-ready")
                self.assertFalse(list(self.state.glob("*.patch")))

    def test_late_result_and_cancellation_are_refused(self):
        def late(answer):
            self.now += 6100
        self.assertNotEqual(self.run_fix(late)["state"],"review-ready")
        self.assertFalse(list(self.state.glob("*.patch")))

    def test_stop_during_missing_source_cancels_job(self):
        self.tick()
        self.grant(self.approve())
        job = self.tick()["job"]
        self.app.tick(CONFIG,{})
        self.assertTrue((self.jobs/(job+".cancel")).exists())
        self.assertFalse(list(self.state.glob("*.patch")))

    def test_check_and_live_requests_are_bound_to_request_and_authority(self):
        self.assertEqual(self.run_fix()["state"],"review-ready")
        revision = files.digest(self.dest.read_bytes())
        live = dict(self.granted,report_revision=revision,request_id="1"*32,release_id="e"*64,
                    env="staging",versions={"fe":"7"*40})
        check = dict(self.granted,request_id="2"*32,repo="fe",target="master",
                     head_sha="9"*40,base_sha="2"*40,tree_sha="3"*40)
        del check["report_revision"]
        for kind,req in (("live",live),("check",check)):
            path = self.paths.fixes/f"{kind}-5.json"
            put(path,dict(req,number=6))
            self.tick()
            self.assertFalse(list(self.jobs.glob(f"5-{kind}-*.json")))
            put(path,req)
            self.tick()
            job, = self.jobs.glob(f"5-{kind}-*.json")
            self.assertEqual(load_json(job)["live"],req)
            self.begin(job.stem)
            answer = dict(schema=1,id=job.stem,kind=kind,number=5,state="done",code="",reason="",result={})
            if kind == "check":
                answer.update(checks={"fe":load_json(self.dest)["patches"]["fe"]["checks"]})
            else:
                png = b"\x89PNG\r\n\x1a\n"+b"0"*2000
                put(self.jobs/(job.stem+"-live.png"),png)
                answer.update(result=dict(status="fixed",note="Đã thấy bộ lọc"),evidence={"live.png":files.digest(png)})
            put(job.with_suffix(".result"),answer)
            self.tick()
            receipt = load_json(self.state/f"{kind}-5.json")
            self.assertEqual(receipt["state"],"done")
            self.assertEqual(receipt["request_id"],req["request_id"])
            if kind == "live":
                self.assertEqual(receipt["verdict"],"fixed")
                self.assertEqual(receipt["release_id"],live["release_id"])
            else:
                self.assertEqual(receipt["tree_sha"],check["tree_sha"])


def load_json(path):
    return json.loads(path.read_bytes())
