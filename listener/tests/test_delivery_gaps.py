"""The QA variants of GĐ3 that need injected faults, crash points or a switch moved mid-claim."""
import asyncio
import contextlib
from dataclasses import replace
import io
import json
import logging
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from tests.delivery_support import ACTOR, FILE_A, FILE_B, FakeTelegram, Install
from tests.test_delivery_safety import Case as SafetyCase
from tg_triage import admin, delivery_cli, delivery_files as files, delivery_gate as gate, delivery_github
from tg_triage import delivery_send, telegram_io

A = {FILE_A: b"const a = 10;\nconst b = 2;\n"}
B = {FILE_B: b"const c = 30;\n"}
SECOND = {FILE_B: "const c = 30;\n"}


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

    def shared_pull_request(self):
        env = self.env
        env.new_ticket(101)
        env.new_ticket(102, SECOND)
        env.approve_patch(101)
        env.approve_patch(102)
        head = self.commit({**A, **B})
        env.github.refs["manual"] = head
        env.github.add_pull(700, "manual", head)
        env.command("link_pr", 101, dict(pr=700))
        env.command("link_pr", 102, dict(pr=700))
        env.github.ci(700)
        env.cycle(2)

    def merges(self):
        return len(self.env.github.writes("/merge"))

    def rows(self, sql):
        with contextlib.closing(sqlite3.connect(self.env.paths.db / "delivery.sqlite3")) as db:
            return db.execute(sql).fetchall()


class Links(Case):
    def test_tc05_issue_of_another_author_is_held(self):
        env = self.env
        env.new_ticket(101)
        env.github.issues[101]["user"] = dict(id=1)
        env.approve_patch(101)
        self.assertEqual(env.last(101)["code"], "ticket_changed", env.view(101))
        self.assertEqual((env.state(101), env.github.writes()), ("patch_pending", []))

    def test_tc05_ticket_without_a_followup_root_is_not_adopted(self):
        env = self.env
        env.github.add_issue(102)
        env.gd1_ticket(102)
        env.report(102)
        env.listener.connection.execute("DELETE FROM followup_roots")
        env.listener.connection.commit()
        env.new_ticket(101)
        env.cycle(2)
        self.assertEqual([t["number"] for t in env.overview()["tickets"]], [101])

    def test_tc22_another_ticket_merging_the_same_file_holds_the_reply(self):
        env = self.env
        env.to_reply_wait(101)
        env.new_ticket(102, {FILE_A: "const a = 20;\nconst b = 2;\n"})
        env.approve_patch(102)
        env.create_pr(102)
        env.github.ci(env.view(102)["pr"][0]["number"])
        env.cycle()
        env.command("merge", 102, env.merge_payload(102))
        env.clock.advance(400)
        env.cycle(2)
        view = env.view(101)
        self.assertEqual((view["state"], view["reason"]), ("deploy_unverified", "content_changed"), view)
        env.command("approve_send", 101, env.send_payload(101), expect=409)
        self.assertEqual(env.telegram.sent, [])

    def test_tc23_merge_names_both_tickets_and_binds_each_approval(self):
        env = self.env
        self.shared_pull_request()
        payload = env.merge_payload(101)
        env.command("merge", 101, payload, tick=False)
        env.intake()
        with mock.patch.object(env.worker, "_merges"):
            env.worker.tick()
        rows = self.rows("SELECT ticket, head_sha, base_sha FROM approvals WHERE kind='merge' ORDER BY ticket")
        self.assertEqual(rows, [(101, payload["head_sha"], payload["base_sha"]),
                                (102, payload["head_sha"], payload["base_sha"])])

    def test_tc23_reworked_or_rejected_neighbour_blocks_manual_and_auto_merge(self):
        env = self.env
        env.switch("auto_merge")
        self.shared_pull_request()
        env.github.pulls[700]["draft"] = True
        env.cycle()
        env.command("rework", 102, dict(report_revision=env.view(102)["report"]["revision"]))
        env.github.pulls[700]["draft"] = False
        env.cycle(2)
        # 102 no longer covers its own file and, having answered for this pull request, still holds it.
        self.assertEqual(env.view(101)["pr"][0]["reasons"], ["uncovered_files", "shared_blocked"], env.view(101))
        env.command("merge", 101, env.merge_payload(101), expect=409)
        report = env.view(102)["report"]
        env.command("reject_patch", 102)
        env.cycle(2)
        self.assertEqual((env.state(102), env.state(101), self.merges()), ("rejected", "pr_blocked", 0), report)

    def test_tc23_two_replies_go_to_their_own_source_messages(self):
        env = self.env
        self.shared_pull_request()
        env.command("merge", 101, env.merge_payload(101))
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        env.cycle()
        env.send()
        env.cycle()
        for number in (101, 102):
            env.describe(number, f"phần số {number} trên điện thoại")
            env.approve_send(number)
        for _ in range(3):
            env.cycle()
            env.send()
            env.cycle()
            env.clock.advance(31)
        self.assertEqual((env.state(101), env.state(102)), ("replied", "replied"), env.view(102))
        self.assertEqual(sorted((m["reply_to"], m["text"].split("phần số ")[1][:3]) for m in env.telegram.sent),
                         [(1010, "101"), (1020, "102")])

    def test_tc24_missing_main_tip_shows_why_and_offers_no_merge(self):
        env = self.env
        env.to_merge_wait(101)
        original = env.github.get

        def without_base(path):
            value = original(path)
            if path.startswith("/compare/main..."):
                value.pop("base_commit")
            return value

        env.github.get = without_base
        env.new_ticket(102, SECOND)
        env.cycle(2)
        view = env.view(101)
        self.assertEqual(view["state"], "pr_blocked", view)
        self.assertIn("main_unknown", view["pr"][0]["reasons"])
        self.assertNotIn("merge", view["actions"])
        env.command("merge", 101, env.merge_payload(101), expect=409)
        self.assertEqual((env.state(102), self.merges()), ("patch_pending", 0))
        self.assertEqual(env.overview()["heartbeat_at"], int(env.clock()))
        env.github.get = original
        env.cycle()
        self.assertEqual(env.state(101), "merge_wait", env.view(101))

    def test_tc24_an_unreadable_answer_never_ends_the_pass(self):
        env = self.env
        env.to_merge_wait(101)
        number = env.view(101)["pr"][0]["number"]
        env.github.pulls[number]["number"] = number + 1
        env.clock.advance(20)
        env.cycle()
        self.assertEqual(env.overview()["heartbeat_at"], int(env.clock()))
        self.assertEqual(self.merges(), 0)


