"""QA cases TC01–TC38 of GĐ3 (tickets, pull requests, Actions) over fake services.

Each test name carries the case id from Docs/03-qa.  A case is covered only as
far as its assertions go; the evidence report states what is left out.
"""
import json
import unittest

from tests.delivery_support import ACTOR, FILE_A, FILE_B, GEN, Install, sha1
from tg_triage import delivery_files as files
from tg_triage import delivery_flow as flow
from tg_triage import delivery_intake as intake
from tg_triage.delivery_github import GitHubError


class Case(unittest.TestCase):
    enable = True

    def setUp(self):
        self.env = Install()
        self.addCleanup(self.env.close)
        if self.enable:
            self.env.enable()

    def known(self):
        return [t["number"] for t in self.env.overview()["tickets"]]

    def external_writes(self):
        return self.env.github.writes()


class Tickets(Case):
    enable = False

    def test_tc01_new_install_is_off_and_writes_nothing(self):
        env = self.env
        env.github.add_issue(101)
        env.gd1_ticket(101)
        env.report(101)
        env.cycle(3)
        overview = env.overview()
        self.assertEqual(overview["policy"], dict(enabled=False, auto_merge=False, auto_send=False,
                                                  ops_alert=False, stopped=False, revision=1))
        self.assertEqual(overview["tickets"], [])
        self.assertEqual(env.github.calls, [])
        self.assertEqual(list(env.paths.outbox.iterdir()), [])

    def test_tc02_enable_records_floor_and_adopts_nothing_old(self):
        env = self.env
        env.github.add_issue(101)
        env.gd1_ticket(101)
        env.report(101)
        env.clock.advance(60)
        env.enable()
        env.cycle(3)
        self.assertEqual(self.known(), [])
        self.assertEqual(env.github.writes(), [])

    def test_tc03_new_ticket_waits_for_patch_approval(self):
        env = self.env
        env.enable()
        env.new_ticket(101)
        view = env.view(101)
        self.assertEqual((view["state"], view["step"]), ("patch_pending", 4))
        self.assertEqual(view["source"]["message_id"], 1010)
        self.assertEqual(view["actions"], ["approve_patch", "rework", "reject_patch"])

    def test_tc04_route_out_of_scope_is_ignored(self):
        env = self.env
        env.enable()
        env.write_route(mode="off")
        env.clock.advance(1)
        env.new_ticket(101)
        self.assertEqual(self.known(), [])
        self.assertFalse(env.overview()["route_live"])
        env.write_route(mode="live", groups=[-100999])
        env.cycle()
        self.assertEqual(self.known(), [])
        env.write_route(groups=[flow.GROUP], repo="PersonalProjectJob/other")
        env.cycle()
        self.assertEqual(self.known(), [])
        self.assertEqual(env.github.writes(), [])

    def test_tc05_intake_uses_the_same_links_as_the_agent(self):
        import importlib.util
        from pathlib import Path

        env = self.env
        env.enable()
        env.new_ticket(101)
        for number, spoil in ((102, "UPDATE groups SET status='planned' WHERE issue_number=102"),
                              (103, "UPDATE messages SET issue_url='x' WHERE issue_number=103"),
                              (104, "INSERT INTO followup_roots(root_key,chat_id,source_message_id,group_key,"
                                    "case_key,issue_number) VALUES('second',-1005964032909,1040,'group-104',"
                                    "'case-104',104)")):
            env.github.add_issue(number)
            env.gd1_ticket(number)
            env.report(number)
            env.listener.connection.execute(spoil)
            env.listener.connection.commit()
        env.cycle()
        self.assertEqual(self.known(), [101])
        source = Path(__file__).resolve().parents[1] / "tools" / "microbig_review" / "review.py"
        spec = importlib.util.spec_from_file_location("review_for_delivery", source)
        review = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(review)
        self.assertEqual(flow.ACTOR, review.ACTOR)
        arguments = (flow.GROUP, 100, intake.WEB)
        mine = [row[0] for row in env.listener.connection.execute(intake.SQL, arguments)]
        theirs = [row[0] for row in env.listener.connection.execute(review.SQL, arguments)]
        self.assertEqual(mine, theirs)
        issue = env.github.issues[101]
        from tg_triage.delivery_worker import issue_digest
        self.assertEqual(issue_digest(issue), review.ticket_digest(issue))

    def test_tc06_agent_waiting_for_gd2_is_only_shown(self):
        env = self.env
        env.enable()
        env.github.add_issue(101)
        env.gd1_ticket(101)
        env.report(101, state="waiting-gd2")
        before = (env.review / "issue-101.json").read_bytes()
        env.cycle(3)
        view = env.view(101)
        self.assertEqual((view["state"], view["step"]), ("tracking", 2))
        self.assertEqual(view["actions"], ["stop_ticket"])
        self.assertEqual((env.review / "issue-101.json").read_bytes(), before)

    def test_tc07_tickets_made_while_off_stay_out(self):
        env = self.env
        env.enable()
        env.switch("enabled", False)
        env.clock.advance(5)
        env.new_ticket(101)
        env.clock.advance(5)
        env.command("set_policy", payload=dict(key="enabled", value=True))
        env.clock.advance(5)
        env.cycle(3)
        self.assertEqual(self.known(), [])
        env.new_ticket(102)
        self.assertEqual(self.known(), [102])

    def test_tc08_new_generation_blocks_writes(self):
        env = self.env
        env.enable()
        env.to_merge_wait(101)
        env.command("merge", 101, env.merge_payload(101), tick=False)
        env.write_route(generation="0" * 32)
        env.cycle(3)
        self.assertEqual(env.github.writes("/merge"), [])
        self.assertFalse(env.overview()["route_live"])

    def test_tc09_issue_changed_before_approval(self):
        env = self.env
        env.enable()
        for number, change in ((101, dict(state="closed")), (102, dict(labels=[{"name": "needs-human"}])),
                               (103, dict(body="khác"))):
            env.new_ticket(number)
            env.github.issues[number].update(change)
            env.approve_patch(number)
            self.assertEqual(env.last(number)["code"], "ticket_changed", number)
            self.assertEqual(env.state(number), "patch_pending")
        self.assertEqual(env.github.writes(), [])

    def test_tc10_one_damaged_ticket_does_not_block_others(self):
        env = self.env
        env.enable()
        for number in (101, 102):
            env.github.add_issue(number)
            env.gd1_ticket(number)
            env.report(number)
        (env.review / "issue-101.json").write_bytes(b"{broken")
        env.cycle()
        self.assertEqual(self.known(), [102])
        (env.paths.inbox / "issue-103.json").write_bytes(b"[]")
        env.cycle()
        self.assertEqual(env.state(102), "patch_pending")


