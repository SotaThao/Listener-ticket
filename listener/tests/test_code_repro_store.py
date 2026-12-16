"""CAS, crash accounting and no-duplicate checks against real SQLite."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from tg_triage import code_repro_store as jobs
from tg_triage import rules_creation_store as creation
from tg_triage.store import Store
from tests.helpers import NOW


class CodeReproStoreTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'job-test.sqlite3'
        self.store = Store(self.path)
        self.addCleanup(self.store.close)

    def create(self, db, job_id='job', *, batch=None):
        creation.insert_intent(db,intent_id=f'intent:{job_id}',topic_id=f'topic:{job_id}',caller='single',
            source_chat_id=-1,anchor_message_id=1,repo='Owner/Repo',plan={},fingerprint='fp',now=NOW,
            batch_id=batch,batch_ordinal=0 if batch is not None else None)
        jobs.enqueue_create(db,job_id=job_id,intent_id=f'intent:{job_id}',source_refs=[(-1,1)],now=NOW)

    def enqueue_followup(self, db, job_id, message_id, *, now=NOW, repo='owner/repo'):
        jobs.enqueue_followup(db,job_id=job_id,repo=repo,issue_number=7,
                              append_chat_id=-1,append_message_id=message_id,source_refs=[(-1,message_id)],now=now)

    def test_create_and_followup_uniques_and_kind_checks(self):
        with self.store.transaction() as db:
            self.create(db,batch='batch')
            self.enqueue_followup(db,'followup',9)
            with self.assertRaises(sqlite3.IntegrityError):
                jobs.enqueue_create(db,job_id='duplicate',intent_id='intent:job',source_refs=[(-1,1)],now=NOW)
            with self.assertRaises(sqlite3.IntegrityError):
                self.enqueue_followup(db,'same-append',9,repo='different/repo')
            for assignment in ("intent_id=NULL WHERE job_id='job'","append_chat_id=NULL WHERE kind='followup'",
                               "append_message_id=NULL WHERE kind='followup'", "issue_number=NULL WHERE kind='followup'",
                               "intent_id='intent:job' WHERE kind='followup'"):
                with self.subTest(assignment=assignment), self.assertRaises(sqlite3.IntegrityError):
                    db.execute('UPDATE code_repro_jobs SET '+assignment)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("""INSERT INTO code_repro_jobs(job_id,kind,intent_id,batch_id,batch_ordinal,repo,source_refs,created_at)
                    VALUES('same-batch','create','other-intent','batch',0,'owner/repo','[[-1,1]]','now')""")
            for batch,ordinal in ((None,0),('batch',None),('',0),('batch',-1),('batch',.5)):
                with self.subTest(batch=batch,ordinal=ordinal), self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE code_repro_jobs SET batch_id=?,batch_ordinal=? WHERE job_id='job'",(batch,ordinal))

    def test_oldest_eligible_order_and_one_running_job(self):
        with self.store.transaction() as db:
            self.enqueue_followup(db,'later',3,now=NOW+timedelta(seconds=1))
            self.enqueue_followup(db,'b',2)
            self.enqueue_followup(db,'a',1)
            self.assertEqual('a',jobs.claim_next_job(db,worker_epoch='first',now=NOW)['job_id'])
            self.assertIsNone(jobs.claim_next_job(db,worker_epoch='concurrent',now=NOW))
        with self.store.transaction() as db:
            self.assertFalse(jobs.finish_job(db,'a','stale',jobs.TerminalRun('not-written','ok'),now=NOW))
            self.assertTrue(jobs.finish_job(db,'a','first',jobs.TerminalRun('run-a','ok'),now=NOW))
            self.assertEqual('b',jobs.claim_next_job(db,worker_epoch='next',now=NOW)['job_id'])
            self.assertTrue(jobs.finish_job(db,'b','next',jobs.TerminalRun('run-b','ok'),now=NOW))
            self.assertEqual('later',jobs.claim_next_job(db,worker_epoch='next',now=NOW)['job_id'])

    def test_stop_orphan_epoch_and_terminal_crash_are_atomic(self):
        with self.store.transaction() as db:
            self.create(db)
            jobs.claim_next_job(db,worker_epoch='stopping',now=NOW)
        with self.store.transaction() as db:
            self.assertFalse(jobs.stop_job(db,'job','not-owner'))
            self.assertTrue(jobs.stop_job(db,'job','stopping'))
            next_job=jobs.claim_next_job(db,worker_epoch='dead-1',now=NOW)
            self.assertEqual(0,next_job['crash_attempts'])
        with self.store.transaction() as db:
            self.assertIsNone(jobs.recover_orphan(db,'job','stopping',now=NOW))
            self.assertEqual('requeued',jobs.recover_orphan(db,'job','dead-1',now=NOW))
            self.assertIsNone(jobs.recover_orphan(db,'job','dead-1',now=NOW))
            job=jobs.claim_next_job(db,worker_epoch='dead-2',now=NOW)
            self.assertEqual(1,job['crash_attempts'])
        with self.store.transaction() as db:
            db.execute("""CREATE TEMP TRIGGER reject_run BEFORE INSERT ON code_repro_runs
                BEGIN SELECT RAISE(ABORT,'fixture write failure'); END""")
            with self.assertRaisesRegex(sqlite3.IntegrityError,'fixture write failure'):
                jobs.recover_orphan(db,'job','dead-2',now=NOW)
            # Catching the failed insert and committing must not leave the job done.
            self.assertEqual(('running',1),tuple(db.execute('SELECT status,crash_attempts FROM code_repro_jobs').fetchone()))
            db.execute('DROP TRIGGER temp.reject_run')
        with self.store.transaction() as db:
            self.assertEqual('done',jobs.recover_orphan(db,'job','dead-2',now=NOW))
            with closing(sqlite3.connect(self.path)) as other:
                self.assertEqual(('running',1),other.execute('SELECT status,crash_attempts FROM code_repro_jobs').fetchone())
                self.assertIsNone(other.execute('SELECT outcome FROM code_repro_runs').fetchone())
        with self.store.transaction() as db:
            self.assertIsNone(jobs.recover_orphan(db,'job','dead-2',now=NOW))
            self.assertFalse(jobs.finish_job(db,'job','dead-2',jobs.TerminalRun('late','ok'),now=NOW))
            self.assertEqual(('done',2),tuple(db.execute('SELECT status,crash_attempts FROM code_repro_jobs').fetchone()))
            self.assertEqual([('job','dead-2','worker_crash')],[
                tuple(row) for row in db.execute('SELECT job_id,worker_epoch,outcome FROM code_repro_runs')])

    def test_call_metadata_only_is_fenced_by_epoch_and_seq(self):
        with self.store.transaction() as db:
            self.create(db)
            jobs.claim_next_job(db,worker_epoch='epoch',now=NOW)
            meta=dict(seq=0,tool='search_code',outcome='ok',elapsed_ms=1,now=NOW,signature='a'*64)
            self.assertFalse(jobs.record_tool_call(db,'job','stale',**meta))
            self.assertTrue(jobs.record_tool_call(db,'job','epoch',**meta))
            with self.assertRaises(sqlite3.IntegrityError):
                jobs.record_tool_call(db,'job','epoch',**meta)
            with self.assertRaises(ValueError):
                jobs.record_tool_call(db,'job','epoch',**dict(meta,signature='raw result or path'))
            self.assertTrue(jobs.stop_job(db,'job','epoch'))
            jobs.claim_next_job(db,worker_epoch='new-epoch',now=NOW)
            self.assertFalse(jobs.record_tool_call(db,'job','epoch',**meta))
            self.assertTrue(jobs.record_tool_call(db,'job','new-epoch',**meta))
