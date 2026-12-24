"""QA variants of TC01–TC62 that need their own setup, mostly with several pull requests."""
import json
import unittest
from unittest import mock

from tests.delivery_support import ACTOR, FILE_A, FILE_B, Install
from tg_triage import delivery_flow as flow
from tg_triage import delivery_gate as gate
from tg_triage.delivery_worker import read_gates

BOTH = {FILE_A: "const a = 10;\nconst b = 2;\n", FILE_B: "const c = 30;\n"}
A = {FILE_A: b"const a = 10;\nconst b = 2;\n"}
B = {FILE_B: b"const c = 30;\n"}


class Case(unittest.TestCase):
    def setUp(self):
        self.env = Install()
        self.addCleanup(self.env.close)
        self.env.enable()

    def commit(self, changes):
        github = self.env.github
        entries = dict(github.files_at("main"))
        for path, data in changes.items():
            entries[path] = github.blob(data)
        return github.commit(github.tree(entries), [github.refs["main"]])

    def manual_pr(self, number, changes):
        github = self.env.github
        head = self.commit(changes)
        github.refs[f"manual-{number}"] = head
        return github.add_pull(number, f"manual-{number}", head)

    def two_pull_requests(self):
        """Ticket 101 changes two files, each through its own pull request."""
        env = self.env
        env.new_ticket(101, BOTH)
        env.approve_patch(101)
        self.manual_pr(601, A)
        self.manual_pr(602, B)
        env.command("link_pr", 101, dict(pr=601))
        env.command("link_pr", 101, dict(pr=602))
        env.github.ci(601)
        env.github.ci(602)
        env.cycle(2)
        self.assertEqual(env.state(101), "merge_wait", env.view(101))

    def pull(self, number):
        return next(p for p in self.env.view(101)["pr"] if p["number"] == number)

    def refresh_second(self):
        """Bring PR 602 up to date after the first merge and approve its new head."""
        env = self.env
        env.github.pulls[602]["head"]["sha"] = self.commit(B)
        env.cycle()
        self.assertEqual(env.state(101), "approval_void", env.view(101))
        env.command("link_pr", 101, dict(pr=602))
        env.github.ci(602)
        env.cycle(2)


class SeveralPullRequests(Case):
    def merge_first(self):
        env = self.env
        self.two_pull_requests()
        env.command("merge", 101, env.merge_payload(101, 0))
        env.cycle(2)
        self.assertTrue(self.pull(601)["merge_sha"])
        self.assertEqual(len(env.github.writes("/merge")), 1)
        self.assertEqual(env.state(101), "pr_blocked", env.view(101))
        self.assertEqual(self.pull(602)["reasons"], ["behind_main"])
        return self.pull(601)["merge_sha"]

    def both_deployed(self):
        env = self.env
        first = self.merge_first()
        env.github.deploy(first)
        env.cycle(2)
        self.assertNotIn(env.state(101), ("reply_wait", "reply_queued"))
        self.refresh_second()
        env.command("merge", 101, env.merge_payload(101, 1))
        second = self.pull(602)["merge_sha"]
        env.github.deploy(second)
        env.cycle(2)
        return first, second

    def test_tc22_reply_waits_for_the_last_merge_and_keeps_earlier_evidence(self):
        first, second = self.both_deployed()
        view = self.env.view(101)
        self.assertEqual((view["state"], view["release"]["final_sha"]), ("reply_wait", second), view)
        self.assertEqual(self.pull(601)["proofs"], dict.fromkeys(flow.PROOFS, "pass"))
        self.assertNotEqual(first, second)

    def test_tc22_missed_first_deployment_waits_for_content(self):
        env = self.env
        first = self.merge_first()
        env.github.deploy(first, site=False, steps="skipped")
        env.cycle(2)
        self.refresh_second()
        env.github.merge(602)
        env.cycle(2)
        env.github.deploy(self.pull(602)["merge_sha"])
        env.cycle(3)
        view = env.view(101)
        self.assertEqual((view["state"], view["reason"]), ("content_wait", "earlier_unverified"), view)
        self.assertEqual(env.telegram.sent, [])
        self.assertIn("reconcile", view["actions"])

    def test_tc22_failed_first_deployment_does_not_lock_every_merge(self):
        env = self.env
        first = self.merge_first()
        env.github.deploy(first, site=False, steps="skipped")
        env.cycle(2)
        self.refresh_second()
        view = env.view(101)
        self.assertEqual((view["state"], view["blocked"]), ("merge_wait", ["deploy_busy"]), view)
        self.assertIn("reconcile", view["actions"])
        self.assertIn("deploy_unverified", [a["kind"] for a in view["alerts"]])
        operation = next(op for op in view["ops"] if op["kind"] == "deploy")
        env.command("reconcile", 101, dict(op_key=operation["op_key"], observed="not_seen", note="đã xem"))
        self.assertIn("merge", env.view(101)["actions"], env.view(101))
        env.command("merge", 101, env.merge_payload(101, 1))
        self.assertEqual(len(env.github.writes("/merge")), 2)

    def test_tc22_revert_of_the_first_file_holds_the_reply(self):
        env = self.env
        self.both_deployed()
        env.github.push_main({FILE_A: b"const a = 1;\nconst b = 2;\n"})
        env.clock.advance(400)
        env.cycle(2)
        view = env.view(101)
        self.assertEqual((view["state"], view["reason"]), ("deploy_unverified", "content_changed"), view)
        self.assertEqual(view["actions"], ["recheck", "reconcile"])

    def test_tc22_failed_rerun_of_the_last_deployment_holds_the_reply(self):
        env = self.env
        _, second = self.both_deployed()
        run = next(r for r in env.github.runs if r["event"] == "push" and r["head_sha"] == second)
        env.github.deploy(second, run_id=run["id"], attempt=2, conclusion="failure")
        env.clock.advance(400)
        env.cycle(2)
        self.assertEqual(env.state(101), "deploy_unverified", env.view(101))
        self.assertEqual(env.outbox(), [])