class PullRequests(Case):
    def test_tc11_patch_approval_binds_the_reviewed_report(self):
        env = self.env
        env.new_ticket(101)
        report = env.view(101)["report"]
        env.command("approve_patch", 101, dict(report_revision="0" * 64, patch_sha=report["patch_sha"],
                                               main=report["main"]))
        self.assertEqual(env.last(101)["code"], "report_changed")
        env.approve_patch(101)
        self.assertEqual(env.state(101), "pr_pending")
        self.assertEqual(env.github.writes(), [])

    def test_tc12_rejected_patch_makes_no_pull_request(self):
        env = self.env
        env.new_ticket(101)
        env.command("reject_patch", 101)
        self.assertEqual(env.state(101), "rejected")
        self.assertEqual(env.view(101)["actions"], [])
        self.assertIsNotNone(env.view(101)["patch"])
        self.assertEqual(env.github.writes(), [])

    def test_tc14_creates_one_branch_and_one_pull_request(self):
        env = self.env
        env.new_ticket(101)
        env.approve_patch(101)
        main = env.github.refs["main"]
        env.create_pr(101)
        pr = env.view(101)["pr"][0]
        head = env.github.commits[pr["head_sha"]]
        self.assertEqual(head["parents"], [main])
        self.assertEqual(env.github.blobs[env.github.files_at(pr["head_sha"])[FILE_A]],
                         b"const a = 10;\nconst b = 2;\n")
        self.assertEqual(env.github.files_at(pr["head_sha"])[FILE_B], env.github.files_at(main)[FILE_B])
        body = env.github.pulls[pr["number"]]["body"]
        self.assertIn("Refs #101", body)
        for word in ("close", "fix", "resolve"):
            self.assertNotIn(word, body.lower())
        self.assertEqual(env.github.pulls[pr["number"]]["base"]["ref"], "main")

    def test_tc15_main_changed_a_patched_file(self):
        env = self.env
        env.new_ticket(101)
        env.approve_patch(101)
        env.github.push_main({FILE_A: b"const a = 1;\nconst b = 3;\n"})
        env.create_pr(101)
        self.assertEqual(env.state(101), "approval_void")
        self.assertEqual(env.github.writes(), [])

    def test_tc16_main_changed_another_file(self):
        env = self.env
        env.new_ticket(101)
        env.approve_patch(101)
        main = env.github.push_main({FILE_B: b"const c = 4;\n"})
        env.create_pr(101)
        head = env.view(101)["pr"][0]["head_sha"]
        self.assertEqual(env.github.commits[head]["parents"], [main])
        self.assertEqual(env.github.blobs[env.github.files_at(head)[FILE_B]], b"const c = 4;\n")

    def test_tc17_denied_and_secret_patches_are_refused_before_any_write(self):
        env = self.env
        cases = ((101, {FILE_A: "const key = 'ghp_" + "a1B2" * 9 + "';\nconst b = 2;\n"}, "secret"),
                 (102, {flow.WORKFLOW_PATH: "name: other\n"}, "path_denied"))
        for number, changes, code in cases:
            env.new_ticket(number, changes)
            env.approve_patch(number)
            env.create_pr(number)
            self.assertEqual(env.last(number)["code"], code)
        env.new_ticket(103)
        env.approve_patch(103)
        entry = json.loads((env.review / "issue-103.json").read_bytes())
        patch = (env.review / "issue-103.patch").read_bytes().replace(b"src/app.js", b"src/other.js")
        inbox = env.paths.inbox / f"issue-103-{entry['patch_sha']}.patch"
        inbox.write_bytes(patch)
        env.command("create_pr", 103, dict(patch_sha=entry["patch_sha"]), tick=False)
        env.worker.tick()
        self.assertEqual(env.last(103)["code"], "patch_changed")
        self.assertEqual(env.github.writes(), [])

    def test_tc18_unknown_pull_request_result_is_read_back_not_resent(self):
        env = self.env
        env.new_ticket(101)
        env.approve_patch(101)
        env.github.fail("POST", "^/pulls$", applied=True)
        env.github.fail("GET", r"^/pulls\?")
        env.create_pr(101)
        self.assertEqual(env.state(101), "pr_unknown", env.view(101))
        env.worker = env.new_worker()
        env.cycle(2)
        self.assertEqual(env.state(101), "ci_wait", env.view(101))
        self.assertEqual(len(env.github.writes("^/pulls$")), 1)
        self.assertEqual(len(env.github.writes("/git/refs")), 1)

    def test_tc18_unknown_branch_result_is_read_back(self):
        env = self.env
        env.new_ticket(101)
        env.approve_patch(101)
        env.github.fail("POST", "/git/refs", applied=True)
        env.create_pr(101)
        self.assertEqual(env.state(101), "pr_pending", env.view(101))
        env.create_pr(101)
        self.assertEqual(env.state(101), "ci_wait", env.view(101))
        self.assertEqual(len(env.github.writes("/git/refs")), 1)

    def test_tc19_double_click_and_second_session_create_once(self):
        env = self.env
        env.new_ticket(101)
        env.approve_patch(101)
        body = env.body("create_pr", 101, dict(patch_sha=env.view(101)["report"]["patch_sha"]))
        first = env.admin.command(dict(body), ACTOR)
        second = env.admin.command(dict(body), "admin-ui.ffffffffffff")
        self.assertEqual(first[1]["command_id"], second[1]["command_id"])
        env.cycle(3)
        status, result = env.admin.command(dict(body), ACTOR)
        env.cycle()
        self.assertEqual(status, 202, result)
        self.assertEqual(len(env.github.writes("^/pulls$")), 1)
        self.assertEqual(len(env.github.writes("/git/refs")), 1)

    def manual_pr(self, number, changes, *, branch=None, **options):
        github = self.env.github
        entries = dict(github.files_at("main"))
        for path, data in changes.items():
            entries[path] = github.blob(data)
        head = github.commit(github.tree(entries), [github.refs["main"]])
        branch = branch or f"manual-{number}"
        github.refs[branch] = head
        return github.add_pull(number, branch, head, **options)

    def test_tc20_linked_pull_request_is_never_auto_merged(self):
        env = self.env
        env.switch("auto_merge")
        env.new_ticket(101)
        env.approve_patch(101)
        self.manual_pr(601, {FILE_A: b"const a = 11;\nconst b = 2;\n"})
        env.command("link_pr", 101, dict(pr=601))
        env.github.ci(601)
        env.cycle(3)
        self.assertEqual(env.state(101), "merge_wait", env.view(101))
        self.assertEqual(env.github.writes("/merge"), [])

    def test_tc21_wrong_pull_requests_are_refused(self):
        env = self.env
        env.new_ticket(101)
        env.approve_patch(101)
        change = {FILE_A: b"const a = 11;\nconst b = 2;\n"}
        self.manual_pr(601, change, base_ref="release/1.0.0")
        self.manual_pr(602, change, repo="stranger/microbig")
        self.manual_pr(603, change, state="closed")
        self.manual_pr(604, {FILE_B: b"const c = 9;\n"})
        for number, code in ((601, "pr_unusable"), (602, "pr_unusable"), (603, "pr_unusable"),
                             (604, "pr_unrelated")):
            env.command("link_pr", 101, dict(pr=number))
            self.assertEqual(env.last(101)["code"], code, number)
        self.manual_pr(605, {**change, FILE_B: b"const c = 9;\n"})
        env.command("link_pr", 101, dict(pr=605))
        env.github.ci(605)
        env.cycle()
        view = env.view(101)
        self.assertEqual(view["state"], "pr_blocked")
        self.assertEqual(view["pr"][0]["uncovered"], [FILE_B])
        self.assertNotIn("merge", view["actions"])

    def shared(self):
        env = self.env
        env.new_ticket(101)
        env.new_ticket(102, {FILE_B: "const c = 30;\n"})
        env.approve_patch(101)
        env.approve_patch(102)
        self.manual_pr(700, {FILE_A: b"const a = 10;\nconst b = 2;\n", FILE_B: b"const c = 30;\n"})
        env.command("link_pr", 101, dict(pr=700))
        env.command("link_pr", 102, dict(pr=700))
        env.github.ci(700)
        env.cycle(2)

    def test_tc23_shared_pull_request_needs_every_ticket(self):
        env = self.env
        self.shared()
        self.assertEqual((env.state(101), env.state(102)), ("merge_wait", "merge_wait"), env.view(101))
        payload = env.merge_payload(101)
        self.assertEqual([t["number"] for t in payload["tickets"]], [101, 102])
        env.command("merge", 101, dict(payload, tickets=payload["tickets"][:1]))
        self.assertEqual(env.last(101)["code"], "tickets_incomplete")
        env.command("stop_ticket", 102)
        status, result = env.admin.command(env.body("merge", 101, env.merge_payload(101)), ACTOR)
        self.assertEqual((status, result["error"]), (409, "not_allowed"))
        self.assertEqual(env.view(101)["pr"][0]["reasons"], ["shared_blocked"])
        env.cycle(2)
        self.assertEqual(env.github.writes("/merge"), [])
        env.command("resume_ticket", 102)
        env.cycle(2)
        env.command("merge", 101, env.merge_payload(101))
        self.assertEqual(len(env.github.writes("/merge")), 1)
        self.assertEqual((env.state(101), env.state(102)), ("deploy_wait", "deploy_wait"), env.view(101))
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        env.cycle(2)
        self.assertEqual((env.state(101), env.state(102)), ("reply_wait", "reply_wait"))
        self.assertNotEqual(env.view(101)["source"]["message_id"], env.view(102)["source"]["message_id"])

    def test_tc24_blocked_pull_request_cannot_be_merged(self):
        env = self.env
        env.to_merge_wait(101)
        number = env.view(101)["pr"][0]["number"]
        pr = env.github.pulls[number]
        review = lambda ident, state: dict(id=ident, state=state, user=dict(id=1))
        for change, reason in ((dict(draft=True), "draft"), (dict(mergeable=False), "not_mergeable"),
                               (dict(mergeable_state="dirty"), "not_mergeable")):
            saved = dict(pr)
            pr.update(change)
            env.cycle()
            self.assertEqual(env.state(101), "pr_blocked")
            self.assertIn(reason, env.view(101)["pr"][0]["reasons"])
            self.assertNotIn("merge", env.view(101)["actions"])
            pr.update(saved)
            env.cycle()
        env.github.reviews[number] = [review(1, "CHANGES_REQUESTED"), review(2, "COMMENTED")]
        env.cycle()
        self.assertIn("changes_requested", env.view(101)["pr"][0]["reasons"])
        env.command("merge", 101, env.merge_payload(101), expect=409)
        env.github.reviews[number].append(review(3, "APPROVED"))
        env.cycle()
        self.assertEqual(env.state(101), "merge_wait")
        env.github.push_main({FILE_B: b"const c = 8;\n"})
        env.cycle()
        self.assertIn("behind_main", env.view(101)["pr"][0]["reasons"])
        entries = dict(env.github.files_at(pr["head"]["sha"]))
        entries[FILE_A] = env.github.blob(b"const a = 99;\nconst b = 2;\n")
        pr["head"]["sha"] = env.github.commit(env.github.tree(entries), [env.github.refs["main"]])
        env.cycle()
        self.assertEqual(env.state(101), "approval_void", env.view(101))
        self.assertEqual(env.github.writes("/merge"), [])


