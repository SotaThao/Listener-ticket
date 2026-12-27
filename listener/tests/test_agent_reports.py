"""Offline-only trigger and Admin tests. No network access outside the test HTTP server."""
import importlib.util
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tg_triage import admin
from tests import test_admin_service as service
from tests.delivery_support import agent_jobs, gd2_folder

SPEC = importlib.util.spec_from_file_location(
    "microbig_review", Path(__file__).resolve().parents[1] / "tools" / "microbig_review" / "review.py")
worker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(worker)
FILE = "src/components/Gallery.tsx"
BASE = dict(repo=worker.RID, group=worker.GROUP, generation=worker.GEN, floor=33)
ROOT = (34, 77, "task")
ISSUE = dict(number=34, id=12345, title="Bố cục ảnh", state="open",
             html_url=worker.WEB + "/issues/34", repository_url=worker.API,
             user=dict(id=worker.ACTOR), labels=[dict(name=n) for n in ("source:telegram", "task")],
             body=f"<!-- tg:{worker.GROUP}:77 -->\nĐổi vị trí nút xem ảnh.")
PLAN = dict(ui=False, questions=[], proposed=["Giữ nguồn ảnh"], summary="Kiểm tra ảnh",
            findings=[dict(path=FILE, observation="Nút mở ảnh")], checks=["Kiểm tra trên điện thoại"],
            screen="", layout=[])
GD2 = dict({k: PLAN[k] for k in ("summary", "findings", "proposed", "checks", "questions")}, status="ready")