class Errors(Case):
    def test_tc38_every_github_failure_leaves_the_other_ticket_working(self):
        env = self.env
        env.to_merge_wait(101)
        number = env.view(101)["pr"][0]["number"]
        for count, status in enumerate((401, 403, 429, 500, 502, 0)):
            env.github.fail("GET", f"^/pulls/{number}$", status=status)
            other = 110 + count
            env.new_ticket(other, {FILE_B: f"const c = {other};\n"})
            self.assertEqual(env.state(101), "merge_wait", status)
            self.assertEqual(env.state(other), "patch_pending", status)
        self.assertEqual(env.github.writes("/merge"), [])

    def test_tc38_the_token_is_never_printed_stored_or_shown(self):
        env = self.env
        env.to_merge_wait(101)
        token = "ghp_" + "Zz9" * 12

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                status = (401, 403, 429, 500, 200)[len(self.path) % 5]
                body = json.dumps(dict(message="bad " + self.headers.get("Authorization", ""))).encode()
                body = body if status != 200 else b"{" + body
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        secret = Path(env.tmp) / "token"
        secret.write_text(token, encoding="ascii")
        client = lambda value: delivery_github.GitHub(value, api=base + "/repos/o/r", version_url=base + "/v")
        output, logged = io.StringIO(), []
        handler = logging.Handler()
        handler.emit = lambda record: logged.append(handler.format(record))
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)
        with mock.patch.object(delivery_cli, "GitHub", client), contextlib.redirect_stdout(output), \
                contextlib.redirect_stderr(output):
            arguments = SimpleNamespace(root=env.paths.root, token_file=secret, gates=Path(env.tmp) / "none")
            delivery_cli.run_worker(arguments)
            delivery_cli.run_preflight(arguments)
        stored = b"".join(p.read_bytes() for p in env.paths.root.rglob("*") if p.is_file())
        self.assertIn("skipped", output.getvalue())
        self.assertNotIn(token, output.getvalue() + "".join(logged))
        self.assertNotIn(token.encode(), stored)


class AutoSend(Case):
    def ready(self, number, changes, *, describe=True):
        env = self.env
        env.new_ticket(number, changes)
        env.approve_patch(number)
        if describe:
            env.describe(number)
        env.create_pr(number)
        env.github.ci(env.view(number)["pr"][0]["number"])
        env.cycle()
        env.command("merge", number, env.merge_payload(number))
        env.clock.advance(5)
        env.github.deploy(env.view(number)["pr"][0]["merge_sha"])
        for _ in range(3):
            env.clock.advance(31)
            env.cycle()
            env.send()
            env.cycle()

    def test_tc42_only_the_new_ticket_with_a_description_is_sent_by_itself(self):
        env = self.env
        env.github.push_main({"src/third.js": b"const d = 1;\n"})
        env.to_reply_wait(101)
        env.switch("auto_send")
        self.ready(102, SECOND)
        self.ready(103, {"src/third.js": "const d = 2;\n"}, describe=False)
        self.assertEqual([m["reply_to"] for m in env.telegram.sent], [1020])
        self.assertEqual((env.state(102), env.state(103)), ("replied", "reply_wait"), env.view(103))
        self.assertNotEqual(env.state(101), "replied")


