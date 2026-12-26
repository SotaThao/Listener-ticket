"""One permission carries a ticket from the Agent's edit to the pull request, CI repairs and the reply.

The real Agent service, intake, Admin, worker and sender run together. Only GitHub, Telegram and the model are fake.
"""
import json
from types import SimpleNamespace
import unittest
from unittest import mock

from tests import test_agent_reports as reports
from tests.delivery_support import ACTOR, FILE_A, FILE_B, Install, agent_answer, agent_fix, agent_jobs
from tg_triage import admin, delivery_gate, microbig_models
from tg_triage import delivery_files as files
from tg_triage import delivery_flow as flow
from tg_triage import delivery_github
from tg_triage.delivery_worker import issue_digest

review = reports.worker
REPLY = "phần hiển thị ảnh trên điện thoại"
SENT = f"Em đã cập nhật {REPLY} và kiểm tra trên website. Anh/Chị xem lại giúp Em nhé."
FIRST, SECOND, THIRD = "const a = 10;", "const a = 11;", "const a = 12;"
LOG = "2030-03-17T10:00:00.0000000Z npm test\n2030-03-17T10:00:01.0000000Z a phải là 11\n" \
      "2030-03-17T10:00:02.0000000Z ##[error]Process completed with exit code 1.\n"


class AgentCase(unittest.TestCase):
    def setUp(self):
        self.env = env = Install()
        self.addCleanup(env.close)
        github = env.github
        self.edits, self.reply, self.seen = [], REPLY, []
        self.on_edit = None
        for name, value in dict(
                STATE=env.review, DELIVERY=env.paths.root, token=lambda: "test", identity=lambda: None,
                verified_blob=lambda sha: github.blobs[sha],
                verify_ticket=self.verify_ticket,
                source_index=lambda head=None: (head or github.refs["main"],
                                                dict(github.files_at(head or github.refs["main"]))),
                get=lambda path: {"/commits/main": dict(sha=github.refs["main"])}[path]).items():
            self.enterContext(mock.patch.object(review, name, value))
        choice = dict(model="gpt-6.3-astra", effort="high")
        self.enterContext(mock.patch.object(microbig_models, "pinned",
                                            return_value=dict(analysis=choice, execution=choice)))
        (env.review / "jobs").mkdir()
        env.enable()

    def verify_ticket(self, root, floor, doc):
        issue = self.env.github.issues[root[0]]
        if issue["state"] != "open" or issue_digest(issue) != doc["ticket_digest"]:
            raise review.Stale()
        return issue

    def work(self, job):
        """The Agent: read the job, make the next planned change, leave the result."""
        self.seen.append(job)
        if self.on_edit:
            self.on_edit()
        step = self.edits.pop(0)
        if step is None:
            return agent_answer(self.env.review, job, "stopped", code="blocked")
        path, before, after = step
        text = job["files"][path] if job["kind"] == "repair" else self.source(path)
        self.assertEqual(text.count(before), 1)
        agent_fix(self.env.review, job, {path: text.replace(before, after)}, self.reply)

    def source(self, path):
        github = self.env.github
        return github.blobs[github.files_at("main")[path]].decode()

    # --- steps -------------------------------------------------------------------

    def propose(self, number=101, paths=(FILE_A,), **source):
        """GĐ1 and GĐ2 are done and the Agent has written its proposal."""
        env = self.env
        env.github.add_issue(number)
        env.gd1_ticket(number, **source)
        env.report(number, state="awaiting-approval", main=env.github.refs["main"], files=[FILE_A, FILE_B],
                   plan=dict(ui=False, screen="", layout=[], questions=[], summary="Sửa ảnh", proposed=["Sửa số"],
                             checks=["Xem lại"], findings=[dict(path=p, observation="Chỗ cần sửa") for p in paths]))
        env.cycle()
        self.assertIn("execute", env.view(number)["actions"], env.view(number))
        return number

    def revision(self, number=101):
        return files.digest((self.env.review / f"issue-{number}.json").read_bytes())

    def allow(self, number=101, *, deliver=True):
        """The Owner presses Duyệt và thực thi, on a page that says what it covers or on an old one."""
        env, revision = self.env, self.revision(number)
        env.write(env.review / "decisions" / f"{number}-{revision}.json",
                  dict(number=number, revision=revision, action="approve", actor=ACTOR, at=int(env.clock())))
        if deliver:
            self.assertTrue(env.admin.permit(number, revision, ACTOR))
        env.cycle()

    def pass_(self, number=101):
        dest = self.env.review / f"issue-{number}.json"
        return review.handle_decision((number, number * 10, "root"), 100, review.load(dest), dest)

    def agent(self, number=101):
        """The review service starts the job, the Agent works, the service takes the result."""
        result = self.pass_(number)
        kind = {"executing": "fix", "fix-running": "repair"}.get(result)
        if kind is None:
            return result
        self.work(next(job for job in agent_jobs(self.env.review, kind) if job not in self.seen))
        return self.pass_(number)

    def to_pr(self, number=101, **options):
        self.edits.append((FILE_A, "const a = 1;", FIRST))
        self.propose(number, **options)
        self.allow(number)
        self.assertEqual(self.agent(number), "review-ready",
                         review.load(self.env.review / f"issue-{number}.json"))
        self.env.cycle()
        self.assertEqual(self.env.state(number), "ci_wait", self.env.view(number))
        return self.env.view(number)["pr"][0]["number"]

    def fail_ci(self, pr, **options):
        self.env.github.ci(pr, conclusion="failure", failed_step="Kiểm thử", log=LOG, **options)
        self.env.cycle()

    def repair(self, before=FIRST, after=SECOND, expect="fix-done"):
        self.edits.append(before and (FILE_A, before, after))
        self.assertEqual(self.agent(), expect)
        self.env.cycle()

    def see_page(self, verdict="fixed", number=101):
        """The Agent opens the real page after the deployment."""
        self.assertEqual(self.pass_(number), "live-running")
        job = agent_jobs(self.env.review, "live")[-1]
        agent_answer(self.env.review, job, result=dict(status=verdict, note="Đã mở trang"))
        self.assertEqual(self.pass_(number), "live-done")

    def merge(self, pr, page="fixed", method="merge"):
        """The Owner merges on GitHub, Actions deploys it and the Agent looks at the page."""
        github = self.env.github
        github.deploy(github.merge(pr, method))
        self.env.cycle(2)
        if page:
            self.see_page(page)
        for _ in range(3):
            self.env.send()
            self.env.cycle()

    def count(self, method, pattern):
        return len([1 for m, p in self.env.github.calls if m == method and flow.re.search(pattern, p)])

    def content(self, pr, path=FILE_A):
        github = self.env.github
        return github.blobs[github.files_at(github.pulls[pr]["head"]["sha"])[path]].decode()

    def alerts(self):
        return [a["kind"] for a in self.env.overview()["alerts"]]