class SourceAreaTests(unittest.TestCase):
    def test_a_plan_may_change_checks_but_no_script_that_holds_the_token(self):
        inside = ["src/app/[[...slug]]/page.tsx", "scripts/postbuild.mjs", "scripts/verify.mjs", "tests/website.spec.ts",
                  "scripts/prototype/publication.mjs", "content/articles.json", "package.json"]
        outside = ["scripts/prototype/published.mjs", "scripts/content-pull.mjs", "scripts/staff-bootstrap.mjs", "scripts/lib/db.mjs",
                   ".github/workflows/prototype.yml", "wrangler.jsonc", "package-lock.json", "scripts/secrets.mjs", "tests/run.sh"]
        tree = [dict(path=p, sha="b"*40, type="blob", mode="100644", size=9) for p in inside + outside]
        with patch.object(worker, "get", return_value=dict(truncated=False, tree=tree)):
            self.assertEqual(sorted(worker.source_index("a"*40)[1]), sorted(inside))


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(worker, "STATE", self.path))
        self.enterContext(patch.object(worker, "FOLDERS", self.path / "folders"))
        self.dest = self.path / "issue-34.json"
        worker.save(self.path / "start.json", BASE)
        (self.path / "jobs").mkdir()
        self.enterContext(patch.object(worker, "token", return_value="test"))
        self.enterContext(patch.object(worker, "identity"))
        self.enterContext(patch.object(worker, "get", return_value=ISSUE))
        self.enterContext(patch.object(worker, "source_index", return_value=("a"*40, {FILE:"b"*40})))
        self.enterContext(patch.object(worker, "candidates", return_value=[ROOT]))
        self.gd2()

    def gd2(self, plan=GD2, **options):
        gd2_folder(self.path / "folders", 34, plan, kind="task", **options)

    def jobs(self, kind="fix"):
        return agent_jobs(self.path, kind)

    def test_one_proposal_per_issue_and_no_raw_data(self):
        self.assertEqual(worker.tick(), "awaiting-approval")
        before = self.dest.read_bytes()
        worker.get.return_value = dict(ISSUE, body=ISSUE["body"]+"\n\n<!-- tg-gd2:start -->result<!-- tg-gd2:end -->")
        self.assertEqual(worker.tick(), "idle")
        self.assertEqual((self.dest.read_bytes(), self.jobs()), (before, []))
        record = worker.load(self.dest)
        self.assertEqual((record["plan"], record["tools"]), (PLAN, []))
        self.assertNotIn("<!-- tg", str(record))

    def test_nothing_runs_until_the_loops_are_enabled(self):
        (self.path / "jobs").rmdir()
        with self.assertRaises(ValueError):
            worker.tick()
        worker.get.assert_not_called()
        self.assertFalse(self.dest.exists())

    def test_github_outage_is_tried_again(self):
        worker.identity.side_effect = TimeoutError
        with patch.object(worker, "print", create=True):
            self.assertEqual(worker.tick(), "idle")
        self.assertFalse(self.dest.exists())
        worker.identity.side_effect = None
        self.assertEqual(worker.tick(), "awaiting-approval")

    def cancel(self):
        (self.path / "decisions").mkdir(mode=0o700)
        worker.save(self.path / "decisions" / "34.cancel.json",
                    dict(number=34, action="cancel", actor="admin-ui.0123456789ab", at=123))

    def test_cancel_before_gd2_closes_only_the_bound_issue_once(self):
        self.gd2(status="running")
        self.assertEqual(worker.tick(), "idle")
        self.cancel()
        with patch.object(worker.urllib.request, "build_opener") as opener:
            def close(request, **kwargs):
                self.assertEqual(worker.load(self.dest)["state"], "cancelling")
                self.assertEqual((request.method, request.full_url), ("PATCH", worker.API + "/issues/34"))
                self.assertEqual(json.loads(request.data), dict(state="closed", state_reason="not_planned"))
                return io.BytesIO(json.dumps(dict(ISSUE, state="closed")).encode())
            opener.return_value.open.side_effect = close
            self.assertEqual(worker.tick(), "cancelled")
            self.gd2(version=2)
            self.assertEqual(worker.tick(), "idle")
            self.assertEqual(opener.return_value.open.call_count, 1)
        self.assertEqual((worker.load(self.dest)["state"], self.jobs()), ("cancelled", []))

    def test_retry_after_a_lost_patch_response_keeps_the_first_issue_identity(self):
        self.gd2(status="running")
        self.assertEqual(worker.tick(), "idle")
        self.cancel()
        with patch.object(worker, "close_issue", side_effect=TimeoutError()) as close:
            self.assertEqual(worker.tick(), "idle")
            self.assertEqual(worker.load(self.dest)["issue_id"], ISSUE["id"])
            worker.get.return_value = dict(ISSUE, id=12346)
            self.assertEqual(worker.tick(), "idle")
            worker.get.return_value = dict(ISSUE, state="closed")
            self.assertEqual(worker.tick(), "cancelled")
            close.assert_called_once_with(34)

    def test_failed_or_unconfirmed_close_retries_without_blocking_the_next_issue(self):
        self.assertEqual(worker.tick(), "awaiting-approval")
        self.cancel()
        worker.candidates.return_value = [ROOT, (35, 78, "bug")]
        gd2_folder(worker.FOLDERS, 35, GD2)
        other = dict(ISSUE, number=35, id=12346, html_url=worker.WEB + "/issues/35", state="closed")
        worker.get.side_effect = lambda path: ISSUE if path.endswith("/34") else other
        with patch.object(worker, "close_issue", side_effect=[TimeoutError(), ISSUE, dict(ISSUE, state="closed")]) as close:
            self.assertEqual(worker.tick(), "closed")
            self.assertEqual(worker.load(self.path / "issue-35.json")["state"], "closed")
            self.assertEqual(worker.load(self.dest)["state"], "cancelling")
            self.assertEqual(worker.tick(), "idle")
            self.assertEqual(worker.load(self.dest)["state"], "cancelling")
            self.assertEqual(worker.tick(), "cancelled")
            self.assertEqual(close.call_count, 3)

    def test_cancel_never_writes_a_different_issue_and_treats_closed_as_success(self):
        self.assertEqual(worker.tick(), "awaiting-approval")
        self.cancel()
        with patch.object(worker, "close_issue") as close:
            for wrong in (dict(id=12346), dict(user={"id": 7}), dict(pull_request={}), dict(number=47),
                          dict(repository_url="other"), dict(body="wrong"), dict(body=["wrong"]), dict(id=12345.0),
                          dict(labels=[dict(name="needs-human")])):
                worker.get.return_value = dict(ISSUE, **wrong)
                self.assertEqual(worker.tick(), "idle")
                self.assertEqual(worker.load(self.dest)["state"], "cancelling")
            worker.get.return_value = dict(ISSUE, state="closed")
            self.assertEqual(worker.tick(), "cancelled")
            close.assert_not_called()

    def test_a_malformed_cancel_never_authorises_a_write(self):
        self.cancel()
        worker.save(self.path / "decisions" / "34.cancel.json",
                    dict(number=34, action="cancel", actor="bad", at=123))
        with patch.object(worker, "close_issue") as close:
            self.assertEqual(worker.tick(), "idle")
            close.assert_not_called()
            self.assertFalse(self.dest.exists())

    def test_reports_left_by_the_earlier_version(self):
        for state, expected in (("retry", "awaiting-approval"), ("running", "awaiting-approval"),
                                ("waiting-model", "awaiting-approval"), ("held", "idle"), ("closed", "idle")):
            with self.subTest(state):
                worker.save(self.dest, dict(state=state, number=34, attempts=1, seen=1, message=77, error="x", next=9999999999))
                self.assertEqual(worker.tick(), expected)

    def test_closed_and_human(self):
        for case in (dict(ISSUE,state="closed"),dict(ISSUE,labels=[dict(name="needs-human")])):
            self.dest.unlink(missing_ok=True)
            worker.get.return_value = case
            self.assertIn(worker.tick(), ("closed","needs-human"))
            self.assertNotIn("plan", worker.load(self.dest))

    def test_wrong_identity(self):
        for values in (dict(user={"id":7}),dict(body="<!-- tg:-1:77 -->"),dict(pull_request={}),
                       dict(repository_url=worker.API+"2"),dict(labels=[]),dict(number=47)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                worker.check_issue(ROOT, dict(ISSUE, **values))

    def test_no_old_jobs(self):
        worker.candidates.return_value = []
        worker.init()
        self.assertEqual(worker.tick(),"idle")
        worker.candidates.assert_called_once_with(33)
        worker.get.assert_not_called()

    def test_pause_and_other_project(self):
        valid=dict(id=worker.RID,repo=worker.REPO,groups=[worker.GROUP],mode="live",generation=worker.GEN,token="ok")
        self.assertEqual(worker.route({"projects":[valid]}),"ok")
        for bad in (dict(mode="shadow"),dict(repo="other/repo"),dict(groups=[7]),dict(generation="new"),dict(id=42)):
            with self.assertRaises(ValueError):
                worker.route({"projects":[dict(valid,**bad)]})

    def test_wait_gd2_then_ready(self):
        self.gd2(status="running")
        self.assertEqual(worker.tick(),"idle")
        self.assertEqual(worker.load(self.dest)["state"],"waiting-gd2")
        self.gd2()
        self.assertEqual(worker.tick(),"awaiting-approval")

    def test_split_two_issues_and_exclude_previous(self):
        p=self.path/"listener.sqlite3"
        db=sqlite3.connect(p)
        self.addCleanup(db.close)
        db.executescript("""
        CREATE TABLE followup_roots(root_key,chat_id,source_message_id,group_key,case_key,issue_number);
        CREATE TABLE messages(chat_id,message_id,group_key,case_key,issue_number,decision,github_called_at,issue_url,type);
        CREATE TABLE cases(chat_id,case_key,status,issue_number,issue_url);
        CREATE TABLE groups(chat_id,group_key,case_key,issue_number,decision,github_called_at,issue_url,status);
        """)
        url=worker.WEB+"/issues/"
        db.execute("INSERT INTO cases VALUES(?,1,'done',34,?)",(worker.GROUP,url+"34"))
        for n in (32,34,35):
            db.execute("INSERT INTO followup_roots VALUES(?,?,?,?,1,?)",(n,worker.GROUP,n,n,n))
            db.execute("INSERT INTO messages VALUES(?,?,?,1,?,'issue',1,?,'task')",(worker.GROUP,n,n,n,url+str(n)))
            db.execute("INSERT INTO groups VALUES(?,?,1,?,'issue',1,?,'done')",(worker.GROUP,n,n,url+str(n)))
        db.commit()
        self.assertEqual(db.execute(worker.SQL,(worker.GROUP,33,worker.WEB)).fetchall(),[(34,34,"task"),(35,35,"task")])


class ReportApiTests(unittest.TestCase):
    def setUp(self):
        self.http=service.AdminServiceTests("run")
        self.http.setUp()
        self.addCleanup(self.http.doCleanups)
        self.root=self.http.root
        self.enterContext(patch.object(admin,"_REPORTS",self.root))
        self.api="/api/agent-reports"
        self.cookie=self.http.cookie()

    def save(self, name, value):
        worker.save(self.root/name, value)
        (self.root/name).chmod(0o600)

    def test_unauthorized_and_missing(self):
        for suffix in ("", "/34", "/34/preview.png"):
            self.assertEqual(self.http.request(self.api+suffix)[0],401)
        status,headers,body=self.http.request(self.api,cookie=self.cookie)
        self.assertEqual(status,200)
        self.assertFalse(json.loads(body)["configured"])
        self.assertEqual(headers["Cache-Control"],"no-store")

    def test_scoped_data_and_no_external_writes(self):
        self.save("start.json",BASE)
        d=dict(number=34,state="awaiting-approval",token="MUST_NOT_RETURN",plan=PLAN,
               title="[task] xem video này đã up dùng được ko — video này đã up",
               tools=[dict(tool="read_ticket",status="ok",raw="MUST_NOT_RETURN")])
        self.save("issue-34.json",d)
        self.save("issue-32.json",dict(d,number=32))
        status,_,body=self.http.request(self.api,cookie=self.cookie)
        self.assertEqual([item["number"] for item in json.loads(body)["items"]],[34])
        self.assertEqual(json.loads(body)["chat_id"],worker.GROUP)
        self.assertEqual(json.loads(body)["items"][0]["headline"], "Kiểm tra video đã tải lên")
        status,_,body=self.http.request(self.api+"/34",cookie=self.cookie)
        self.assertEqual(status,200)
        self.assertNotIn(b"MUST_NOT_RETURN",body)
        self.assertEqual(json.loads(body)["title"], d["title"])
        self.assertEqual(json.loads(body)["headline"], "Kiểm tra video đã tải lên")
        self.assertEqual(json.loads(body)["plan"]["summary"],PLAN["summary"])
        for suffix in ("/32","/034","/../34","/34/preview.png","/34%2fpreview.png"):
            self.assertEqual(self.http.request(self.api+suffix,cookie=self.cookie)[0],404)
        self.assertIn(self.http.request(self.api+"/34",cookie=self.cookie,method="POST",body={})[0],(404,405))

    def test_summary_only_exposes_bounded_relative_file_names_from_the_best_source(self):
        self.save("start.json", BASE)
        plan = dict(PLAN, findings=[dict(path=FILE, observation="PRIVATE"), dict(path=FILE), {},
                                    dict(path="../escape"), dict(path=123), dict(path=".env")])
        item = dict(number=34, state="awaiting-approval", plan=plan)
        self.save("issue-34.json", item)
        status, _, body = self.http.request(self.api, cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertNotIn(b"PRIVATE", body)
        self.assertEqual(json.loads(body)["items"][0]["files"], dict(source="plan", paths=[dict(repo="", path=FILE)]))
        changed = ["src/main.ts", "src/main.ts", None, "/absolute", "C:/drive", "src\\x", "a//b",
                   "a/./b", "a/../b", "x\ny", "s"*251, "src/other.ts"]
        self.save("issue-34.json", dict(item, state="review-ready", changed=changed, patch="PRIVATE"))
        with patch.object(admin, "_report_file", wraps=admin._report_file) as read:
            summary = admin._report(self.root, 34, False)
            read.assert_called_once_with(self.root, "issue-34.json", 131072)
        self.assertEqual(summary["files"], dict(source="patch", paths=[dict(repo="", path=name)
                                                                       for name in ("src/main.ts", "src/other.ts")]))
        self.assertNotIn("patch", summary)
        with self.assertRaises(FileNotFoundError):
            admin._report(self.root, 34, True)
        self.save("issue-34.json", dict(item, changed=[f"{i}.js" for i in range(200)]))
        self.assertEqual(len(admin._report(self.root, 34, False)["files"]["paths"]), 12)
        for bad in (dict(plan={"findings": "bad"}, changed="bad"), dict(state="closed"), dict(state="rejected"),
                    dict(state="cancelled")):
            self.save("issue-34.json", dict(item, **bad))
            self.assertNotIn("files", admin._report(self.root, 34, False))

    def test_png_gate(self):
        self.save("start.json",BASE)
        self.save("issue-34.json",dict(number=34,state="awaiting-approval",plan=dict(PLAN,ui=True)))
        image=self.root/"issue-34.png"
        image.write_bytes(b"\x89PNG\r\n\x1a\ntest")
        image.chmod(0o600)
        status,headers,_=self.http.request(self.api+"/34/preview.png",cookie=self.cookie)
        self.assertEqual((status,headers["Content-Type"]),(200,"image/png"))
        self.save("issue-34.json",dict(number=34,state="running"))
        self.assertEqual(self.http.request(self.api+"/34/preview.png",cookie=self.cookie)[0],404)

    def test_admin_reads_closure_strictly_and_damaged_closure_does_not_break_list(self):
        self.save("start.json", BASE)
        good_closure = dict(
            at=1766664949,
            reason="completed",
            prs=[dict(number=100, title="hotfix/99_glass-viewer-buttons", merged_at=1766664538,
                      url="https://evil.example/hijack")],
        )
        self.save("issue-99.json", dict(number=99, state="closed", title="Lỗi nút xem ảnh",
                                        seen=1766660000, closure=good_closure, plan=PLAN))
        self.save("issue-98.json", dict(number=98, state="closed", title="Hỏng closure",
                                        closure={"at": True, "reason": "evil",
                                                 "prs": ["bad", {"number": -1, "merged_at": 10},
                                                         {"number": True, "merged_at": 10},
                                                         {"number": 7, "merged_at": "bad"}]}))
        self.save("issue-97.json", dict(number=97, state="closed", title="Chuỗi hỏng", closure="broken"))
        self.save("issue-96.json", dict(number=96, state="awaiting-approval", title="Đang mở",
                                        plan=PLAN, closure=good_closure))
        status, _, body = self.http.request(self.api, cookie=self.cookie)
        self.assertEqual(status, 200)
        items = {item["number"]: item for item in json.loads(body)["items"]}
        self.assertEqual(set(items), {99, 98, 97, 96})
        self.assertEqual(items[99]["closure"], dict(
            at=1766664949, reason="completed",
            prs=[dict(number=100, title="hotfix/99_glass-viewer-buttons", merged_at=1766664538,
                      url="https://github.com/PersonalProjectJob/microbig/pull/100")]))
        self.assertNotIn("closure", items[98])
        self.assertNotIn("closure", items[97])
        self.assertNotIn("closure", items[96])
        status, _, detail_body = self.http.request(self.api + "/99", cookie=self.cookie)
        self.assertEqual(status, 200)
        detail = json.loads(detail_body)
        self.assertEqual(detail["closure"], items[99]["closure"])
        self.assertEqual(detail["plan"]["summary"], PLAN["summary"])


class ClosedSyncTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(worker, "STATE", self.path))
        self.enterContext(patch.object(worker, "FOLDERS", self.path / "folders"))
        # Root on the server can read the real ledger, and its counters would end the job of a test.
        self.enterContext(patch.object(worker, "DELIVERY", self.path / "delivery"))
        worker.save(self.path / "start.json", BASE)
        (self.path / "jobs").mkdir()
        self.enterContext(patch.object(worker, "token", return_value="test"))
        self.enterContext(patch.object(worker, "identity"))
        self.enterContext(patch.object(worker, "source_index", return_value=("a" * 40, {FILE: "b" * 40})))
        self.now = 1766670000
        self.enterContext(patch.object(worker.time, "time", side_effect=lambda: self.now))

    def issue(self, number, *, state="closed", state_reason="completed", closed_at="2026-12-25T12:15:49Z", msg=77):
        return dict(
            number=number, id=10000 + number, title=f"Ticket {number}", state=state,
            state_reason=state_reason, closed_at=closed_at,
            html_url=f"{worker.WEB}/issues/{number}", repository_url=worker.API,
            user=dict(id=worker.ACTOR), labels=[dict(name=n) for n in ("source:telegram", "task")],
            body=f"<!-- tg:{worker.GROUP}:{msg} -->\nChi tiết {number}.",
        )

    def pr_event(self, pr_num, *, merged_at="2026-12-25T12:08:58Z", repo_id=worker.RID,
                 user_id=worker.ACTOR, event="cross-referenced", title="hotfix/99_glass-viewer-buttons"):
        return dict(
            event=event,
            source=dict(
                type="issue",
                issue=dict(
                    number=pr_num, title=title,
                    user=dict(id=user_id),
                    repository=dict(id=repo_id, full_name=worker.REPO if repo_id == worker.RID else "other/repo"),
                    pull_request=dict(merged_at=merged_at),
                ),
            ),
        )

    def github(self, issues, timelines=None, calls=None):
        """GitHub with these issues. An exception in `timelines` is raised instead of answered."""
        def get(path):
            if calls is not None:
                calls.append(path)
            if path.startswith("/issues?state=open"):
                return [i for i in issues if i["state"] == "open"]
            number = int(path.split("/")[2].split("?")[0])
            if "/timeline" in path:
                answer = (timelines or {}).get(number, [])
                if isinstance(answer, Exception):
                    raise answer
                return answer
            return next(i for i in issues if i["number"] == number)
        return patch.object(worker, "get", side_effect=get)

    def test_closed_after_proposal_leaves_owner_queue_and_filters_prs_and_throttles(self):
        worker.save(self.path / "issue-34.json", dict(number=34, message=77, issue_id=10034, state="awaiting-approval",
                                                      attempts=1, seen=1000, title="Ticket 34", plan=PLAN))
        worker.save(self.path / "issue-35.json", dict(number=35, message=78, issue_id=10035, state="gd2-unclear",
                                                      attempts=1, seen=1000, title="Ticket 35", plan=PLAN))
        worker.save(self.path / "issue-36.json", dict(number=36, message=79, issue_id=10036, state="awaiting-approval",
                                                      attempts=1, seen=1000, title="Ticket 36", plan=PLAN))
        roots = [(34, 77, "task"), (35, 78, "task"), (36, 79, "task")]
        calls = []
        issues = [
            self.issue(34, state_reason="completed", closed_at="2026-12-25T12:15:49Z", msg=77),
            self.issue(35, state_reason="not_planned", closed_at="2026-12-25T12:20:00Z", msg=78),
            self.issue(36, state="open", state_reason=None, closed_at=None, msg=79),
        ]
        timelines = {
            34: [
                self.pr_event(100, merged_at="2026-12-25T12:08:58Z"),
                self.pr_event(101, merged_at=None, title="unmerged"),
                self.pr_event(102, repo_id=999, title="other repo"),
                self.pr_event(103, user_id=999, title="untrusted account"),
                self.pr_event(104, event="mentioned", title="not cross-referenced"),
            ],
            35: [],
        }

        with patch.object(worker, "candidates", return_value=roots), self.github(issues, timelines, calls):
            self.assertEqual(worker.tick(), "closed")
            doc34 = worker.load(self.path / "issue-34.json")
            doc35 = worker.load(self.path / "issue-35.json")
            doc36 = worker.load(self.path / "issue-36.json")
            self.assertEqual(doc34["state"], "closed")
            self.assertEqual(doc34["closure"]["reason"], "completed")
            self.assertEqual([p["number"] for p in doc34["closure"]["prs"]], [100])
            self.assertEqual(doc34["plan"], PLAN)
            self.assertEqual(doc35["state"], "closed")
            self.assertEqual(doc35["closure"]["reason"], "not_planned")
            self.assertEqual(doc35["closure"]["prs"], [])
            self.assertEqual(doc36["state"], "awaiting-approval")
            self.assertFalse([c for c in calls if c.startswith("/issues/36")])
            # Within 5 minutes: no GitHub calls at all.
            calls.clear()
            self.now += 60
            self.assertEqual(worker.tick(), "idle")
            self.assertEqual(calls, [])
            # After 5 minutes: one list request for the ticket that is still open.
            self.now += 300
            self.assertEqual(worker.tick(), "idle")
            self.assertEqual(len(calls), 1)

    def test_a_ticket_missed_once_is_found_later(self):
        """Its history could not be read, or it was closed while the Agent worked on it."""
        for number, state in ((34, "gd2-unclear"), (35, "review-ready")):
            worker.save(self.path / f"issue-{number}.json", dict(number=number, message=77, issue_id=10000 + number,
                        state=state, attempts=1, seen=1000, title="T", plan=PLAN))
        state = lambda n: worker.load(self.path / f"issue-{n}.json")["state"]
        timelines = {34: TimeoutError()}
        roots = [(34, 77, "task"), (35, 77, "task")]
        with patch.object(worker, "candidates", return_value=roots), self.github([self.issue(34), self.issue(35)], timelines):
            worker.tick()
            self.assertEqual((state(34), state(35)), ("gd2-unclear", "review-ready"))
            timelines.clear()
            worker.save(self.path / "issue-35.json", dict(worker.load(self.path / "issue-35.json"), state="execution-failed"))
            self.now += 86400
            worker.tick()
            self.assertEqual((state(34), state(35)), ("closed", "closed"))

    def test_an_open_issue_missing_in_the_list_stays(self):
        worker.save(self.path / "issue-34.json", dict(number=34, message=77, issue_id=10034, state="awaiting-approval",
                                                      attempts=1, seen=1000, title="T", plan=PLAN))
        before = (self.path / "issue-34.json").read_bytes()
        answers = lambda path: [] if "?state=open" in path else self.issue(34, state="open")
        with patch.object(worker, "candidates", return_value=[(34, 77, "task")]), patch.object(worker, "get", side_effect=answers):
            self.assertEqual(worker.tick(), "idle")
        self.assertEqual((self.path / "issue-34.json").read_bytes(), before)

    def test_already_closed_99_gets_closure_once_and_not_asked_again(self):
        worker.save(self.path / "issue-99.json", dict(number=99, message=77, issue_id=10099, state="closed",
                                                      attempts=1, seen=1000, title="Glass viewer buttons"))
        calls = []
        issue99 = self.issue(99, state_reason="completed", closed_at="2026-12-25T12:15:49Z", msg=77)

        with patch.object(worker, "candidates", return_value=[(99, 77, "bug")]), \
                self.github([issue99], {99: [self.pr_event(100)]}, calls):
            self.assertEqual(worker.tick(), "closed")
            doc99 = worker.load(self.path / "issue-99.json")
            self.assertEqual(doc99["closure"]["reason"], "completed")
            self.assertEqual([p["number"] for p in doc99["closure"]["prs"]], [100])
            calls.clear()
            self.now += 600
            self.assertEqual(worker.tick(), "idle")
            self.assertEqual(calls, [])

    def test_github_error_changes_nothing_and_stops_no_other_ticket(self):
        worker.save(self.path / "issue-34.json", dict(number=34, message=77, issue_id=10034, state="awaiting-approval",
                                                      attempts=1, seen=1000, title="Ticket 34", plan=PLAN))
        worker.save(self.path / "issue-35.json", dict(number=35, message=78, issue_id=10035, state="awaiting-approval",
                                                      attempts=1, seen=1000, title="Ticket 35", plan=PLAN))
        roots = [(34, 77, "task"), (35, 78, "task")]
        with patch.object(worker, "candidates", return_value=roots), patch.object(worker, "get", side_effect=TimeoutError()):
            self.assertEqual(worker.tick(), "idle")
            self.assertEqual(worker.load(self.path / "issue-34.json")["state"], "awaiting-approval")
            self.assertEqual(worker.load(self.path / "issue-35.json")["state"], "awaiting-approval")

        self.now += 300
        issues = [self.issue(34, msg=77), self.issue(35, msg=78)]
        with patch.object(worker, "candidates", return_value=roots), self.github(issues, {34: TimeoutError()}):
            self.assertEqual(worker.tick(), "closed")
            self.assertEqual(worker.load(self.path / "issue-34.json")["state"], "awaiting-approval")
            self.assertEqual(worker.load(self.path / "issue-35.json")["state"], "closed")

    def test_protected_states_and_recorded_owner_decision_are_untouched(self):
        protected = ("executing", "review-ready", "rejected", "cancelling", "cancelled")
        roots = []
        closed_list = []
        for idx, st in enumerate(protected, start=40):
            doc = dict(number=idx, message=idx + 10, issue_id=10000 + idx, state=st, attempts=1, seen=1000, title=st)
            if st == "executing":
                doc["job"] = f"{idx}-fix-" + "a" * 16
                doc["authority"] = None
                worker.save(self.path / "jobs" / f"{doc['job']}.json", dict(id=doc["job"]))
            worker.save(self.path / f"issue-{idx}.json", doc)
            roots.append((idx, idx + 10, "task"))
            closed_list.append(self.issue(idx, msg=idx + 10))
        # Ticket 50 has an already recorded reject decision on this exact report revision.
        dest50 = self.path / "issue-50.json"
        worker.save(dest50, dict(number=50, message=60, issue_id=10050, state="awaiting-approval",
                                 attempts=1, seen=1000, title="T50", plan=PLAN))
        rev50 = worker.hashlib.sha256(dest50.read_bytes()).hexdigest()
        (self.path / "decisions").mkdir(mode=0o700, exist_ok=True)
        worker.save(self.path / "decisions" / f"50-{rev50}.json",
                    dict(number=50, revision=rev50, action="reject", actor="admin-ui.0123456789ab", at=self.now))
        roots.append((50, 60, "task"))
        closed_list.append(self.issue(50, msg=60))

        with patch.object(worker, "candidates", return_value=roots), self.github(closed_list):
            self.assertEqual(worker.tick(), "rejected")
            for idx, st in enumerate(protected, start=40):
                self.assertEqual(worker.load(self.path / f"issue-{idx}.json")["state"], st)
            self.assertEqual(worker.load(dest50)["state"], "rejected")