class Switches(SafetyCase):
    """TC42, TC43 and TC57: a switch or a draft moves at B1–B5 of QA 2.1."""

    def off(self, key):
        env = self.env
        status, result = env.admin.command(env.body("set_policy", payload=dict(key=key, value=False)), ACTOR)
        self.assertEqual(status, 202, result)
        return result

    def edit(self):
        env = self.env
        draft = env.view(101)["draft"]
        text = draft["text"].replace("trên điện thoại", "trên máy tính")
        status, result = env.admin.command(
            env.body("edit_draft", 101, dict(draft_revision=draft["revision"], text=text)), ACTOR)
        self.assertEqual(status, 202, result)
        return result

    def queued_auto_merge(self):
        env = self.env
        env.switch("auto_merge")
        env.new_ticket(101)
        env.approve_patch(101)
        env.create_pr(101)
        env.github.ci(env.view(101)["pr"][0]["number"])

    def queued_auto_send(self):
        """The next worker pass writes the permit by itself."""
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
        env.intake()

    def at(self, kind, point, action, *, auto=False, expected):
        """Run `action` at one of B1–B5 and count the outward calls afterwards."""
        env = self.env
        getattr(self, ("queued_auto_" if auto else "queued_") + kind)()
        results, fired = [], []
        act = lambda: results.append(action())
        if point == "b1":
            act()
            fired.append(True)
        elif point == "b2" and kind == "send":
            env.cycle()
            self.assertEqual(len(env.outbox()), 1, env.view(101))
            act()
            fired.append(True)
        elif point == "b2":
            original = env.worker._pull_facts

            def reading(pr):
                value = original(pr)
                if not fired and env.worker.store.ticket(101)["state"] in ("merge_queued", "merge_wait") \
                        and sys._getframe(1).f_code.co_name == "_merge":
                    fired.append(True)
                    act()
                return value

            env.worker._pull_facts = reading
        elif point == "b3":
            env.admin.lock_timeout = 2.0
            thread = threading.Thread(target=act)

            def while_locked():
                thread.start()
                time.sleep(0.3)

            fired = self.hook(kind, "inside_lock", while_locked)
            self.hook(kind, "during_call", lambda: thread.join(5))
        else:
            fired = self.hook(kind, "after_claim" if point == "b4" else "during_call", act)
        self.drive(kind)
        self.assertTrue(fired, (kind, point))
        self.drive(kind)
        self.drive(kind)
        self.assertEqual(self.calls(kind), expected, (kind, point, env.view(101)))
        if point in ("b3", "b4", "b5"):
            self.assertEqual([i["ticket"] for i in results[0]["inflight"]], [101], results)
        return results

    def matrix(self, kind, action, *, auto, allowed):
        for point in ("b1", "b2", "b3", "b4", "b5"):
            with self.subTest(point=point):
                self.at(kind, point, action, auto=auto, expected=1 if allowed or point > "b2" else 0)
            self.env.close()
            self.env = Install()
            self.addCleanup(self.env.close)
            self.env.enable()

    def test_tc57_auto_merge_off(self):
        self.matrix("merge", lambda: self.off("auto_merge"), auto=True, allowed=False)

    def test_tc57_auto_merge_off_keeps_a_manual_merge(self):
        self.matrix("merge", lambda: self.off("auto_merge"), auto=False, allowed=True)

    def test_tc57_auto_send_off(self):
        self.matrix("send", lambda: self.off("auto_send"), auto=True, allowed=False)

    def test_tc57_auto_send_off_keeps_a_manual_send(self):
        self.matrix("send", lambda: self.off("auto_send"), auto=False, allowed=True)

    def test_tc57_disable_stops_a_manual_merge(self):
        self.matrix("merge", lambda: self.off("enabled"), auto=False, allowed=False)

    def test_tc57_disable_stops_a_manual_send(self):
        self.matrix("send", lambda: self.off("enabled"), auto=False, allowed=False)

    def test_tc43_edit_of_a_manual_draft(self):
        self.matrix("send", self.edit, auto=False, allowed=False)
        # Whatever left the machine is exactly the text that had been approved.
        self.assertTrue(all("điện thoại" in m["text"] for m in self.env.telegram.sent))

    def test_tc43_edit_of_an_automatic_draft(self):
        self.matrix("send", self.edit, auto=True, allowed=False)
        self.assertTrue(all("điện thoại" in m["text"] for m in self.env.telegram.sent))

    def test_tc42_auto_send_off_at_every_point_then_sent_by_hand(self):
        env = self.env
        self.at("send", "b2", lambda: self.off("auto_send"), auto=True, expected=0)
        env.cycle()
        self.assertEqual(env.state(101), "reply_wait", env.view(101))
        env.approve_send(101)
        env.send()
        env.cycle()
        self.assertEqual((len(env.telegram.sent), env.state(101)), (1, "replied"))

    def test_tc57_busy_lock_restart_and_a_switch_turned_off_twice(self):
        env = self.env
        self.queued_auto_merge()
        with gate.lock(env.paths):
            first, second = self.off("auto_merge"), self.off("auto_merge")
            self.assertEqual((first["revocation"], second["revocation"]), ("pending", "pending"))
            status, result = env.admin.command(
                env.body("set_policy", payload=dict(key="auto_merge", value=True)), ACTOR)
            self.assertNotEqual(status, 202, result)
        env.worker = env.new_worker()
        env.cycle(2)
        self.assertEqual(self.calls("merge"), 0)
        self.assertTrue(env.admin.settle())
        applied = gate.read_ledger(env.paths)["auto_merge_off"]
        self.assertGreaterEqual(applied, 1)
        self.assertTrue(env.admin.settle())
        self.assertEqual(gate.read_ledger(env.paths)["auto_merge_off"], applied)
        env.cycle()
        env.switch("auto_merge")
        env.cycle(3)
        self.assertEqual((self.calls("merge"), env.state(101)), (0, "merge_wait"), env.view(101))