class OnePermission(AgentCase):
    def test_from_one_permission_to_the_reply(self):
        env = self.env
        pr = self.to_pr()
        self.assertEqual(env.github.pulls[pr]["base"]["ref"], "main")
        self.assertIn(FIRST, self.content(pr))
        view = env.view(101)
        self.assertEqual((view["permitted"], view["draft"]["text"], view["draft"]["origin"]), (True, SENT, "agent"))
        env.github.ci(pr)
        env.cycle(3)
        self.assertEqual(env.state(101), "merge_wait")
        self.assertEqual(self.count("PUT", "/merge"), 0, "the Owner is the one who merges")
        env.send()
        self.assertEqual(env.telegram.sent, [], "nothing is said before the deployment")
        self.merge(pr)
        self.assertEqual(env.state(101), "replied", env.view(101))
        message, = env.telegram.sent
        self.assertEqual((message["chat"], message["reply_to"], message["text"]), (flow.GROUP, 1010, SENT))
        env.cycle(3)
        env.send()
        self.assertEqual((len(env.telegram.sent), self.count("POST", "^/pulls$"), self.count("POST", "/git/refs")),
                         (1, 1, 1))
        self.assertEqual([c["action"] for c in map(json.loads, (p.read_text("utf-8") for p in
                          env.paths.commands.iterdir())) if c["ticket"]], ["execute"], "one Owner click in GĐ3")
        self.assertFalse(env.overview()["policy"]["auto_send"], "the general switch was never needed")

    def test_both_merge_buttons_of_github_are_the_checked_merge(self):
        for method in ("squash", "merge"):
            with self.subTest(method):
                self.doCleanups()
                self.setUp()
                pr = self.to_pr()
                self.env.github.ci(pr)
                self.env.cycle()
                self.merge(pr, method=method)
                self.assertEqual((self.env.state(101), len(self.env.telegram.sent)), ("replied", 1), self.env.view(101))

    def test_a_merge_onto_another_main_is_still_refused(self):
        env = self.env
        pr = self.to_pr()
        env.github.ci(pr)
        env.cycle()
        env.github.push_main({FILE_B: b"const c = 7;\n"})
        env.github.deploy(env.github.merge(pr, "merge"))
        env.cycle(2)
        env.command("recheck", 101)
        view = env.view(101)
        self.assertEqual((view["state"], view["reason"]), ("deploy_unverified", "merge_base_differs"))
        self.assertEqual(env.telegram.sent, [])

    def test_a_merge_refused_by_mistake_goes_on_after_a_recheck(self):
        for site, state in ((True, "reply_wait"), (False, "deploy_unverified")):
            with self.subTest(site=site):
                self.doCleanups()
                self.setUp()
                env = self.env
                pr = self.to_pr()
                env.github.ci(pr)
                env.cycle()
                with mock.patch.object(type(env.worker), "_merge_checked", lambda *a: (["0" * 40], False)):
                    env.github.deploy(env.github.merge(pr, "merge"), site=site)
                    env.cycle(2)
                    self.assertEqual(env.view(101)["reason"], "merge_base_differs")
                env.cycle(2)
                self.assertEqual(env.state(101), "deploy_unverified", "nothing moves until the Owner asks")
                env.command("recheck", 101)
                self.assertEqual(env.state(101), state, env.view(101))
                self.assertNotEqual(env.view(101)["reason"], "merge_base_differs")
                for _ in range(3):
                    env.send()
                    env.cycle()
                self.assertEqual(env.telegram.sent, [], "after a refusal the Owner sends the reply")
                if site:
                    self.see_page()
                    env.cycle()
                    env.approve_send(101)
                    env.send()
                    env.cycle()
                    self.assertEqual([m["text"] for m in env.telegram.sent], [SENT])

    def test_the_worker_may_merge_at_the_owners_request(self):
        env = self.env
        pr = self.to_pr()
        env.github.ci(pr)
        env.cycle()
        env.command("merge", 101, env.merge_payload(101))
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        env.cycle(2)
        self.see_page()
        for _ in range(3):
            env.send()
            env.cycle()
        self.assertEqual((env.state(101), len(env.telegram.sent)), ("replied", 1), env.view(101))

    def test_a_failed_deployment_says_nothing(self):
        env = self.env
        pr = self.to_pr()
        env.github.ci(pr)
        env.cycle()
        env.github.deploy(env.github.merge(pr), site=False, conclusion="failure")
        env.cycle(3)
        env.send()
        self.assertEqual((env.state(101), env.telegram.sent), ("deploy_unverified", []), env.view(101))

    def test_the_owner_rewrites_the_reply_before_merging(self):
        env = self.env
        pr = self.to_pr()
        env.github.ci(pr)
        env.cycle()
        text = env.describe(101, "nút xem ảnh lớn")
        self.merge(pr)
        self.assertEqual([m["text"] for m in env.telegram.sent], [text])

    def test_an_edit_after_the_deployment_waits_for_the_owner(self):
        env = self.env
        pr = self.to_pr()
        env.github.ci(pr)
        env.cycle()
        env.github.deploy(env.github.merge(pr))
        env.cycle(2)
        self.assertEqual(env.state(101), "reply_wait", env.view(101))
        text = env.describe(101, "nút xem ảnh lớn")
        for _ in range(3):
            env.send()
            env.cycle()
        self.assertEqual((env.telegram.sent, env.state(101)), ([], "reply_wait"))
        env.approve_send(101)
        env.send()
        env.cycle()
        self.assertEqual([m["text"] for m in env.telegram.sent], [text])

    def test_a_reply_that_breaks_a_text_rule_is_left_to_the_owner(self):
        env = self.env
        self.reply = "tệp src/app.js, xem https://example.test"
        pr = self.to_pr()
        self.assertEqual(env.view(101)["draft"]["origin"], "template")
        env.github.ci(pr)
        env.cycle()
        self.merge(pr)
        self.assertEqual((env.state(101), env.telegram.sent), ("reply_wait", []), env.view(101))
        env.describe(101)
        env.approve_send(101)
        env.send()
        self.assertEqual(len(env.telegram.sent), 1)

    def test_an_approval_that_never_mentioned_the_pull_request_stays_manual(self):
        env = self.env
        self.edits.append((FILE_A, "const a = 1;", FIRST))
        self.propose()
        self.allow(deliver=False)
        self.assertEqual(self.agent(), "review-ready")
        env.cycle(3)
        self.assertEqual((env.state(101), env.view(101)["permitted"], env.github.writes()),
                         ("patch_pending", False, []))
        env.approve_patch(101)
        env.create_pr(101)
        pr = env.view(101)["pr"][0]["number"]
        self.fail_ci(pr)
        self.assertFalse(list(env.paths.fixes.iterdir()), "nobody let the Agent touch this pull request")
        env.github.ci(pr)
        env.cycle()
        self.merge(pr, page=None)
        self.assertIsNone(self.agent(), "nor look at the page for it")
        self.assertEqual((env.state(101), env.telegram.sent), ("reply_wait", []))

    def test_the_permission_names_one_proposal(self):
        env = self.env
        self.propose()
        self.assertEqual(env.admin.permit(101, "0" * 64, ACTOR), True)
        env.cycle()
        self.assertEqual((env.last(101)["status"], env.last(101)["code"]), ("rejected", "report_changed"))
        self.allow()
        self.assertNotIn("execute", env.view(101)["actions"])
        # The edit failed and the Agent proposed again: the first permission does not carry over.
        env.report(101, state="awaiting-approval", main=env.github.refs["main"], files=[FILE_A, FILE_B], round=2,
                   plan=dict(review.load(env.review / "issue-101.json")["plan"], summary="Cách khác"))
        env.cycle()
        self.assertEqual((env.view(101)["permitted"], "execute" in env.view(101)["actions"]), (False, True))
        self.edits.append((FILE_A, "const a = 1;", FIRST))
        self.allow(deliver=False)
        self.assertEqual(self.agent(), "review-ready")
        env.cycle(2)
        self.assertEqual((env.state(101), env.github.writes()), ("patch_pending", []))

    def test_whatever_takes_the_permission_back_stops_the_pull_request(self):
        for name, take in dict(
                stop_ticket=lambda env: (env.command("stop_ticket", 101), env.command("resume_ticket", 101)),
                emergency=lambda env: (env.command("emergency_stop"), env.command("resume")),
                off=lambda env: env.switch("enabled", False)).items():
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                self.edits.append((FILE_A, "const a = 1;", FIRST))
                self.propose()
                self.allow()
                take(self.env)
                self.assertEqual(self.agent(), "review-ready")
                self.env.cycle(3)
                self.assertEqual(self.env.github.writes(), [], self.env.view(101))
                self.assertFalse(self.env.view(101)["permitted"])
                self.assertFalse(self.env.view(101)["auto"]["send"])

    def test_turning_automatic_replies_off_takes_the_reply_back(self):
        env = self.env
        pr = self.to_pr()
        env.switch("auto_send")
        env.switch("auto_send", False)
        env.github.ci(pr)
        env.cycle()
        self.merge(pr)
        self.assertEqual((env.state(101), env.telegram.sent), ("reply_wait", []), env.view(101))

    def test_a_reply_already_queued_is_taken_back_at_once(self):
        env = self.env
        env.switch("auto_send")
        pr = self.to_pr()
        env.github.ci(pr)
        env.cycle()
        env.github.deploy(env.github.merge(pr))
        env.cycle(2)
        self.see_page()
        env.cycle()
        env.send()
        env.cycle()
        self.assertEqual((env.state(101), len(env.outbox())), ("reply_queued", 1), env.view(101))
        env.command("set_policy", payload=dict(key="auto_send", value=False), tick=False)
        env.send()
        env.cycle(2)
        env.send()
        self.assertEqual((env.telegram.sent, env.state(101)), ([], "reply_wait"), env.view(101))

    def test_the_write_gate_and_a_lost_answer(self):
        env = self.env
        env.gates["github_write"] = False
        self.edits.append((FILE_A, "const a = 1;", FIRST))
        self.propose()
        self.allow()
        self.assertEqual(self.agent(), "review-ready")
        env.cycle(3)
        self.assertEqual((env.github.writes(), env.state(101)), ([], "patch_pending"))
        env.gates["github_write"] = True
        env.github.fail("POST", "^/pulls$", applied=True)
        env.cycle()
        self.assertEqual(env.state(101), "pr_unknown")
        env.cycle(2)
        self.assertEqual((env.state(101), self.count("POST", "^/pulls$")), ("ci_wait", 1), env.view(101))

    def test_a_refusal_goes_to_the_owner_and_is_not_repeated(self):
        for name, prepare, reason in (
                ("main moved", lambda env: env.github.push_main({FILE_A: b"const a = 5;\nconst b = 2;\n"}), None),
                ("GitHub refused", lambda env: env.github.fail("POST", "^/pulls$", status=422), "create_not_sent"),
                ("no right to write", lambda env: env.github.fail("POST", "^/git/blobs$", status=403), "github_error"),
                ("ticket closed", lambda env: env.github.issues[101].update(state="closed"), "ticket_changed")):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                env = self.env
                self.edits.append((FILE_A, "const a = 1;", FIRST))
                self.propose()
                self.allow()
                self.assertEqual(self.agent(), "review-ready")
                prepare(env)
                env.cycle()
                writes, state = env.github.writes(), env.state(101)
                self.assertNotIn(state, ("ci_wait", "merge_wait"), env.view(101))
                if reason:
                    self.assertEqual(env.view(101)["reason"], reason)
                env.cycle(3)
                self.assertEqual((env.github.writes(), env.state(101)), (writes, state), "tried again by itself")
                self.assertEqual(env.github.pulls, {})

    def test_a_patch_outside_the_approved_files_is_not_published(self):
        env = self.env
        self.propose()
        self.allow()
        doc = review.load(env.review / "issue-101.json")
        env.report(101, {FILE_B: "const c = 30;\n"}, plan=doc["plan"], reply=REPLY,
                   decision=dict(action="approve", revision=self.revision(), number=101, actor=ACTOR, at=1))
        env.cycle(3)
        self.assertEqual((env.state(101), env.github.writes()), ("patch_pending", []), env.view(101))


