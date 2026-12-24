"""QA cases TC39–TC54 of GĐ3 (Telegram) over a fake Telethon client."""
import asyncio
import sqlite3
import unittest

from tests.delivery_support import (ACTOR, ChatWriteForbiddenError, Chat, FILE_B, FloodWaitError, Install,
                                    OPS_GROUP)
from tg_triage import delivery_files as files
from tg_triage import delivery_flow as flow


class Case(unittest.TestCase):
    def setUp(self):
        self.env = Install()
        self.addCleanup(self.env.close)
        self.env.enable()

    def queued(self, number=101, **source):
        env = self.env
        env.to_reply_wait(number, **source)
        text = env.describe(number)
        env.approve_send(number)
        self.assertEqual(env.state(number), "reply_queued", env.view(number))
        return text

    def deliver(self):
        self.env.send()
        self.env.cycle()

    def held(self, number, change, code, state):
        env = self.env
        self.queued(number)
        change(env)
        self.deliver()
        self.assertEqual(env.telegram.sent, [])
        self.assertEqual((env.state(number), env.view(number)["reason"]), (state, code), env.view(number))


class Telegram(Case):
    def test_tc39_sends_exactly_once_and_respects_the_send_gate(self):
        env = self.env
        text = self.queued()
        self.deliver()
        env.sender.close()
        env.sender = env.new_sender()
        for _ in range(3):
            env.clock.advance(31)
            self.deliver()
        self.assertEqual([(m["reply_to"], m["text"], m["parse_mode"], m["link_preview"]) for m in env.telegram.sent],
                         [(1010, text, None, False)])
        receipt = env.view(101)["receipt"]
        self.assertEqual((receipt["status"], receipt["message_id"]), ("sent", 7001))

    def test_tc39_closed_send_gate_refuses_manual_send(self):
        env = self.env
        env.sender.close()
        env.sender = env.new_sender(send_enabled=False)
        self.queued()
        self.deliver()
        self.assertEqual(env.telegram.sent, [])
        self.assertEqual((env.state(101), env.view(101)["reason"]), ("reply_wait", "send_disabled"))

    def test_tc40_forum_topic_and_plain_group(self):
        env = self.env
        self.queued(101, topic=55)
        self.assertEqual(env.view(101)["source"]["topic_id"], 55)
        self.deliver()
        env.clock.advance(31)
        env.telegram.entity = Chat()
        self.queued(102, changes={FILE_B: "const c = 30;\n"})
        self.assertIsNone(env.view(102)["source"]["topic_id"])
        self.deliver()
        self.assertEqual([m["reply_to"] for m in env.telegram.sent], [1010, 1020])

    def test_tc41_default_needs_the_owner(self):
        env = self.env
        env.to_reply_wait(101)
        env.describe(101)
        for _ in range(10):
            env.clock.advance(31)
            self.deliver()
        self.assertEqual((env.state(101), env.telegram.sent), ("reply_wait", []))

    def test_tc42_auto_send_needs_a_description_written_beforehand(self):
        env = self.env
        env.new_ticket(101)
        env.switch("auto_send")
        env.new_ticket(102, {FILE_B: "const c = 30;\n"})
        env.approve_patch(102)
        env.describe(102)
        env.create_pr(102)
        env.github.ci(env.view(102)["pr"][0]["number"])
        env.cycle()
        env.command("merge", 102, env.merge_payload(102))
        env.clock.advance(5)
        env.github.deploy(env.view(102)["pr"][0]["merge_sha"])
        env.cycle()
        self.deliver()
        self.assertEqual(env.state(102), "reply_queued", env.view(102))
        self.assertEqual(env.outbox()[-1]["origin"], "auto")
        self.deliver()
        self.assertEqual(env.state(102), "replied", env.view(102))
        self.assertEqual(len(env.telegram.sent), 1)

    def test_tc42_auto_send_without_description_waits(self):
        env = self.env
        env.switch("auto_send")
        env.to_reply_wait(101)
        for _ in range(4):
            env.clock.advance(31)
            self.deliver()
        self.assertEqual((env.state(101), env.telegram.sent), ("reply_wait", []))
        env.describe(101)
        env.clock.advance(31)
        self.deliver()
        self.assertEqual(env.telegram.sent, [])

    def test_tc43_approval_is_bound_to_the_draft_that_was_seen(self):
        env = self.env
        env.to_reply_wait(101)
        env.describe(101)
        stale = env.body("approve_send", 101, env.send_payload(101))
        env.describe(101, "phần giỏ hàng")
        status, result = env.admin.command(stale, ACTOR)
        self.assertEqual((status, result["error"]), (409, "revision_changed"))
        env.approve_send(101)
        old = env.view(101)["draft"]
        text = old["text"].replace("phần giỏ hàng", "phần thanh toán")
        env.command("edit_draft", 101, dict(draft_revision=old["revision"], text=text), tick=False)
        self.deliver()
        self.assertEqual(env.telegram.sent, [])
        env.cycle()
        self.assertEqual(env.state(101), "reply_wait", env.view(101))
        self.assertEqual(env.view(101)["draft"]["text"], text)

    def test_tc44_deleted_source_message(self):
        self.held(101, lambda env: env.telegram.messages.clear(), "source_missing", "reply_held")
        env = self.env
        self.assertNotIn("approve_send", env.view(101)["actions"])

    def test_tc45_edited_source(self):
        self.held(101, lambda env: setattr(env.telegram.messages[flow.GROUP, 1010], "raw_text", "khác"),
                  "source_changed", "reply_held")

    def test_tc45_moved_topic(self):
        from types import SimpleNamespace

        def move(env):
            env.telegram.messages[flow.GROUP, 1010].reply_to = SimpleNamespace(
                forum_topic=True, reply_to_top_id=9, reply_to_msg_id=9)

        self.held(101, move, "topic_changed", "reply_held")

    def test_tc45_route_no_longer_live(self):
        self.held(101, lambda env: env.write_route(mode="off"), "route_changed", "reply_wait")

    def test_tc45_site_changed_before_claim(self):
        self.held(101, lambda env: setattr(env.github, "site", "e" * 40), "version_changed", "deploy_unverified")
        self.assertEqual(self.env.view(101)["actions"], ["recheck", "reconcile"])

    def test_tc45_site_changed_after_send_alerts_only(self):
        env = self.env
        self.queued()
        env.send()
        env.github.site = "e" * 40
        env.cycle(2)
        self.assertEqual(env.state(101), "replied")
        self.assertIn("changed_after_send", [a["kind"] for a in env.overview()["alerts"]])
        self.assertEqual(len(env.telegram.sent), 1)

    def test_tc46_no_write_permission(self):
        env = self.env
        self.queued()
        env.telegram.send_error = ChatWriteForbiddenError()
        self.deliver()
        self.assertEqual((env.state(101), env.view(101)["reason"]), ("reply_held", "forbidden"))
        self.assertEqual(len(env.telegram.sent), 1)
        self.assertEqual(env.telegram.sent[0]["reply_to"], 1010)

    def test_tc46_flood_wait_pauses_only_this_task(self):
        env = self.env
        self.queued()
        env.telegram.send_error = FloodWaitError()
        self.deliver()
        self.assertEqual((env.state(101), env.view(101)["reason"]), ("reply_wait", "flood_wait"))
        env.telegram.send_error = None
        env.approve_send(101)
        self.deliver()
        self.assertEqual(len(env.telegram.sent), 1)
        env.clock.advance(125)
        env.cycle()
        self.deliver()
        self.assertEqual(env.state(101), "reply_wait")
        env.approve_send(101)
        self.deliver()
        self.assertEqual(env.state(101), "replied", env.view(101))

    def unknown(self):
        env = self.env
        self.queued()
        env.telegram.send_error = TimeoutError()
        self.deliver()
        env.telegram.send_error = None
        env.sender.close()
        env.sender = env.new_sender()
        env.worker = env.new_worker()
        for _ in range(3):
            env.clock.advance(61)
            self.deliver()
        self.assertEqual(env.state(101), "reply_unknown", env.view(101))
        self.assertEqual(env.view(101)["actions"], ["reconcile"])
        self.assertEqual(len(env.telegram.sent), 1)

    def test_tc47_unknown_send_reconciled_as_seen(self):
        env = self.env
        self.unknown()
        env.command("reconcile", 101, dict(op_key="send:101", observed="done", note="thấy"))
        self.assertEqual(env.last(101)["code"], "receipt_required")
        env.command("reconcile", 101, dict(op_key="send:101", observed="done", message_id=42, note="thấy"))
        self.assertEqual(env.state(101), "replied")

    def test_tc47_unknown_send_not_seen_never_reopens(self):
        env = self.env
        self.unknown()
        env.command("reconcile", 101, dict(op_key="send:101", observed="not_seen", note="không"))
        self.assertEqual(env.state(101), "reply_hold_final")
        self.assertEqual(env.view(101)["actions"], ["self_replied", "skip"])

    def test_tc48_crash_after_claim_is_unknown(self):
        env = self.env
        self.queued()
        permit = env.outbox()[0]
        env.sender.executor.submit(env.sender._open).result()
        env.sender.executor.submit(env.sender._claim, permit).result()
        env.sender.close()
        env.sender = env.new_sender()
        env.clock.advance(5)
        self.deliver()
        self.assertEqual(env.receipt(permit["id"])["status"], "unknown")
        self.assertEqual((env.state(101), env.telegram.sent), ("reply_unknown", []))

    def test_tc49_copied_outbox_cannot_send_twice(self):
        env = self.env
        self.queued()
        permit = env.outbox()[0]
        copy = dict(permit, id="f" * 32)
        files.write_json(env.paths.outbox / f"{copy['id']}.json", copy)
        env.send()
        env.clock.advance(31)
        env.send()
        self.assertEqual(len(env.telegram.sent), 1)
        statuses = sorted(env.receipt(i)["code"] for i in (permit["id"], copy["id"]))
        self.assertEqual(statuses, ["duplicate", "ok"])

    def refused(self, change, code):
        env = self.env
        self.queued()
        permit = env.outbox()[0]
        change(env)
        env.send()
        self.assertEqual(env.telegram.sent, [])
        if code is None:
            self.assertFalse((env.paths.receipts / f"{permit['id']}.json").exists())
        else:
            self.assertEqual(env.receipt(permit["id"])["code"], code)

    def test_tc50_expired_permit(self):
        self.refused(lambda env: env.clock.advance(61), None)

    def test_tc50_stale_inbox(self):
        def age(env):
            permit = env.outbox()[0]
            files.write_json(env.paths.outbox / f"{permit['id']}.json", dict(permit, inbox_at=permit["inbox_at"] - 200))

        self.refused(age, "stale_intake")

    def test_tc50_stop_ticket(self):
        self.refused(lambda env: env.command("stop_ticket", 101, tick=False), "revoked")

    def test_tc50_disable(self):
        self.refused(lambda env: env.command("set_policy", payload=dict(key="enabled", value=False), tick=False),
                     "disabled")

    def test_tc50_damaged_ledger(self):
        self.refused(lambda env: env.paths.ledger.write_bytes(b"{"), "revoked")

    def test_tc50_damaged_state(self):
        self.refused(lambda env: env.paths.state.write_bytes(b"{"), "revoked")

    def test_tc50_busy_lock(self):
        from tg_triage import delivery_gate as gate

        env = self.env
        self.queued()
        permit = env.outbox()[0]
        original = gate.lock

        def short(paths, timeout=2.0):
            return original(paths, 0.05)

        with original(env.paths):
            gate.lock = short
            try:
                env.send()
            finally:
                gate.lock = original
        self.assertEqual((env.telegram.sent, env.receipt(permit["id"])["code"]), ([], "lock_busy"))

    def test_tc50_recreated_ledger_turns_gd3_off(self):
        env = self.env
        env.paths.ledger.unlink()
        env.command("emergency_stop", tick=False)
        env.cycle()
        self.assertFalse(env.overview()["policy"]["enabled"])
        env.command("set_policy", payload=dict(key="enabled", value=True))
        self.assertTrue(env.overview()["policy"]["enabled"], env.overview())
        env.command("emergency_stop")
        self.assertTrue(env.overview()["policy"]["stopped"])

    def test_tc50_lost_worker_database_starts_off_and_cannot_resend(self):
        env = self.env
        self.queued()
        self.deliver()
        for path in env.paths.db.glob("delivery.sqlite3*"):
            path.unlink()
        env.clock.advance(1000)
        env.cycle(2)
        self.assertFalse(env.overview()["policy"]["enabled"])
        self.assertEqual(env.overview()["tickets"], [])
        journal = sqlite3.connect(env.journal)
        self.assertEqual(journal.execute("SELECT ticket, status FROM sends").fetchall(), [(101, "sent")])
        journal.close()

    def test_tc51_self_replied_and_skip(self):
        env = self.env
        env.to_reply_wait(101)
        env.command("self_replied", 101, dict(message_id=5, note="đã trả lời tay"))
        env.to_reply_wait(102, changes={FILE_B: "const c = 30;\n"})
        env.command("skip", 102, dict(note="không cần"))
        self.assertEqual((env.state(101), env.state(102)), ("self_replied", "skipped"))
        self.deliver()
        self.assertEqual(env.telegram.sent, [])
        status, result = env.admin.command(env.body("self_replied", 101, dict(note="x")), ACTOR)
        self.assertEqual(status, 400)

    def test_tc52_open_followups_hold_and_changed_issue_stops_auto_send(self):
        env = self.env
        env.to_deploy_wait(101)
        db = env.listener.connection
        db.execute("INSERT INTO followup_jobs(chat_id,message_id,root_key,status) VALUES(?,?,?,?)",
                   (flow.GROUP, 1011, "root-101", "queued"))
        db.commit()
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        env.cycle(2)
        self.assertEqual(env.state(101), "content_wait", env.view(101))
        db.execute("UPDATE followup_jobs SET status='done'")
        db.commit()
        env.cycle()
        self.assertEqual(env.state(101), "reply_wait")
        self.assertFalse(env.view(101)["content_changed"])
        env.github.issues[101]["body"] = "Nội dung đã bổ sung"
        env.clock.advance(400)
        env.cycle()
        self.assertTrue(env.view(101)["content_changed"])

    def test_tc53_ops_alerts_go_only_to_the_ops_group_once(self):
        env = self.env
        env.to_deploy_wait(101)
        env.switch("ops_alert")
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"], conclusion="failure")
        env.cycle(2)
        env.send()
        env.clock.advance(31)
        env.cycle(2)
        env.send()
        self.assertEqual([(m["chat"], m["reply_to"]) for m in env.telegram.sent], [(OPS_GROUP, None)])
        self.assertIn("#101", env.telegram.sent[0]["text"])

    def test_tc53_ops_off_or_same_as_source_sends_nothing(self):
        env = self.env
        env.write_route(ops_chat_id=flow.GROUP)
        env.switch("ops_alert")
        env.to_deploy_wait(101)
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"], conclusion="failure")
        env.cycle(2)
        env.send()
        self.assertEqual(env.telegram.sent, [])

    def test_tc54_only_the_approved_frame_is_accepted(self):
        env = self.env
        env.to_reply_wait(101)
        draft = env.view(101)["draft"]
        self.assertIn(flow.PLACEHOLDER, draft["text"])
        self.assertNotIn("approve_send", env.view(101)["actions"])
        frame = draft["text"]
        bad = ["Xong rồi nhé.", frame.replace("{mô tả}", " "), frame.replace("{mô tả}", "x" * 250),
               frame.replace("{mô tả}", "xem https://a.vn"), frame.replace("{mô tả}", "@an"),
               frame.replace("{mô tả}", "file src/app.js"), frame.replace("{mô tả}", "a1b2c3d4e5f6")]
        for text in bad:
            revision = env.view(101)["draft"]["revision"]
            status, result = env.admin.command(
                env.body("edit_draft", 101, dict(draft_revision=revision, text=text[:400])), ACTOR)
            self.assertEqual(status, 202, result)
            env.cycle()
            self.assertTrue(env.last(101)["code"].startswith("text_"), (text, env.last(101)))
            self.assertEqual(env.view(101)["draft"]["text"], frame)
        self.assertEqual(files.frames()["completion"], frame)


if __name__ == "__main__":
    unittest.main()
