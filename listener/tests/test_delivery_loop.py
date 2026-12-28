"""The Agent loops of GĐ2 and GĐ3: from the GĐ2 folder to the pull request, the real website and the reply.

The real Agent service, intake, Admin, worker and sender run together. Only GitHub, Telegram and the Agent are fake;
what the Agent leaves behind has the shape of gd2-native/microbig-gd3.mjs, which has its own tests.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import unittest
from unittest import mock

from tests import test_delivery_agent as base
from tests.delivery_support import ACTOR, FILE_A, FILE_B, agent_answer, agent_fix, agent_jobs, gd2_folder
from tg_triage import delivery_files as files
from tg_triage import delivery_flow as flow
from tg_triage import microbig_models as models

review = base.review
NEW = "tests-unit/anh.test.mjs"
ASSET = "https://github.com/user-attachments/assets/00000000-0000-0000-0000-00000000000"
PLAN = dict(status="ready", summary="Ảnh tính sai bề rộng", findings=[dict(path=FILE_A, observation="Tính sai")],
            proposed=["Sửa phép tính"], checks=["Chụp lại trang"], questions=[])


class LoopCase(base.AgentCase):
    def setUp(self):
        super().setUp()
        env = self.env
        self.folders = Path(env.tmp) / "folders"
        for name, value in dict(FOLDERS=self.folders, check_issue=lambda root, issue: issue["state"],
                                get=self.get).items():
            self.enterContext(mock.patch.object(review, name, value))

    def get(self, path):
        github = self.env.github
        if path.startswith("/issues/"):
            return github.issues[int(path.rsplit("/", 1)[1])]
        return {"/commits/main": dict(sha=github.refs["main"])}[path]

    def gd2(self, number=101, plan=PLAN, **options):
        gd2_folder(self.folders, number, plan, **options)

    def tick(self, number=101):
        """One pass of the Agent service for this ticket."""
        with mock.patch.object(review, "print", create=True):
            return review.process((number, number * 10, "bug"), 100)

    def doc(self, number=101):
        return review.load(self.env.review / f"issue-{number}.json")

    def ticket(self, number=101, **options):
        self.env.github.add_issue(number)
        self.env.gd1_ticket(number)
        self.gd2(number, **options)
        result = self.tick(number)
        self.env.cycle()
        return result

    def jobs(self, kind="fix"):
        return agent_jobs(self.env.review, kind)

    def answer(self, job, state="done", **values):
        agent_answer(self.env.review, job, state, **values)

    def fixed(self, job, changes=None, **values):
        agent_fix(self.env.review, job, changes or {FILE_A: "const a = 10;\nconst b = 2;\n"}, base.REPLY, **values)

    def to_job(self, **options):
        self.assertEqual(self.ticket(**options), "awaiting-approval", self.doc())
        self.allow()
        self.assertEqual(self.tick(), "executing", self.doc())
        self.env.cycle()
        return self.jobs()[-1]

    def to_pull(self, changes=None):
        self.fixed(self.to_job(), changes)
        self.assertEqual(self.tick(), "review-ready", self.doc())
        self.env.cycle()
        self.assertEqual(self.env.state(101), "ci_wait", self.env.view(101))
        return self.env.view(101)["pr"][0]["number"]

    def deployed(self, pr):
        self.env.github.ci(pr)
        self.env.cycle()
        self.merge(pr, page=None)

    def look(self, verdict="fixed", **options):
        self.assertEqual(self.tick(), "live-running")
        job, = self.jobs("live")
        self.answer(job, result=dict(status=verdict, note="Đã mở trang"), **options)
        self.assertEqual(self.tick(), "live-" + ("done" if options.get("state", "done") == "done" else "failed"))
        self.env.cycle()
        self.env.send()
        self.env.cycle()
        return job


class Proposal(LoopCase):
    def test_the_gd2_report_is_the_proposal(self):
        self.assertEqual(self.ticket(), "awaiting-approval")
        doc = self.doc()
        self.assertEqual((doc["plan"]["summary"], doc["files"], doc["main"], doc["tools"]),
                         (PLAN["summary"], [FILE_A], self.env.github.refs["main"], []))
        self.assertIsNone(self.tick(), "nothing more happens before the Owner decides")

    def test_waiting_for_gd2(self):
        env = self.env
        env.github.add_issue(101)
        env.gd1_ticket(101)
        for status, plan, seen in ((None, None, "pending"), ("running", None, "pending"), ("failed", None, "failed"),
                                   ("published", None, "pending")):
            if status:
                self.gd2(status=status, plan=plan)
            for _ in range(3):
                self.assertIsNone(self.tick())
            self.assertEqual((self.doc()["state"], self.doc()["gd2_state"]), ("waiting-gd2", seen))
        self.gd2(version=2, status="published")
        progress = self.folders / "bug/ticket-101/logs/progress.json"
        env.write(progress, dict(issue_number=101, revision=1, status="published"))
        self.assertIsNone(self.tick(), "a report about an earlier version does not count")
        self.gd2(version=2)
        self.assertEqual(self.tick(), "awaiting-approval")

    def test_nothing_to_approve_without_a_reproduced_fault(self):
        for name, plan in (("unclear", dict(PLAN, status="unclear", findings=[], questions=["Trang nào?"])),
                           ("path", dict(PLAN, findings=[dict(path="scripts/deploy.mjs", observation="x")]))):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.assertEqual(self.ticket(plan=plan), "gd2-unclear")
                doc = self.doc()
                self.assertTrue(doc["plan"]["questions"])
                self.assertEqual(doc["plan"]["findings"], [])
                self.assertNotIn("execute", self.env.view(101)["actions"])
                self.gd2(version=2)
                self.assertEqual((self.tick(), self.tick()), ("new", "awaiting-approval"), "the reporter answered")

    def test_a_new_message_replaces_the_proposal(self):
        self.ticket()
        old = self.revision()
        self.gd2(version=2, plan=dict(PLAN, summary="Khác"))
        self.assertEqual((self.tick(), self.tick()), ("new", "awaiting-approval"))
        self.assertNotEqual(self.revision(), old)
        self.assertEqual(self.doc()["plan"]["summary"], "Khác")

    def test_a_damaged_report_stops_only_this_ticket(self):
        self.env.github.add_issue(101)
        self.env.gd1_ticket(101)
        for plan in ([], dict(status="ready"), dict(PLAN, findings=[dict(path=FILE_A)]), dict(PLAN, proposed=[1])):
            self.gd2(plan=plan)
            with self.assertRaises((ValueError, KeyError, TypeError)):
                self.tick()


class Fixing(LoopCase):
    def test_two_owner_actions_from_ticket_to_reply(self):
        env = self.env
        test = "test('ảnh', () => {});\n"
        pr = self.to_pull({FILE_A: "const a = 10;\nconst b = 2;\n", NEW: test})
        self.assertEqual((self.content(pr), self.content(pr, NEW)), ("const a = 10;\nconst b = 2;\n", test))
        view = env.view(101)
        self.assertEqual((view["report"]["changed"], view["draft"]["text"], view["agent"]["cause"]),
                         ([FILE_A, NEW], base.SENT, "Sai phép tính"))
        self.assertIsNone(self.tick())
        self.deployed(pr)
        self.assertEqual((env.state(101), env.telegram.sent), ("reply_wait", []), "nothing is said before the page is seen")
        self.assertEqual(env.view(101)["live"]["status"], "requested")
        job = self.look()
        self.assertEqual((job["page"], job["steps"], job["source"]), ("/san-pham", ["Mở trang"], self.doc()["agent"]["job"]))
        self.assertEqual((env.state(101), env.view(101)["live"]["status"]), ("replied", "fixed"), env.view(101))
        self.assertEqual([m["text"] for m in env.telegram.sent], [base.SENT])
        self.assertIsNone(self.tick())
        self.assertEqual((len(self.jobs()), len(self.jobs("live"))), (1, 1))

    def test_a_page_that_is_not_right_is_left_to_the_owner(self):
        for verdict, state in (("still", "done"), ("unsure", "done"), ("fixed", "failed")):
            with self.subTest(verdict=verdict, state=state):
                self.doCleanups()
                self.setUp()
                self.deployed(self.to_pull())
                self.look(verdict, state=state)
                env = self.env
                self.assertEqual((env.state(101), env.telegram.sent), ("reply_wait", []))
                self.assertIn("live_check", self.alerts())
                env.cycle(3)
                self.assertIsNone(self.tick(), "asked once per deployment")
                env.approve_send(101)
                env.send()
                env.cycle()
                self.assertEqual(env.state(101), "replied", "the Owner may still answer")

    def test_no_answer_about_the_page(self):
        self.deployed(self.to_pull())
        self.env.clock.advance(1801)
        self.env.cycle(2)
        self.assertEqual((self.env.state(101), self.env.view(101)["live"]["status"]), ("reply_wait", "failed"))
        self.assertIsNone(self.tick(), "the request is withdrawn")

    def test_the_job_names_what_was_approved_and_the_newest_main(self):
        self.ticket()
        self.env.github.push_main({FILE_B: b"const c = 4;\n"})
        self.allow()
        self.assertEqual(self.tick(), "executing")
        job, = self.jobs()
        self.assertEqual((job["main"], job["scope"], job["model"], job["plan"]["summary"]),
                         (self.env.github.refs["main"], [FILE_A], "gpt-6.3-astra", PLAN["summary"]))
        for _ in range(3):
            self.assertIsNone(self.tick(), "one job, however often the service looks")
        self.assertEqual(len(self.jobs()), 1)
        self.fixed(job)
        self.assertEqual(self.tick(), "review-ready", self.doc())
        self.env.cycle()
        self.assertEqual(self.env.state(101), "ci_wait", self.env.view(101))

    def test_what_the_agent_left_is_checked_again(self):
        cases = dict(outside={FILE_A: "x\n", FILE_B: "x\n"}, only_test={NEW: "x\n"}, workflow={FILE_A: "x\n", flow.WORKFLOW_PATH: "x\n"},
                     path={FILE_A: "x\n", "tests-unit/../x.test.mjs": "x\n"}, invisible={FILE_A: "x\u202e\n"}, secret={FILE_A: "ghp_" + "a1" * 18 + "\n"},
                     same={FILE_A: "const a = 1;\nconst b = 2;\n"})
        for name, changes in cases.items():
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.fixed(self.to_job(), changes)
                self.assertEqual((self.tick(), self.doc()["reason"]), ("execution-failed", "check"))
                self.env.cycle(2)
                self.assertEqual(self.env.github.pulls, {})

    def test_the_agent_stops_and_asks(self):
        self.answer(self.to_job(), "stopped", code="blocked", reason="Không thấy lỗi trên bản mới.")
        self.assertEqual(self.tick(), "execution-failed")
        self.assertEqual((self.doc()["reason"], self.doc()["note"]), ("blocked", "Không thấy lỗi trên bản mới."))
        self.env.cycle(2)
        self.assertEqual(self.env.github.pulls, {})

    def test_a_wider_fix_needs_a_new_approval(self):
        first = self.to_job()
        self.answer(first, "stopped", code="needs_scope", reason="Tệp kia dùng chung.", paths=[FILE_B, "scripts/x.mjs"])
        self.assertEqual(self.tick(), "awaiting-approval")
        doc = self.doc()
        self.assertEqual((doc["files"], "decision" in doc, len(doc["plan"]["questions"])), ([FILE_A, FILE_B], False, 1))
        self.env.cycle(2)
        self.assertIsNone(self.tick(), "the first approval does not cover it")
        self.assertIn("execute", self.env.view(101)["actions"])
        self.allow()
        self.assertEqual(self.tick(), "executing")
        second = next(j for j in self.jobs() if j["id"] != first["id"])
        self.assertEqual(second["scope"], [FILE_A, FILE_B])
        self.fixed(second, {FILE_A: "const a = 10;\n", FILE_B: "const c = 4;\n"})
        self.assertEqual(self.tick(), "review-ready", self.doc())
        self.env.cycle()
        self.assertEqual(self.env.state(101), "ci_wait", self.env.view(101))

    def test_stopping_reaches_a_running_agent(self):
        for name, stop in (("ticket", lambda env: env.command("stop_ticket", 101)), ("all", lambda env: env.command("emergency_stop"))):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                job = self.to_job()
                stop(self.env)
                self.assertEqual((self.tick(), self.doc()["reason"]), ("execution-failed", "cancelled"))
                self.assertTrue((self.env.review / "jobs" / f"{job['id']}.cancel").exists())
                self.fixed(job)
                self.assertIsNone(self.tick(), "an answer that comes later is not used")
                self.env.cycle(2)
                self.assertEqual(self.env.github.pulls, {})

    def test_a_lost_or_endless_job_fails_and_is_not_repeated(self):
        job = self.to_job()
        path = self.env.review / "jobs" / f"{job['id']}.json"
        cases = (("timeout", ".started", 101 * 60), ("not_started", ".json", 6 * 3600 + 60))
        for code, suffix, age in cases:
            target = path.with_suffix(suffix)
            data = self.env.review / "issue-101.json"
            before = data.read_bytes()
            if suffix == ".started":
                target.touch()
            old = time.time() - age
            os.utime(target, (old, old))
            self.assertEqual((self.tick(), self.doc()["reason"]), ("execution-failed", code))
            self.env.write(data, before)
            path.with_suffix(".started").unlink(missing_ok=True)
        path.unlink()
        self.assertEqual((self.tick(), self.doc()["reason"]), ("execution-failed", "interrupted"))
        self.assertIsNone(self.tick())

    def test_a_ticket_changed_meanwhile_is_not_published(self):
        self.fixed(self.to_job())
        self.env.github.issues[101]["title"] = "Khác"
        self.assertEqual(self.tick(), "stale")

    def test_the_pull_request_text(self):
        for images, expected in ((True, "![Trước](" + ASSET + "1)"), (False, "Ảnh xem trên Admin.")):
            job = dict(cause="Do @someone, Fixes #7 <img src=x> [a](https://evil.example)", change="Sửa", page="/",
                       checks=[dict(name="lint", ok=True, seconds=3)],
                       images={"before.png": ASSET + "1", "after.png": ASSET + "2"} if images else {})
            text = flow.pr_body(101, dict(agent=job, changed=[FILE_A], patch_sha="a" * 64))
            self.assertIn(expected, text)
            for bad in ("@someone", "#7", "<img", "evil.example"):
                self.assertNotIn(bad, text)
            self.assertTrue(text.startswith("Refs #101\n"))


class Repairing(LoopCase):
    def test_the_agent_repairs_ci_on_the_same_pull_request(self):
        test = "test('ảnh', () => {});\n"
        pr = self.to_pull({FILE_A: "const a = 10;\nconst b = 2;\n", NEW: test})
        head = self.env.github.pulls[pr]["head"]["sha"]
        self.fail_ci(pr)
        self.assertEqual(self.tick(), "fix-running")
        self.env.cycle()
        job, = self.jobs("repair")
        self.assertEqual((job["files"], job["ci"]["step"]), ({FILE_A: "const a = 10;\nconst b = 2;\n", NEW: test}, "Kiểm thử"))
        self.env.clock.advance(3000)
        self.env.cycle()
        self.assertEqual(self.env.view(101)["reason"], "agent_fixing", "an Agent at work gets its time")
        self.fixed(job, {FILE_A: "const a = 12;\nconst b = 2;\n"})
        self.assertEqual(self.tick(), "fix-done")
        self.env.cycle()
        self.assertEqual((self.env.state(101), list(self.env.github.pulls)), ("ci_wait", [pr]), self.env.view(101))
        self.assertEqual(self.content(pr), "const a = 12;\nconst b = 2;\n")
        now = self.env.github.pulls[pr]["head"]["sha"]
        self.assertEqual((self.env.github.commits[now]["parents"], NEW in self.env.github.files_at(now)), ([head], False))
        self.deployed(pr)
        self.look()
        self.assertEqual(self.env.state(101), "replied", self.env.view(101))

    def test_an_agent_that_gives_up_leaves_it_to_the_owner(self):
        pr = self.to_pull()
        self.fail_ci(pr)
        self.tick()
        self.answer(self.jobs("repair")[0], "stopped", code="blocked", reason="Lỗi mạng")
        self.assertEqual(self.tick(), "fix-failed")
        self.env.cycle(2)
        self.assertEqual((self.env.state(101), self.env.view(101)["reason"]), ("pr_blocked", "ci_failed"))
        self.assertIn("fix_failed", self.alerts())


class ModelCheck(LoopCase):
    """The Owner's model check is answered by the CLI that does the work, not by the App Server."""

    PAIR = dict(analysis=dict(model="gpt-6.3-astra", effort="high"), execution=dict(model="gpt-6.3-astra", effort="medium"))

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(models, "catalog", return_value=({"gpt-6.3-astra": ["medium", "high"]}, "v1")))
        self.enterContext(mock.patch.object(review, "token"))
        self.enterContext(mock.patch.object(review, "candidates", return_value=[]))
        self.env.write(self.env.review / "start.json", dict(repo=review.RID, generation=review.GEN, group=review.GROUP, floor=33))
        self.ask("a")

    def ask(self, name, at=None):
        (self.env.review / "decisions").mkdir(exist_ok=True)
        models._publish(self.env.review / "decisions" / models.SETTINGS, dict(selected=models.defaults(), previous=None,
                        check=dict(selected=self.PAIR, at=at or int(time.time()), catalog="v1", id=name * 32)))

    def state(self):
        return models.view(self.env.review)["check"]["state"]

    def test_the_agent_loop_answers_the_check_once(self):
        review.tick()
        job, = self.jobs("probe")
        self.assertEqual((job["number"], job["choices"]), (0, [self.PAIR["analysis"], self.PAIR["execution"]]))
        review.tick()
        self.assertEqual((self.state(), len(self.jobs("probe"))), ("running", 1))
        self.answer(job)
        review.tick()
        review.tick()
        self.assertEqual((self.state(), len(self.jobs("probe"))), ("ok", 1))

    def test_a_model_the_agent_cannot_use_fails(self):
        review.tick()
        self.answer(self.jobs("probe")[0], state="failed")
        review.tick()
        self.assertEqual(self.state(), "failed")
        self.assertNotIn("problem", models.view(self.env.review)["check"])

    def test_a_failed_check_says_what_to_do(self):
        for name, answer, told in (("b", dict(code="login", model="gpt-6.3-astra", reason="private"), ("login", "gpt-6.3-astra")),
                                   ("c", dict(code="quota", model="private"), ("quota", None)), ("d", dict(code="private"), (None, None))):
            with self.subTest(name):
                self.ask(name)
                review.tick()
                job = next(job for job in self.jobs("probe") if job["id"] not in getattr(self, "answered", ()))
                self.answered = (*getattr(self, "answered", ()), job["id"])
                self.answer(job, state="failed", **answer)
                review.tick()
                check = models.view(self.env.review)["check"]
                self.assertEqual((check["state"], check.get("problem"), check.get("model")), ("failed", *told))
                self.assertNotIn("private", json.dumps(check))

    def test_a_check_nobody_waits_for_is_cancelled(self):
        cancelled = lambda: len(list((self.env.review / "jobs").glob("*.cancel")))
        review.tick()
        self.ask("b")
        review.tick()
        self.assertEqual((len(self.jobs("probe")), cancelled(), self.state()), (2, 1, "running"))
        self.ask("b", int(time.time()) - 700)
        review.tick()
        review.tick()
        self.assertEqual((len(self.jobs("probe")), cancelled(), self.state()), (2, 2, "failed"))


@unittest.skipUnless(shutil.which("node") and shutil.which("git"), "needs node and git")
class Runner(unittest.TestCase):
    def test_the_runner(self):
        """gd2-native/test: the private copy, what is refused, what the checks decide."""
        folder = Path(__file__).resolve().parents[1] / "gd2-native" / "test"
        files = sorted(folder.glob("*.test.mjs"))
        if not files:
            self.skipTest("no *.test.mjs files tracked in source")
        result = subprocess.run([shutil.which("node"), "--test", *map(str, files)],
                                capture_output=True, encoding="utf-8", timeout=170,
                                env=dict(os.environ, MICROBIG_GIT=shutil.which("git")))
        self.assertEqual(result.returncode, 0, result.stdout[-6000:])


if __name__ == "__main__":
    unittest.main()
