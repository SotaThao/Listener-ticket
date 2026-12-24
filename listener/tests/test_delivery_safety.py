"""Revocation interleaved with claims (QA 2.1, B1–B5) and TC55–TC60, TC62."""
import json
import sqlite3
import threading
import time
import unittest
from unittest import mock

from tests.delivery_support import ACTOR, FILE_B, Install
from tg_triage import delivery_files as files
from tg_triage import delivery_gate as gate


class Case(unittest.TestCase):
    def setUp(self):
        self.env = Install()
        self.addCleanup(self.env.close)
        self.env.enable()

    def stop(self):
        status, result = self.env.admin.command(self.env.body("emergency_stop"), ACTOR)
        self.assertEqual(status, 202, result)
        return result

    def queued_send(self):
        """An approved reply whose command the worker has not seen yet."""
        env = self.env
        env.to_reply_wait(101)
        env.describe(101)
        env.command("approve_send", 101, env.send_payload(101), tick=False)

    def queued_merge(self):
        env = self.env
        env.to_merge_wait(101)
        env.command("merge", 101, env.merge_payload(101), tick=False)

    def calls(self, kind):
        return len(self.env.telegram.sent) if kind == "send" else len(self.env.github.writes("/merge"))

    def drive(self, kind):
        self.env.cycle()
        if kind == "send":
            self.env.send()
            self.env.cycle()

    def prepare(self, kind):
        getattr(self, "queued_" + kind)()

    def hook(self, kind, moment, action):
        """Run `action` once at the given point of the claim that precedes a call."""
        env, fired = self.env, []

        def once():
            if not fired:
                fired.append(True)
                action()

        if moment == "inside_lock":
            original = files.write_json

            def writing(path, value, **options):
                original(path, value, **options)
                if path.parent == env.paths.claims and kind == "merge" or (
                        kind == "send" and path.name.endswith(".claim.json")):
                    once()

            patcher = mock.patch.object(files, "write_json", writing)
        elif moment == "after_claim":
            target, name = (env.worker, "_reserve") if kind == "merge" else (env.sender, "_claim")
            original = getattr(target, name)

            def claiming(*args):
                result = original(*args)
                once()
                return result

            patcher = mock.patch.object(target, name, claiming)
        else:  # during the call
            if kind == "merge":
                original = env.github.put

                def putting(path, body):
                    once()
                    return original(path, body)

                patcher = mock.patch.object(env.github, "put", putting)
            else:
                original = env.telegram.send_message

                async def sending(*args, **kwargs):
                    once()
                    return await original(*args, **kwargs)

                patcher = mock.patch.object(env.telegram, "send_message", sending)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fired


class Interleaving(Case):
    def b1(self, kind):
        self.prepare(kind)
        claims = lambda: sorted(p.name for folder in (self.env.paths.claims, self.env.paths.receipts)
                                for p in folder.glob("*claim*.json" if folder == self.env.paths.receipts else "*.json"))
        before = claims()
        self.stop()
        self.drive(kind)
        self.env.worker = self.env.new_worker()
        self.drive(kind)
        self.assertEqual(self.calls(kind), 0)
        self.assertEqual(claims(), before)

    def test_b1_send(self):
        self.b1("send")

    def test_b1_merge(self):
        self.b1("merge")

    def test_b2_send_permit_waiting(self):
        env = self.env
        self.queued_send()
        env.cycle()
        permit = env.outbox()[0]
        self.stop()
        env.sender.close()
        env.sender = env.new_sender()
        env.send()
        self.assertEqual(self.calls("send"), 0)
        self.assertEqual(env.receipt(permit["id"])["code"], "stopped")

    def test_b2_merge_checked_not_claimed(self):
        env = self.env
        self.queued_merge()
        original = env.worker._pull_facts
        stopped = []

        def reading(pr):
            result = original(pr)
            if env.view(101)["state"] == "merge_queued" or stopped == []:
                if env.worker.store.ticket(101)["state"] == "merge_queued":
                    stopped.append(self.stop())
            return result

        env.worker._pull_facts = reading
        env.cycle(3)
        self.assertTrue(stopped)
        self.assertEqual(self.calls("merge"), 0)

    def b3(self, kind):
        env = self.env
        self.prepare(kind)
        env.admin.lock_timeout = 2.0
        results = []
        thread = threading.Thread(target=lambda: results.append(self.stop()))

        def revoke_while_locked():
            thread.start()
            time.sleep(0.3)

        fired = self.hook(kind, "inside_lock", revoke_while_locked)
        # The outward call is slow, so the claim is still unfinished when the revocation gets the lock.
        self.hook(kind, "during_call", lambda: thread.join(5))
        self.drive(kind)
        self.assertTrue(fired)
        thread.join(5)
        self.assertEqual(results[0]["revocation"], "confirmed")
        self.assertEqual([i["ticket"] for i in results[0]["inflight"]], [101])
        self.drive(kind)
        self.assertEqual(self.calls(kind), 1)

    def test_b3_send(self):
        self.b3("send")

    def test_b3_merge(self):
        self.b3("merge")

    def b4(self, kind, moment="after_claim"):
        self.prepare(kind)
        results = []
        fired = self.hook(kind, moment, lambda: results.append(self.stop()))
        self.drive(kind)
        self.assertTrue(fired)
        self.assertEqual([i["ticket"] for i in results[0]["inflight"]], [101])
        self.assertEqual(self.calls(kind), 1)
        self.env.worker = self.env.new_worker()
        self.drive(kind)
        self.assertEqual(self.calls(kind), 1)

    def test_b4_send(self):
        self.b4("send")

    def test_b4_merge(self):
        self.b4("merge")

    def test_b5_send(self):
        self.b4("send", "during_call")

    def test_b5_merge(self):
        self.b4("merge", "during_call")

    def b4_marker(self, kind):
        """A block marker left after the check under the lock still stops the call."""
        self.prepare(kind)
        results = []

        def stop_while_busy():
            with gate.lock(self.env.paths):
                results.append(self.stop())

        self.hook(kind, "after_claim", stop_while_busy)
        self.drive(kind)
        self.assertEqual(results[0]["revocation"], "pending")
        self.assertEqual(self.calls(kind), 0)

    def test_b4_send_pending_marker(self):
        self.b4_marker("send")

    def test_b4_merge_pending_marker(self):
        self.b4_marker("merge")


