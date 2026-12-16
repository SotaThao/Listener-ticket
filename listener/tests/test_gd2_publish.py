"""Offline GĐ2 publishing against a managed GĐ1 creation and a fake REST transport."""
import base64
import copy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from tg_triage import gd2_publish as pub, gd2_worker as w
from tg_triage.config import ConfigError, parse_gd2
from tg_triage.github_issues import GitHubConflict, GitHubIssues
from tests.helpers import config
from tests import test_published_evidence
from tests.test_followup_enrichment import IssueAPI
from tests.test_gd2_worker import ACTION, APPROVAL, PNGS, bug_plan, good_exchange

REPO = "sandbox/triage"
URLS = ["https://github.com/user-attachments/assets/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa" + i for i in "12"]
FILES = [[url, hashlib.sha256(data).hexdigest(), len(data)] for url, data in zip(URLS, PNGS.values())]
TABLE = dict(enabled=True, publish=True, repo=REPO, actor="issue-writer", repo_id=42,
             db_path="worker.db", listener_db_path="listener.db", actions_path="actions.json")


class Contracts(unittest.TestCase):
    def test_strict_settings_and_isolation(self):
        cfg = parse_gd2(TABLE)
        argv = pub.sandbox(cfg, 47)
        self.assertEqual(argv[-9:], ("/node", "/kit/live.mjs", "writer", "upload", "47", REPO, "42", cfg.actor, "{}"))
        for arg in ("--unshare-net", "--clearenv", "--die-with-parent", "/auth/writer.json", "/auth/qa.json",
                    "/run/tg-bug/github.sock", "/opt/agentfleet/gd2/kit"):
            self.assertIn(arg, argv)
        for key in ("repo", "actor", "repo_id"):
            with self.assertRaises(ConfigError):
                parse_gd2({k: v for k, v in TABLE.items() if k != key})
        for field, value in (("publish", 1), ("publish", "true"), ("repo_id", True), ("repo_id", 0),
                             ("repo_id", 2**53), ("repo_id", "42"), ("actor", "foo/bar"), ("actor", "-user"),
                             ("actor", "a"*40), ("repo", "x/.."), ("root", "kit"), ("state_dir", "/etc/../bad")):
            with self.subTest(field=field, value=value), self.assertRaises(ConfigError):
                parse_gd2(dict(TABLE, **{field: value}))
        for base in (config("dry-run"), replace(config("live"), gh_repo="different/repo")):
            with self.assertRaises(ConfigError):
                w.Gd2Worker(replace(base, gd2=cfg), classifier=None)

    def test_compose_replaces_exactly_one_section_and_preserves_surroundings(self):
        prefix, suffix = "text  \r\n\n", "\r\n# human notes\n "
        original = prefix + pub.START + "\nold\n" + pub.END + suffix
        body = pub.compose(original, ACTION, "OBSERVED", URLS)
        self.assertEqual(body.split(pub.START)[0], prefix)
        self.assertEqual(body.split(pub.END)[1], suffix)
        self.assertEqual(pub.compose(body, ACTION, "OBSERVED", URLS), body)
        self.assertIn("Chọn thẻ `t1`", body)
        self.assertIn("OBSERVED", body)
        for wrong in (pub.END, pub.START, pub.END + pub.START, original + pub.START, original * 2):
            with self.assertRaises(ValueError):
                pub.compose(wrong, ACTION, "OBSERVED", URLS)

    def test_upload_protocol_checks_order_and_clears_session(self):
        cfg = parse_gd2(TABLE)
        with patch.object(pub, "session") as session:
            process = session.return_value.__enter__.return_value
            def call(op, **packet):
                if op == "open":
                    return dict(packet, opened=True, title="", body="")
                if op == "attach":
                    frame = base64.b64decode(packet["data"])
                    url, sha, size = FILES[list(PNGS.values()).index(frame)]
                    return dict(request=packet["request"], url=url, digest=sha, size=size)
                if op == "finish":
                    return dict(files=FILES)
                self.fail(op)
            process.call.side_effect = call
            self.assertEqual(pub.upload_pair(cfg, 47, list(PNGS.values()), 123), FILES)
            self.assertEqual([c.args[0] for c in process.call.call_args_list], ["open", "attach", "attach", "finish"])
            session.return_value.__exit__.assert_called_once()

    def test_legacy_schema_upgrade_preserves_pair_and_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.db"
            db = sqlite3.connect(path, isolation_level=None)
            db.execute(w._SCHEMA.replace("'uploaded','published',", "").replace(
                " uploads TEXT, edit_sha TEXT, published_sha TEXT,", ""))
            db.execute(w._CAPTURES)
            db.execute("""INSERT INTO gd2_jobs(repo,issue_number,topic_id,state,result,created_at,updated_at)
                        VALUES(?,47,'topic','captured','pair',1,2)""", (REPO,))
            db.execute("""INSERT INTO gd2_captures(repo,issue_number,job,run,ticket,started_at,outcome)
                        VALUES(?,47,'j','r','{}',2,'stored')""", (REPO,))
            db.close()
            store = w.Gd2Store(path)
            try:
                self.assertEqual(store.get(REPO, 47)["result"], "pair")
                self.assertEqual(store.captures_since(0), 1)
                self.assertEqual(store.open_rows(), [])
                store.advance(REPO, 47, "captured", "uploaded", 3, uploads="pair")
                self.assertEqual(store.open_rows(True)[0]["state"], "uploaded")
            finally:
                store.close()