class RepairingCI(AgentCase):
    def test_the_agent_reads_the_error_and_commits_onto_the_same_pull_request(self):
        env = self.env
        pr = self.to_pr()
        report = (env.review / "issue-101.json").read_bytes()
        first = env.github.pulls[pr]["head"]["sha"]
        self.fail_ci(pr)
        view = env.view(101)
        self.assertEqual((view["state"], view["reason"], [f["status"] for f in view["fixes"]]),
                         ("pr_blocked", "agent_fixing", ["requested"]))
        env.cycle(3)
        self.assertEqual(len(env.view(101)["fixes"]), 1)
        self.repair()
        ci = self.seen[-1]["ci"]
        self.assertEqual(ci["step"], "Kiểm thử")
        self.assertIn("a phải là 11", ci["log"])
        self.assertNotIn("2030-03-17T", ci["log"])
        head = env.github.pulls[pr]["head"]["sha"]
        self.assertEqual((env.github.commits[head]["parents"], self.content(pr)), ([first], SECOND + "\nconst b = 2;\n"))
        self.assertEqual((env.state(101), list(env.github.pulls)), ("ci_wait", [pr]), env.view(101))
        self.assertEqual((env.review / "issue-101.json").read_bytes(), report, "the approved report keeps its bytes")
        self.assertIsNone(self.agent(), "one answer per request")
        env.github.ci(pr)
        env.cycle()
        self.assertEqual((env.state(101), env.view(101)["pr"][0]["differs"]), ("merge_wait", []), env.view(101))
        self.merge(pr)
        self.assertEqual((env.state(101), len(env.telegram.sent), self.count("POST", "^/pulls$")), ("replied", 1, 1))

    def test_two_rounds_then_the_owner(self):
        env = self.env
        pr = self.to_pr()
        for before, after in ((FIRST, SECOND), (SECOND, THIRD)):
            self.fail_ci(pr)
            self.repair(before, after)
            self.assertEqual(env.state(101), "ci_wait", env.view(101))
        self.assertIn(THIRD, self.content(pr))
        self.fail_ci(pr)
        env.cycle(3)
        self.assertEqual((env.state(101), env.view(101)["reason"], len(env.view(101)["fixes"])),
                         ("pr_blocked", "ci_failed", 2), env.view(101))
        self.assertIn("fix_exhausted", self.alerts())
        self.assertEqual((self.count("PATCH", "/git/refs"), list(env.paths.fixes.iterdir())), (2, []))
        self.assertIsNone(self.agent())
        # The Owner's own commit or a rerun may still turn it green.
        env.github.ci(pr)
        env.cycle()
        self.assertEqual(env.state(101), "merge_wait")
        self.assertNotIn("fix_exhausted", self.alerts())

    def test_the_agent_gives_up_or_is_cut_off(self):
        def cut(env):
            answer = env.review / "fix-101.json"
            env.write(answer, dict(number=101, request_id=files.read_json(env.paths.fixes / "101.json")["request_id"],
                                   state="running", code="", tools=[], started=1))
            self.assertEqual(self.agent(), "fix-failed")
        for name, act, code in (("blocked", lambda env: self.repair(None, expect="fix-failed"), "edit"),
                                ("interrupted", cut, "interrupted"),
                                ("silent", lambda env: env.clock.advance(1801), "timeout")):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                env = self.env
                pr = self.to_pr()
                self.fail_ci(pr)
                act(env)
                env.cycle(3)
                view = env.view(101)
                self.assertEqual((view["state"], view["reason"], [(f["status"], f["code"]) for f in view["fixes"]]),
                                 ("pr_blocked", "ci_failed", [("failed", code)]), view)
                self.assertIn("fix_failed", self.alerts())
                self.assertEqual(self.count("PATCH", "."), 0)
                self.assertIsNone(self.agent(), "the paid work is not repeated")

    def test_taking_the_permission_back_stops_the_repair(self):
        env = self.env
        pr = self.to_pr()
        self.fail_ci(pr)
        self.on_edit = lambda: env.command("stop_ticket", 101)
        self.repair(expect=None)
        env.command("resume_ticket", 101)
        env.cycle(2)
        self.assertEqual((self.count("PATCH", "."), [f["status"] for f in env.view(101)["fixes"]]), (0, ["void"]))

    def test_an_answer_lost_on_the_way_is_read_back_and_not_sent_again(self):
        for applied in (True, False):
            with self.subTest(applied=applied):
                self.doCleanups()
                self.setUp()
                env = self.env
                pr = self.to_pr()
                self.fail_ci(pr)
                env.github.fail("PATCH", ".", applied=applied, status=502)
                self.repair()
                env.cycle(3)
                self.assertEqual(self.count("PATCH", "."), 1)
                if applied:
                    self.assertIn(env.state(101), ("ci_wait",), env.view(101))
                    self.assertNotIn("fix_unknown", self.alerts())
                    continue
                self.assertIn("fix_unknown", self.alerts())
                op, = env.view(101)["ops"]
                self.assertEqual(op["kind"], "update_ref")
                env.command("reconcile", 101, dict(op_key=op["op_key"], observed="not_seen", note="đã xem nhánh"))
                env.cycle(2)
                self.assertEqual((env.view(101)["fixes"][0]["code"], self.count("PATCH", ".")), ("not_seen", 1))

    def test_someone_elses_commit_is_never_overwritten(self):
        env = self.env
        pr = self.to_pr()
        self.fail_ci(pr)
        pull = env.github.pulls[pr]
        branch = pull["head"]["ref"]
        other = env.github.commit(env.github.tree(dict(env.github.files_at(pull["head"]["sha"]),
                                                       **{FILE_B: env.github.blob(b"const c = 9;\n")})),
                                  [pull["head"]["sha"]])
        env.github.refs[branch] = other
        env.github.catch_up(branch)
        self.repair()
        env.cycle(2)
        self.assertEqual((env.state(101), env.github.refs[branch]), ("approval_void", other), env.view(101))
        self.assertEqual(self.count("PATCH", "."), 0)

    def test_a_branch_moved_at_the_last_moment_refuses_the_push(self):
        env = self.env
        pr = self.to_pr()
        self.fail_ci(pr)
        env.github.fail("PATCH", ".", status=422)
        self.repair()
        env.cycle(2)
        self.assertEqual((self.count("PATCH", "."), env.view(101)["fixes"][0]["code"]), (1, "not_sent"))
        self.assertEqual(env.view(101)["reason"], "ci_failed")

    def test_github_still_showing_the_old_head_is_not_a_foreign_commit(self):
        env = self.env
        pr = self.to_pr()
        self.fail_ci(pr)
        env.github.lag = True
        self.repair()
        env.cycle(2)
        self.assertEqual(env.state(101), "ci_wait", env.view(101))
        env.github.catch_up(env.github.pulls[pr]["head"]["ref"])
        env.github.ci(pr)
        env.cycle()
        self.assertEqual(env.state(101), "merge_wait", env.view(101))

    def test_only_a_failing_check_is_repaired(self):
        env = self.env
        pr = self.to_pr()
        env.github.pulls[pr].update(mergeable=False, mergeable_state="dirty")
        self.fail_ci(pr)
        env.cycle()
        self.assertEqual((env.state(101), env.view(101)["fixes"], list(env.paths.fixes.iterdir())),
                         ("pr_blocked", [], []), env.view(101))

    def test_a_forged_or_old_request_is_ignored_by_the_agent_service(self):
        env = self.env
        pr = self.to_pr()
        self.fail_ci(pr)
        path = env.paths.fixes / "101.json"
        good = files.read_json(path)
        for change in (dict(store_id="0" * 32), dict(report_revision="0" * 64), dict(number=102),
                       dict(request_id="../x"), dict(extra=1)):
            with self.subTest(change):
                files.write_json(path, {**good, **change})
                self.assertIsNone(self.agent())
        self.assertFalse((env.review / "fix-101.json").exists())
        files.write_json(path, good)
        self.repair()
        self.assertEqual(env.state(101), "ci_wait")

    def test_the_log_is_cleaned_before_the_agent_sees_it(self):
        env = self.env
        pr = self.to_pr()
        env.github.ci(pr, conclusion="failure", failed_step="Kiểm thử",
                      log="x" * 20000 + "\nghp_" + "a" * 36 + "\n\x1b[31mđỏ\x1b[0m\n##[error]hỏng\nsau lỗi\n")
        env.cycle()
        log = files.read_json(env.paths.fixes / "101.json")["log"]
        self.assertNotIn("ghp_", log)
        self.assertNotIn("\x1b", log)
        self.assertNotIn("sau lỗi", log)
        self.assertTrue(log.endswith("##[error]hỏng"))
        self.assertLessEqual(len(log), flow.LOG_LIMIT)


