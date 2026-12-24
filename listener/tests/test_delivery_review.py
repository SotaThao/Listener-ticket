"""Regressions for the independent P6.3 review: every write is decided by what is true at its claim."""
import contextlib
from copy import deepcopy
import json
import sqlite3
from types import SimpleNamespace
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from tests.delivery_support import ACTOR, FILE_A, FILE_B, Install, OPS_GROUP
from tg_triage import delivery_files as files
from tg_triage import delivery_flow as flow
from tg_triage import delivery_gate as gate
from tg_triage.delivery_github import GitHub

OTHER_GEN = "a" * 32
A = {FILE_A: b"const a = 10;\nconst b = 2;\n"}


class Case(unittest.TestCase):
    def setUp(self):
        self.env = Install()
        self.addCleanup(self.env.close)
        self.env.enable()

    def fresh(self):
        self.env.close()
        self.env = Install()
        self.addCleanup(self.env.close)
        self.env.enable()
        return self.env

    def merges(self):
        return len(self.env.github.writes("/merge"))

    def commit(self, changes):
        github = self.env.github
        entries = dict(github.files_at("main"))
        for path, data in changes.items():
            entries[path] = github.blob(data)
        return github.commit(github.tree(entries), [github.refs["main"]])

    def approved(self, number=101):
        env = self.env
        env.new_ticket(number)
        env.approve_patch(number)
        return number

    def queued_merge(self):
        env = self.env
        env.to_merge_wait(101)
        env.command("merge", 101, env.merge_payload(101), tick=False)

    def auto_ready(self):
        """A ticket whose next worker pass would merge by itself."""
        env = self.env
        env.switch("auto_merge")
        self.approved()
        env.create_pr(101)
        env.github.ci(env.view(101)["pr"][0]["number"])

    def during_merge(self, pattern, action):
        """Run `action` once, right after the merge step has read something matching `pattern`."""
        import sys

        env, fired = self.env, []
        for name in ("get", "pages"):
            original = getattr(env.github, name)

            def reading(path, *args, original=original, **kwargs):
                value = original(path, *args, **kwargs)
                frames, frame = [], sys._getframe(1)
                while frame:
                    frames.append(frame.f_code.co_name)
                    frame = frame.f_back
                if not fired and "_merge" in frames and pattern in path:
                    fired.append(True)
                    action()
                return value

            setattr(env.github, name, reading)
        return fired

    def both_ways(self, pattern, action, check=None):
        """Manual and automatic merge: a change made during the last reads stops the call."""
        for automatic in (False, True):
            with self.subTest(automatic=automatic):
                env = self.fresh()
                (self.auto_ready if automatic else self.queued_merge)()
                fired = self.during_merge(pattern, lambda: action(env))
                env.cycle()
                self.assertTrue(fired)
                self.assertEqual(self.merges(), 0, env.view(101))
                if check:
                    check(env)


