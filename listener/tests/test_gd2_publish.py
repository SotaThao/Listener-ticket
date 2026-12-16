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
from unittest.mock import Mock, patch

import tg_triage
from tg_triage import bug_actor, followups, gd2_publish as pub, gd2_worker as w
from tg_triage.config import ConfigError, parse_gd2
from tg_triage.gd2_section import split_section
from tg_triage.evidence_format import BODY_MAX_CHARS
from tg_triage.github_issues import GitHubConflict, GitHubError, GitHubIssues
from tg_triage.issue_format import Issue
from tg_triage.pipeline import Pipeline
from tests.helpers import config, message
from tests import test_published_evidence
from tests.test_followup_enrichment import IssueAPI, projection
from tests.test_gd2_worker import ACTION, APPROVAL, PNGS, bug_plan, good_exchange

REPO = "sandbox/triage"
URLS = ["https://github.com/user-attachments/assets/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa" + i for i in "12"]
FILES = [[url, hashlib.sha256(data).hexdigest(), len(data)] for url, data in zip(URLS, PNGS.values())]
TABLE = dict(enabled=True, publish=True, repo=REPO, actor="issue-writer", repo_id=42,
             db_path="worker.db", listener_db_path="listener.db", actions_path="actions.json")


class Contracts(unittest.TestCase):
    def test_both_browsers_and_the_transient_unit_require_private_bwrap(self):
        from tg_triage import editor_unit
        from tg_triage.editor_supervisor import SupervisedEditor
        argv = pub.sandbox(parse_gd2(TABLE), 47)
        self.assertEqual(argv[:3], ("/opt/agentfleet/gd2/bin/bwrap", "--cap-drop", "ALL"))
        self.assertEqual(argv[3:7], ("--unshare-user", "--disable-userns", "--uid", "994"))
        with patch.object(bug_actor.subprocess, "run", return_value=Mock(stdout=b"{}")) as launch:
            bug_actor.browser({"deadline": 100}, {})
            self.assertEqual(tuple(launch.call_args.args[0][:3]), argv[:3])
            self.assertEqual(launch.call_args.args[0][3:7], ["--unshare-user", "--disable-userns", "--uid", "966"])
        wrong = ("/usr/bin/bwrap", *argv[1:])
        with patch.object(editor_unit, "sys") as python, patch.dict(editor_unit.os.environ, INVOCATION_ID=""):
            python.flags.isolated = python.flags.dont_write_bytecode = True
            self.assertEqual(editor_unit.run(wrong), 2)
            self.assertEqual(editor_unit.run(argv), 3)  # passed executable check, stopped before identity
        host = Mock(_owner="o", _active=(None, dict(owner="o", invocation=None, reader=True)))
        host._sandbox.return_value = wrong
        with self.assertRaises(pub.e.Hold):
            SupervisedEditor._start(host, Mock())
        host.units.launch.assert_not_called()
        host._sandbox.return_value = argv
        host.units.launch.side_effect = OSError("simulated stop")
        with self.assertRaisesRegex(OSError, "simulated stop"):
            SupervisedEditor._start(host, Mock())

    def test_strict_settings_and_isolation(self):
        cfg = parse_gd2(TABLE)
        argv = pub.sandbox(cfg, 47)
        self.assertEqual(argv[-9:], ("/node", "/kit/live.mjs", "writer", "gd2", "47", REPO, "42", cfg.actor, "{}"))
        for arg in ("--unshare-net", "--clearenv", "--die-with-parent", "/auth/writer.json", "/auth/qa.json",
                    "/run/tg-gd2/github.sock", "/opt/agentfleet/gd2/kit"):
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

    def test_split_undoes_only_the_inserted_separator(self):
        for ending in ("", "  \r\n\n", "\n\n\n"):
            for evidence in (None, "Evidence\n<!-- tg-evidence:test -->"):
                draft = "text" + ending + ("\n\n" + evidence if evidence else "")
                self.assertEqual(split_section(draft), (draft, None, None))
                body = pub.compose(draft, ACTION, "OBSERVED", URLS, evidence)
                stripped, section, position = split_section(body)
                self.assertEqual(stripped, draft)
                self.assertEqual(body[position:position + len(section)], section)
                self.assertTrue(section.startswith(pub.START) and section.endswith(pub.END))

    def test_listener_without_evidence_checks_markers_final_size_and_full_readback(self):
        api = IssueAPI()
        marker = "<!-- tg:-1:42 -->"
        original = marker + "\noriginal  \r\n"
        published = pub.compose(original, ACTION, "OBSERVED", URLS)
        api.issue = dict(number=47, html_url=f"https://github.com/{REPO}/issues/47",
                         title="old", body=published, labels=["bug"])
        draft = Issue("new", marker + "\nnew", ("bug",))
        github = GitHubIssues(REPO, "offline", opener=api)

        def refresh(issue=draft):
            return github.refresh_issue(47, pub.digest(original), "old", marker, issue, expected_labels=["bug"])

        for bad in (published + pub.START, published + pub.END, published.replace(pub.END, "")):
            api.issue["body"] = bad
            with self.assertRaises(GitHubConflict):
                refresh()
        api.issue["body"] = published
        with self.assertRaises(GitHubConflict):
            refresh(replace(draft, body=marker.ljust(BODY_MAX_CHARS)))
        self.assertEqual(api.patches, 0)

        def lost_section(request, timeout):
            if request.method == "GET" and api.patches:
                api.issue["body"] = draft.body
            return api(request, timeout)

        github.opener = lost_section
        with self.assertRaisesRegex(GitHubError, "readback"):
            refresh()
        self.assertEqual(json.loads(api.requests[-2][2])["body"], pub.compose(draft.body, ACTION, "OBSERVED", URLS))

    def test_upload_protocol_checks_order_and_clears_session(self):
        cfg = parse_gd2(TABLE)
        with patch.object(pub, "session") as session:
            process = session.return_value.__enter__.return_value
            def call(op, **packet):
                if op == "open":
                    self.assertEqual((packet["kind"], packet["mode"]), ("gd2", "attach"))
                    return dict(current=dict(node="I_123456789", number=47, title="Test", state="open",
                                             labels=["bug"], body="test", version=pub.digest("test")))
                if op == "attach":
                    frame = base64.b64decode(packet["data"])
                    url, sha, size = FILES[list(PNGS.values()).index(frame)]
                    return dict(request=packet["request"], url=url, digest=sha, size=size)
                if op == "finish":
                    return dict(files=FILES)
                self.fail(op)
            process.call.side_effect = call
            self.assertEqual(pub.upload_pair(cfg, 47, list(PNGS.values()), int(time.time()) + 300, check=lambda: True,
                             marker="test", preflight=lambda r: self.assertEqual(r["body"], "test"),
                             checkpoint=lambda files, request: None), FILES)
            self.assertEqual([c.args[0] for c in process.call.call_args_list], ["open", "attach", "attach", "finish"])
            session.return_value.__exit__.assert_called_once()

    def test_editor_binds_version_rechecks_and_never_uses_listener_token(self):
        cfg = parse_gd2(TABLE)
        marker = "<!-- tg:-1:42 -->"
        original = marker + "\noriginal"
        prior = dict(node="I_123456789", number=47, state="open", title="Test", labels=["bug"],
                     body=original, version=pub.digest(original))
        issue = Issue("Test", original + "\nAdded", ("bug",))
        final = dict(prior, body=issue.body, version=pub.digest(issue.body))
        end = time.time() + 180
        with patch.object(pub, "session") as session:
            process = session.return_value.__enter__.return_value
            def call(op, **packet):
                if op == "open":
                    self.assertEqual((packet["kind"], packet["actor"], packet["files"]), ("gd2", cfg.actor, FILES))
                    return dict(current=prior)
                if op == "fill":
                    return dict(digest=pub.digest(packet["body"]))
                self.assertEqual(op, "press")
                return dict(current=final)
            process.call.side_effect = call
            browser = pub.BrowserIssues(cfg)
            self.assertEqual(browser.read(47, end, FILES), prior)
            self.assertEqual(browser.save(47, prior, marker, issue, None, end, FILES, lambda: True), 47)
            for stale in (dict(prior, node="I_000000000"), dict(prior, body=original + " ")):
                with self.assertRaises(GitHubConflict):
                    browser.save(47, stale, marker, issue, None, end, FILES, lambda: True)
            with self.assertRaises(pub.GitHubNotSent):
                browser.save(47, prior, marker, issue, None, end, FILES, lambda: False)
            self.assertEqual(sum(c.args == ("press",) for c in process.call.call_args_list), 1)

    def test_legacy_schema_upgrade_preserves_pair_and_history(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.db"
            db = sqlite3.connect(path, isolation_level=None)
            db.execute(w._SCHEMA.replace("'uploaded','published',", "").replace(
                " uploads TEXT, edit_sha TEXT, published_sha TEXT, section_sha TEXT,", ""))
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

    def test_upgrade_keeps_legacy_body_receipt_without_inventing_a_section_digest(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = directory / "published.db"
        db = sqlite3.connect(path, isolation_level=None)
        db.execute(w._SCHEMA.replace(" section_sha TEXT,", ""))
        db.execute("""INSERT INTO gd2_jobs(repo,issue_number,topic_id,state,published_sha,created_at,updated_at)
                      VALUES(?,47,'topic','published','old',1,2)""", (REPO,))
        db.close()
        store = w.Gd2Store(path)
        self.addCleanup(store.close)
        store.reset(REPO, 47, 3)
        row = store.get(REPO, 47)
        self.assertEqual((row["published_sha"], row["section_sha"]), ("old", None))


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
        policy = dict(approval=APPROVAL, start=1, end=now + 3600, max_jobs=2, views=[dict(action=ACTION)])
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
        self.enterContext(patch.object(self.github, "authenticated_comment_author", return_value=TABLE["actor"]))
        self.enterContext(patch.object(self.github, "private_creation_destination_verified", return_value=True))
        # Reuse the legacy issue fixture as a reference model for GĐ1 interleaving only.
        def save(number, prior, marker, issue, proof, deadline, files, check):
            self.assertTrue(check())
            return self.github.refresh_issue(number, pub.digest(prior["body"]), prior["title"], marker, issue,
                expected_labels=issue.labels, expected_evidence=proof, body_only=True)
        browser = Mock()
        browser.read.side_effect = lambda n, *_: self.github._issue_request(n)[0]
        browser.save.side_effect = save
        self.constructor = self.enterContext(patch.object(pub, "BrowserIssues", return_value=browser))
        self.upload = self.enterContext(patch.object(pub, "upload_pair", return_value=copy.deepcopy(FILES)))
        self.enterContext(patch.object(w, "latest_plan", side_effect=lambda conn, topic: bug_plan(topic)))
        self.enterContext(patch.object(w.Gd2Worker, "_plan", return_value=dict(
            ACTION, source_path="src/tab.tsx", binding_digest=bug_plan(self.fixture.topic)["binding_digest"])))
        self.log = []

    def worker(self, publish=True, **kwargs):
        cfg = replace(self.fixture.config, gd2=replace(self.cfg, publish=publish))
        kwargs.setdefault("exchange", good_exchange(self.log))
        worker = w.Gd2Worker(cfg, classifier=None, **kwargs)
        worker.store = w.Gd2Store(self.cfg.db_path)
        self.addCleanup(worker.store.close)
        return worker

    def test_capture_upload_checkpoint_then_body_only_patch_and_verified_readback(self):
        worker = self.worker()
        original = copy.deepcopy(self.api.issue)
        block = self.fixture.managed()[1]["evidence_block"]
        seen = []
        def upload(cfg, number, frames, deadline, *, check, **kwargs):
            self.assertTrue(check())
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

    def test_interrupted_attachment_checkpoint_cannot_be_replayed(self):
        worker = self.worker()
        def lost(*args, **kwargs):
            kwargs["checkpoint"]([], "a"*32)
            kwargs["checkpoint"](FILES[:1], None)
            kwargs["checkpoint"](FILES[:1], "b"*32)
            raise TimeoutError()
        self.upload.side_effect = lost
        self.assertEqual(worker.sweep(), {"captured": 1})
        self.assertEqual(self.worker().sweep(), {"failed": 1})
        row = worker.store.get(REPO, 47)
        self.assertEqual(json.loads(row["uploads"])["files"], FILES[:1])
        self.assertEqual(row["reason"], "UploadUncertain")
        self.upload.assert_called_once()
        self.assertEqual(self.api.requests, [])

    def test_confirmed_pair_survives_restart_before_transition(self):
        worker = self.worker()
        def lost(*args, **kwargs):
            kwargs["checkpoint"](FILES, None)
            raise TimeoutError()
        self.upload.side_effect = lost
        self.assertEqual(worker.sweep(), {"captured": 1})
        self.assertEqual(self.worker().sweep(), {"published": 1})
        self.upload.assert_called_once()

    def test_disabled_never_contacts_editor_or_github_and_can_resume(self):
        worker = self.worker(False)
        self.assertEqual(worker.sweep(), {"captured": 1})
        self.assertEqual(worker.sweep(), {"captured": 1})
        self.constructor.assert_not_called()
        self.upload.assert_not_called()
        self.assertEqual(self.worker().sweep(), {"published": 1})
        self.assertEqual(self.log.count(("gd2play", "capture")), 1)

    def test_delayed_upload_and_retry_use_fresh_reads_of_the_original_claim(self):
        now = int(time.time())
        policy = json.loads(Path(self.cfg.policy_path).read_text())
        directory = Path(self.cfg.db_path).parent
        for name in ("claims", "receipts"):
            (directory / name).mkdir()
        vault = Mock(regular=Path.read_bytes, POLICIES=[None])
        vault.export.return_value = PNGS
        self.enterContext(patch.object(tg_triage, "bug_vault", vault, create=True))
        self.enterContext(patch.object(bug_actor, "DATA", directory))
        self.enterContext(patch.object(bug_actor, "sync"))
        self.enterContext(patch.object(bug_actor.time, "time", lambda: now))
        reads = []

        def exchange(service, packet):
            if service == "gd2play":
                pair = good_exchange(self.log)("gd2store", packet)
                bug_actor.handle("gd2store", 966, dict(op="put", ticket=packet["ticket"], capture=pair), policy)
                return dict(status="CAPTURED", files=pair["files"])
            reads.append(packet)
            # Real actor deadline, policy, claim and receipt checks. Only the POSIX vault is fake.
            return bug_actor.handle(service, 994, packet, policy)

        worker = self.worker(False, clock=lambda: now, exchange=exchange)
        self.assertEqual(worker.sweep(), {"captured": 1})
        capture = reads[0]["ticket"]
        now += 300
        with self.assertRaises(ValueError):
            bug_actor.handle("gd2store", 994, reads[0], policy)
        self.upload.side_effect = [TimeoutError(), FILES]
        worker = self.worker(clock=lambda: now, exchange=exchange)
        self.assertEqual(worker.sweep(), {"captured": 1})
        self.assertEqual(reads[1]["ticket"], dict(capture, deadline=now + bug_actor.UPLOAD_READ_SECONDS))
        overlong = dict(reads[1], ticket=dict(reads[1]["ticket"], deadline=now + 240))
        with self.assertRaises(ValueError):
            bug_actor.handle("gd2store", 994, overlong, policy)
        now = policy["end"] - 5
        self.assertEqual(worker.sweep(), {"published": 1})
        self.assertEqual(reads[2]["ticket"], dict(capture, deadline=policy["end"]))
        self.assertEqual(len(reads), 3)
        self.assertEqual(worker.store.captures_since(0), 1)
        self.assertEqual(len(list((directory / "claims").iterdir())), 1)
        self.assertEqual(worker.store.stored_ticket(worker.store.get(REPO, 47)), capture)
        for changed in (dict(reads[2], capture_sha="0" * 64),
                        dict(reads[2], ticket=dict(reads[2]["ticket"], job="1" * 64)),
                        dict(reads[2], ticket=dict(reads[2]["ticket"], kind="issue"))):
            with self.assertRaises(ValueError):
                bug_actor.handle("gd2store", 994, changed, policy)
        claim, = (directory / "claims").iterdir()
        claim.write_bytes(b"0" * 64)
        with self.assertRaises(ValueError):
            bug_actor.handle("gd2store", 994, reads[2], policy)
        self.assertEqual(vault.export.call_count, 3)

    def test_two_listener_refreshes_then_recapture_and_external_edit(self):
        # Isolate the writable Listener fixture from the rest of this class.
        fixture = test_published_evidence.PublishedEvidenceTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.cfg = replace(self.cfg, listener_db_path=str(fixture.root / "fixture.sqlite"))
        # Exercise the default followup path with a sent same-chat confirmation.
        sender = Mock(side_effect=[500, 501, 502, 503])
        pipeline = Pipeline(config("live"), fixture.store, Mock(), self.github, notice_sender=sender)
        followups.send_reserved(fixture.store, sender, fixture.source.chat_id, 42, "issue", "Ticket #47")
        worker = self.worker()
        self.assertEqual(worker.sweep(), {"published": 1})
        original, section, _ = split_section(self.api.issue["body"])
        self.assertEqual(pub.digest(original), fixture.managed()[1]["body_sha"])
        self.assertEqual(worker.store.get(REPO, 47)["section_sha"], pub.digest(section))

        def refresh(mid):
            root, snapshot = fixture.managed()
            reply = message(mid, text=f"Lỗi vẫn còn trên web app {mid}", sender_id=12, reply_to_id=42)
            fixture.store.enqueue(reply)
            fixture.store.enqueue_followup(reply, root)
            job, = fixture.store.pending_followups()
            payload = dict(number=47, analysis=projection(key_message_ids=[42, mid]), reply_id=mid,
                           expected_sha=snapshot["body_sha"], expected_title=snapshot["title"],
                           expected_labels=snapshot["owned_labels"], materialized=False)
            fixture.store.save_followup_plan(job, {"action": "update"}, [("refresh", payload)])
            followups.sweep(pipeline)
            op, = fixture.store.followup_operations(job)
            self.assertEqual(sender.call_args.args[1], mid)
            return op, sender.call_args.args[2]

        for mid in (43, 44):
            op, result = refresh(mid)
            self.assertEqual(op["status"], "done", result)
            self.assertNotIn("có chỉnh sửa ngoài", result)
            draft = json.loads(op["payload"])["body"]
            snapshot = fixture.managed()[1]
            self.assertEqual(snapshot["body_sha"], pub.digest(draft))
            self.assertNotEqual(draft, original)
            self.assertEqual(split_section(self.api.issue["body"])[:2], (draft, section))
            self.assertTrue(self.api.issue["body"].endswith(section + "\n\n" + snapshot["evidence_block"]))
            self.assertEqual([r[0] for r in self.api.requests[-3:]], ["GET", "PATCH", "GET"])

        before = self.api.issue["body"]
        worker.store.reset(REPO, 47, time.time())
        worker.cfg = replace(worker.cfg, max_captures_per_hour=2)
        replacement = URLS[0].replace("aaaa", "bbbb")
        self.upload.return_value[0][0] = replacement
        self.assertEqual(worker.sweep(), {"published": 1})
        self.assertEqual(self.api.issue["body"], before.replace(URLS[0], replacement))
        self.api.issue["body"] = self.api.issue["body"].replace("\n", "\nhuman edit\n", 1)
        op, result = refresh(45)
        self.assertEqual(op["status"], "conflict")
        self.assertIn("có chỉnh sửa ngoài", result)
        self.assertEqual(self.api.patches, 4)

    def test_recapture_refuses_modified_or_missing_section(self):
        worker = self.worker()
        self.assertEqual(worker.sweep(), {"published": 1})
        body = self.api.issue["body"]
        worker.store.reset(REPO, 47, time.time())
        worker.cfg = replace(worker.cfg, max_captures_per_hour=2)
        self.api.issue["body"] = body.replace(URLS[0], "manual")
        self.assertEqual(worker.sweep(), {"uploaded": 1})
        self.assertEqual(worker.store.get(REPO, 47)["reason"], "GitHubConflict")
        self.api.issue["body"] = split_section(body)[0]
        self.assertEqual(worker.sweep(), {"failed": 1})
        self.assertEqual(self.api.patches, 1)

    def test_operator_recapture_replaces_only_the_previously_verified_section(self):
        worker = self.worker()
        self.assertEqual(worker.sweep(), {"published": 1})
        self.api.issue["body"] = self.api.issue["body"].replace(pub.START, "human note  \r\n" + pub.START)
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

    def test_lowercase_creation_matches_canonical_browser_repo_only(self):
        row = dict(repo="Sandbox/Triage", topic_id=self.fixture.topic, issue_number=47)
        conn = self.fixture.store.connection
        snapshot, marker, proof = pub._managed(conn, row)
        self.assertEqual(snapshot["repo"], REPO)
        self.assertEqual(proof.source_marker, marker)
        for change in (dict(repo="Sandbox/Other"), dict(repo="Other/Triage"), dict(issue_number=48)):
            with self.assertRaises((ValueError, pub.e.Hold)):
                pub._managed(conn, dict(row, **change))

    def test_conflict_after_final_check_reconciles_read_only(self):
        worker = self.worker()
        human = self.api.issue["body"] + " human"
        def reject(*args):
            self.api.issue["body"] = human
            raise pub.e.Hold()  # The browser rejected the stale revision during Save.
        browser = self.constructor.return_value
        browser.save.side_effect = reject
        self.assertEqual(worker.sweep(), {"uploaded": 1})
        self.assertIsNotNone(worker.store.get(REPO, 47)["edit_sha"])
        self.assertEqual(self.worker().sweep(), {"failed": 1})
        browser.save.assert_called_once()
        self.assertEqual(self.api.issue["body"], human)
        self.upload.assert_called_once()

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