class Sources(Case):
    def queued(self):
        env = self.env
        env.to_reply_wait(101)
        env.describe(101)
        env.approve_send(101)

    def test_tc45_route_moved_to_another_group(self):
        env = self.env
        self.queued()
        env.write_route(groups=[-1001111111111])
        env.send()
        env.cycle()
        self.assertEqual(env.telegram.sent, [])
        self.assertEqual(env.receipt(self.outbox_id())["code"], "route_changed")

    def outbox_id(self):
        with contextlib.closing(sqlite3.connect(self.env.paths.db / "delivery.sqlite3")) as db:
            return db.execute("SELECT outbox_id FROM sends WHERE ticket=101").fetchone()[0]

    def test_tc45_source_is_no_longer_a_group(self):
        env = self.env
        self.queued()
        env.telegram.entity = SimpleNamespace(megagroup=False)
        env.send()
        env.cycle()
        self.assertEqual((env.telegram.sent, env.state(101), env.view(101)["reason"]),
                         ([], "reply_held", "not_group"), env.view(101))

    def crashed_sender(self, patcher):
        env = self.env
        with patcher, self.assertRaises(SystemExit):
            env.send()
        env.sender.close()
        env.sender = env.new_sender()
        for _ in range(3):
            env.send()
            env.cycle()
            env.clock.advance(70)

    def test_tc48_crash_after_reserving_before_the_claim_file(self):
        env = self.env
        self.queued()
        original = files.write_json

        def crashing(path, value, **options):
            if path.name.endswith(".claim.json"):
                raise SystemExit("crash")
            return original(path, value, **options)

        self.crashed_sender(mock.patch.object(files, "write_json", crashing))
        self.assertEqual((env.state(101), env.telegram.sent), ("reply_unknown", []), env.view(101))

    def test_tc48_crash_after_sending_before_the_receipt(self):
        env = self.env
        self.queued()
        self.crashed_sender(mock.patch.object(env.sender, "_settle", side_effect=SystemExit("crash")))
        self.assertEqual((env.state(101), len(env.telegram.sent)), ("reply_unknown", 1), env.view(101))