class Routes(Case):
    def no_github_write(self, change):
        for automatic in (False, True):
            with self.subTest(automatic=automatic):
                env = self.fresh()
                (self.auto_ready if automatic else self.queued_merge)()
                writes = len(env.github.writes())
                change(env)
                env.worker.tick()
                self.assertEqual(len(env.github.writes()), writes, env.view(101))

    def test_route_paused_before_create_writes_nothing(self):
        env = self.env
        self.approved()
        env.command("create_pr", 101, dict(patch_sha=env.view(101)["report"]["patch_sha"]), tick=False)
        env.write_route(mode="paused")
        env.cycle()
        self.assertEqual((env.github.writes(), env.github.pulls), ([], {}))
        self.assertEqual(env.last(101)["code"], "route_changed")

    def test_missing_stale_or_damaged_route_and_intake_block_the_merge(self):
        route = lambda env: env.paths.inbox / "route.json"
        self.no_github_write(lambda env: route(env).unlink())
        self.no_github_write(lambda env: route(env).write_bytes(b"{"))
        self.no_github_write(lambda env: env.clock.advance(181))
        self.no_github_write(lambda env: (env.paths.inbox / "issue-101.json").unlink())
        self.no_github_write(lambda env: (env.paths.inbox / "issue-101.json").write_bytes(b"{"))

    def test_route_paused_during_the_last_reads_stops_the_merge(self):
        def pause(env):
            env.write_route(mode="paused")
            env.intake()

        self.both_ways("/reviews", pause)

    def test_a_ticket_of_an_earlier_generation_is_never_written_for(self):
        env = self.env
        self.approved()
        env.switch("enabled", False)
        env.write_route(generation=OTHER_GEN)
        env.write(env.review / "start.json",
                  dict(repo=flow.RID, group=flow.GROUP, generation=OTHER_GEN, floor=101))
        env.enable()
        self.assertTrue(env.overview()["policy"]["enabled"])
        if "create_pr" in env.view(101)["actions"]:
            env.create_pr(101)
        self.assertEqual((env.github.writes(), env.github.pulls), ([], {}), env.view(101))

    def queued_send(self, **source):
        env = self.env
        env.to_reply_wait(101, **source)
        env.describe(101)
        env.approve_send(101)

    def test_route_paused_while_the_site_is_read_sends_nothing(self):
        env = self.env
        self.queued_send(topic=505)

        def paused():
            env.write_route(mode="paused")
            return env.github.site

        env.sender.version_reader = paused
        env.send()
        env.cycle()
        self.assertEqual((env.telegram.sent, env.view(101)["reason"]), ([], "route_changed"), env.view(101))

    def test_route_paused_while_the_ops_group_is_read_sends_nothing(self):
        env = self.env
        env.switch("ops_alert")
        env.to_deploy_wait(101)
        env.clock.advance(301)
        env.cycle(2)
        permit = env.outbox("ops")[0]
        original = env.telegram.get_entity

        async def paused(chat):
            env.write_route(mode="paused")
            return await original(chat)

        env.telegram.get_entity = paused
        env.send()
        self.assertEqual((env.telegram.sent, env.receipt(permit["id"])["code"]), ([], "route_changed"))

    def test_reply_in_another_topic_is_a_mismatch_and_is_never_repeated(self):
        env = self.env
        self.queued_send(topic=505)
        sent = []

        async def elsewhere(entity, text, *, reply_to, **options):
            sent.append(text)
            return SimpleNamespace(id=8511, reply_to=SimpleNamespace(reply_to_msg_id=reply_to, forum_topic=True,
                                                                     reply_to_top_id=707))

        env.telegram.send_message = elsewhere
        env.send()
        permit = env.outbox()[0]
        self.assertEqual(env.receipt(permit["id"])["code"], "reply_mismatch")
        for _ in range(3):
            env.cycle()
            env.clock.advance(61)
            env.send()
        self.assertEqual(len(sent), 1)
        self.assertIn("reply_mismatch", [a["kind"] for a in env.view(101)["alerts"]])


class SharedPullRequest(Case):
    def shared_same_file(self):
        """Tickets 101 and 102 both answer for the one changed file of one pull request."""
        env = self.env
        env.to_merge_wait(101)
        number = env.view(101)["pr"][0]["number"]
        env.new_ticket(102)
        env.approve_patch(102)
        env.command("link_pr", 102, dict(pr=number))
        env.cycle(2)
        return number

    def withdraw(self, pr):
        env = self.env
        env.github.pulls[pr]["draft"] = True
        env.cycle()
        env.command("rework", 102, dict(report_revision=env.view(102)["report"]["revision"]))
        env.github.pulls[pr]["draft"] = False
        env.cycle(2)

    def blocked(self):
        env = self.env
        self.assertEqual(env.view(101)["pr"][0]["reasons"], ["shared_blocked"], env.view(101))
        self.assertNotIn("merge", env.view(101)["actions"])
        env.command("merge", 101, env.merge_payload(101), expect=409)
        env.cycle(2)
        self.assertEqual(self.merges(), 0)

    def test_rework_of_the_other_ticket_blocks_manual_and_automatic_merge(self):
        for automatic in (False, True):
            with self.subTest(automatic=automatic):
                env = self.fresh()
                if automatic:
                    env.switch("auto_merge")
                    env.new_ticket(101)
                    env.approve_patch(101)
                    env.create_pr(101)
                    pr = env.view(101)["pr"][0]["number"]
                    env.new_ticket(102)
                    env.approve_patch(102)
                    env.command("link_pr", 102, dict(pr=pr))
                    env.github.pulls[pr]["draft"] = True
                    env.github.ci(pr)
                    env.cycle()
                else:
                    pr = self.shared_same_file()
                self.withdraw(pr)
                self.blocked()

    def test_rejecting_or_stopping_the_other_ticket_keeps_it_blocked(self):
        env = self.env
        pr = self.shared_same_file()
        self.withdraw(pr)
        env.command("reject_patch", 102)
        env.cycle(2)
        self.assertEqual(env.state(102), "rejected")
        self.blocked()
        env = self.fresh()
        self.shared_same_file()
        env.command("stop_ticket", 102)
        env.cycle()
        self.blocked()

    def test_approving_again_recovers_without_reviving_the_old_click(self):
        env = self.env
        pr = self.shared_same_file()
        env.command("merge", 101, env.merge_payload(101), tick=False)
        env.intake()
        with mock.patch.object(env.worker, "_merges"):
            env.worker.tick()
        self.withdraw(pr)
        self.assertEqual(self.merges(), 0)
        self.assertNotIn("approve_patch", env.view(102)["actions"], "the Agent has not answered yet")
        env.report(102, round=2)
        env.cycle()
        env.approve_patch(102)
        env.cycle()
        self.assertEqual((env.state(102), self.merges()), ("pr_pending", 0))
        env.command("link_pr", 102, dict(pr=pr))
        env.cycle(3)
        self.assertEqual(self.merges(), 0, "the approval given before the rework is gone")
        env.command("merge", 101, env.merge_payload(101))
        self.assertEqual(self.merges(), 1)

    def test_a_new_head_without_its_files_releases_the_withdrawn_ticket(self):
        env = self.env
        env.to_merge_wait(101)
        pr = env.view(101)["pr"][0]["number"]
        env.new_ticket(102, {FILE_B: "const c = 30;\n"})
        env.approve_patch(102)
        env.github.pulls[pr]["head"]["sha"] = self.commit({**A, FILE_B: b"const c = 30;\n"})
        env.github.pr_files[pr] = [dict(filename=FILE_A), dict(filename=FILE_B)]
        env.cycle()
        env.command("link_pr", 101, dict(pr=pr))
        env.command("link_pr", 102, dict(pr=pr))
        self.withdraw(pr)
        self.assertEqual([t["number"] for t in env.view(101)["pr"][0]["tickets"]], [101, 102])
        env.github.pulls[pr]["head"]["sha"] = self.commit(A)
        env.github.pr_files[pr] = [dict(filename=FILE_A)]
        env.cycle(2)
        self.assertEqual([t["number"] for t in env.view(101)["pr"][0]["tickets"]], [101], env.view(101))
        self.assertEqual(env.state(101), "approval_void")