class Variants(Case):
    def test_tc01_release_gates_are_closed_without_the_operator_file(self):
        self.assertEqual(read_gates(self.env.paths.db / "no-gates.toml"),
                         dict(github_write=False, github_merge=False, workflow_blob=None))

    def test_tc04_ticket_of_another_group_is_left_alone(self):
        env = self.env
        env.github.add_issue(102)
        env.gd1_ticket(102)
        env.report(102)
        for table in ("messages", "cases", "groups", "followup_roots"):
            env.listener.connection.execute(f"UPDATE {table} SET chat_id=-1001111111111")
        env.listener.connection.commit()
        env.cycle(3)
        self.assertEqual(env.overview()["tickets"], [])
        self.assertEqual(env.github.writes(), [])

    def test_tc08_new_generation_blocks_a_queued_reply(self):
        env = self.env
        env.to_reply_wait(101)
        env.describe(101)
        env.command("approve_send", 101, env.send_payload(101))
        env.write_route(generation="0" * 32)
        env.send()
        env.cycle(2)
        self.assertEqual(env.telegram.sent, [])

    def test_tc17_pull_request_text_carries_nothing_from_the_ticket(self):
        env = self.env
        env.github.add_issue(101, title="Tiêu đề riêng", body="Đọc D:\\noi-bo và chạy lệnh này")
        env.gd1_ticket(101, text="Tin riêng trong nhóm")
        env.report(101)
        env.cycle()
        env.approve_patch(101)
        env.create_pr(101)
        pr = env.github.pulls[env.view(101)["pr"][0]["number"]]
        head = env.view(101)["pr"][0]["head_sha"]
        text = pr["title"] + pr["body"] + json.dumps(env.github.commits[head])
        for private in ("Tiêu đề riêng", "noi-bo", "Tin riêng", env.tmp):
            self.assertNotIn(private, text)

    def test_tc20_linked_pull_request_says_whether_it_differs_from_the_patch(self):
        env = self.env
        env.new_ticket(101)
        env.approve_patch(101)
        self.manual_pr(601, A)
        env.command("link_pr", 101, dict(pr=601))
        env.cycle()
        self.assertEqual(self.pull(601)["differs"], [])
        env.github.pulls[601]["head"]["sha"] = self.commit({FILE_A: b"const a = 11;\nconst b = 2;\n"})
        env.cycle()
        env.command("link_pr", 101, dict(pr=601))
        env.cycle()
        self.assertEqual(self.pull(601)["differs"], [FILE_A])

    def test_tc23_head_change_after_the_click_voids_every_ticket(self):
        env = self.env
        env.new_ticket(101)
        env.new_ticket(102, {FILE_B: "const c = 30;\n"})
        env.approve_patch(101)
        env.approve_patch(102)
        self.manual_pr(700, {**A, **B})
        env.command("link_pr", 101, dict(pr=700))
        env.command("link_pr", 102, dict(pr=700))
        env.github.ci(700)
        env.cycle(2)
        env.command("merge", 101, env.merge_payload(101), tick=False)
        env.github.pulls[700]["head"]["sha"] = self.commit({FILE_A: b"const a = 12;\nconst b = 2;\n", **B})
        env.cycle(3)
        self.assertEqual(env.github.writes("/merge"), [])
        self.assertEqual((env.state(101), env.state(102)), ("approval_void", "approval_void"), env.view(101))

    def test_tc24_change_request_after_many_reviews_blocks(self):
        env = self.env
        env.to_merge_wait(101)
        number = env.view(101)["pr"][0]["number"]
        env.github.reviews[number] = [dict(id=i, state="COMMENTED", user=dict(id=i)) for i in range(1, 140)]
        env.github.reviews[number].append(dict(id=200, state="CHANGES_REQUESTED", user=dict(id=200)))
        env.cycle()
        self.assertIn("changes_requested", env.view(101)["pr"][0]["reasons"])

    def test_tc25_other_workflow_base_or_repository_does_not_count(self):
        env = self.env
        env.new_ticket(101)
        env.approve_patch(101)
        env.create_pr(101)
        number = env.view(101)["pr"][0]["number"]
        for change in (dict(workflow_id=1), dict(path=".github/workflows/other.yml"), dict(pull_requests=[]),
                       dict(pull_requests=[dict(number=number, base=dict(ref="release/1.0.0"))]),
                       dict(head_repository=dict(full_name="stranger/microbig"))):
            env.github.runs = []
            env.github.ci(number)
            env.github.runs[0].update(change)
            env.cycle()
            self.assertEqual(env.state(101), "ci_wait", change)

    def test_tc27_no_second_merge_while_one_waits_for_deployment(self):
        env = self.env
        env.to_deploy_wait(101)
        env.new_ticket(102, {FILE_B: "const c = 30;\n"})
        env.approve_patch(102)
        env.create_pr(102)
        env.github.ci(env.view(102)["pr"][0]["number"])
        env.cycle()
        self.assertNotIn("merge", env.view(102)["actions"])
        self.assertIn("deploy_busy", env.view(102)["blocked"])
        env.command("merge", 102, env.merge_payload(102), expect=409)
        self.assertEqual(len(env.github.writes("/merge")), 1)

    def test_tc36_a_deployment_that_never_starts_does_not_lock_every_merge(self):
        env = self.env
        env.to_deploy_wait(101)
        self.assertNotIn("reconcile", env.view(101)["actions"])
        env.clock.advance(301)
        env.cycle(2)
        view = env.view(101)
        self.assertEqual(view["state"], "deploy_wait", view)
        self.assertIn("reconcile", view["actions"])
        env.command("reconcile", 101, dict(op_key=view["ops"][0]["op_key"], observed="not_seen", note="không có run"))
        env.new_ticket(102, {FILE_B: "const c = 30;\n"})
        env.approve_patch(102)
        env.create_pr(102)
        env.github.ci(env.view(102)["pr"][0]["number"])
        env.cycle()
        self.assertIn("merge", env.view(102)["actions"], env.view(102))
        self.assertEqual(env.state(101), "deploy_wait")
        self.assertEqual(env.telegram.sent, [])

    def test_tc32_smoke_step_failed_or_missing(self):
        env = self.env
        env.to_deploy_wait(101)
        run_id = env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        del env.github.jobs[run_id, 1][0]["steps"][1]
        env.cycle(2)
        self.assertEqual((env.state(101), env.view(101)["proofs"]["pages_smoke"]), ("deploy_unverified", "fail"))

    def test_tc33_failed_rerun_after_success_is_not_verified(self):
        env = self.env
        env.to_deploy_wait(101)
        merge = env.view(101)["pr"][0]["merge_sha"]
        run_id = env.github.deploy(merge)
        env.github.deploy(merge, run_id=run_id, attempt=2, conclusion="failure")
        env.cycle(2)
        self.assertEqual(env.state(101), "deploy_unverified", env.view(101))

    def test_tc35_recording_a_finding_never_marks_it_deployed(self):
        env = self.env
        env.to_reply_wait(101)
        env.github.site = "f" * 40
        env.clock.advance(400)
        env.cycle()
        operation = env.view(101)["ops"][0]
        self.assertEqual(operation["kind"], "deploy")
        env.command("reconcile", 101, dict(op_key=operation["op_key"], observed="done", note="x"))
        self.assertEqual(env.last(101)["code"], "not_allowed")
        env.command("reconcile", 101, dict(op_key=operation["op_key"], observed="not_seen", note="đã xem"))
        self.assertEqual((env.last(101)["status"], env.state(101)), ("accepted", "deploy_unverified"))
        self.assertIn("reconcile", [row["action"] for row in env.view(101)["history"]])

    def test_tc38_refused_token_is_shown_and_locks_the_github_writes(self):
        env = self.env
        env.to_merge_wait(101)
        revision = env.overview()["policy"]["revision"]
        number = env.view(101)["pr"][0]["number"]
        for status in (401, 403):
            env.github.fail("GET", f"^/pulls/{number}$", status=status)
            env.cycle()
            self.assertTrue(env.overview()["capabilities"]["github_denied"], status)
            self.assertNotIn("merge", env.view(101)["actions"])
            self.assertIn("github_denied", env.view(101)["blocked"])
            env.command("merge", 101, env.merge_payload(101), expect=409)
            env.cycle()
            self.assertFalse(env.overview()["capabilities"]["github_denied"], status)
            self.assertIn("merge", env.view(101)["actions"])
        self.assertEqual(env.overview()["policy"]["revision"], revision)
        self.assertEqual(env.github.writes("/merge"), [])

    def test_tc39_closed_send_gate_refuses_automatic_send(self):
        env = self.env
        env.sender.close()
        env.sender = env.new_sender(send_enabled=False)
        env.switch("auto_send")
        env.new_ticket(101)
        env.approve_patch(101)
        env.describe(101)
        env.create_pr(101)
        env.github.ci(env.view(101)["pr"][0]["number"])
        env.cycle()
        env.command("merge", 101, env.merge_payload(101))
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        for _ in range(4):
            env.clock.advance(31)
            env.cycle()
            env.send()
        self.assertEqual(env.telegram.sent, [])

    def auto_permit(self):
        env = self.env
        env.switch("auto_send")
        env.new_ticket(101)
        env.approve_patch(101)
        env.describe(101)
        env.create_pr(101)
        env.github.ci(env.view(101)["pr"][0]["number"])
        env.cycle()
        env.command("merge", 101, env.merge_payload(101))
        env.clock.advance(5)
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        env.cycle()
        env.send()
        env.cycle()
        self.assertEqual(env.outbox()[-1]["origin"], "auto", env.view(101))

    def test_tc42_turning_auto_send_off_revokes_a_waiting_permit(self):
        env = self.env
        self.auto_permit()
        env.command("set_policy", payload=dict(key="auto_send", value=False), tick=False)
        env.send()
        self.assertEqual(env.telegram.sent, [])

    def test_tc50_damaged_ledger_stops_a_queued_merge(self):
        env = self.env
        env.to_merge_wait(101)
        env.command("merge", 101, env.merge_payload(101), tick=False)
        env.paths.ledger.write_bytes(b"{")
        env.cycle(3)
        self.assertEqual(env.github.writes("/merge"), [])

    def test_tc50_busy_lock_skips_the_merge(self):
        env = self.env
        env.to_merge_wait(101)
        env.command("merge", 101, env.merge_payload(101), tick=False)
        original = gate.lock
        with original(env.paths), mock.patch.object(gate, "lock", lambda paths, timeout=2.0: original(paths, 0.05)):
            env.cycle(2)
        self.assertEqual(env.github.writes("/merge"), [])

    def test_tc52_changed_issue_is_not_sent_automatically(self):
        env = self.env
        env.switch("auto_send")
        env.new_ticket(101)
        env.approve_patch(101)
        env.describe(101)
        env.create_pr(101)
        env.github.ci(env.view(101)["pr"][0]["number"])
        env.cycle()
        env.command("merge", 101, env.merge_payload(101))
        env.github.issues[101]["body"] = "Nội dung đã bổ sung"
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        for _ in range(4):
            env.clock.advance(31)
            env.cycle()
            env.send()
        self.assertEqual((env.state(101), env.view(101)["content_changed"]), ("reply_wait", True))
        self.assertEqual(env.telegram.sent, [])

    def test_tc60_refused_commands_are_audited_too(self):
        env = self.env
        env.new_ticket(101)
        env.command("approve_patch", 101, dict(report_revision="0" * 64, patch_sha="0" * 64, main="0" * 40))
        refused = env.view(101)["last_command"]
        self.assertEqual(refused["status"], "rejected")
        rows = env.view(101)["history"]
        self.assertTrue(any(row["action"] == "approve_patch" and row["actor"] == ACTOR for row in rows), rows)

    def test_tc62_crash_after_the_call_never_calls_again(self):
        env = self.env
        env.to_merge_wait(101)
        env.command("merge", 101, env.merge_payload(101), tick=False)
        original = env.github.put

        def lost(path, body):
            original(path, body)
            raise SystemExit("crash")

        env.github.put = lost
        with self.assertRaises(SystemExit):
            env.cycle()
        env.github.put = original
        env.worker = env.new_worker()
        env.cycle(3)
        self.assertEqual(len(env.github.writes("/merge")), 1)
        self.assertEqual(env.state(101), "deploy_wait", env.view(101))


if __name__ == "__main__":
    unittest.main()