class Damage(Case):
    """TC50 on the merge side: nothing damaged or withdrawn ever merges."""

    def queued_merge(self):
        env = self.env
        env.to_merge_wait(101)
        env.command("merge", 101, env.merge_payload(101), tick=False)

    def test_tc50_expired_command(self):
        self.queued_merge()
        self.env.clock.advance(901)
        self.env.cycle(2)
        self.assertEqual((self.env.last(101)["code"], self.merges()), ("expired", 0))

    def test_tc50_stale_inbox(self):
        self.queued_merge()
        self.env.clock.advance(181)
        self.env.worker.tick()
        self.env.worker.tick()
        self.assertEqual(self.merges(), 0)

    def test_tc50_stop_then_restart(self):
        env = self.env
        self.queued_merge()
        env.command("emergency_stop", tick=False)
        env.worker = env.new_worker()
        env.cycle(3)
        env.worker = env.new_worker()
        env.cycle()
        self.assertEqual((self.merges(), env.overview()["policy"]["stopped"]), (0, True))

    def test_tc50_disable_then_enable(self):
        env = self.env
        self.queued_merge()
        env.command("set_policy", payload=dict(key="enabled", value=False), tick=False)
        env.cycle()
        env.command("set_policy", payload=dict(key="enabled", value=True))
        env.cycle(3)
        self.assertEqual((self.merges(), env.state(101)), (0, "merge_wait"))

    def test_tc50_stopped_ticket(self):
        self.queued_merge()
        self.env.command("stop_ticket", 101, tick=False)
        self.env.cycle(3)
        self.assertEqual(self.merges(), 0)

    def test_tc50_missing_ledger(self):
        self.queued_merge()
        self.env.paths.ledger.unlink()
        self.env.cycle(3)
        self.assertEqual(self.merges(), 0)

    def test_tc50_recreated_ledger(self):
        env = self.env
        self.queued_merge()
        env.paths.ledger.unlink()
        env.command("emergency_stop", tick=False)
        env.cycle(3)
        self.assertEqual((self.merges(), env.overview()["policy"]["enabled"]), (0, False))

    def test_tc50_lost_worker_database(self):
        env = self.env
        self.queued_merge()
        for path in env.paths.db.glob("delivery.sqlite3*"):
            path.unlink()
        env.cycle(3)
        self.assertEqual(self.merges(), 0)

    def test_tc50_busy_lock_keeps_the_approval_for_later(self):
        env = self.env
        self.queued_merge()
        original = gate.lock
        with original(env.paths), mock.patch.object(gate, "lock", lambda paths, timeout=2.0: original(paths, 0.05)):
            env.cycle(2)
        self.assertEqual(self.merges(), 0)


class Drafts(Case):
    def test_tc54_every_bad_draft_is_refused_and_cannot_be_sent(self):
        env = self.env
        env.to_reply_wait(101)
        frame = "Em đã cập nhật {mô tả} và kiểm tra trên website. Anh/Chị xem lại giúp Em nhé."
        token = "ghp_" + "A1b2" * 9
        for middle, code in ((" ", "text_empty_or_long"), ("a" * 201, "text_empty_or_long"),
                             ("x" * 400, "text_frame"), ("xem www.example.com", "text_link_or_address"),
                             ("cho @nguoidung", "text_link_or_address"), (token, "text_token"),
                             ("tệp src/app.js", "text_path"), ("<b>đậm</b>", "text_characters")):
            draft = env.view(101)["draft"]
            env.command("edit_draft", 101, dict(draft_revision=draft["revision"],
                                                text=frame.replace("{mô tả}", middle))
                        if code != "text_frame" or len(middle) < 300 else
                        dict(draft_revision=draft["revision"], text="x" * 400))
            self.assertEqual(env.last(101)["code"], code, middle[:20])
        draft = env.view(101)["draft"]
        env.command("edit_draft", 101, dict(draft_revision=draft["revision"], text="Chào " + frame))
        self.assertEqual(env.last(101)["code"], "text_frame")
        self.assertNotIn("approve_send", env.view(101)["actions"])
        env.command("approve_send", 101, env.send_payload(101), expect=409)
        env.send()
        self.assertEqual(env.telegram.sent, [])
        self.assertNotIn(token, json.dumps(env.view(101), ensure_ascii=False))

    def test_tc54_without_the_template_nothing_starts_or_sends(self):
        env = self.env
        with mock.patch.object(files, "__file__", str(Path(env.tmp) / "a" / "b" / "c.py")), \
                mock.patch.object(sys, "prefix", env.tmp):
            with self.assertRaises(OSError):
                env.new_worker()
            with self.assertRaises(OSError):
                env.new_sender()

            async def start():
                return delivery_send.start(env.telegram, SimpleNamespace(
                    db_path=str(Path(env.tmp) / "x.db"), delivery_telegram_send=True))

            with self.assertLogs("tg_triage.delivery_send", level="WARNING"):
                self.assertIsNone(asyncio.run(start()))