class LostState(Case):
    def off(self):
        env = self.env
        self.assertFalse(env.overview()["policy"]["enabled"], env.overview())
        self.assertIn("state_lost", [a["kind"] for a in env.overview()["alerts"]])
        self.assertEqual(self.merges(), 0)

    def damaged(self, damage):
        env = self.fresh()
        self.queued_merge()
        damage(env)
        env.cycle(2)
        self.off()
        env.worker = env.new_worker()
        env.cycle(3)
        self.off()
        env.command("set_policy", payload=dict(key="enabled", value=True))
        env.cycle(3)
        self.assertTrue(env.overview()["policy"]["enabled"], env.overview())
        self.assertEqual(self.merges(), 0, "the click made before the loss stays refused")
        self.assertNotIn("state_lost", [a["kind"] for a in env.overview()["alerts"]])
        env.command("merge", 101, env.merge_payload(101))
        self.assertEqual(self.merges(), 1)

    def test_damaged_or_missing_state_turns_gd3_off_until_enabled_again(self):
        self.damaged(lambda env: env.paths.state.write_bytes(b"!"))
        self.damaged(lambda env: env.paths.state.unlink())

    def test_an_older_copy_put_back_is_refused_too(self):
        env = self.env
        older = env.paths.state.read_bytes()
        env.switch("auto_send")
        self.queued_merge()
        env.paths.state.write_bytes(older)
        env.cycle(2)
        self.off()

    def test_a_waiting_reply_is_not_sent(self):
        env = self.env
        env.to_reply_wait(101)
        env.describe(101)
        env.approve_send(101)
        env.paths.state.write_bytes(b"!")
        env.cycle()
        env.send()
        env.cycle()
        self.assertEqual(env.telegram.sent, [])

    def test_a_new_install_and_a_write_that_failed_are_not_a_loss(self):
        env = self.env
        self.assertNotIn("state_lost", [a["kind"] for a in env.overview()["alerts"]])
        original = files.write_json

        def failing(path, value, **options):
            if path == env.paths.state:
                raise OSError(28, "full")
            return original(path, value, **options)

        with mock.patch.object(files, "write_json", failing):
            env.command("set_policy", payload=dict(key="auto_merge", value=True))
        env.cycle(2)
        self.assertTrue(env.overview()["policy"]["enabled"], env.overview())