class JobLog(unittest.TestCase):
    """The link GitHub answers with must be one of its own stores and must not receive the token."""

    def read(self, link, status=302):
        import io
        import urllib.error
        sent = []

        def open_(request, timeout):
            sent.append(request)
            if len(sent) == 1:
                raise urllib.error.HTTPError(request.full_url, status, "x", {"Location": link}, io.BytesIO())
            return io.BytesIO("nhật ký".encode())

        with mock.patch.object(delivery_github, "_opener", return_value=SimpleNamespace(open=open_)):
            try:
                return delivery_github.GitHub("secret").job_log(7), sent
            except delivery_github.GitHubError as error:
                return error, sent

    def test_the_token_stays_with_github(self):
        text, sent = self.read("https://productionresults.blob.core.windows.net/x?sig=1")
        self.assertEqual((text, len(sent)), ("nhật ký", 2))
        self.assertIn("secret", sent[0].get_header("Authorization"))
        self.assertIsNone(sent[1].get_header("Authorization"))

    def test_any_other_link_is_refused(self):
        for link in ("https://example.test/x", "http://a.blob.core.windows.net/x", "https://blob.core.windows.net.evil.test/",
                     "https://u@a.blob.core.windows.net/x", "https://evilblob.core.windows.net/x", ""):
            with self.subTest(link):
                error, sent = self.read(link)
                self.assertIsInstance(error, delivery_github.GitHubError)
                self.assertEqual(len(sent), 1)