class Audit(Case):
    def test_tc60_every_processed_command_has_its_audit_line_and_actor(self):
        env = self.env
        env.switch("ops_alert")
        env.switch("auto_merge")
        env.switch("auto_merge", False)
        env.switch("auto_send")
        env.switch("auto_send", False)
        env.new_ticket(101)
        env.approve_patch(101)
        env.create_pr(101)
        env.command("recheck", 101)
        env.github.ci(env.view(101)["pr"][0]["number"])
        env.cycle()
        env.command("stop_ticket", 101)
        env.command("resume_ticket", 101)
        env.command("emergency_stop")
        env.command("resume")
        env.cycle()
        env.command("merge", 101, env.merge_payload(101))
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        env.cycle()
        env.send()
        env.cycle()
        env.describe(101)
        env.approve_send(101)
        env.telegram.send_error = TimeoutError()
        env.send()
        env.cycle()
        env.command("reconcile", 101, dict(op_key="send:101", observed="not_seen", note="không thấy"))
        env.command("self_replied", 101, dict(message_id=9, note="đã trả lời"))
        env.new_ticket(102, SECOND)
        env.command("rework", 102, dict(report_revision=env.view(102)["report"]["revision"]))
        env.command("reject_patch", 102)
        env.command("approve_patch", 102, dict(report_revision="0" * 64, patch_sha="0" * 64, main="0" * 40),
                    expect=409)
        commands = self.rows("SELECT action, ticket, actor, status, code FROM commands ORDER BY rowid")
        audited = self.rows("SELECT action, ticket, actor, detail FROM audit ORDER BY id")
        for action, ticket, actor, status, code in commands:
            expected = (action, ticket, actor, json.dumps(dict(result=code or "accepted")))
            self.assertIn(expected, audited)
        self.assertGreaterEqual(len({row[0] for row in commands}), 13, commands)
        text = json.dumps(audited, ensure_ascii=False)
        for private in (env.telegram.messages[-1005964032909, 1010].raw_text, "Em đã cập nhật"):
            self.assertNotIn(private, text)


class Crashes(Case):
    """TC62: a crash at any point never repeats a write and never leaves a phantom request."""

    def restart(self):
        env = self.env
        env.worker = env.new_worker()
        env.cycle(3)

    def queued_merge(self):
        env = self.env
        env.to_merge_wait(101)
        env.command("merge", 101, env.merge_payload(101), tick=False)

    def test_tc62_crash_before_reserving(self):
        env = self.env
        self.queued_merge()
        with mock.patch.object(env.worker, "_reserve", side_effect=SystemExit("crash")), \
                self.assertRaises(SystemExit):
            env.cycle()
        self.restart()
        self.assertEqual((self.merges(), env.state(101)), (1, "deploy_wait"), env.view(101))

    def test_tc62_crash_inside_the_reservation(self):
        env = self.env
        self.queued_merge()
        original = files.write_json

        def crashing(path, value, **options):
            original(path, value, **options)
            if path.parent == env.paths.claims:
                raise SystemExit("crash")

        with mock.patch.object(files, "write_json", crashing), self.assertRaises(SystemExit):
            env.cycle()
        self.restart()
        self.assertEqual(self.merges(), 1, env.view(101))
        self.assertEqual(gate.unfinished_claims(env.paths), [])

    def test_tc62_crash_around_the_branch_and_pull_request_writes(self):
        for path, lose in (("/git/refs", False), ("/git/refs", True), ("/pulls", False), ("/pulls", True)):
            with self.subTest(path=path, after=lose):
                env = self.env
                env.new_ticket(101)
                env.approve_patch(101)
                env.command("create_pr", 101, dict(patch_sha=env.view(101)["report"]["patch_sha"]), tick=False)
                original = env.github.post

                def crashing(target, body):
                    if target != path:
                        return original(target, body)
                    if lose:
                        original(target, body)
                    raise SystemExit("crash")

                env.github.post = crashing
                with self.assertRaises(SystemExit):
                    env.cycle()
                env.github.post = original
                self.restart()
                made = [p for _, p in env.github.writes() if p in ("/git/refs", "/pulls")]
                self.assertLessEqual(made.count("/git/refs"), 1)
                self.assertLessEqual(made.count("/pulls"), 1)
                self.assertIn(env.state(101), ("pr_pending", "pr_unknown", "ci_wait"), env.view(101))
            self.env.close()
            self.env = Install()
            self.addCleanup(self.env.close)
            self.env.enable()

    def test_tc62_admin_crash_between_the_ledger_and_the_command(self):
        env = self.env
        self.queued_merge()
        with mock.patch.object(env.admin, "_publish", side_effect=SystemExit("crash")), \
                self.assertRaises(SystemExit):
            env.admin.command(env.body("emergency_stop"), ACTOR)
        self.assertEqual(gate.read_ledger(env.paths)["stop"], 1)
        self.restart()
        self.assertEqual((self.merges(), env.overview()["policy"]["stopped"]), (0, True))