class Actions(Case):
    def waiting_ci(self):
        env = self.env
        env.new_ticket(101)
        env.approve_patch(101)
        env.create_pr(101)
        return env.view(101)["pr"][0]

    def test_tc25_only_the_run_of_this_head_and_pull_request_counts(self):
        env = self.env
        pr = self.waiting_ci()
        head, branch = pr["head_sha"], env.github.pulls[pr["number"]]["head"]["ref"]
        env.github.run("pull_request", "0" * 40, branch, pulls=[pr["number"]])
        env.github.run("pull_request", head, branch, pulls=[999])
        env.github.run("pull_request", head, "other-branch", pulls=[pr["number"]])
        env.github.run("push", head, branch, steps="success")
        env.cycle()
        self.assertEqual(env.state(101), "ci_wait")
        self.assertIn("ci_missing", env.view(101)["pr"][0]["reasons"])
        env.github.ci(pr["number"])
        env.cycle()
        self.assertEqual(env.state(101), "merge_wait")

    def test_tc26_latest_attempt_wins(self):
        env = self.env
        pr = self.waiting_ci()
        run_id = env.github.ci(pr["number"])
        env.cycle()
        self.assertEqual(env.state(101), "merge_wait")
        env.github.ci(pr["number"], run_id=run_id, attempt=2, status="in_progress")
        env.cycle()
        self.assertEqual(env.state(101), "ci_wait")
        env.github.ci(pr["number"], run_id=run_id, attempt=2, conclusion="failure")
        env.cycle()
        self.assertEqual(env.state(101), "pr_blocked")

    def test_tc27_manual_merge_is_one_squash_put(self):
        env = self.env
        env.to_merge_wait(101)
        env.gates["github_merge"] = False
        env.cycle()
        self.assertNotIn("merge", env.view(101)["actions"])
        self.assertIn("merge_gate_closed", env.view(101)["blocked"])
        env.command("merge", 101, env.merge_payload(101), expect=409)
        env.gates["github_merge"] = True
        env.cycle()
        head = env.view(101)["pr"][0]["head_sha"]
        env.command("merge", 101, env.merge_payload(101))
        self.assertEqual(len(env.github.writes("/merge")), 1)
        self.assertEqual(env.state(101), "deploy_wait")
        merged = env.view(101)["pr"][0]["merge_sha"]
        self.assertEqual(len(env.github.commits[merged]["parents"]), 1)
        self.assertEqual(env.github.commits[merged]["tree"], env.github.commits[head]["tree"])

    def test_tc28_unknown_merge_is_never_sent_again(self):
        env = self.env
        env.to_merge_wait(101)
        env.github.fail("PUT", "/merge", status=500)
        env.command("merge", 101, env.merge_payload(101))
        self.assertEqual(env.state(101), "merge_unknown", env.view(101))
        env.worker = env.new_worker()
        env.cycle(3)
        self.assertEqual(len(env.github.writes("/merge")), 1)
        operation = env.view(101)["ops"][0]
        env.command("reconcile", 101, dict(op_key=operation["op_key"], observed="done", note="x"))
        self.assertEqual(env.last(101)["code"], "not_confirmed")
        env.command("reconcile", 101, dict(op_key=operation["op_key"], observed="not_seen", note="x"))
        self.assertEqual(env.state(101), "merge_hold", env.view(101))
        self.assertNotIn("merge", env.view(101)["actions"])
        env.cycle(3)
        self.assertEqual(len(env.github.writes("/merge")), 1)

    def test_tc28_main_moved_between_check_and_merge(self):
        env = self.env
        env.to_merge_wait(101)
        original = env.github.put

        def racing(path, body):
            env.github.push_main({FILE_B: b"const c = 7;\n"})
            return original(path, body)

        env.github.put = racing
        env.command("merge", 101, env.merge_payload(101))
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        env.cycle(2)
        view = env.view(101)
        self.assertEqual((view["state"], view["reason"]), ("deploy_unverified", "merge_base_differs"))
        self.assertEqual(env.outbox(), [])

    def test_tc29_auto_merge_is_one_at_a_time_and_only_for_new_tickets(self):
        env = self.env
        env.new_ticket(101)
        env.switch("auto_merge")
        env.new_ticket(102, {FILE_B: "const c = 30;\n"})
        env.approve_patch(101)
        env.create_pr(101)
        env.github.ci(env.view(101)["pr"][0]["number"])
        env.cycle(3)
        self.assertEqual((env.state(101), env.github.writes("/merge")), ("merge_wait", []))
        env.approve_patch(102)
        env.create_pr(102)
        env.github.ci(env.view(102)["pr"][0]["number"])
        env.cycle(2)
        self.assertEqual(len(env.github.writes("/merge")), 1)
        self.assertEqual(env.state(102), "deploy_wait", env.view(102))
        env.new_ticket(103, {FILE_A: "const a = 1;\nconst b = 20;\n"})
        env.approve_patch(103)
        env.create_pr(103)
        env.github.ci(env.view(103)["pr"][0]["number"])
        env.cycle(3)
        self.assertEqual(len(env.github.writes("/merge")), 1)
        self.assertEqual(env.state(103), "merge_wait", env.view(103))
        env.github.deploy(env.view(102)["pr"][0]["merge_sha"])
        env.cycle(2)
        self.assertEqual(len(env.github.writes("/merge")), 2)
        self.assertEqual(env.state(103), "deploy_wait", env.view(103))

    def test_tc30_five_proofs_and_evidence_is_kept(self):
        env = self.env
        env.to_deploy_wait(101)
        merge = env.view(101)["pr"][0]["merge_sha"]
        env.github.deploy(merge)
        env.cycle()
        self.assertEqual(env.view(101)["proofs"], dict.fromkeys(flow.PROOFS, "pass"))
        self.assertEqual(env.state(101), "reply_wait")
        env.github.site = "f" * 40
        env.clock.advance(400)
        env.cycle()
        view = env.view(101)
        self.assertEqual(view["state"], "deploy_unverified")
        self.assertEqual(view["pr"][0]["proofs"], dict.fromkeys(flow.PROOFS, "pass"))
        self.assertEqual(view["actions"], ["recheck", "reconcile"])

    def test_tc31_pull_request_run_is_not_a_deployment(self):
        env = self.env
        env.to_deploy_wait(101)
        merge = env.view(101)["pr"][0]["merge_sha"]
        env.github.run("pull_request", merge, "main", pulls=[500])
        env.github.site = merge
        env.cycle(2)
        self.assertEqual(env.state(101), "deploy_wait")
        env.github.deploy(merge, steps="skipped")
        env.cycle()
        self.assertEqual(env.state(101), "deploy_unverified")
        self.assertEqual(env.outbox("send"), [])

    def unverified(self, prepare):
        env = self.env
        env.to_deploy_wait(101)
        prepare(env, env.view(101)["pr"][0]["merge_sha"])
        env.cycle(2)
        self.assertEqual(env.state(101), "deploy_unverified", env.view(101))
        self.assertEqual(env.outbox("send"), [])

    def test_tc32_pages_step_skipped(self):
        def prepare(env, merge):
            run_id = env.github.deploy(merge)
            env.github.jobs[run_id, 1][0]["steps"][0]["conclusion"] = "skipped"

        self.unverified(prepare)

    def test_tc32_smoke_step_renamed(self):
        def prepare(env, merge):
            run_id = env.github.deploy(merge)
            env.github.jobs[run_id, 1][0]["steps"][1]["name"] = "Smoke"

        self.unverified(prepare)

    def test_tc32_workflow_changed_from_pinned_blob(self):
        def prepare(env, merge):
            env.gates["workflow_blob"] = "a" * 40
            env.github.deploy(merge)

        self.unverified(prepare)

    def test_tc32_run_cancelled(self):
        self.unverified(lambda env, merge: env.github.deploy(merge, conclusion="cancelled"))

    def test_tc33_job_failed(self):
        self.unverified(lambda env, merge: env.github.deploy(merge, job_conclusion="failure"))

    def test_tc34_site_version_mismatch(self):
        self.unverified(lambda env, merge: env.github.deploy(merge, site=False))

    def test_tc34_version_unreadable_stays_waiting(self):
        env = self.env
        env.to_deploy_wait(101)
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        env.github.site = None
        env.cycle(2)
        self.assertEqual(env.state(101), "deploy_wait")
        self.assertEqual(env.view(101)["proofs"]["version"], "wait")

    def test_tc35_newer_version_holds_and_refuses_reply_commands(self):
        env = self.env
        env.to_reply_wait(101)
        env.describe(101)
        payload = env.send_payload(101)
        env.github.site = env.github.push_main({FILE_B: b"const c = 6;\n"})
        env.clock.advance(400)
        env.cycle()
        view = env.view(101)
        self.assertEqual(view["state"], "deploy_unverified")
        self.assertEqual(view["actions"], ["recheck", "reconcile"])
        for action, data in (("skip", dict(note="x")), ("self_replied", dict(message_id=5, note="x")),
                             ("approve_send", payload)):
            status, result = env.admin.command(env.body(action, 101, data), ACTOR)
            self.assertEqual((status, result["error"]), (409, "not_allowed"), action)
        env.command("recheck", 101)
        self.assertEqual(env.state(101), "deploy_unverified")
        self.assertEqual(env.telegram.sent, [])

    def test_tc35_later_revert_holds(self):
        env = self.env
        env.to_reply_wait(101)
        env.github.push_main({FILE_A: b"const a = 1;\nconst b = 2;\n"})
        env.clock.advance(400)
        env.cycle()
        self.assertEqual(env.view(101)["reason"], "content_changed")

    def test_tc36_slow_runs_alert_once(self):
        env = self.env
        env.to_deploy_wait(101)
        env.clock.advance(301)
        env.cycle(3)
        self.assertEqual([a["kind"] for a in env.overview()["alerts"]], ["no_run"])
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"], status="in_progress", site=False)
        env.clock.advance(2101)
        env.cycle(3)
        self.assertEqual(sorted(a["kind"] for a in env.overview()["alerts"]), ["no_run", "slow_run"])

    def test_tc37_merge_made_on_github_is_verified(self):
        env = self.env
        env.to_merge_wait(101)
        env.github.merge(env.view(101)["pr"][0]["number"])
        env.cycle()
        self.assertEqual(env.state(101), "deploy_wait", env.view(101))
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        env.cycle(2)
        self.assertEqual(env.state(101), "reply_wait")

    def test_tc37_merge_of_an_unapproved_head_gets_no_reply(self):
        env = self.env
        env.to_merge_wait(101)
        number = env.view(101)["pr"][0]["number"]
        pr = env.github.pulls[number]
        entries = dict(env.github.files_at(pr["head"]["sha"]))
        entries[FILE_A] = env.github.blob(b"const a = 42;\nconst b = 2;\n")
        pr["head"]["sha"] = env.github.commit(env.github.tree(entries), [env.github.refs["main"]])
        env.github.merge(number)
        env.cycle()
        env.github.deploy(env.github.refs["main"])
        env.cycle(2)
        view = env.view(101)
        self.assertEqual((view["state"], view["reason"]), ("deploy_unverified", "merge_outside_approval"))

    def test_tc38_github_errors_never_pass_and_do_not_block_others(self):
        env = self.env
        env.to_merge_wait(101)
        env.new_ticket(102, {FILE_B: "const c = 30;\n"})
        env.approve_patch(102)
        env.create_pr(102)
        env.github.ci(env.view(102)["pr"][0]["number"])
        first = env.view(101)["pr"][0]["number"]
        for status in (401, 403, 429, 502, 0):
            env.github.fail("GET", f"^/pulls/{first}$", status=status)
            env.cycle()
        self.assertEqual(env.state(102), "merge_wait")
        self.assertEqual(env.github.writes("/merge"), [])


if __name__ == "__main__":
    unittest.main()