class CancelDelivery(unittest.TestCase):
    def setUp(self):
        self.env = env = Install()
        self.addCleanup(env.close)
        (env.review / "decisions").chmod(0o700)
        env.enable()

    def cancel(self):
        env = self.env
        admin._save_decision(env.review, 101, None, "cancel", ACTOR, env.clock(), delivery=env.admin)

    def test_a_queued_merge_is_revoked_and_the_pr_stays_open_even_after_a_late_report(self):
        env = self.env
        env.to_merge_wait()
        pr = env.view(101)["pr"][0]["number"]
        merge = env.body("merge", 101, env.merge_payload(101))
        self.assertEqual(env.admin.command(merge, ACTOR)[0], 202)
        before = env.github.writes()
        self.cancel()
        self.assertEqual(env.admin.command(merge, ACTOR), (409, dict(error="cancel_not_allowed")))
        self.assertTrue(delivery_gate.cancelled(env.paths, 101))
        env.cycle(2)
        self.assertEqual((env.state(101), env.view(101)["actions"]), ("cancelling", []))
        env.report(101, state="cancelled")
        env.cycle()
        env.report(101)
        env.cycle()
        self.assertEqual((env.state(101), env.view(101)["actions"]), ("cancelled", []))
        env.command("resume_ticket", 101, expect=409)
        self.assertEqual((env.github.pulls[pr]["state"], env.github.writes(), env.outbox()), ("open", before, []))
        self.assertEqual(env.new_ticket(102), 102)
        self.assertEqual(env.state(102), "patch_pending")

    def test_even_an_old_ops_permit_and_a_late_alert_cannot_send_on_a_cancelled_ticket(self):
        env = self.env
        env.new_ticket()
        env.switch("ops_alert")
        publish = env.worker._ops

        def alert(key):
            env.worker.store.alert(key, 101, "held")
            publish()

        with mock.patch.object(env.worker, "_ops", side_effect=lambda: alert("first")):
            env.cycle()
        permit, = env.outbox("ops")
        permit["vector"]["tickets"] = {}  # permits written before this release
        files.write_json(env.paths.outbox / (permit["id"] + ".json"), permit)
        self.cancel()
        env.send()
        self.assertEqual(env.receipt(permit["id"])["code"], "revoked")
        with mock.patch.object(env.worker, "_ops", side_effect=lambda: alert("late")):
            env.cycle()
        self.assertEqual([p["id"] for p in env.outbox("ops")], [permit["id"]])
        self.assertEqual(env.telegram.sent, [])

    def test_stop_ticket_is_required_even_when_the_ticket_is_paused_and_gd3_is_off(self):
        env = self.env
        env.new_ticket()
        env.command("stop_ticket", 101)
        env.switch("enabled", False)
        self.cancel()
        self.assertTrue(delivery_gate.cancelled(env.paths, 101))
        self.assertTrue((env.review / "decisions" / "101.cancel.json").exists())

    def test_no_re_admission_when_intake_has_not_yet_seen_the_report(self):
        env = self.env
        env.github.add_issue(101)
        env.gd1_ticket(101)
        env.report(101)
        self.cancel()
        env.cycle(2)
        self.assertIsNone(env.view(101))

    def test_a_merge_claim_that_beats_the_cancel_refuses_even_before_the_next_overview(self):
        env = self.env
        env.to_merge_wait()
        original = env.worker._finish
        def finish(*args):
            original(*args)
            with self.assertRaises(admin.CancelRefused):
                self.cancel()
        with mock.patch.object(env.worker, "_finish", side_effect=finish) as hook:
            env.command("merge", 101, env.merge_payload(101))
            hook.assert_called_once()
        self.assertEqual(env.state(101), "deploy_wait")
        self.assertFalse((env.review / "decisions" / "101.cancel.json").exists())


