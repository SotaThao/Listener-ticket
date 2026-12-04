"""Offline fixtures for the intent ledger, without running admission or a worker."""

import sqlite3
import unittest

from tg_triage import code_repro_store as jobs
from tg_triage import rules_creation_store as creation
from tg_triage.rules_pending_store import PARENT_PULL_CLAIM, RulesPendingStore
from tg_triage.store import Store
from tests.helpers import NOW, message


REPO = 'sandbox/triage'
ISSUE_URL = f'https://github.com/{REPO}/issues/42'
DIGEST = '1' * 64


def park_fixture(store, pending, *, mid=20, batched=True, pulled=(), sibling=False):
    """Materialize exactly the persisted state of a committed P on a fake DB."""
    source = message(mid)
    chat = source.chat_id
    topic, batch, intent = f'{chat}:{mid}', f'batch:{chat}:{mid}' if batched else None, f'intent:{mid}'
    store.enqueue(source)
    pending.create(topic,chat,mid)
    for parent in pulled:
        store.enqueue(message(parent))
        pending.add_source(topic,chat,parent)
    plan = {'state':'READY','source_keys':[[chat,mid]],'pulled_keys':[[chat,parent] for parent in pulled]}
    if batch is not None:
        plans = [plan, {'state':'CHAT','source_keys':[]}] if sibling else [plan]
        pending.save_batch(batch,'fingerprint',plans)
    with store.transaction() as db:
        creation.insert_intent(db,intent_id=intent,topic_id=topic,caller='batch' if batched else 'single',
            batch_id=batch,batch_ordinal=0 if batched else None,source_chat_id=chat,
            anchor_message_id=mid,repo=REPO,plan=plan,fingerprint='fingerprint',now=NOW)
        db.execute("UPDATE rules_topics SET phase='CREATE_CLAIMED' WHERE topic_id=?",(topic,))
        db.execute("UPDATE messages SET decision='pending_review' WHERE chat_id=? AND message_id=?",(chat,mid))
        creation.insert_source(db,intent_id=intent,chat_id=chat,message_id=mid,ref=1,role='current',digest=DIGEST,owned=True)
        for ref,parent in enumerate(pulled,2):
            db.execute("UPDATE messages SET decision='chat',reason=? WHERE chat_id=? AND message_id=?",(PARENT_PULL_CLAIM,chat,parent))
            creation.insert_source(db,intent_id=intent,chat_id=chat,message_id=parent,ref=ref,
                                   role='pulled',digest=DIGEST,owned=True)
        jobs.enqueue_create(db,job_id=f'job:{mid}',intent_id=intent,source_refs=[(chat,mid),*((chat,p) for p in pulled)],now=NOW)
        if batch is not None:
            assert pending.transition_group(batch,0,'PLANNED','REPRO',intent_id=intent)
    return source,topic,batch,intent


def posting_fixture(store, pending, owner, *, kind='create'):
    source,topic,batch,intent = owner
    chat,mid = source.chat_id,source.message_id
    now = creation.utc_timestamp(NOW)
    with store.transaction() as db:
        job = jobs.claim_next_job(db,worker_epoch='worker-1',now=NOW)
        assert job['intent_id']==intent
        assert jobs.finish_job(db,job['job_id'],'worker-1',jobs.TerminalRun('fixture-run','ok'),now=NOW)
        case = group = topic if kind=='create' else None
        if case is not None:
            db.execute("""INSERT INTO cases(case_key,chat_id,first_message_id,status,created_at,last_message_at,message_count)
                VALUES(?,?,?,'analyzing',?,?,1)""",(case,chat,mid,now,now))
            db.execute("""INSERT INTO groups(group_key,case_key,chat_id,first_message_id,message_count,status,created_at)
                VALUES(?,?,?,?,1,'planned',?)""",(group,case,chat,mid,now))
            db.execute("UPDATE messages SET case_key=?,group_key=?,decision='in_case' WHERE chat_id=? AND message_id=?",
                       (case,group,chat,mid))
        else:
            db.execute("INSERT INTO rules_notices VALUES(?,1,-99,'escalation','sent',517)",(topic,))
        assert creation.transition_intent(db,intent,'parked','posting',now=NOW,write_kind=kind,case_key=case,group_key=group)
        if batch is not None:
            assert pending.transition_group(batch,0,'REPRO','RESERVED',intent_id=intent)


def finish_intent_fixture(store, pending, owner, state):
    source,topic,batch,intent = owner
    with store.transaction() as db:
        if state in ('issue_proven','done'):
            now = creation.utc_timestamp(NOW)
            db.execute("""UPDATE messages SET decision='issue',github_called_at=?,issue_number=42,issue_url=?
                WHERE case_key=? AND group_key=?""",(now,ISSUE_URL,topic,topic))
            db.execute("UPDATE cases SET status='done',github_called_at=?,issue_number=42,issue_url=? WHERE case_key=?",
                       (now,ISSUE_URL,topic))
            db.execute("UPDATE groups SET status='issue',github_called_at=?,issue_number=42,issue_url=? WHERE group_key=?",
                       (now,ISSUE_URL,topic))
            assert creation.transition_intent(db,intent,'posting','issue_proven',now=NOW,
                issue_receipt={'number':42,'url':ISSUE_URL},body_receipt={'sha':DIGEST,'marker':'fixture-marker','labels':[]})
            if state=='issue_proven':
                return
            db.execute("INSERT INTO rules_notices VALUES(?,1,-99,'other','sent',517)",(topic,))
        if state=='ambiguous':
            assert creation.transition_intent(db,intent,'posting','ambiguous',now=NOW)
            if batch is not None:
                assert pending.transition_group(batch,0,'RESERVED','AMBIGUOUS',intent_id=intent)
            return
        old = 'issue_proven' if state=='done' else 'posting'
        assert creation.transition_intent(db,intent,old,state,now=NOW,notice_receipt={'ops_chat_id':-99,'notice_id':517})
        db.execute("UPDATE rules_topics SET status=?,phase='WAITING' WHERE topic_id=?",
                   ('CLOSED' if state=='done' else 'ESCALATED',topic))
        db.execute('UPDATE rules_creation_sources SET owned=0 WHERE intent_id=?',(intent,))
        if batch is not None:
            assert pending.transition_group(batch,0,'RESERVED','DONE' if state=='done' else 'BLOCKED',intent_id=intent)


class CreationStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(':memory:')
        self.addCleanup(self.store.close)
        self.pending = RulesPendingStore(self.store)

    def insert(self, db, intent, *, topic='topic', batch_id=None, ordinal=None, plan=None):
        creation.insert_intent(db,intent_id=intent,topic_id=topic,caller='fixture',
            source_chat_id=-1,anchor_message_id=1,repo='Owner/Repo',plan={} if plan is None else plan,
            fingerprint='fp',now=NOW,batch_id=batch_id,batch_ordinal=ordinal)

    def test_n1_rejects_half_null_empty_and_non_integer_ordinals(self):
        for batch,ordinal in ((None,0),('batch',None),('',0),('batch',-1),('batch',.5),(b'batch',0)):
            with self.subTest(batch=batch,ordinal=ordinal), self.assertRaises(sqlite3.IntegrityError), self.store.transaction() as db:
                self.insert(db,'bad',batch_id=batch,ordinal=ordinal)
        with self.store.transaction() as db:
            self.insert(db,'unbatched')
            self.insert(db,'batched',topic='other',batch_id='batch',ordinal=0)
        self.assertEqual('owner/repo',creation.active_intent_for_topic(self.store.connection,'topic')['repo'])
        self.assertEqual('batched',creation.intent_for_batch(self.store.connection,'batch',0)['intent_id'])

    def test_unique_topic_batch_and_owned_source(self):
        source,topic,batch,intent = park_fixture(self.store,self.pending)
        with self.store.transaction() as db:
            with self.assertRaises(sqlite3.IntegrityError):
                self.insert(db,'same-topic',topic=topic)
            with self.assertRaises(sqlite3.IntegrityError):
                self.insert(db,'same-batch',batch_id=batch,ordinal=0)
            self.insert(db,'context-only')
            with self.assertRaises(sqlite3.IntegrityError):
                creation.insert_source(db,intent_id='context-only',chat_id=source.chat_id,message_id=source.message_id,
                                       ref=1,role='current',digest=DIGEST,owned=True)
            creation.insert_source(db,intent_id='context-only',chat_id=source.chat_id,message_id=source.message_id,
                                   ref=1,role='context',digest=DIGEST,owned=False)
        self.assertEqual(2,creation.count_active_intents(self.store.connection))
        self.assertEqual(intent,creation.owned_source(self.store.connection,source.chat_id,source.message_id)['intent_id'])

    def test_transition_validation_and_state_write_kind_check(self):
        for old,new in (('parked','done'),('parked','issue_proven'),('posting','done'),('issue_proven','posting'),
                        ('ambiguous','posting'),('escalated','parked'),('done','parked')):
            with self.subTest(old=old,new=new), self.assertRaises(ValueError):
                creation.validate_intent_transition(old,new)
        with self.store.transaction() as db:
            self.insert(db,'owner')
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE rules_creation_intents SET write_kind='create' WHERE intent_id='owner'")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE rules_creation_intents SET state='posting' WHERE intent_id='owner'")
            self.assertTrue(creation.transition_intent(db,'owner','parked','posting',now=NOW,write_kind='create'))
            self.assertFalse(creation.transition_intent(db,'owner','parked','posting',now=NOW,write_kind='create'))

    def test_plan_and_proof_are_bounded_metadata(self):
        for plan in ({'raw_code':'text'},{'proof':{'temp_path':'anything'}},{'path':'/tmp/blob'},
                     {'path':r'C:\Users\fixture\Temp\file'},{'padding':'x'*(creation.MAX_RECORD_BYTES+1)}):
            with self.subTest(keys=list(plan)), self.assertRaises(ValueError), self.store.transaction() as db:
                self.insert(db,'bad',plan=plan)
        self.assertEqual(0,creation.count_active_intents(self.store.connection))

    def test_helpers_require_a_transaction_and_do_not_commit(self):
        with self.assertRaisesRegex(RuntimeError,'caller transaction'):
            self.insert(self.store.connection,'outside')
        with self.assertRaisesRegex(RuntimeError,'test rollback'):
            with self.store.transaction() as db:
                self.insert(db,'rollback')
                jobs.enqueue_create(db,job_id='job',intent_id='rollback',source_refs=[(-1,1)],now=NOW)
                raise RuntimeError('test rollback')
        self.assertEqual(0,creation.count_active_intents(self.store.connection))
        self.assertEqual(0,self.store.connection.execute('SELECT count(*) FROM code_repro_jobs').fetchone()[0])
