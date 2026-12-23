"""Offline-only trigger and Admin tests. No network access outside the test HTTP server."""
import importlib.util
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tg_triage import admin, codex_app_server
from tests import test_admin_service as service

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


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(worker, "STATE", self.path))
        self.dest = self.path / "issue-34.json"
        worker.save(self.path / "start.json", BASE)
        self.enterContext(patch.object(worker, "token", return_value="test"))
        self.enterContext(patch.object(worker, "identity"))
        self.enterContext(patch.object(worker, "available", return_value=True))
        self.enterContext(patch.object(worker, "assessment", return_value={"state":"skipped"}))
        self.enterContext(patch.object(worker, "get", return_value=ISSUE))
        self.enterContext(patch.object(worker, "source_index", return_value=("a"*40, {FILE:"b"*40})))
        self.enterContext(patch.object(worker, "blob", return_value="export function Gallery() {}"))
        self.enterContext(patch.object(worker, "candidates", return_value=[ROOT]))
        self.loop = self.enterContext(patch.object(codex_app_server, "run_gd2_loop", side_effect=self.model))

    def model(self, app, model, effort, prompt, images, callback, deadline):
        self.assertEqual((model, effort), ("gpt-6.3-astra", "high"))
        self.assertIn("issue", json.loads(callback("read_ticket", "{}")))
        self.assertIn(FILE, json.loads(callback("find_modules", "{}"))["paths"])
        self.assertIn("source", json.loads(callback("search_code", json.dumps(dict(path=FILE)))))
        self.assertEqual(json.loads(callback("finish", json.dumps(PLAN))), {"finished":True})

    def test_required_order_and_untrusted_paths(self):
        def wrong(*args):
            call = args[-2]
            for name, data in [("finish", PLAN), ("read_ticket", {}), ("find_modules", {}),
                               ("search_code", {"path":"../../.env"}), ("playwright", {}), ("finish", PLAN)]:
                value = json.loads(call(name, json.dumps(data)))
                if name not in ("read_ticket","find_modules"):
                    self.assertIn("error", value)
        self.loop.side_effect = wrong
        self.assertEqual(worker.tick(), "retry")
        worker.blob.assert_not_called()
        self.assertNotIn("plan", worker.load(self.dest))

    def test_one_proposal_per_issue_and_no_raw_data(self):
        self.assertEqual(worker.tick(), "awaiting-approval")
        worker.get.return_value = dict(ISSUE, body=ISSUE["body"]+"\n\n<!-- tg-gd2:start -->result<!-- tg-gd2:end -->")
        self.assertEqual(worker.tick(), "idle")
        self.loop.assert_called_once()
        record = worker.load(self.dest)
        self.assertEqual([t["tool"] for t in record["tools"]], ["read_ticket","find_modules","search_code","finish"])
        self.assertNotIn("export function", str(record))
        self.assertNotIn("<!-- tg", str(record))

    def test_edited_during_review(self):
        worker.get.side_effect = [ISSUE, ISSUE, dict(ISSUE, title="Changed")]
        self.assertEqual(worker.tick(), "retry")
        self.assertNotIn("plan", worker.load(self.dest))

    def test_closed_and_human(self):
        for case in (dict(ISSUE,state="closed"),dict(ISSUE,labels=[dict(name="needs-human")])):
            self.dest.unlink(missing_ok=True)
            worker.get.return_value = case
            self.assertIn(worker.tick(), ("closed","needs-human"))
        self.loop.assert_not_called()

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
        self.loop.assert_not_called()

    def test_pause_and_other_project(self):
        valid=dict(id=worker.RID,repo=worker.REPO,groups=[worker.GROUP],mode="live",generation=worker.GEN,token="ok")
        self.assertEqual(worker.route({"projects":[valid]}),"ok")
        for bad in (dict(mode="shadow"),dict(repo="other/repo"),dict(groups=[7]),dict(generation="new"),dict(id=42)):
            with self.assertRaises(ValueError):
                worker.route({"projects":[dict(valid,**bad)]})

    def test_wait_gd2_then_ready(self):
        worker.assessment.return_value = {"state":"pending"}
        self.assertEqual(worker.tick(),"idle")
        self.assertEqual(worker.load(self.dest)["state"],"waiting-gd2")
        worker.assessment.return_value = {"state":"published","sha":"c"*40}
        self.assertEqual(worker.tick(),"awaiting-approval")
        self.assertEqual(worker.load(self.dest)["gd2_sha"],"c"*40)
        self.loop.assert_called_once()

    def test_gd2_timeout(self):
        worker.assessment.return_value = {"state":"unavailable"}
        with patch.object(worker.time,"time",return_value=100):
            worker.tick()
        with patch.object(worker.time,"time",return_value=401):
            self.assertEqual(worker.tick(),"awaiting-approval")

    def test_recovery_and_busy(self):
        worker.available.return_value=False
        self.assertEqual(worker.tick(),"deferred")
        self.loop.assert_not_called()
        worker.available.return_value=True
        worker.save(self.dest,dict(state="running",number=34,attempts=1,seen=1,message=77))
        self.assertEqual(worker.tick(),"awaiting-approval")
        self.assertEqual(worker.load(self.dest)["attempts"],2)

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
               tools=[dict(tool="read_ticket",status="ok",raw="MUST_NOT_RETURN")])
        self.save("issue-34.json",d)
        self.save("issue-32.json",dict(d,number=32))
        status,_,body=self.http.request(self.api,cookie=self.cookie)
        self.assertEqual([item["number"] for item in json.loads(body)["items"]],[34])
        status,_,body=self.http.request(self.api+"/34",cookie=self.cookie)
        self.assertEqual(status,200)
        self.assertNotIn(b"MUST_NOT_RETURN",body)
        self.assertEqual(json.loads(body)["plan"]["summary"],PLAN["summary"])
        for suffix in ("/32","/034","/../34","/34/preview.png","/34%2fpreview.png"):
            self.assertEqual(self.http.request(self.api+suffix,cookie=self.cookie)[0],404)
        self.assertIn(self.http.request(self.api+"/34",cookie=self.cookie,method="POST",body={})[0],(404,405))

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