class HangingTelegram(FakeTelegram):
    async def get_messages(self, entity, ids):
        await asyncio.sleep(3600)


class BrokenTelegram(FakeTelegram):
    async def get_entity(self, chat):
        raise RuntimeError("boom")


class LegacyUnderFault(unittest.TestCase):
    """TC63 and REG01: GĐ1 turns the same messages into the same tickets while GĐ3 misbehaves."""

    TEXTS = ("Đăng nhập bị lỗi trên trình duyệt", "Ảnh sản phẩm bị lệch trên điện thoại",
             "Nút thanh toán không bấm được")

    def install(self):
        env = Install()
        self.addCleanup(env.close)
        env.enable()
        env.to_reply_wait(101)
        env.describe(101)
        env.approve_send(101)
        self.assertEqual(len(env.outbox()), 1)
        return env

    async def gd1(self, *, enabled, env=None):
        """Drive the registered Listener handler; returns (tickets, decisions, slowest seconds)."""
        from tests.helpers import FakeClassifier, FakeGitHub, classification, config
        from tests.test_telegram_io import event
        from tg_triage.pipeline import Pipeline
        from tg_triage.store import Store

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = Store(":memory:")
        self.addCleanup(store.close)
        cfg = replace(config("live"), delivery_enabled=enabled, db_path=str(Path(folder.name) / "triage.db"))
        github = FakeGitHub()
        pipeline = Pipeline(cfg, store, FakeClassifier(classification()), github)
        handlers, registered, disconnected, started = [], asyncio.Event(), asyncio.Event(), []
        client = SimpleNamespace(
            add_event_handler=lambda h, b: (handlers.append(h), registered.set()),
            remove_event_handler=mock.Mock(), connect=mock.AsyncMock(), disconnect=mock.AsyncMock(),
            get_me=mock.AsyncMock(return_value=SimpleNamespace(id=42, bot=False)),
            run_until_disconnected=mock.AsyncMock(side_effect=disconnected.wait))
        router = SimpleNamespace(subscribe=mock.Mock(), start=mock.AsyncMock(), close=mock.AsyncMock(),
                                 is_legacy=lambda chat: True)

        def start(_client, _config):
            task = asyncio.get_running_loop().create_task(env.sender.run())
            started.append(task)
            return env.sender, task

        telethon = SimpleNamespace(events=SimpleNamespace(NewMessage=lambda **k: k))
        slowest = 0.0
        with mock.patch.dict("sys.modules", {"telethon": telethon}), \
                mock.patch("tg_triage.telegram_io.make_client", return_value=client), \
                mock.patch("tg_triage.project_router.ProjectRouter", return_value=router), \
                mock.patch("tg_triage.reactions.react", new=mock.AsyncMock(return_value=False)), \
                mock.patch.object(delivery_send, "INTERVAL", 0.01), \
                mock.patch.object(delivery_send, "start", side_effect=start):
            task = asyncio.create_task(telegram_io.run(cfg, pipeline))
            await asyncio.wait_for(registered.wait(), 5)
            for index, text in enumerate(self.TEXTS, 1):
                begun = time.monotonic()
                await handlers[0](event(id=index, raw_text=text))
                while len(github.calls) < index:
                    self.assertFalse(task.done(), "Listener stopped")
                    self.assertLess(time.monotonic() - begun, 10, "GĐ1 is stuck")
                    await asyncio.sleep(0.01)
                slowest = max(slowest, time.monotonic() - begun)
            await asyncio.sleep(0.1)
            alive = not task.done() and all(not item.done() for item in started)
            disconnected.set()
            with self.assertRaises(RuntimeError):
                await asyncio.wait_for(task, 20)
        self.assertTrue(alive)
        self.assertEqual(bool(started), enabled)
        tickets = [(issue.title, issue.body, tuple(issue.labels)) for issue in github.calls]
        decisions = store.connection.execute("SELECT message_id, decision FROM messages ORDER BY message_id")
        return tickets, [tuple(row) for row in decisions], slowest

    def test_tc63_reg01_faults_of_the_sender_never_reach_gd1(self):
        baseline = asyncio.run(self.gd1(enabled=False))
        self.assertEqual(len(baseline[0]), 3)
        slow_site = lambda env: lambda: time.sleep(1.5)
        faults = {
            "flag on": lambda env: None,
            "telegram hangs": lambda env: setattr(env.sender, "client", HangingTelegram()),
            "telegram raises": lambda env: setattr(env.sender, "client", BrokenTelegram()),
            "site hangs": lambda env: setattr(env.sender, "version_reader", slow_site(env)),
            "disk full": lambda env: setattr(env.sender, "_receipt", mock.Mock(side_effect=OSError(28, "full"))),
            "journal unusable": lambda env: setattr(env.sender, "journal_path", Path(env.tmp)),
            "thousand permits": lambda env: [(env.paths.outbox / f"{n:032x}.json").write_bytes(b"{")
                                             for n in range(1000)],
        }
        timings = {"flag off": round(baseline[2], 3)}
        for name, inject in faults.items():
            with self.subTest(fault=name):
                env = self.install()
                if name == "journal unusable":
                    env.sender.close()
                    env.sender = env.new_sender()
                inject(env)
                with contextlib.redirect_stderr(io.StringIO()):
                    result = asyncio.run(self.gd1(enabled=True, env=env))
                self.assertEqual(result[:2], baseline[:2])
                self.assertLess(result[2], baseline[2] + 1.0)
                timings[name] = round(result[2], 3)
        with self.subTest(fault="gate lock held"):
            env = self.install()
            with gate.lock(env.paths):
                result = asyncio.run(self.gd1(enabled=True, env=env))
            self.assertEqual(result[:2], baseline[:2])
            self.assertLess(result[2], baseline[2] + 1.0)
            timings["gate lock held"] = round(result[2], 3)
        print("GD1 slowest seconds per fault:", json.dumps(timings))


