"""End-to-end Owner decisions on a temporary Admin and a private copy. No external API."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import unittest
from unittest.mock import patch

from tg_triage import admin
from tests import test_agent_reports as reports
from tests import test_admin_service as service

worker = reports.worker
FILE = reports.FILE
SOURCE = 'export const hint = "Xem ảnh";\n'
AFTER = 'export const hint = "Xem ảnh lớn";\n'
REV = "a"*40


class DecisionTests(unittest.TestCase):
    def setUp(self):
        runner = reports.ReaderTests("run")
        runner.setUp()
        self.addCleanup(runner.doCleanups)
        self.runner = runner
        self.http = service.AdminServiceTests("run")
        self.http.setUp()
        self.addCleanup(self.http.doCleanups)
        self.enterContext(patch.object(admin, "_REPORTS", runner.path))
        self.root = runner.path
        self.inbox = self.root / "decisions"
        self.inbox.mkdir(mode=0o700)
        self.patch = self.root / "issue-34.patch"
        self.dest = runner.dest
        self.detail = "/api/agent-reports/34"
        self.cookie = self.http.cookie()
        self.assertEqual(worker.tick(), "awaiting-approval")
        for f in self.root.glob("*.json"):
            f.chmod(0o600)
        self.item = self.get()
        self.headers = {"Origin": "http://127.0.0.1:"+str(self.http.server.server_address[1]),
                        "X-CSRF-Token": self.item["csrf_token"]}
        self.choice = {"confirm_password": service.PASSWORD, "action":"approve", "revision":self.item["revision"]}
        self.runner.loop.reset_mock()
        self.runner.loop.side_effect = self.model
        self.enterContext(patch.object(worker, "verified_blob", return_value=SOURCE.encode()))
        worker.get.side_effect = lambda path: {"sha":REV} if path == "/commits/main" else reports.ISSUE

    def get(self):
        status, _, body = self.http.request(self.detail, cookie=self.cookie)
        self.assertEqual(status, 200)
        return json.loads(body)

    def post(self, body=None, headers=None, cookie=None, path=None):
        return self.http.request(path or self.detail+"/decision", method="POST",
                                 cookie=self.cookie if cookie is None else cookie, body=body or self.choice,
                                 headers=self.headers if headers is None else headers)[0]

    def model(self, app, model, effort, prompt, images, callback, deadline):
        self.assertEqual((model,effort), ("gpt-6.3-astra","high"))
        ticket = json.loads(callback("read_ticket", "{}"))
        self.assertIn("approved", ticket)
        self.assertNotIn("layout", ticket["approved"])
        self.assertEqual([FILE], json.loads(callback("find_modules", "{}"))["paths"])
        self.assertIn("source", json.loads(callback("search_code", json.dumps(dict(path=FILE)))))
        edit = dict(path=FILE, before=SOURCE.strip(), after=AFTER.strip())
        self.assertTrue(json.loads(callback("code_repro", json.dumps(edit)))["edited"])
        self.assertTrue(json.loads(callback("finish", "{}"))["finished"])

    def test_auth_csrf_and_reauthentication(self):
        self.assertEqual(self.post(cookie=""),401)
        self.assertEqual(self.post(headers={}),403)
        self.assertEqual(self.post(headers=dict(self.headers,Origin="http://example.test")),403)
        self.assertEqual(self.post(headers={**self.headers,"X-CSRF-Token":"0"*64}),403)
        self.assertEqual(self.post(dict(self.choice,confirm_password="wrong")),401)
        self.assertEqual(self.post(cookie=self.http.cookie()),403)
        self.assertEqual(self.post(dict(self.choice,action="shell")),400)
        self.assertEqual(self.post(dict(self.choice,repo="other")),400)
        self.assertEqual(self.post(dict(self.choice,revision="0"*64)),409)
        self.assertEqual(self.post(path=self.detail+"/decision?extra"),404)
        self.assertEqual(self.post(path="/api/agent-reports/33/decision"),409)
        self.assertEqual(self.post(path="/api/agent-reports/35/decision"),409)
        self.assertEqual(list(self.inbox.iterdir()),[])
        self.assertEqual(worker.tick(),"idle")
        self.runner.loop.assert_not_called()

    def test_expired_session_and_lockout(self):
        for _ in range(4):
            self.assertEqual(self.post(dict(self.choice,confirm_password="bad")),401)
        self.assertEqual(self.post(dict(self.choice,confirm_password="bad")),429)
        self.assertEqual(self.post(),429)
        self.http.now += 4000
        self.assertEqual(self.post(),401)
        self.assertEqual(list(self.inbox.iterdir()),[])

    def test_dual_approval_and_decline_are_exclusive(self):
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(self.post,[self.choice,dict(self.choice,action="reject")]))
        self.assertEqual(sorted(responses), [202,409])
        decision, = list(self.inbox.iterdir())
        self.assertNotIn(service.PASSWORD,decision.read_text())
        self.assertNotIn(self.headers["X-CSRF-Token"],decision.read_text())
        self.assertEqual(self.post(),409)

    def test_reject_never_runs(self):
        self.assertEqual(self.post(dict(self.choice,action="reject")),202)
        self.assertEqual(self.get()["state"],"rejected")
        self.assertEqual(worker.tick(),"rejected")
        self.assertEqual(worker.tick(),"idle")
        self.assertEqual(self.post(),409)
        self.runner.loop.assert_not_called()
        self.assertFalse(self.patch.exists())

    def test_full_flow_and_artifact_integrity(self):
        self.assertEqual(self.post(),202)
        self.assertEqual(self.get()["state"],"queued")
        worker.available.return_value = False
        self.assertEqual(worker.tick(),"deferred")
        worker.available.return_value = True
        self.assertEqual(worker.tick(),"review-ready",worker.load(self.dest).get("error"))
        self.assertEqual(worker.tick(),"idle")
        self.assertEqual(self.post(),409)
        self.runner.loop.assert_called_once()
        detail = self.get()
        self.assertNotIn("actions",detail)
        self.assertNotIn("csrf_token",detail)
        self.assertEqual(detail["changed"],[FILE])
        self.assertIn("+"+AFTER,detail["patch"])
        self.assertEqual(detail["tools"][-1]["tool"],"verify_result")
        url = self.detail + "/changes.patch"
        self.assertEqual(self.http.request(url)[0],401)
        code,headers,body = self.http.request(url,cookie=self.cookie)
        self.assertEqual(code,200)
        self.assertIn("attachment",headers["Content-Disposition"])
        self.assertEqual(body.decode(),detail["patch"])
        self.patch.write_bytes(b"forged")
        self.assertEqual(self.http.request(url,cookie=self.cookie)[0],503)

    def test_legacy_requires_new_analysis(self):
        doc = worker.load(self.dest)
        del doc["ticket_digest"]
        worker.save(self.dest,doc)
        self.assertEqual(self.post(),409)
        item = self.get()
        self.assertEqual(item["actions"],["refresh","reject"])
        self.assertEqual(self.post(dict(self.choice,revision=item["revision"])),409)
        self.assertEqual(self.post(dict(self.choice,revision=item["revision"],action="refresh")),202)
        self.assertEqual(worker.tick(),"new")
        self.runner.loop.side_effect = self.runner.model
        self.assertEqual(worker.tick(),"awaiting-approval")
        self.assertNotEqual(self.get()["revision"],item["revision"])
        self.assertEqual(worker.tick(),"idle")

    def test_tampered_preview_prevents_approval(self):
        doc = worker.load(self.dest)
        doc["plan"]["ui"] = True
        png = self.root/"issue-34.png"
        png.write_bytes(b"\x89PNG\r\n\x1a\ntest")
        png.chmod(0o600)
        doc["preview_sha"] = hashlib.sha256(png.read_bytes()).hexdigest()
        worker.save(self.dest,doc)
        item = self.get()
        self.assertIn("approve",item["actions"])
        png.write_bytes(b"changed")
        self.assertEqual(self.post(dict(self.choice,revision=item["revision"])),409)
        self.assertNotIn("approve",self.get()["actions"])

    def test_wrong_binding_and_no_permission(self):
        for change in (dict(generation="other"),dict(floor=34)):
            worker.save(self.root/"start.json",dict(reports.BASE,**change))
            self.assertEqual(self.post(),409)
        worker.save(self.root/"start.json",reports.BASE)
        self.inbox.rmdir()
        self.assertEqual(self.post(),409)
        self.assertNotIn("actions",self.get())

    def test_issue_changed(self):
        self.assertEqual(self.post(),202)
        worker.get.side_effect = None
        worker.get.return_value = dict(reports.ISSUE,body=reports.ISSUE["body"]+" updated")
        self.assertEqual(worker.tick(),"stale")
        self.assertEqual(self.get()["actions"],["refresh"])
        self.runner.loop.assert_not_called()
        self.assertFalse(self.patch.exists())

    def test_main_changed_before(self):
        self.assertEqual(self.post(),202)
        worker.source_index.return_value = ("c"*40,{FILE:"d"*40})
        self.assertEqual(worker.tick(),"stale")
        self.runner.loop.assert_not_called()

    def test_main_changed_during(self):
        self.assertEqual(self.post(),202)
        worker.get.side_effect = lambda path: {"sha":"c"*40} if path == "/commits/main" else reports.ISSUE
        self.assertEqual(worker.tick(),"stale")
        self.assertFalse(self.patch.exists())

    def test_interrupted_never_replays(self):
        self.assertEqual(self.post(),202)
        self.runner.loop.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            worker.tick()
        self.assertEqual(worker.tick(),"execution-failed")
        self.assertEqual(self.get()["reason"],"interrupted")
        self.assertEqual(worker.tick(),"idle")
        self.runner.loop.assert_called_once()

    def test_untrusted_edits(self):
        self.assertEqual(self.post(),202)
        def invalid(*args):
            call = args[-2]
            for name, params in (("read_ticket",{}), ("find_modules",{}), ("search_code",{"path":FILE})):
                call(name,json.dumps(params))
            for path, before, after in (("../../x","hint","x"), ("src/other.ts","hint","x"),
                                       (FILE,"missing","foo"), (FILE,"hint","bad\x00"),(FILE,"","test")):
                answer = json.loads(call("code_repro",json.dumps(dict(path=path,before=before,after=after))))
                self.assertIn("error",answer)
            self.assertIn("error",json.loads(call("finish","{}")))
        self.runner.loop.side_effect = invalid
        self.assertEqual(worker.tick(),"execution-failed")
        self.assertFalse(self.patch.exists())

    def test_one_broken_report_does_not_block_another(self):
        self.dest.write_text("broken")
        worker.candidates.return_value = [reports.ROOT, (35,78,"task")]
        worker.get.side_effect = lambda path: dict(reports.ISSUE, number=35, html_url=worker.WEB+"/issues/35",
                                            body=reports.ISSUE["body"].replace(":77",":78"),state="closed")
        self.assertEqual(worker.tick(),"closed")
        self.assertEqual(worker.load(self.root/"issue-35.json")["state"],"closed")

    def test_model_in_use_after_github_readback(self):
        self.assertEqual(self.post(),202)
        worker.available.side_effect = [True,False]
        self.assertEqual(worker.tick(),"deferred")
        self.runner.loop.assert_not_called()
        self.assertEqual(self.get()["state"],"queued")
        worker.available.side_effect = None
        self.assertEqual(worker.tick(),"review-ready")

    def test_reject_malformed_changes_and_check_git(self):
        originals = {"src/abc.json":"{}"}
        with self.assertRaises(ValueError):
            worker.make_patch(originals,{"src/abc.json":"{"})
        for suffix in ("","\r\n","\n"):
            old, new = {FILE:"X"+suffix}, {FILE:"Y"+suffix}
            diff = worker.make_patch(old,new)
            worker.verify_patch(old,new,diff)
            with self.assertRaises(ValueError):
                worker.verify_patch(old,{FILE:"z"},diff)
