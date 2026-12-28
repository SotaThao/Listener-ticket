"""Offline integration of the Listener receipt, native input folder and review worker."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tg_triage import gd2_intake, manual_handoff as handoff, manual_tickets as manual
from tools.microbig_review import review


class ManualReviewTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        db = root / "projects" / manual.GEN / "triage.sqlite3"
        db.parent.mkdir(parents=True)
        self.db = sqlite3.connect(db)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE followup_roots(root_key,chat_id,source_message_id,group_key,case_key,issue_number);
            CREATE TABLE messages(chat_id,message_id,group_key,case_key,issue_number,decision,github_called_at,issue_url,type);
            CREATE TABLE cases(chat_id,case_key,status,issue_number,issue_url);
            CREATE TABLE groups(chat_id,group_key,case_key,issue_number,decision,github_called_at,issue_url,status);
            CREATE TABLE admin_tickets(request_id, payload, number, issue_id, created_at, status, revision);
        """)
        home = root / "gd2"
        project = home / "projects" / str(manual.RID)
        for folder in (home, home / "projects", project, root / "jobs", root / "decisions"):
            folder.mkdir(mode=0o700)
        self.folder = project / manual.GEN / "task" / "ticket-34"
        self.report = root / "issue-34.json"
        self.enterContext(patch.dict(os.environ, TG_GD2_FOLDER_SINCE="1"))
        self.enterContext(patch.object(gd2_intake, "_HOME", home))
        self.enterContext(patch.object(handoff, "ROOT", root))
        self.enterContext(patch.multiple(review, STATE=root, FOLDERS=project / manual.GEN, SOURCE=db))
        self.enterContext(patch.object(review, "token", return_value="test"))
        self.enterContext(patch.object(review, "identity"))
        self.enterContext(patch.object(review, "source_index", return_value=("a"*40, {"src/a.ts": "b"*40})))
        self.enterContext(patch.object(review.microbig_models, "check_by_job"))
        self.route = root / "project-routes.json"
        review.save(self.route, dict(projects=[dict(mode="live", id=manual.RID, repo=manual.REPO,
                    generation=manual.GEN, groups=[manual.GROUP], token="test")]))
        review.save(root / "start.json", dict(repo=manual.RID, generation=manual.GEN, group=manual.GROUP, floor=33))
        self.payload = dict(project_id=str(manual.RID), generation=manual.GEN, status="mine", kind="task",
                            request_id="ab000000-0000-4000-8000-000000000001", title="Tìm kiếm", details="Nút bị che")
        self.row = manual.source(self.payload, 34, 123, "2026-12-28T10:00:00Z", "confirm")
        self.issue = dict(number=34, id=123, title=self.row["title"], state="open", user=dict(id=manual.ACTOR),
                          repository_url=manual.API, html_url=self.row["url"], body=manual.issue_for(self.payload).body,
                          labels=[dict(name="task"), dict(name="triage")])
        self.enterContext(patch.object(review, "get", side_effect=self.github))
        self.set_status("confirm")

    def github(self, path):
        if path == "/issues?state=open&per_page=100":
            return [self.issue] if self.issue["state"] == "open" else []
        if path == "/issues/34/timeline?per_page=100":
            return []
        self.assertEqual(path, "/issues/34")
        return self.issue

    def set_status(self, status):
        revision = manual.revision(self.row, status)
        with self.db:
            self.db.execute("DELETE FROM admin_tickets")
            self.db.execute("INSERT INTO admin_tickets VALUES(?,?,?,?,?,?,?)",
                            (self.row["request_id"], json.dumps(self.payload), 34, 123,
                             self.row["created_at"], status, revision))

    def test_pending_can_only_sync_closure(self):
        self.set_status("mine")
        with self.assertRaises(ValueError):
            handoff.enqueue(review.candidates(33)[0][2])
        with patch.object(review, "gd2_result", side_effect=AssertionError):
            self.assertEqual(review.tick(), "idle")
            self.assertFalse(self.report.exists() or self.folder.exists())
            self.issue.update(state="closed", state_reason="completed")
            (self.report.parent / "closed-sync.json").unlink()
            self.assertEqual(review.tick(), "closed")
            self.assertEqual(review.load(self.report)["message"], self.row["request_id"])

    @unittest.skipUnless(os.name == "posix", "Linux private folder and flock")
    def test_atomic_retry_cannot_replace_results_or_source(self):
        with patch.object(Path, "rename", side_effect=OSError):
            with self.assertRaises(OSError):
                handoff.enqueue(self.row)
        self.assertFalse(self.folder.exists())
        handoff.enqueue(self.row)
        self.assertFalse((self.folder / "context/telegram").exists())
        result = self.folder / "RESULT.md"
        result.write_bytes(b"done")
        handoff.enqueue(self.row)
        self.assertEqual(result.read_bytes(), b"done")
        (self.folder / "context/request.md").write_bytes(b"tampered")
        with self.assertRaises(ValueError):
            handoff.enqueue(self.row)
        with self.assertRaises(ValueError):
            handoff.verify_native(self.folder, self.issue)

    @unittest.skipUnless(os.name == "posix", "Linux private folder and flock")
    def test_native_requires_current_route_confirmed_source_and_matching_open_issue(self):
        handoff.enqueue(self.row)
        handoff.verify_native(self.folder, self.issue)
        for change in (dict(id=999), dict(body="edited"), dict(state="closed"), dict(user=dict(id=9))):
            with self.assertRaises(ValueError):
                handoff.verify_native(self.folder, dict(self.issue, **change))
        self.set_status("mine")
        with self.assertRaises(ValueError):
            handoff.verify_native(self.folder, self.issue)
        self.set_status("confirm")
        review.save(self.route, dict(projects=[]))
        with self.assertRaises(ValueError):
            handoff.verify_native(self.folder, self.issue)

    @unittest.skipUnless(os.name == "posix", "Linux private folder and flock")
    def test_confirmed_requires_gd2_then_separate_owner_approval(self):
        handoff.enqueue(self.row)
        self.assertEqual(review.tick(), "idle")
        self.assertEqual(review.load(self.report)["state"], "waiting-gd2")
        digest = review.ticket_digest(self.issue)
        self.issue["body"] += "\n\n<!-- gd2-native-result:start -->\nGĐ2\n<!-- gd2-native-result:end -->\n"
        self.assertEqual(review.ticket_digest(self.issue), digest)
        review.save(self.folder / "logs/progress.json", dict(issue_number=34, revision=1, status="published"))
        review.save(self.folder / "PLAN.json", dict(status="ready", summary="Kiểm tra", proposed=["Sửa nút"],
                    checks=["Kiểm tra"], questions=[], findings=[dict(path="src/a.ts", observation="Che nút")]))
        self.assertEqual(review.tick(), "awaiting-approval")
        self.assertEqual(review.tick(), "idle")
        self.assertFalse(list((self.report.parent / "jobs").iterdir()))
        revision = hashlib.sha256(self.report.read_bytes()).hexdigest()
        review.save(self.report.parent / "decisions" / f"34-{revision}.json",
                    dict(number=34, revision=revision, action="approve", actor="admin-ui.000000000000", at=123))
        with patch.object(review, "authority", return_value=None):
            self.assertEqual(review.tick(), "executing")
        self.assertEqual(len(list((self.report.parent / "jobs").glob("34-fix-*.json"))), 1)