class LostDatabase(Case):
    """TC50/TC65: the command files outlive the database that accepted them."""

    def remove(self):
        env = self.env
        for path in env.paths.db.glob("delivery.sqlite3*"):
            path.unlink()
        env.worker = env.new_worker()

    def switches(self):
        policy = self.env.overview()["policy"]
        return policy["enabled"], policy["auto_merge"], policy["auto_send"]

    def stays_off(self):
        env = self.env
        for _ in range(4):
            env.cycle()
            self.assertEqual(self.switches(), (False, False, False), env.overview())
            env.clock.advance(200)
        self.assertIn("store_lost", [a["kind"] for a in env.overview()["alerts"]])

    def test_lost_at_once_with_switch_commands_still_in_their_window(self):
        env = self.env
        env.switch("auto_merge")
        env.switch("auto_send")
        commands = sorted(p.name for p in env.paths.commands.iterdir())
        self.remove()
        env.cycle(2)
        self.assertEqual(self.switches(), (False, False, False), env.overview())
        self.stays_off()
        self.assertEqual(sorted(p.name for p in env.paths.commands.iterdir()), commands, "nothing was deleted")

    def test_the_owner_turns_it_on_again_and_the_automatics_stay_off(self):
        env = self.env
        first = env.overview()["policy"]["revision"]
        env.switch("auto_merge")
        self.remove()
        env.cycle(2)
        env.enable()
        self.assertEqual(self.switches(), (True, False, False), env.overview())
        self.assertNotIn("store_lost", [a["kind"] for a in env.overview()["alerts"]])
        # The same switch click at the same revision as before the loss is a new command.
        env.switch("auto_merge")
        self.assertEqual(self.switches(), (True, True, False), (first, env.overview()))

    def test_waiting_approvals_and_tickets_from_before_are_not_taken_up(self):
        env = self.env
        env.to_reply_wait(101)
        env.describe(101)
        env.approve_send(101)
        calls = len(env.github.writes())
        self.remove()
        env.cycle(2)
        env.send()
        env.enable()
        env.cycle(3)
        env.send()
        self.assertEqual((env.telegram.sent, len(env.github.writes()), env.overview()["tickets"]),
                         ([], calls, []), env.overview())

    def test_a_merge_click_in_its_window_is_not_replayed(self):
        env = self.env
        self.queued_merge()
        self.remove()
        env.cycle(2)
        env.enable()
        env.cycle(3)
        self.assertEqual(self.merges(), 0)

    def test_an_emergency_stop_survives_the_loss(self):
        env = self.env
        env.command("emergency_stop", tick=False)
        self.remove()
        env.cycle(2)
        self.assertFalse(env.overview()["policy"]["enabled"])
        # Enabling again does not lift the stop: the ledger kept it, so the Owner has to resume.
        env.command("set_policy", payload=dict(key="enabled", value=True))
        env.cycle()
        self.assertEqual((env.overview()["policy"]["enabled"], env.overview()["policy"]["stopped"]), (True, True),
                         env.overview())
        env.command("resume")
        self.assertFalse(env.overview()["policy"]["stopped"])


class LostDatabaseViews(LostDatabase):
    """The ticket files of the lost database stay on disk and must not be shown or obeyed."""

    def rebuilt(self):
        env = self.env
        self.approved()
        payload = dict(patch_sha=env.view(101)["report"]["patch_sha"])
        stale = env.view(101)
        self.remove()
        env.cycle(2)
        env.enable()
        env.new_ticket(102)
        env.cycle()
        return payload, stale

    def test_an_old_ticket_is_neither_shown_nor_commandable(self):
        env = self.env
        payload, stale = self.rebuilt()
        self.assertEqual([t["number"] for t in env.overview()["tickets"]], [102])
        self.assertTrue((env.paths.tickets / "101.json").exists(), "nothing was deleted")
        self.assertIsNone(env.admin.ticket(101))
        commands = len(list(env.paths.commands.iterdir()))
        for action, body in (("create_pr", payload), ("reject_patch", {}), ("stop_ticket", {}),
                             ("rework", dict(report_revision=stale["report"]["revision"]))):
            with self.subTest(action=action):
                status, _ = env.admin.command(dict(action=action, ticket=101, revision=stale["revision"],
                                                   payload=body), ACTOR)
                self.assertEqual(status, 404)
        self.assertEqual(len(list(env.paths.commands.iterdir())), commands)
        decisions = env.review / "decisions"
        self.assertEqual(list(decisions.glob("101-*.rework.json")) if decisions.is_dir() else [], [])
        env.command("emergency_stop")
        self.assertTrue(env.overview()["policy"]["stopped"])

    def test_an_old_ticket_cannot_ride_along_in_a_shared_merge(self):
        env = self.env
        self.rebuilt()
        env.approve_patch(102)
        env.create_pr(102)
        env.github.ci(env.view(102)["pr"][0]["number"])
        env.cycle()
        payload = env.merge_payload(102)
        payload["tickets"].append(dict(number=101, revision=1))
        env.command("merge", 102, payload, expect=409)
        self.assertEqual(self.merges(), 0)