class FakeDelivery:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def permit(self, *args):
        self.calls.append(args)
        return self.answer


class AdminDecision(unittest.TestCase):
    """The permission is recorded only for an approval made on a page that described it."""

    def setUp(self):
        from tests import test_agent_execution as execution
        case = execution.DecisionTests("run")
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.case = case

    def post(self, body, delivery):
        case = self.case
        case.http.server.delivery = delivery
        status, _, answer = case.http.request(case.detail + "/decision", method="POST", cookie=case.cookie, body=body,
                                              headers=case.headers)
        return status, json.loads(answer)

    def cancel_target(self):
        env = Install()
        self.addCleanup(env.close)
        env.enable()
        env.new_ticket()
        template = dict(env.view(101), number=34)
        files.write_json(env.paths.tickets / "34.json", template)
        return env, template

    def test_cancel_is_refused_by_the_server_for_outward_unknown_merged_and_finished_states(self):
        env, template = self.cancel_target()
        body = dict(self.case.choice, action="cancel")
        for state in ("pr_creating", "pr_unknown", "merging", "merge_unknown", "reply_queued", "reply_unknown",
                      "deploy_wait", "deploy_unverified", "content_wait", "reply_wait", "reply_held", "reply_hold_final",
                      "replied", "skipped", "self_replied", "rejected"):
            with self.subTest(state=state):
                files.write_json(env.paths.tickets / "34.json", dict(template, state=state, paused=True))
                self.assertEqual(self.post(body, env.admin), (409, dict(error="cancel_not_allowed")))
        for partial in (dict(pr=[dict(merge_sha="a"*40)]), dict(ops=[dict(status="unknown")])):
            files.write_json(env.paths.tickets / "34.json", dict(template, state="ci_wait", **partial))
            self.assertEqual(self.post(body, env.admin)[0], 409)
        self.assertEqual(list(self.case.inbox.iterdir()), [])
        self.assertFalse(delivery_gate.cancelled(env.paths, 34))

    def test_cancel_requires_a_fresh_matching_delivery_view(self):
        env, ticket = self.cancel_target()
        body = dict(self.case.choice, action="cancel")
        for bad in (dict(ticket, number=35), dict(ticket, store_id="old"), {}):
            files.write_json(env.paths.tickets / "34.json", bad)
            self.assertEqual(self.post(body, env.admin), (409, dict(error="cancel_unconfirmed")))
        files.write_json(env.paths.tickets / "34.json", ticket)
        env.clock.advance(181)
        self.assertEqual(self.post(body, env.admin), (409, dict(error="cancel_unconfirmed")))
        self.assertFalse(delivery_gate.cancelled(env.paths, 34))

    def test_retry_after_revocation_but_before_the_decision_survives_a_new_revision(self):
        env, ticket = self.cancel_target()
        self.assertIsNone(env.admin.stop_for_cancel(34, ACTOR))
        self.assertEqual(list(self.case.inbox.iterdir()), [])
        files.write_json(env.paths.tickets / "34.json", dict(ticket, revision=ticket["revision"] + 1, paused=True))
        self.assertEqual(self.post(dict(self.case.choice, action="cancel"), env.admin), (202, dict(accepted=True)))
        self.assertTrue((self.case.inbox / "34.cancel.json").exists())

    def test_cancel_never_claims_success_until_the_stop_is_confirmed(self):
        env, _ = self.cancel_target()
        body = dict(self.case.choice, action="cancel")
        for result in (("pending", []), ("confirmed", [dict(kind="merge", ticket=34)])):
            with mock.patch.object(delivery_gate, "revoke", return_value=result):
                self.assertEqual(self.post(body, env.admin), (409, dict(error="cancel_unconfirmed")))
                self.assertEqual(list(self.case.inbox.iterdir()), [])
        self.assertEqual(self.post(body, env.admin), (202, dict(accepted=True)))
        self.assertTrue(delivery_gate.cancelled(env.paths, 34))
        commands = [files.read_json(path) for path in env.paths.commands.glob("*.json")]
        self.assertEqual([c["action"] for c in commands if c["ticket"] == 34], ["stop_ticket"])

    def test_only_an_informed_approval_reaches_gd3(self):
        choice, delivery = self.case.choice, FakeDelivery(True)
        for bad in (dict(choice, delivery="yes"), dict(choice, action="reject", delivery=True), dict(choice, other=True)):
            self.assertEqual(self.post(bad, delivery)[0], 400)
        self.assertEqual(self.post(dict(choice, confirm_password="wrong", delivery=True), delivery)[0], 401)
        self.assertEqual(self.post(dict(choice, revision="0" * 64, delivery=True), delivery)[0], 409)
        self.assertEqual(delivery.calls, [])
        self.assertEqual(self.post(dict(choice, delivery=True), delivery), (202, dict(accepted=True, delivery=True)))
        (number, revision, actor), = delivery.calls
        self.assertEqual((number, revision), (34, choice["revision"]))
        self.assertRegex(actor, "^admin-ui[.]")

    def test_the_old_request_answers_as_before(self):
        delivery = FakeDelivery(True)
        self.assertEqual(self.post(self.case.choice, delivery), (202, dict(accepted=True)))
        self.assertEqual(delivery.calls, [])

    def test_the_decision_stands_without_gd3(self):
        self.assertEqual(self.post(dict(self.case.choice, delivery=True), None),
                         (202, dict(accepted=True, delivery=False)))
        self.assertEqual(len(list(self.case.inbox.iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