class Stopping(Case):
    def test_tc55_busy_lock_leaves_a_marker_that_blocks_and_applies_once(self):
        env = self.env
        self.queued_send()
        env.cycle()
        before = env.paths.ledger.read_bytes()
        with gate.lock(env.paths):
            first = self.stop()
            second = env.admin.command(env.body("set_policy", payload=dict(key="enabled", value=False)), ACTOR)[1]
            self.assertEqual((first["revocation"], second["revocation"]), ("pending", "pending"))
            self.assertEqual(env.paths.ledger.read_bytes(), before)
            self.assertEqual(len(list(env.paths.pending.iterdir())), 2)
            status, result = env.admin.command(env.body("resume", revision=env.overview()["policy"]["revision"]),
                                               ACTOR)
            self.assertIn(status, (409, 503), result)
        env.send()
        self.assertEqual(env.telegram.sent, [])
        self.assertTrue(env.admin.settle())
        ledger = gate.read_ledger(env.paths)
        self.assertEqual((ledger["stop"], ledger["disable"]), (1, 1))
        self.assertEqual(list(env.paths.pending.iterdir()), [])
        env.cycle(2)
        self.assertEqual(env.telegram.sent, [])
        self.assertFalse(env.overview()["policy"]["enabled"])

    def test_tc55_crash_between_ledger_write_and_marker_removal(self):
        env = self.env
        with gate.lock(env.paths):
            self.stop()
        with mock.patch("pathlib.Path.unlink", side_effect=OSError("crash")):
            self.assertFalse(env.admin.settle())
        self.assertEqual(gate.read_ledger(env.paths)["stop"], 1)
        self.assertTrue(env.admin.settle())
        self.assertEqual(gate.read_ledger(env.paths)["stop"], 1)

    def test_tc55_unwritable_marker_is_reported_as_not_revoked(self):
        env = self.env
        original = files.write_json

        def failing(path, value, **options):
            if path.parent == env.paths.pending:
                raise OSError("disk full")
            return original(path, value, **options)

        with gate.lock(env.paths), mock.patch.object(files, "write_json", failing):
            status, result = env.admin.command(env.body("emergency_stop"), ACTOR)
        self.assertEqual((status, result), (503, dict(error="revoke_failed")))

    def test_tc55_stop_works_with_stale_view_and_dead_worker(self):
        env = self.env
        env.clock.advance(1000)
        self.assertTrue(env.admin.overview()["stale"])
        self.assertEqual(self.stop()["revocation"], "confirmed")
        self.assertEqual(gate.read_ledger(env.paths)["stop"], 1)

    def test_tc56_resume_does_not_revive_revoked_authority(self):
        env = self.env
        env.switch("auto_merge")
        env.new_ticket(101)
        env.approve_patch(101)
        env.create_pr(101)
        env.command("emergency_stop")
        env.github.ci(env.view(101)["pr"][0]["number"])
        env.command("resume")
        env.cycle(3)
        self.assertEqual(env.state(101), "merge_wait", env.view(101))
        self.assertEqual(env.github.writes("/merge"), [])
        self.assertTrue(env.overview()["policy"]["auto_merge"])

    def test_tc56_newer_stop_wins_over_an_accepted_resume(self):
        env = self.env
        env.command("emergency_stop")
        env.command("resume", tick=False)
        self.stop()
        env.cycle()
        self.assertTrue(env.overview()["policy"]["stopped"])

    def test_tc57_turning_off_auto_merge_keeps_manual_approvals(self):
        env = self.env
        env.switch("auto_merge")
        env.new_ticket(101)
        env.approve_patch(101)
        env.create_pr(101)
        env.command("set_policy", payload=dict(key="auto_merge", value=False), tick=False)
        env.github.ci(env.view(101)["pr"][0]["number"])
        env.cycle(3)
        self.assertEqual((env.state(101), env.github.writes("/merge")), ("merge_wait", []))
        env.command("merge", 101, env.merge_payload(101))
        self.assertEqual(len(env.github.writes("/merge")), 1)

    def test_tc57_turning_off_auto_send_keeps_a_manual_send(self):
        env = self.env
        env.switch("auto_send")
        self.queued_send()
        env.command("set_policy", payload=dict(key="auto_send", value=False))
        env.send()
        self.assertEqual(len(env.telegram.sent), 1)

    def test_tc57_disable_then_enable_runs_nothing_old(self):
        env = self.env
        self.queued_send()
        env.cycle()
        env.command("set_policy", payload=dict(key="enabled", value=False))
        env.command("set_policy", payload=dict(key="enabled", value=True))
        env.send()
        env.cycle(3)
        env.send()
        self.assertEqual(env.telegram.sent, [])
        self.assertEqual(env.state(101), "reply_wait")

    def test_tc59_stale_revision_refuses_grants_but_not_narrowing(self):
        env = self.env
        env.to_merge_wait(101)
        old = env.body("merge", 101, env.merge_payload(101))
        stop = env.body("stop_ticket", 101)
        env.describe(101)
        status, result = env.admin.command(old, ACTOR)
        self.assertEqual((status, result["error"]), (409, "revision_changed"))
        status, result = env.admin.command(stop, ACTOR)
        self.assertEqual(status, 202, result)
        env.cycle()
        self.assertTrue(env.view(101)["paused"])
        self.assertEqual(env.view(101)["actions"], ["resume_ticket"])
        self.assertEqual(env.github.writes("/merge"), [])

    def test_tc59_stale_heartbeat_locks_everything_but_stop(self):
        env = self.env
        env.to_merge_wait(101)
        body = env.body("merge", 101, env.merge_payload(101))
        env.clock.advance(200)
        status, result = env.admin.command(body, ACTOR)
        self.assertEqual((status, result["error"]), (409, "stale"))
        self.assertEqual(self.stop()["revocation"], "confirmed")

    def test_tc60_audit_covers_changes_and_cannot_be_edited(self):
        env = self.env
        env.to_reply_wait(101)
        env.command("approve_patch", 101, dict(report_revision="0" * 64, patch_sha="0" * 64, main="0" * 40),
                    revision=0, expect=409)
        env.command("skip", 101, dict(note="ghp_" + "A1b2" * 9))
        db = sqlite3.connect(env.paths.db / "delivery.sqlite3")
        actions = {row[0] for row in db.execute("SELECT action FROM audit")}
        for action in ("set_policy", "admit", "approve_patch", "create_pr", "merge", "merged", "skip"):
            self.assertIn(action, actions)
        text = json.dumps(db.execute("SELECT * FROM audit").fetchall())
        self.assertNotIn("ghp_", text)
        self.assertNotIn(env.telegram.messages[-1005964032909, 1010].raw_text, text)
        for statement in ("UPDATE audit SET actor='x'", "DELETE FROM audit"):
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute(statement)
        db.close()

    def test_tc62_crash_after_reserving_never_calls_again(self):
        env = self.env
        self.queued_merge()
        with mock.patch.object(env.worker, "_call", side_effect=SystemExit("crash")):
            with self.assertRaises(SystemExit):
                env.cycle()
        env.worker = env.new_worker()
        env.cycle(3)
        self.assertEqual(env.github.writes("/merge"), [])
        self.assertEqual(env.state(101), "merge_unknown", env.view(101))

    def test_tc62_only_one_worker_and_unknown_database_version_stops(self):
        env = self.env
        with gate.file_lock(env.paths.db / "lock"):
            self.assertFalse(env.new_worker().tick())
        db = sqlite3.connect(env.paths.db / "delivery.sqlite3")
        db.execute("PRAGMA user_version=99")
        db.close()
        with self.assertRaises(RuntimeError):
            env.worker.tick()

    def test_tc63_broken_github_keeps_views_fresh(self):
        env = self.env
        env.to_merge_wait(101)
        env.github.fail("GET", ".", status=502, times=1000)
        env.clock.advance(60)
        env.cycle(2)
        self.assertEqual(env.overview()["heartbeat_at"], int(env.clock()))
        self.assertEqual(env.state(101), "merge_wait")

    def test_tc63_thousand_stray_permits_do_not_stop_the_sender(self):
        env = self.env
        for index in range(1000):
            (env.paths.outbox / f"{index:032x}.json").write_bytes(b"{")
        self.queued_send()
        env.cycle()
        env.send()
        self.assertEqual(len(env.telegram.sent), 1)

    def test_tc65_disabled_then_database_removed_never_resends(self):
        env = self.env
        self.queued_send()
        env.cycle()
        env.send()
        env.cycle()
        env.command("set_policy", payload=dict(key="enabled", value=False))
        for path in env.paths.db.glob("delivery.sqlite3*"):
            path.unlink()
        env.clock.advance(1000)
        env.cycle()
        env.command("set_policy", payload=dict(key="enabled", value=True))
        env.cycle(3)
        env.send()
        self.assertEqual(len(env.telegram.sent), 1)


if __name__ == "__main__":
    unittest.main()