class UnknownPullRequest(Case):
    """TC18, Engineering 6.5: recovery reads every page and links one certain result only."""

    def lost(self):
        env = self.fresh()
        self.approved()
        env.github.fail("POST", "^/pulls$", applied=True)
        env.github.fail("GET", r"^/pulls\?")
        env.create_pr(101)
        self.assertEqual(env.state(101), "pr_unknown")
        self.made = deepcopy(next(iter(env.github.pulls.values())))
        env.worker = env.new_worker()
        return env

    def paged(self, env, pages, *, endless=False):
        """The real pagination code over a transport that answers with Link: rel=next."""
        api, requests = GitHub("fixture"), []
        other = dict(self.made, head=dict(self.made["head"], repo=dict(full_name="someone/else")))

        def call(method, url, body=None):
            self.assertEqual(method, "GET")
            query = parse_qs(urlsplit(url).query)
            page, size = int(query.get("page", ["1"])[0]), int(query["per_page"][0])
            requests.append((page, size))
            found = pages.get(page, [])
            filler = [dict(other, number=1000 * page + i) for i in range(size - len(found))]
            last = not endless and page >= max(pages)
            return found + filler, "" if last else f'<{url.split("&page=")[0]}&page={page + 1}>; rel="next"'

        api._call = call
        original = env.github.pages
        env.github.pages = lambda path, key=None: (api.pages(path, key) if path.startswith("/pulls?")
                                                   else original(path, key))
        return requests

    def reconcile(self, env, observed, number=101):
        operation = next(o for o in env.view(number)["ops"] if o["kind"] == "create_pr")
        env.command("reconcile", number, dict(op_key=operation["op_key"], observed=observed,
                                              message_id=None, note="TC18"))
        return env.view(number)["last_command"]["code"]

    def posts(self, env):
        return len(env.github.writes("^/pulls$"))

    def test_the_only_match_on_a_later_page_is_linked(self):
        env = self.lost()
        requests = self.paged(env, {1: [], 2: [self.made]})
        env.cycle()
        self.assertEqual((env.state(101), self.posts(env)), ("ci_wait", 1), env.view(101))
        self.assertEqual(requests[:2], [(1, 100), (2, 100)])

    def test_two_matches_are_never_linked_nor_taken_as_absent(self):
        for pages in ({1: ["made"], 2: ["twin"]}, {1: ["made", "twin"]}):
            with self.subTest(pages=pages):
                env = self.lost()
                named = dict(made=self.made, twin=dict(self.made, number=998, state="closed"))
                self.paged(env, {page: [named[n] for n in names] for page, names in pages.items()})
                env.cycle(2)
                self.assertEqual(env.state(101), "pr_unknown", env.view(101))
                self.assertIn("pr_ambiguous", [a["kind"] for a in env.view(101)["alerts"]])
                for observed in ("not_seen", "done"):
                    self.assertEqual(self.reconcile(env, observed), "ambiguous")
                    self.assertEqual(env.state(101), "pr_unknown")
                    self.assertNotIn("create_pr", env.view(101)["actions"])
                self.assertEqual(self.posts(env), 1)

    def test_a_list_that_cannot_be_read_to_the_end_closes_the_door(self):
        env = self.lost()
        requests = self.paged(env, {1: []}, endless=True)
        env.cycle()
        self.assertEqual(max(page for page, _ in requests), 10)
        self.assertEqual(self.reconcile(env, "not_seen"), "github_error")
        self.assertEqual((env.state(101), self.posts(env)), ("pr_unknown", 1), env.view(101))

    def test_another_head_on_the_same_branch_is_not_absence(self):
        env = self.lost()
        env.github.pulls[self.made["number"]]["head"]["sha"] = "e" * 40
        env.cycle()
        self.assertEqual(self.reconcile(env, "not_seen"), "ambiguous")
        self.assertEqual(self.posts(env), 1)

    def test_the_owner_settles_it_by_linking_the_right_one(self):
        env = self.lost()
        twin = deepcopy(self.made)
        twin.update(number=998, state="closed")
        env.github.pulls[998] = twin
        env.github.pr_files[998] = list(env.github.pr_files[self.made["number"]])
        env.cycle()
        env.command("link_pr", 101, dict(pr=self.made["number"]))
        env.cycle(2)
        self.assertEqual(([p["number"] for p in env.view(101)["pr"]], self.posts(env)), ([self.made["number"]], 1),
                         env.view(101))
        self.assertNotIn("pr_ambiguous", [a["kind"] for a in env.view(101)["alerts"]])

    def lost_shared(self, first=101):
        """Two tickets with the same change; the request of one is lost and the other can still be linked."""
        env = self.fresh()
        env.switch("auto_merge")
        self.approved(101)
        self.approved(102)
        env.github.fail("POST", "^/pulls$", applied=True)
        env.github.fail("GET", r"^/pulls\?")
        env.create_pr(first)
        self.assertEqual(env.state(first), "pr_unknown")
        self.made = deepcopy(next(iter(env.github.pulls.values())))
        env.worker = env.new_worker()
        return env

    def recorded(self, env):
        """What is stored about the pull requests, who is bound to them and what was approved."""
        def rows(query):
            with contextlib.closing(sqlite3.connect(env.paths.db / "delivery.sqlite3")) as db:
                return db.execute(query).fetchall()

        return (rows("SELECT number,head_sha,base_sha,branch,created_by_gd3,auto_eligible,files FROM prs "
                     "ORDER BY number"),
                rows("SELECT ticket,pr,head_sha,scope FROM ticket_prs ORDER BY ticket,pr"),
                rows("SELECT id,ticket,kind,status,binding_sha FROM approvals ORDER BY id"))

    def held(self, env, number):
        """Neither linked nor taken as absent, and no second request."""
        for observed in ("not_seen", "done"):
            self.assertEqual(self.reconcile(env, observed, number), "ambiguous")
            self.assertEqual(env.state(number), "pr_unknown", env.view(number))
            self.assertNotIn("create_pr", env.view(number)["actions"])
        self.assertIn("pr_ambiguous", [a["kind"] for a in env.view(number)["alerts"]])
        self.assertEqual(self.posts(env), 1)

    def settled(self, env, number):
        """The Owner links the right one: both tickets share it and nothing merges by itself."""
        pr = self.made["number"]
        env.command("link_pr", number, dict(pr=pr))
        env.github.ci(pr)
        env.cycle(3)
        for ticket in (101, 102):
            self.assertEqual([p["number"] for p in env.view(ticket)["pr"]], [pr], env.view(ticket))
        self.assertEqual(sorted(t["number"] for t in env.view(101)["pr"][0]["tickets"]), [101, 102])
        self.assertNotIn("pr_ambiguous", [a["kind"] for a in env.view(number)["alerts"]])
        self.assertEqual((self.posts(env), self.merges(), env.telegram.sent), (1, 0, []))

    def test_a_pull_request_linked_to_another_ticket_is_never_taken_as_absent(self):
        for first, other in ((101, 102), (102, 101)):
            with self.subTest(first=first):
                env = self.lost_shared(first)
                env.command("link_pr", other, dict(pr=self.made["number"]))
                env.cycle(2)
                before = self.recorded(env)
                self.held(env, first)
                self.assertEqual(self.recorded(env), before)
                self.settled(env, first)
                self.assertEqual([row[5] for row in self.recorded(env)[0]], [0], "no automatic right was given")

    def test_a_linked_pull_request_found_only_on_a_later_page_still_counts(self):
        env = self.lost_shared()
        env.command("link_pr", 102, dict(pr=self.made["number"]))
        requests = self.paged(env, {1: [], 2: [self.made]})
        env.cycle(2)
        self.held(env, 101)
        self.assertIn((2, 100), requests)

    def test_a_closed_match_is_not_taken_beside_one_that_is_linked_elsewhere(self):
        env = self.lost_shared()
        env.command("link_pr", 102, dict(pr=self.made["number"]))
        twin = dict(deepcopy(self.made), number=998, state="closed")
        env.github.pulls[998] = twin
        env.github.pr_files[998] = list(env.github.pr_files[self.made["number"]])
        self.paged(env, {1: [twin], 2: [self.made]})
        env.cycle(2)
        self.assertEqual(env.view(101)["pr"], [], env.view(101))
        self.held(env, 101)

    def test_a_linked_pull_request_merged_meanwhile_is_still_not_absence(self):
        env = self.lost_shared()
        env.command("link_pr", 102, dict(pr=self.made["number"]))
        env.github.merge(self.made["number"])
        env.cycle(2)
        self.held(env, 101)

    def rework(self, env, number, changes):
        env.command("rework", number, dict(report_revision=env.view(number)["report"]["revision"]))
        env.report(number, changes, note="làm lại")
        env.cycle()
        env.approve_patch(number)

    def test_an_earlier_closed_pull_request_of_the_same_branch_is_history(self):
        env = self.lost()
        number = self.made["number"]
        env.command("link_pr", 101, dict(pr=number))
        env.github.pulls[number]["state"] = "closed"
        env.cycle(2)
        self.rework(env, 101, {FILE_A: "const a = 10;\nconst b = 2;\n"})
        env.github.fail("POST", "^/pulls$")
        env.create_pr(101)
        self.assertEqual(env.state(101), "pr_unknown", env.view(101))
        env.cycle()
        self.reconcile(env, "not_seen")
        self.assertEqual(env.state(101), "pr_pending", env.view(101))

    def test_rework_of_a_shared_pull_request_recovers_as_it_would_have_without_the_loss(self):
        outcomes = []
        for lost in (False, True):
            env = self.fresh()
            self.approved(101)
            self.approved(102)
            env.create_pr(101)
            old = env.view(101)["pr"][0]["number"]
            env.command("link_pr", 102, dict(pr=old))
            env.github.ci(old, conclusion="failure")
            env.cycle(2)
            self.rework(env, 101, {FILE_A: "const a = 11;\nconst b = 2;\n"})
            kept = self.recorded(env)
            if lost:
                env.github.fail("POST", "^/pulls$", applied=True)
                env.github.fail("GET", r"^/pulls\?")
            env.create_pr(101)
            env.cycle(2)
            new = max(env.github.pulls)
            self.assertNotEqual(new, old)
            self.assertIn(new, [p["number"] for p in env.view(101)["pr"]], env.view(101))
            after = self.recorded(env)
            self.assertEqual([r for r in after[0] if r[0] == old], [r for r in kept[0] if r[0] == old])
            self.assertEqual([r for r in after[1] if r[1] == old], [r for r in kept[1] if r[1] == old])
            outcomes.append((env.state(101), env.state(102), sorted(p["number"] for p in env.view(101)["pr"]),
                             [p["number"] for p in env.view(102)["pr"]], self.merges()))
        self.assertEqual(outcomes[1], outcomes[0])


