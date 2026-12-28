"""Admin provenance, approval gates and Telegram isolation in Microbig delivery."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import uuid

from tests.delivery_support import GEN, Install
from tg_triage import delivery_flow as flow, manual_tickets as manual
from tg_triage.delivery_store import Store
from tg_triage.delivery_worker import issue_digest


class ManualDelivery(unittest.TestCase):
    def setUp(self):
        self.env = Install()
        self.addCleanup(self.env.close)
        self.db = self.env.listener.connection
        self.db.execute("CREATE TABLE IF NOT EXISTS admin_tickets(request_id, payload, number, issue_id, "
                        "created_at, status, revision)")
        self.env.enable()

    def source(self, number=101, status="confirm"):
        data = dict(title="Nút tìm kiếm", details="Bị che trên điện thoại", project_id=str(flow.RID),
                    generation=GEN, status=status, kind="bug", request_id=str(uuid.uuid4()))
        ticket = manual.issue_for(data)
        issue = self.env.github.add_issue(number, ticket.title, ticket.body, labels=ticket.labels)
        row = manual.source(data, number, issue["id"], self.env.clock.iso(), status)
        issue.update(html_url=row["url"], repository_url=manual.API)
        self.db.execute("INSERT INTO admin_tickets(request_id,payload,number,issue_id,created_at,status,revision)"
                        " VALUES(?,?,?,?,?,?,?)", (row["request_id"], json.dumps(data), number, row["issue_id"],
                                                  row["created_at"], status, row["revision"]))
        self.db.commit()
        self.env.report(number, message=row["request_id"])
        return issue

    def test_approved_patch_to_verified_deployment_without_any_telegram_activity(self):
        env = self.env
        env.switch("auto_send")
        env.switch("ops_alert")
        issue = self.source()
        digest = issue_digest(issue)
        issue["body"] += "\n\n<!-- gd2-native-result:start -->\nResult\n<!-- gd2-native-result:end -->"
        self.assertEqual(issue_digest(issue), digest)
        env.cycle(2)
        self.assertEqual(env.state(101), "patch_pending")
        self.assertEqual(env.github.writes(), [])
        self.assertEqual(env.view(101)["source"], {"kind": "admin"})
        self.assertFalse(env.view(101)["auto"]["send"])
        env.approve_patch(101)
        self.assertEqual(env.state(101), "pr_pending")
        self.assertIsNone(env.view(101)["draft"])
        self.assertFalse(flow.REPLY_ACTIONS.intersection(env.view(101)["actions"]))
        env.command("skip", 101, {"note": "none"}, expect=409)
        with closing(Store(env.paths.db / "delivery.sqlite3", clock=env.clock)) as store:
            self.assertIsNone(store.ticket(101)["chat_id"])
            self.assertIsNone(store.ticket(101)["message_id"])
            store.alert("held:101", 101, "held")
        env.create_pr(101)
        env.github.ci(env.view(101)["pr"][0]["number"])
        env.cycle()
        self.assertEqual(env.state(101), "merge_wait")
        env.command("merge", 101, env.merge_payload(101))
        self.assertEqual(env.state(101), "deploy_wait")
        env.github.deploy(env.view(101)["pr"][0]["merge_sha"])
        env.cycle(2)
        env.send()
        self.assertEqual(env.state(101), "skipped")
        self.assertEqual(env.view(101)["reason"], "admin_source")
        self.assertEqual(set(env.view(101)["proofs"].values()), {"pass"})
        self.assertIsNone(env.view(101)["receipt"])
        self.assertEqual(list(env.paths.outbox.iterdir()), [])
        self.assertEqual((env.telegram.reads, env.telegram.sent), (0, []))

    def test_only_confirmed_matching_sources_enter_delivery(self):
        self.source(101, "mine")
        self.source(102)["state"] = "closed"
        self.source(103)["body"] = "<!-- admin:fake -->"
        self.source(104)
        self.env.report(104, message=str(uuid.uuid4()))
        self.source(105)
        self.env.gd1_ticket(105)
        self.env.report(105)
        self.source(106)["repository_url"] += "-other"
        self.source(107)["user"]["id"] += 1
        self.source(108)["labels"].append({"name": "source:telegram"})
        self.env.cycle()
        self.assertEqual(self.env.overview()["tickets"], [])
        self.assertEqual(self.env.github.writes(), [])

    def test_invalidated_source_blocks_approval_even_in_same_second(self):
        self.source()
        self.env.cycle()
        self.db.execute("UPDATE admin_tickets SET revision='damaged'")
        self.db.commit()
        self.env.approve_patch(101)
        self.assertEqual(self.env.state(101), "patch_pending")
        self.assertFalse((self.env.paths.inbox / "issue-101.json").exists())
        self.assertEqual(self.env.github.writes(), [])

    def test_edited_issue_blocks_pr_after_approval(self):
        issue = self.source()
        self.env.cycle()
        self.env.approve_patch(101)
        issue["labels"].append({"name": "source:telegram"})
        self.env.create_pr(101)
        self.assertEqual(self.env.state(101), "pr_pending")
        self.assertEqual(self.env.github.writes(), [])


class Migration(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "delivery.sqlite3"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                PRAGMA user_version=1;
                CREATE TABLE policy(id INTEGER PRIMARY KEY, store_id TEXT);
                INSERT INTO policy VALUES(1,'previous');
                CREATE TABLE activations(id INTEGER PRIMARY KEY);
                INSERT INTO activations VALUES(1);
                CREATE TABLE tickets(number INTEGER PRIMARY KEY, activation_id INTEGER REFERENCES activations(id),
                  issue_id INTEGER UNIQUE, chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, topic_id,
                  source_sha, source_code, verify_id, state, paused DEFAULT 0, reason, ticket_digest, report,
                  report_revision, patch_sha, content_changed DEFAULT 0, revision DEFAULT 1, auto_merge_grant,
                  auto_send_grant, created_at, updated_at, UNIQUE(chat_id,message_id));
                INSERT INTO tickets(number,activation_id,issue_id,chat_id,message_id,state,ticket_digest,report,
                    created_at,updated_at) VALUES(101,1,123,-100,44,'replied','digest','{}','before','after');
                CREATE TABLE sends(ticket INTEGER REFERENCES tickets(number));
                INSERT INTO sends VALUES(101);
            """)

    def test_upgrade_preserves_telegram_and_related_records(self):
        with closing(Store(self.path, clock=lambda: 0)) as store:
            self.assertEqual(store.policy()["store_id"], "previous")
            self.assertEqual(store.ticket(101)["message_id"], 44)
            self.assertIsNone(store.ticket(101)["admin_request_id"])
            self.assertEqual(store.one("SELECT ticket FROM sends")["ticket"], 101)
            self.assertEqual(store.all("PRAGMA foreign_key_check"), [])
            self.assertEqual(store.one("PRAGMA user_version")["user_version"], 2)
            with self.assertRaises(sqlite3.IntegrityError):
                store.run("UPDATE tickets SET admin_request_id='conflict'")
            with self.assertRaises(sqlite3.IntegrityError):
                store.run("DELETE FROM tickets")

    def test_bad_reference_rolls_back_entire_upgrade(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("UPDATE sends SET ticket=999;")
        with self.assertRaisesRegex(RuntimeError, "foreign key"):
            Store(self.path, clock=lambda: 0)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT message_id FROM tickets").fetchone(), (44,))
            self.assertNotIn("admin_request_id", [r[1] for r in db.execute("PRAGMA table_info(tickets)")])
            self.assertEqual(db.execute("PRAGMA table_info(tickets_v2)").fetchall(), [])
