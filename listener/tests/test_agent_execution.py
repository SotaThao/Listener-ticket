"""End-to-end Owner decisions on a temporary Admin and a private copy. No external API."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import unittest
from unittest.mock import patch

from tg_triage import admin
from tests import test_agent_reports as reports
from tests import test_admin_service as service
from tests.delivery_support import agent_answer, agent_fix, gd2_folder

worker = reports.worker
FILE = reports.FILE
SOURCE = 'export const hint = "Xem ảnh";\n'
AFTER = 'export const hint = "Xem ảnh lớn";\n'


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
        self.enterContext(patch.object(worker, "verified_blob", return_value=SOURCE.encode()))

    def get(self):
        status, _, body = self.http.request(self.detail, cookie=self.cookie)
        self.assertEqual(status, 200)
        return json.loads(body)

    def post(self, body=None, headers=None, cookie=None, path=None):
        return self.http.request(path or self.detail+"/decision", method="POST",
                                 cookie=self.cookie if cookie is None else cookie, body=body or self.choice,
                                 headers=self.headers if headers is None else headers)[0]

    def run_agent(self, changes=None):
        """The service hands over the approved work, the Agent answers and the service checks what it left."""
        self.assertEqual(worker.tick(), "executing", worker.load(self.dest))
        job = max(self.runner.jobs(), key=lambda j: j["id"] == worker.load(self.dest)["job"])
        agent_fix(self.root, job, changes or {FILE: AFTER})
        return worker.tick()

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
        self.assertEqual(self.runner.jobs(),[])

    def test_expired_session_and_lockout(self):
        for _ in range(4):
            self.assertEqual(self.post(dict(self.choice,confirm_password="bad")),401)
        self.assertEqual(self.post(dict(self.choice,confirm_password="bad")),429)
        self.assertEqual(self.post(),429)
        self.http.now += 4000
        self.assertEqual(self.post(),401)
        self.assertEqual(list(self.inbox.iterdir()),[])

    def test_one_password_counts_for_the_ticket_steps_of_this_session_only(self):
        def ask(body, headers=None, cookie=None, path=None):
            status, _, raw = self.http.request(path or self.detail+"/decision", method="POST", cookie=cookie or self.cookie,
                                               body=body, headers=headers or self.headers)
            return status, json.loads(raw or b"{}").get("error")
        left = lambda cookie=None: json.loads(self.http.request("/api/agent-reports", cookie=cookie or self.cookie)[2])["confirm_seconds"]
        silent = {key: value for key, value in self.choice.items() if key != "confirm_password"}
        old = dict(silent, revision="0"*64)  # the password is looked at first, then the report: 409 means that it counted
        again = (401, "reauth_required")
        self.assertEqual((ask(silent), left()), (again, 0))
        self.assertEqual(ask(dict(self.choice, confirm_password="wrong")), (401, "reauth_failed"))
        self.assertEqual(ask(silent), again)
        self.assertEqual(ask(dict(self.choice, revision="0"*64)), (409, "report_changed"))
        self.assertEqual((ask(old), left()), ((409, "report_changed"), admin.CONFIRM_SECONDS))
        # Not without the token of the page, not in another session, not from another address, not for the models.
        self.assertEqual(ask(old, {"Origin": self.headers["Origin"], "X-CSRF-Token": "0"*64})[0], 403)
        other = self.http.cookie()
        token = json.loads(self.http.request("/api/agent-reports", cookie=other)[2])["csrf_token"]
        self.assertEqual((ask(old, dict(self.headers, **{"X-CSRF-Token": token}), other), left(other)), (again, 0))
        sessions, sid = self.http.server.sessions, self.cookie.partition("=")[2]
        self.assertEqual(ask(dict(old, action="check", selected={}, catalog="0"*64), path="/api/agent-reports/models"), (400, "bad_request"))
        # Using it does not make it longer.
        self.http.now += admin.CONFIRM_SECONDS - 1
        self.assertEqual((ask(old), left()), ((409, "report_changed"), 1))
        self.http.now += 1
        self.assertEqual((ask(silent), left()), (again, 0))
        self.assertEqual(ask(dict(self.choice, revision="0"*64))[0], 409)
        self.assertEqual((sessions.confirm_left(sid, "127.0.0.2"), ask(old)), (0, again))
        # The Owner locks it again, and only the page of the Owner can.
        self.assertEqual(ask(dict(self.choice, revision="0"*64))[0], 409)
        end = "/api/agent-reports/confirm-end"
        self.assertEqual(ask({}, dict(self.headers, Origin="http://example.test"), path=end)[0], 403)
        self.assertEqual(ask(old)[0], 409)
        self.assertEqual((ask({}, path=end), ask(silent)), ((204, None), again))
        self.assertEqual(list(self.inbox.iterdir()), [])
        self.assertEqual(ask(dict(self.choice, revision="0"*64))[0], 409)
        self.assertEqual(ask(silent), (202, None))
        sessions.logout(sid)
        self.assertEqual(sessions.confirmed, {})

    def test_dual_approval_and_decline_are_exclusive(self):
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(self.post,[self.choice,dict(self.choice,action="reject")]))
        self.assertEqual(sorted(responses), [202,409])
        decision, = list(self.inbox.iterdir())
        self.assertNotIn(service.PASSWORD,decision.read_text())
        self.assertNotIn(self.headers["X-CSRF-Token"],decision.read_text())
        self.assertEqual(self.post(),409)

    def answer(self, note="Duyệt mẫu hiện tại, giao ảnh tách nền.", **values):
        item = self.get()
        return self.post({**dict(confirm_password=service.PASSWORD, action="answer", revision=item["revision"], note=note), **values})

    def progress(self, **values):
        path = self.root / "folders/task/ticket-34/logs/progress.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), **values)))

    def test_an_answer_starts_gd2_again_and_only_its_new_result_counts(self):
        self.runner.gd2(dict(reports.GD2, status="unclear", findings=[], questions=["Mẫu nào?"]))
        self.assertEqual(self.post(dict(self.choice, action="reject", revision=self.get()["revision"])), 202)
        self.dest.unlink()
        self.assertEqual(worker.tick(), "gd2-unclear")
        item = self.get()
        self.assertEqual((item["actions"], item["answerable"], "csrf_token" in item), ([], True, True))
        for bad in ("", "  ", "x"*2001, 7, None):
            self.assertEqual(self.answer(bad), 400, bad)
        self.assertEqual(self.answer(action="approve"), 400)
        self.assertEqual(self.answer(confirm_password="sai"), 401)
        self.assertFalse((self.root / "answers").exists())
        self.assertEqual(self.answer(), 202)
        self.assertEqual((self.get()["state"], self.post(dict(self.choice, revision=item["revision"]))), ("refreshing", 409))
        self.assertEqual(worker.tick(), "new")
        saved, = worker.load(self.root / "answers/34.json")["items"]
        self.assertEqual(saved["note"], "Duyệt mẫu hiện tại, giao ảnh tách nền.")
        # The old result is still in the folder. It must not come back as the new one.
        self.runner.gd2()
        self.assertEqual(worker.tick(), "idle")
        self.assertEqual(self.get()["state"], "waiting-gd2")
        self.assertNotIn("answerable", self.get())
        self.progress(answers=1)
        self.assertEqual(worker.tick(), "awaiting-approval")

    def test_nothing_to_change_is_a_result_with_ready_answers(self):
        self.dest.unlink()
        self.runner.gd2(dict(reports.GD2, findings=[], proposed=[], checks=[], options=["Chờ đủ 27 ảnh.", 7, "x"*400, "", "c", "d"]))
        self.assertEqual(worker.tick(), "gd2-unclear")
        item = self.get()
        self.assertEqual((item["idle"], item["actions"], item["answerable"]), (True, [], True))
        self.assertEqual(item["plan"]["options"], ["Chờ đủ 27 ảnh.", "x"*300])
        self.assertEqual(self.answer("Chờ đủ 27 ảnh."), 202)
        self.assertEqual(worker.tick(), "new")
        self.runner.gd2(dict(reports.GD2, status="unclear", findings=[], questions=["Mẫu nào?"]))
        self.progress(answers=1)
        self.assertEqual(worker.tick(), "gd2-unclear")
        self.assertNotIn("idle", self.get())
        self.assertEqual(self.get()["plan"]["options"], [])

    def test_waiting_for_quota_asks_nothing_and_goes_on_by_itself(self):
        self.dest.unlink()
        self.runner.gd2(None, status="queued")
        self.assertEqual(worker.tick(), "idle")
        item = self.get()
        self.assertEqual((item["state"], item["gd2_state"]), ("waiting-gd2", "quota"))
        self.assertFalse({"actions", "answerable", "csrf_token"} & set(item))
        self.runner.gd2()
        self.assertEqual(worker.tick(), "awaiting-approval")

    def test_an_answer_restarts_a_ticket_gd2_gave_up_on(self):
        self.dest.unlink()
        self.runner.gd2(None, status="failed")
        self.assertEqual(worker.tick(), "idle")
        self.assertEqual((self.get()["gd2_state"], self.get()["actions"], self.get()["answerable"]), ("failed", [], True))
        self.assertEqual(self.post(dict(self.choice, revision=self.get()["revision"])), 409)
        self.assertEqual(self.answer("Gỡ cả 31 bài"), 202)
        self.assertEqual(worker.tick(), "new")
        self.assertEqual(worker.tick(), "idle")
        self.assertEqual((self.get()["state"], self.get()["gd2_state"]), ("waiting-gd2", "pending"))
        self.runner.gd2()
        self.progress(answers=1)
        self.assertEqual(worker.tick(), "awaiting-approval")
        self.assertEqual(self.answer("Chỉ gỡ tin tức"), 202)
        self.assertEqual(worker.tick(), "new")
        self.assertEqual([i["note"] for i in worker.answers(34)], ["Gỡ cả 31 bài", "Chỉ gỡ tin tức"])
        self.assertEqual(self.runner.jobs(), [])

    def test_reject_never_runs(self):
        self.assertEqual(self.post(dict(self.choice,action="reject")),202)
        self.assertEqual(self.get()["state"],"rejected")
        self.assertEqual(worker.tick(),"rejected")
        self.assertEqual(worker.tick(),"idle")
        self.assertEqual(self.post(),409)
        self.assertEqual(self.runner.jobs(),[])
        self.assertFalse(self.patch.exists())

    def test_full_flow_and_artifact_integrity(self):
        self.assertEqual(self.post(),202)
        self.assertEqual(self.get()["state"],"queued")
        self.assertEqual(self.run_agent(),"review-ready",worker.load(self.dest).get("error"))
        self.assertEqual(worker.tick(),"idle")
        self.assertEqual(self.post(),409)
        self.assertEqual(len(self.runner.jobs()),1)
        detail = self.get()
        self.assertNotIn("actions",detail)
        self.assertNotIn("csrf_token",detail)
        self.assertEqual(detail["changed"],[FILE])
        self.assertIn("+"+AFTER,detail["patch"])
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
        worker.get.return_value = dict(reports.ISSUE,body=reports.ISSUE["body"]+" updated")
        self.assertEqual(worker.tick(),"stale")
        self.assertEqual(self.get()["actions"],["refresh"])
        self.assertEqual(self.runner.jobs(),[])
        self.assertFalse(self.patch.exists())

    def test_issue_changed_while_the_agent_works(self):
        self.assertEqual(self.post(),202)
        self.assertEqual(worker.tick(),"executing")
        worker.get.return_value = dict(reports.ISSUE,title="Khác")
        agent_fix(self.root, self.runner.jobs()[0], {FILE: AFTER})
        self.assertEqual(worker.tick(),"stale")
        self.assertFalse(self.patch.exists())

    def test_an_approved_file_is_gone_from_main(self):
        self.assertEqual(self.post(),202)
        worker.source_index.return_value = ("c"*40,{"src/other.ts":"d"*40})
        self.assertEqual(worker.tick(),"stale")
        self.assertEqual(self.runner.jobs(),[])

    def test_interrupted_never_replays(self):
        self.assertEqual(self.post(),202)
        real = worker.save
        def cut(path, doc):
            if path.parent.name == "jobs":
                raise KeyboardInterrupt()
            real(path, doc)
        with patch.object(worker, "save", side_effect=cut), self.assertRaises(KeyboardInterrupt):
            worker.tick()
        self.assertEqual(worker.tick(),"execution-failed")
        self.assertEqual(self.get()["reason"],"interrupted")
        self.assertEqual(worker.tick(),"idle")
        self.assertEqual(self.runner.jobs(),[])

    def test_work_left_by_the_earlier_version_is_not_repeated(self):
        worker.save(self.dest, dict(worker.load(self.dest), state="executing", execution_tools=[]))
        self.assertEqual(worker.tick(),"execution-failed")
        self.assertEqual((self.get()["reason"],self.runner.jobs()),("interrupted",[]))

    def test_untrusted_edits(self):
        for name, changes in dict(path={"../../x":"x\n"}, other={"src/other.ts":"x\n"}, both={FILE:AFTER,"src/other.ts":"x\n"},
                                  control={FILE:"bad\x00\n"}, hidden={FILE:AFTER+"\u202e\n"}, empty={FILE:""}, same={FILE:SOURCE},
                                  none={}, wrong=[FILE], number={FILE:1}).items():
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.assertEqual(self.post(),202)
                self.assertEqual(self.run_agent(changes or {"":""}),"execution-failed")
                self.assertFalse(self.patch.exists())

    def test_the_agent_stops(self):
        self.assertEqual(self.post(),202)
        self.assertEqual(worker.tick(),"executing")
        agent_answer(self.root, self.runner.jobs()[0], "stopped", code="blocked", reason="Không thấy lỗi")
        self.assertEqual(worker.tick(),"execution-failed")
        self.assertEqual((self.get()["reason"],self.get()["actions"]),("blocked",["refresh"]))

    def test_one_broken_report_does_not_block_another(self):
        self.dest.write_text("broken")
        gd2_folder(self.root / "folders", 35, reports.GD2, kind="task")
        worker.candidates.return_value = [reports.ROOT, (35,78,"task")]
        worker.get.side_effect = lambda path: dict(reports.ISSUE, number=35, html_url=worker.WEB+"/issues/35",
                                            body=reports.ISSUE["body"].replace(":77",":78"),state="closed")
        self.assertEqual(worker.tick(),"closed")
        self.assertEqual(worker.load(self.root/"issue-35.json")["state"],"closed")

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
        # What is already in the file may stay, nothing invisible may be added.
        worker.make_patch({FILE:"a\x1b\n"},{FILE:"b\x1b\n"})
        for mark in "\x00\x1b\u202e\u2066":
            with self.assertRaises(ValueError):
                worker.make_patch({FILE:"a\n"},{FILE:"b"+mark+"\n"})
