"""Prove followup eligibility and at-most-once comment publication offline."""

from dataclasses import replace
from datetime import timedelta
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from tg_triage import code_repro_store as jobs, evidence_format, rules_creation_store as creation
from tg_triage.code_repro_comments import CommentWorker
from tg_triage.github_issues import GitHubError, GitHubNotSent
from tg_triage.models import Decision
from tg_triage.rules_pending_store import RulesPendingStore
from tg_triage.store import Store
from tests.helpers import NOW, config, message


REPO = 'PersonalProjectJob/telegram-agent'
OPS_CHAT_ID = -1009876543210


class EvidenceCommentTests(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(folder / 'repro.db', clock=lambda: self.now)
        self.addCleanup(self.store.close)
        self.github = Mock(repo=REPO)
        self.github.authenticated_comment_author.return_value = 'fixture-bot'
        self.github.private_creation_destination_verified.return_value = True
        base = config(mode='live')
        self.settings = replace(base, gh_repo=REPO, code_repro=replace(base.code_repro, enabled=True,
                               board=replace(base.code_repro.board, enabled=True)))
        self.worker = CommentWorker(self.store, self.github, self.settings)

    def queue(self, job_id, number, source):
        msg = message(source, text='Receipt printed twice')
        self.store.enqueue(msg)
        with self.store.transaction() as db:
            jobs.enqueue_followup(db, job_id=job_id, repo=REPO, issue_number=number,
                                  append_chat_id=msg.chat_id, append_message_id=source,
                                  source_refs=[(msg.chat_id, source)], now=self.now)

    def analyzed(self, job_id, *, contents='```\nint FixtureReceipt() {}\n```'):
        result = dict(contract=evidence_format.CONTRACT, platform='be', searched_scope='modules',
                      conclusion='matched', confidence='high', cause=contents)
        delta = dict(previous_conclusion='matched', previous_confidence='high', removed=[],
                     added=[dict(target='be', path='Receipt.cs', line=1, symbol='FixtureReceipt')])
        body = '## Evidence\n\n' + contents + '\n\n' + evidence_format.update_marker(job_id)
        with self.store.transaction() as db:
            self.assertEqual(jobs.claim_next_job(db, worker_epoch='epoch', now=self.now)['job_id'], job_id)
            self.assertTrue(jobs.finish_job(db, job_id, 'epoch', jobs.TerminalRun(
                'run-' + job_id, 'ok', result=result, evidence=body, delta=delta), now=self.now))
        return body

    def outcome(self, job_id):
        row = self.store.connection.execute("""SELECT r.published_at,c.status,c.comment_id
            FROM code_repro_runs r LEFT JOIN code_repro_comment_ops c USING (job_id) WHERE r.job_id=?""",
            (job_id,)).fetchone()
        return tuple(row)

    def test_comment_waits_for_exact_board_receipt_and_publishes_once(self):
        self.queue('first', 23, 1)
        self.analyzed('first')
        with self.store.transaction() as db:
            db.execute("""INSERT INTO code_repro_board_ops (job_id,kind,repo,issue_number,stage,status,
                board_snapshot,created_at) VALUES ('first','promote',?,23,'set','reserved','{}',?)""",
                (REPO, creation.utc_timestamp(NOW)))
        self.assertFalse(self.worker.tick())
        self.github.add_comment.assert_not_called()
        with self.store.transaction() as db:
            db.execute("UPDATE code_repro_board_ops SET status='done',receipt=?",
                       (json.dumps({'outcome': 'updated', 'write_ack': True}),))

        def add(number, body, *, evidence):
            self.assertEqual(number, 23)
            self.assertTrue(evidence)
            self.assertIn('Todo.', body)
            self.assertIn('Có thêm vị trí đã xác minh trên code.', body)
            for source in ('FixtureReceipt', 'Receipt.cs', '```'):
                self.assertNotIn(source, body)
            receipt = self.store.connection.execute(
                "SELECT body_sha FROM code_repro_comment_ops WHERE job_id='first' AND status='reserved'").fetchone()
            self.assertEqual(receipt[0], hashlib.sha256(body.encode('utf-8')).hexdigest())
            self.github.get_comment.return_value = dict(id=98, body=body, user={'login': 'Fixture-Bot'},
                                                       issue_url=f'https://api.github.com/repos/{REPO}/issues/23')
            return 98

        self.github.add_comment.side_effect = add
        self.assertTrue(self.worker.tick())
        self.assertFalse(self.worker.tick())
        self.github.add_comment.assert_called_once()
        self.assertEqual(self.outcome('first'), (creation.utc_timestamp(NOW), 'done', 98))

    def test_verified_rename_checks_receipt_against_live_destination_only(self):
        moved = "new-owner/moved"
        route = dict(ledger=REPO, choice=dict(repo=moved))
        self.worker = CommentWorker(self.store, self.github, replace(self.settings, main_project=route))
        for job, number, repo, status in (("moved", 71, moved, "done"), ("stale", 72, REPO, "ambiguous")):
            self.queue(job, number, number)
            self.analyzed(job)

            def comment(target, body, *, evidence):
                self.github.get_comment.return_value = dict(id=99, body=body, user={"login": "fixture-bot"},
                    issue_url=f"https://api.github.com/repos/{repo}/issues/{target}")
                return 99
            self.github.add_comment.side_effect = comment
            self.assertTrue(self.worker.tick())
            self.assertEqual(self.outcome(job)[1], status)

    def test_board_confirmation_is_optional_under_the_comment_byte_cap(self):
        job_id = 'bounded'
        self.queue(job_id, 23, 1)
        self.analyzed(job_id)
        row = dict(self.worker._next_publication())
        marker = evidence_format.update_marker(job_id)
        body = self.worker._body(row, marker)
        row.update(board_status='done', board_receipt=json.dumps(dict(outcome='updated', write_ack=True)))
        self.assertIn('Todo.', self.worker._body(row, marker))
        limited = replace(self.settings, code_repro=replace(self.settings.code_repro,
                                                           evidence_max_bytes=len(body.encode('utf-8'))))
        self.assertEqual(CommentWorker(self.store, self.github, limited)._body(row, marker), body)

    def test_ambiguous_comment_recovers_by_marker_without_repeating_post(self):
        self.queue('first', 23, 1)
        self.analyzed('first')
        self.github.add_comment.side_effect = GitHubError('fixture connection dropped')
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.outcome('first'), (None, 'ambiguous', None))
        self.queue('later', 23, 2)
        self.queue('other', 24, 3)
        self.assertEqual(jobs.next_eligible_job(self.store.connection)[0], 'other')
        self.now += timedelta(minutes=1)
        body = self.github.add_comment.call_args.args[1]
        expected = {'id': 77, 'author': 'fixture-bot', 'body': body}
        self.github.list_comments.return_value = [expected, dict(expected, id=78, author='other')]
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.outcome('first'), (None, 'ambiguous', None))
        self.now += timedelta(minutes=1)
        self.github.list_comments.return_value = [expected]
        # A new supervisor must still reconcile by GET only.
        self.assertTrue(CommentWorker(self.store, self.github, self.settings).tick())
        self.assertEqual(self.outcome('first'), (creation.utc_timestamp(self.now), 'done', 77))
        self.assertEqual(jobs.next_eligible_job(self.store.connection)[0], 'later')
        self.github.add_comment.assert_called_once()

    def test_reserved_historical_comment_is_read_back_without_rewriting(self):
        job_id = 'historical'
        self.queue(job_id, 23, 1)
        old_body = self.analyzed(job_id)
        with self.store.transaction() as db:
            db.execute("""INSERT INTO code_repro_comment_ops
                (job_id,repo,issue_number,author,marker,body_sha,status,reserved_at)
                VALUES (?,?,23,'fixture-bot',?,?,'reserved',?)""",
                (job_id, REPO, evidence_format.update_marker(job_id),
                 hashlib.sha256(old_body.encode('utf-8')).hexdigest(), creation.utc_timestamp(NOW)))
        self.github.list_comments.return_value = [dict(id=78, author='fixture-bot', body=old_body)]
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.outcome(job_id), (creation.utc_timestamp(NOW), 'done', 78))
        self.github.add_comment.assert_not_called()

    def test_proven_rejection_and_secret_refusal_never_publish(self):
        self.queue('a-rejected', 23, 1)
        self.analyzed('a-rejected')
        self.github.add_comment.side_effect = GitHubNotSent('fixture 422')
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.outcome('a-rejected'), (None, 'failed', None))
        self.queue('b-unsafe', 23, 2)
        self.analyzed('b-unsafe', contents='ghp_' + 'X' * 36)
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.outcome('b-unsafe'), (None, 'failed', None))
        self.github.add_comment.assert_called_once()

    def test_stop_during_audience_check_prevents_new_reservation(self):
        self.queue('stopping', 23, 1)
        self.analyzed('stopping')
        stopped = False

        def shutting_down():
            nonlocal stopped
            stopped = True
            return True

        self.github.private_creation_destination_verified.side_effect = shutting_down
        worker = CommentWorker(self.store, self.github, self.settings, stopped=lambda: stopped)
        self.assertTrue(worker.tick())
        self.assertEqual(self.outcome('stopping'), (None, None, None))
        self.github.add_comment.assert_not_called()

    def test_append_only_enqueues_against_published_create_and_proven_notice(self):
        pending = RulesPendingStore(self.store)
        initial = message(40)
        self.store.enqueue(initial)
        with self.store.transaction() as db:
            creation.insert_intent(db, intent_id='parent', topic_id='parent-topic', caller='single',
                                   source_chat_id=initial.chat_id, anchor_message_id=40, repo=REPO, plan={},
                                   fingerprint='fixture', now=NOW)
            jobs.enqueue_create(db, job_id='creation', intent_id='parent',
                                source_refs=[(initial.chat_id, 40)], now=NOW)
            jobs.claim_next_job(db, worker_epoch='parent-epoch', now=NOW)
            jobs.finish_job(db, 'creation', 'parent-epoch', jobs.TerminalRun('parent-run', 'router_failure'), now=NOW)
            creation.transition_intent(db, 'parent', 'parked', 'posting', now=NOW, write_kind='create')
            creation.transition_intent(db, 'parent', 'posting', 'issue_proven', now=NOW,
                                       issue_receipt={'number': 23, 'url': f'https://github.com/{REPO}/issues/23'})
            creation.transition_intent(db, 'parent', 'issue_proven', 'done', now=NOW)
            db.execute('UPDATE code_repro_runs SET issue_number=23,published_at=?', (creation.utc_timestamp(NOW),))
        self.store.connection.set_authorizer(lambda action, _first, second, *_: sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION and str(second).startswith('json') else sqlite3.SQLITE_OK)
        for number, notice in ((41, None), (42, 401)):
            msg = message(number)
            self.store.enqueue(msg)
            topic = f'{msg.chat_id}:{number}'
            pending.create(topic, msg.chat_id, number)
            self.assertTrue(pending.reserve_comment(msg.chat_id, number, REPO, 23, topic))
            self.assertTrue(pending.finish_comment(msg.chat_id, number, 60 + number))
            self.store.finish(msg, Decision('followup', 'rule', issue_number=23,
                                            issue_url=f'https://github.com/{REPO}/issues/23'))
            if notice is not None:
                sequence = pending.reserve_notice(topic, OPS_CHAT_ID, 'other')
                self.assertTrue(pending.finish_notice(topic, sequence, notice))
            pending.finish_append(msg.chat_id, number, topic, repro_sources=((msg.chat_id, number),),
                                  ops_chat_id=OPS_CHAT_ID)
        self.assertEqual([tuple(row) for row in self.store.connection.execute(
            "SELECT kind,issue_number,append_message_id FROM code_repro_jobs WHERE kind='followup'")],
            [('followup', 23, 42)])