class Revocable(Case):
    def test_tc57_the_dialog_count_matches_what_each_switch_takes_back(self):
        env = self.env
        count = lambda: env.overview()["revocable"]
        self.assertEqual(count(), dict(enabled=0, auto_merge=0, auto_send=0, ops_alert=0))
        held = mock.patch.object(env.worker, "_merges")
        held.start()
        self.addCleanup(held.stop)
        self.queued_merge()
        env.cycle()
        self.assertEqual(count(), dict(enabled=1, auto_merge=0, auto_send=0, ops_alert=0), env.view(101))
        env.switch("auto_merge")
        env.switch("auto_send")
        env.new_ticket(102)
        self.assertEqual((count()["auto_merge"], count()["auto_send"]), (1, 1), count())
        self.assertEqual(count()["enabled"], 2, count())
        env.switch("auto_merge", False)
        self.assertEqual((count()["auto_merge"], count()["auto_send"]), (0, 1), count())


class ChangedSources(Case):
    def new_report(self, number=101):
        env = self.env
        env.report(number, {FILE_A: "const a = 11;\nconst b = 2;\n"})

    def test_report_replaced_before_the_pull_request_returns_to_patch_approval(self):
        env = self.env
        self.approved()
        old = env.view(101)["report"]["patch_sha"]
        env.command("create_pr", 101, dict(patch_sha=old), tick=False)
        self.new_report()
        env.cycle()
        self.assertEqual((env.github.writes(), env.github.pulls), ([], {}))
        env.cycle()
        self.assertEqual((env.state(101), env.view(101)["reason"]), ("patch_pending", "report_changed"))
        env.approve_patch(101)
        env.create_pr(101)
        self.assertEqual(len(env.github.pulls), 1)

    def test_report_replaced_while_a_merge_waits(self):
        for automatic in (False, True):
            with self.subTest(automatic=automatic):
                env = self.fresh()
                (self.auto_ready if automatic else self.queued_merge)()
                self.new_report()
                env.cycle(3)
                self.assertEqual((self.merges(), env.state(101)), (0, "patch_pending"), env.view(101))

    def test_report_replaced_during_the_last_reads(self):
        def replace(env):
            self.new_report()
            env.intake()

        self.both_ways("/reviews", replace)

    def test_issue_closed_or_handed_to_a_human_after_approval(self):
        for change, reason in ((dict(state="closed"), "issue_closed"),
                               (dict(labels=[dict(name="needs-human")]), "issue_needs_human")):
            for automatic in (False, True):
                with self.subTest(reason=reason, automatic=automatic):
                    env = self.fresh()
                    (self.auto_ready if automatic else self.queued_merge)()
                    env.github.issues[101].update(change)
                    env.cycle(3)
                    view = env.view(101)
                    self.assertEqual((self.merges(), view["state"]), (0, "pr_blocked"), view)
                    self.assertIn(reason, view["pr"][0]["reasons"])
            self.both_ways("/reviews", lambda env, change=change: env.github.issues[101].update(change))

    def test_edited_issue_stops_only_the_automatic_merge(self):
        env = self.env
        self.auto_ready()
        env.github.issues[101]["body"] = "Đã bổ sung yêu cầu"
        env.cycle(3)
        self.assertEqual((self.merges(), env.state(101)), (0, "merge_wait"), env.view(101))
        env.command("merge", 101, env.merge_payload(101))
        self.assertEqual(self.merges(), 1)

    def test_closing_after_the_merge_keeps_the_manual_reply_path(self):
        env = self.env
        env.to_deploy_wait(101)
        env.github.issues[101]["state"] = "closed"
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        env.cycle(2)
        env.send()
        env.cycle()
        env.describe(101)
        env.approve_send(101)
        env.send()
        env.cycle()
        self.assertEqual((env.state(101), len(env.telegram.sent)), ("replied", 1), env.view(101))

    def test_a_merge_made_by_hand_is_recorded_even_if_the_report_changed(self):
        env = self.env
        env.to_merge_wait(101)
        env.github.merge(env.view(101)["pr"][0]["number"])
        self.new_report()
        env.cycle(2)
        self.assertEqual(env.state(101), "deploy_wait", env.view(101))