class Publishing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Exercise real creation receipts, including the trusted final Code Repro Evidence suffix.
        fixture = test_published_evidence.PublishedEvidenceTests()
        cls.addClassCleanup(fixture.doCleanups)
        fixture.setUp()
        cls.fixture = fixture

    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        now = int(time.time())
        policy = dict(approval=APPROVAL, start=now - 60, end=now + 3600, views=[dict(action=ACTION)])
        (directory / "policy").write_text(json.dumps(policy))
        (directory / "actions").write_text(json.dumps([dict(ACTION, path="src/tab.tsx")]))
        self.cfg = parse_gd2(dict(TABLE, policy_path=str(directory / "policy"), actions_path=str(directory / "actions"),
                                  db_path=str(directory / "jobs.db"), max_attempts=2, max_captures_per_hour=1,
                                  listener_db_path=str(self.fixture.root / "fixture.sqlite")))
        self.api = IssueAPI()
        self.api.issue = copy.deepcopy(self.fixture.api.issue)
        self.api.issue["state"] = "open"
        self.api.issue["labels"].append("team-label")
        self.github = GitHubIssues(REPO, "offline", opener=self.api)
        self.constructor = self.enterContext(patch.object(pub, "GitHubIssues", return_value=self.github))
        self.upload = self.enterContext(patch.object(pub, "upload_pair", return_value=copy.deepcopy(FILES)))
        self.enterContext(patch.object(w, "latest_plan", side_effect=lambda conn, topic: bug_plan(topic)))
        self.enterContext(patch.object(w.Gd2Worker, "_plan", return_value=ACTION))
        self.log = []

    def worker(self, publish=True):
        cfg = replace(self.fixture.config, gd2=replace(self.cfg, publish=publish))
        worker = w.Gd2Worker(cfg, classifier=None, exchange=good_exchange(self.log))
        worker.store = w.Gd2Store(self.cfg.db_path)
        self.addCleanup(worker.store.close)
        return worker

    def test_capture_upload_checkpoint_then_body_only_patch_and_verified_readback(self):
        worker = self.worker()
        original = copy.deepcopy(self.api.issue)
        block = self.fixture.managed()[1]["evidence_block"]
        seen = []
        def upload(cfg, number, frames, deadline):
            seen.append(worker.store.get(REPO, number)["state"])
            self.assertEqual(frames, list(PNGS.values()))
            return FILES
        self.upload.side_effect = upload
        def opener(request, timeout):
            if request.method == "PATCH":
                other = w.open_readonly(self.cfg.db_path)
                try:
                    row = other.execute("SELECT * FROM gd2_jobs").fetchone()
                    seen.append(row["state"])
                    self.assertEqual(json.loads(row["uploads"])["files"], FILES)
                    self.assertIsNotNone(row["edit_sha"])
                finally:
                    other.close()
                self.assertEqual(list(json.loads(request.data)), ["body"])
            return self.api(request, timeout)
        self.github.opener = opener
        self.assertEqual(worker.sweep(), {"published": 1})
        self.assertEqual(seen, ["captured", "uploaded"])
        self.assertEqual(worker.sweep(), {"published": 1})
        self.assertEqual([r[0] for r in self.api.requests], ["GET", "GET", "PATCH", "GET"])
        body = self.api.issue["body"]
        self.assertEqual(self.api.issue, dict(original, body=body))
        self.assertTrue(body.endswith("\n\n" + block))
        self.assertEqual(body.split(pub.START)[0], original["body"].removesuffix(block))
        self.assertIn(f"![Trước]({URLS[0]})\n\n![Sau]({URLS[1]})", body)
        self.assertIn("NOT_OBSERVED", body)
        self.assertEqual(pub.compose(body, ACTION, "NOT_OBSERVED", URLS, block), body)
        self.assertEqual(self.log.count(("gd2play", "capture")), 1)
        self.upload.assert_called_once()

    def test_disabled_never_contacts_editor_or_github_and_can_resume(self):
        worker = self.worker(False)
        self.assertEqual(worker.sweep(), {"captured": 1})
        self.assertEqual(worker.sweep(), {"captured": 1})
        self.constructor.assert_not_called()
        self.upload.assert_not_called()
        self.assertEqual(self.worker().sweep(), {"published": 1})
        self.assertEqual(self.log.count(("gd2play", "capture")), 1)

    def test_operator_recapture_replaces_only_the_previously_verified_section(self):
        worker = self.worker()
        self.assertEqual(worker.sweep(), {"published": 1})
        previous = self.api.issue["body"]
        worker.store.reset(REPO, 47, time.time())
        worker.cfg = replace(worker.cfg, max_captures_per_hour=2)
        replacement = URLS[0].replace("aaaa", "bbbb")
        self.upload.return_value[0][0] = replacement
        self.assertEqual(worker.sweep(), {"published": 1})
        self.assertEqual(self.api.issue["body"], previous.replace(URLS[0], replacement))
        self.assertEqual(self.api.patches, 2)

    def test_preflight_conflict_counts_attempt_restart_never_uploads_again(self):
        worker = self.worker()
        with patch.object(self.github, "refresh_issue", side_effect=GitHubConflict("changed")):
            self.assertEqual(worker.sweep(), {"uploaded": 1})
        row = worker.store.get(REPO, 47)
        self.assertEqual((row["attempts"], row["reason"], row["edit_sha"]), (1, "GitHubConflict", None))
        worker.store.close()
        self.assertEqual(self.worker(False).sweep(), {"uploaded": 1})
        self.assertEqual(self.worker().sweep(), {"published": 1})
        self.upload.assert_called_once()
        self.assertEqual(self.api.patches, 1)

    def test_lost_patch_response_reconciles_by_get_only(self):
        self.api.patch_unknown = True
        worker = self.worker()
        self.assertEqual(worker.sweep(), {"uploaded": 1})
        self.assertEqual(self.worker().sweep(), {"published": 1})
        self.assertEqual([r[0] for r in self.api.requests], ["GET", "GET", "PATCH", "GET"])
        self.upload.assert_called_once()

    def test_wrong_readback_fails_without_repeating_patch(self):
        def opener(request, timeout):
            if request.method == "GET" and self.api.patches:
                self.api.issue["body"] += "manual edit"
            return self.api(request, timeout)
        self.github.opener = opener
        worker = self.worker()
        self.assertEqual(worker.sweep(), {"uploaded": 1})
        self.assertEqual(worker.store.get(REPO, 47)["attempts"], 1)
        self.assertEqual(worker.sweep(), {"failed": 1})
        self.assertEqual(self.api.patches, 1)
        self.upload.assert_called_once()

    def test_untrusted_upload_receipts_fail_before_edit(self):
        worker = self.worker()
        self.upload.return_value[0][1] = "0"*64
        self.assertEqual(worker.sweep(), {"captured": 1})
        self.assertIsNone(worker.store.get(REPO, 47)["uploads"])
        self.upload.return_value = copy.deepcopy(FILES)
        self.upload.return_value[1][2] += 1
        self.assertEqual(worker.sweep(), {"failed": 1})
        self.assertEqual(self.api.requests, [])
        self.assertEqual(self.log.count(("gd2play", "capture")), 1)

    def test_manual_edit_or_closed_issue_is_preserved(self):
        worker = self.worker()
        original = self.api.issue["body"]
        self.api.issue["body"] = original.replace("\n", "\nmanual\n", 1)
        self.assertEqual(worker.sweep(), {"uploaded": 1})
        self.api.issue.update(body=original, state="closed")
        self.assertEqual(worker.sweep(), {"failed": 1})
        self.assertEqual(self.api.patches, 0)
        self.upload.assert_called_once()

    def test_invalid_asset_origin_or_duplicate_cannot_reach_github(self):
        worker = self.worker()
        self.upload.return_value[0][0] = URLS[1]
        self.assertEqual(worker.sweep(), {"captured": 1})
        self.upload.return_value[0][0] = URLS[0].replace("github.com", "example.invalid")
        self.assertEqual(worker.sweep(), {"failed": 1})
        self.assertEqual(self.api.requests, [])

    def test_preflight_rechecks_sha_between_initial_get_and_patch(self):
        worker = self.worker()
        def opener(request, timeout):
            if len(self.api.requests) == 1:
                self.api.issue["body"] = self.api.issue["body"].replace("\n", "\nnew\n", 1)
            return self.api(request, timeout)
        self.github.opener = opener
        self.assertEqual(worker.sweep(), {"uploaded": 1})
        self.assertEqual(worker.store.get(REPO, 47)["reason"], "GitHubConflict")
        self.assertEqual(self.api.patches, 0)
        self.upload.assert_called_once()