class WorkerFaults(Case):
    """TC63 on the worker side: it may miss a pass, it never writes twice or half."""

    def queued_merge(self):
        env = self.env
        env.to_merge_wait(101)
        env.command("merge", 101, env.merge_payload(101), tick=False)

    def test_tc63_hung_worker_leaves_admin_stop_working(self):
        env = self.env
        self.queued_merge()
        with gate.file_lock(env.paths.db / "lock"):
            self.assertFalse(env.new_worker().tick())
            status, result = env.admin.command(env.body("emergency_stop"), ACTOR)
            self.assertEqual((status, result["revocation"]), (202, "confirmed"))
        env.cycle(3)
        self.assertEqual(self.merges(), 0)

    def test_tc63_locked_database_writes_nothing_and_recovers(self):
        env = self.env
        self.queued_merge()
        holder = sqlite3.connect(env.paths.db / "delivery.sqlite3", isolation_level=None)
        holder.execute("PRAGMA locking_mode=EXCLUSIVE")
        holder.execute("BEGIN EXCLUSIVE")
        try:
            with self.assertRaises(sqlite3.OperationalError):
                env.worker.tick()
            self.assertEqual(self.merges(), 0)
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        env.worker = env.new_worker()
        env.cycle()
        self.assertEqual(self.merges(), 1)

    def test_tc63_full_disk_writes_nothing_and_recovers(self):
        env = self.env
        self.queued_merge()
        full = OSError(28, "No space left on device")
        with mock.patch.object(files, "write_json", side_effect=full):
            env.worker.tick()
            env.worker.tick()
        self.assertEqual(self.merges(), 0)
        env.cycle(2)
        self.assertLessEqual(self.merges(), 1)
        self.assertEqual(env.overview()["heartbeat_at"], int(env.clock()))


class OldAgentUnderGd3(unittest.TestCase):
    """TC64: the Agent's own Admin suites, served by an Admin that has GĐ3 in each state."""

    SUITES = ("tests.test_agent_execution", "tests.test_agent_reports.ReportApiTests",
              "tests.test_microbig_models.ModelTests")

    def outcome(self, delivery):
        original = admin.AdminServer.__init__

        def init(server, *args, **kwargs):
            kwargs["delivery"] = delivery
            original(server, *args, **kwargs)

        with mock.patch.object(admin.AdminServer, "__init__", init), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            suite = unittest.defaultTestLoader.loadTestsFromNames(self.SUITES)
            result = suite.run(unittest.TestResult())
        problems = sorted(test.id() for test, _ in result.failures + result.errors)
        return result.testsRun, problems, len(result.skipped)

    def test_tc64_approve_execute_reanalyse_reject_models_and_patch(self):
        baseline = self.outcome(None)
        self.assertGreater(baseline[0], 20)
        self.assertEqual(baseline[1], [])
        for state in ("off", "stopped", "enabled without a ticket"):
            with self.subTest(state=state):
                env = Install()
                self.addCleanup(env.close)
                env.cycle()
                if state != "off":
                    env.enable()
                if state == "stopped":
                    env.command("emergency_stop")
                self.assertEqual(self.outcome(env.admin), baseline)
                self.assertEqual(env.github.writes(), [])


if __name__ == "__main__":
    unittest.main()