class GatesAndRuns(Case):
    def test_merge_gate_closed_during_the_last_reads(self):
        self.both_ways("/reviews", lambda env: env.gates.update(github_merge=False))

    def test_write_gate_closed_between_the_reads_and_each_claim(self):
        for stop_at in ("/git/commits", "/git/refs"):
            with self.subTest(after=stop_at):
                env = self.fresh()
                self.approved()
                original = env.github.post

                def posting(path, body, original=original):
                    value = original(path, body)
                    if path == stop_at:
                        env.gates["github_write"] = False
                    return value

                env.github.post = posting
                env.create_pr(101)
                made = [p for _, p in env.github.writes() if p in ("/git/refs", "/pulls")]
                self.assertEqual(made, [] if stop_at == "/git/commits" else ["/git/refs"])

    def rerun(self, **attempt):
        def action(env):
            number = env.view(101)["pr"][0]["number"]
            env.github.ci(number, attempt=2, run_id=env.github.runs[0]["id"], **attempt)

        return action

    def test_a_new_attempt_after_the_jobs_were_read_stops_the_merge(self):
        self.both_ways("/attempts/1/jobs", self.rerun(status="in_progress"))
        self.both_ways("/attempts/1/jobs", self.rerun(conclusion="failure"))

    def test_a_new_attempt_after_the_last_run_read_stops_the_merge(self):
        self.both_ways("/files", self.rerun(status="in_progress"))

    def test_a_rerun_during_the_deployment_read_proves_nothing(self):
        for attempt, state in ((dict(status="in_progress"), "deploy_wait"),
                               (dict(conclusion="failure"), "deploy_unverified")):
            with self.subTest(attempt=attempt):
                env = self.fresh()
                env.to_deploy_wait(101)
                merge = env.view(101)["pr"][0]["merge_sha"]
                run = env.github.deploy(merge)
                original, fired = env.github.pages, []

                def reading(path, *args, original=original, **kwargs):
                    value = original(path, *args, **kwargs)
                    if not fired and path.endswith(f"/actions/runs/{run}/attempts/1/jobs"):
                        fired.append(True)
                        env.github.deploy(merge, run_id=run, attempt=2, **attempt)
                    return value

                env.github.pages = reading
                env.cycle()
                self.assertTrue(fired)
                self.assertEqual(env.state(101), state, env.view(101))
                env.send()
                self.assertEqual(env.telegram.sent, [])


class ActivationWindow(Case):
    def admitted(self, *, message=None, ticket=None):
        env = self.fresh()
        env.github.add_issue(101)
        env.gd1_ticket(101)
        for column, value in (("received_at", message), ("github_called_at", ticket)):
            if value is not None:
                env.listener.connection.execute(f"UPDATE messages SET {column}=?", (value,))
        env.listener.connection.commit()
        env.report(101)
        env.cycle(3)
        return env.state(101)

    def stamp(self, offset):
        from datetime import datetime, timezone

        return datetime.fromtimestamp(self.env.clock() + offset, timezone.utc).isoformat()

    def test_k9_message_and_ticket_must_both_be_inside_the_activation(self):
        before = self.stamp(-3600)
        self.assertEqual(self.admitted(), "patch_pending")
        for case in (dict(message=before), dict(ticket=before), dict(message=""), dict(ticket=""),
                     dict(message="hôm qua"), dict(message=self.stamp(86400)), dict(ticket=self.stamp(86400))):
            with self.subTest(case=case):
                self.assertIsNone(self.admitted(**case))


if __name__ == "__main__":
    unittest.main()
