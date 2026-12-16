"""Offline fixtures for the intent ledger, without running admission or a worker."""

import sqlite3
import unittest

from tg_triage import code_repro_store as jobs
from tg_triage import rules_creation_store as creation
from tg_triage.rules_pending_store import (PARENT_PULL_CLAIM, RulesHalt, RulesPendingStore,
                                           check_connection_before_recovery)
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


def creation_row(connection, intent):
    cursor = connection.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute('SELECT * FROM rules_creation_intents WHERE intent_id=?',(intent,)).fetchone()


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

    def posting_create(self):
        owner = park_fixture(self.store,self.pending)
        posting_fixture(self.store,self.pending,owner)
        return owner

    def intent_row(self, intent):
        return creation_row(self.store.connection,intent)

    def assert_switch_refused(self, intent, reason):
        with self.store.transaction() as db, self.assertRaisesRegex(creation.EscalationRefused,reason):
            creation.switch_posting_to_escalation(db,intent)
        row = self.intent_row(intent)
        self.assertEqual(('posting','create'),(row['state'],row['write_kind']))

    def test_switch_posting_to_escalation_then_escalated(self):
        source,topic,batch,intent = self.posting_create()
        for status in ('uploaded','prewrite_error'):
            call = self.store.reserve_attachment_call(topic,source.message_id,f'{status}.png',10,
                                                      chat_id=source.chat_id)
            self.assertIsNotNone(call)
            self.store.finish_attachment(call,status)
        with self.store.transaction() as db:
            self.assertTrue(creation.switch_posting_to_escalation(db,intent))
            self.assertFalse(creation.switch_posting_to_escalation(db,intent))
            notice = self.pending._reserve_notice_sql(topic,-99,'escalation',once=True)
        row = self.intent_row(intent)
        self.assertEqual(('posting','escalation'),(row['state'],row['write_kind']))
        self.assertIsNotNone(notice)
        self.assertIsNone(self.pending.reserve_notice(topic,-99,'other'))
        self.assertTrue(self.pending.finish_notice(topic,notice,517))
        check_connection_before_recovery(self.store.connection)
        with self.store.transaction() as db:
            self.assertTrue(creation.transition_intent(db,intent,'posting','escalated',now=NOW,
                                                       notice_receipt={'ops_chat_id':-99,'notice_id':517}))
        row = self.intent_row(intent)
        self.assertEqual(('escalated','escalation'),(row['state'],row['write_kind']))
        self.assertIsNotNone(row['finished_at'])

    def test_switch_rejects_other_states_and_kinds(self):
        source,topic,batch,intent = park_fixture(self.store,self.pending)
        with self.store.transaction() as db:
            self.assertFalse(creation.switch_posting_to_escalation(db,intent))
            self.assertFalse(creation.switch_posting_to_escalation(db,'missing'))
        row = self.intent_row(intent)
        self.assertEqual(('parked',None),(row['state'],row['write_kind']))
        posting_fixture(self.store,self.pending,(source,topic,batch,intent),kind='escalation')
        with self.store.transaction() as db:
            self.assertFalse(creation.switch_posting_to_escalation(db,intent))
        self.assertEqual('escalation',self.intent_row(intent)['write_kind'])
        finish_intent_fixture(self.store,self.pending,(source,topic,batch,intent),'escalated')
        with self.store.transaction() as db:
            self.assertFalse(creation.switch_posting_to_escalation(db,intent))

    def test_switch_rejects_issue_proven_intent(self):
        owner = self.posting_create()
        finish_intent_fixture(self.store,self.pending,owner,'issue_proven')
        with self.store.transaction() as db:
            self.assertFalse(creation.switch_posting_to_escalation(db,owner[3]))
        self.assertEqual('create',self.intent_row(owner[3])['write_kind'])

    def test_switch_rejects_after_rest_reservation(self):
        source,topic,batch,intent = self.posting_create()
        self.assertTrue(self.store.reserve_github_call(source,10))
        self.assert_switch_refused(intent,'reserved')

    def test_switch_rejects_rest_reserved_only_on_current_source(self):
        source,topic,_,intent = self.posting_create()
        with self.store.transaction() as db:
            db.execute("""UPDATE messages SET case_key=NULL,group_key=NULL
                WHERE chat_id=? AND message_id=?""", (source.chat_id,source.message_id))
        self.assertTrue(self.store.reserve_github_call(source,10))
        self.assertIsNotNone(self.store.get(source.chat_id,source.message_id)['github_called_at'])
        self.assertIsNone(self.store.get_case(topic)['github_called_at'])
        self.assertIsNone(self.store.get_group(topic)['github_called_at'])
        self.assert_switch_refused(intent,'reserved')

    def test_switch_rejects_each_reservation_or_issue_marker(self):
        for name,sql in (
            ('group',"UPDATE groups SET github_called_at='2026-12-04T00:00:00+00:00'"),
            ('group-issue',"UPDATE groups SET issue_number=42"),
            ('group-url',"UPDATE groups SET issue_url='https://example.test/1'"),
            ('case',"UPDATE cases SET issue_number=42"),
            ('case-reservation',"UPDATE cases SET github_called_at='2026-12-04T00:00:00+00:00'"),
            ('message',"UPDATE messages SET issue_url='https://example.test/1' WHERE case_key IS NOT NULL"),
            ('receipt','UPDATE rules_creation_intents SET issue_receipt=\'{"number":42}\'')):
            with self.subTest(marker=name):
                store = Store(':memory:')
                self.addCleanup(store.close)
                pending = RulesPendingStore(store)
                source,topic,batch,intent = park_fixture(store,pending)
                posting_fixture(store,pending,(source,topic,batch,intent))
                with store.transaction() as db:
                    db.execute(sql)
                with store.transaction() as db, self.assertRaisesRegex(creation.EscalationRefused,'reserved'):
                    creation.switch_posting_to_escalation(db,intent)
                self.assertEqual('create',creation_row(store.connection,intent)['write_kind'])

    def test_switch_rejects_unproven_upload_statuses(self):
        source,topic,batch,intent = self.posting_create()
        call = self.store.reserve_attachment_call(topic,source.message_id,'a.png',10,chat_id=source.chat_id)
        self.assertIsNotNone(call)
        for status in ('uploading','ambiguous','error','unknown'):
            with self.subTest(status=status):
                self.store.finish_attachment(call,status)
                with self.assertRaises(RulesHalt):
                    check_connection_before_recovery(self.store.connection)
                self.assert_switch_refused(intent,'upload')

    def test_switch_rejects_null_upload_status(self):
        source,topic,_,intent = self.posting_create()
        call = self.store.reserve_attachment_call(topic,source.message_id,'a.png',10,chat_id=source.chat_id)
        self.assertIsNotNone(call)
        self.store.finish_attachment(call,'uploaded')
        check_connection_before_recovery(self.store.connection)

        # Use SQLite's own NULL-on-read for the real row without relaxing status's NOT NULL constraint.
        def mask_status(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and (table,column) == ('attachments','status'):
                return sqlite3.SQLITE_IGNORE
            return sqlite3.SQLITE_OK

        db = self.store.connection
        db.set_authorizer(mask_status)
        try:
            self.assertIsNone(db.execute('SELECT status FROM attachments WHERE id=?',(call,)).fetchone()[0])
            with self.assertRaises(RulesHalt):
                check_connection_before_recovery(db)
            self.assert_switch_refused(intent,'upload')
        finally:
            db.set_authorizer(None)

    def test_switch_rejects_upload_keyed_only_by_group(self):
        source,topic,_,intent = self.posting_create()
        group = f'{topic}:group'
        with self.store.transaction() as db:
            db.execute('UPDATE groups SET group_key=? WHERE group_key=?',(group,topic))
            db.execute('UPDATE messages SET group_key=? WHERE chat_id=? AND message_id=?',
                       (group,source.chat_id,source.message_id))
            db.execute('UPDATE rules_creation_intents SET group_key=? WHERE intent_id=?',(group,intent))
        check_connection_before_recovery(self.store.connection)
        # Legacy group-keyed reservations may not carry a chat ID for a source join.
        call = self.store.reserve_attachment_call(group,source.message_id,'a.png',10)
        self.assertIsNotNone(call)
        self.assert_switch_refused(intent,'upload')

    def test_switch_rejects_upload_linked_only_by_current_source(self):
        source,_,_,intent = self.posting_create()
        call = self.store.reserve_attachment_call('other-key',source.message_id,'a.png',10,chat_id=source.chat_id)
        self.assertIsNotNone(call)
        self.assert_switch_refused(intent,'upload')

    def test_switch_rejects_incomplete_uploaded_case_receipt(self):
        source,topic,_,intent = self.posting_create()
        for name,mid in (('',source.message_id),('a.png',source.message_id+1)):
            with self.subTest(name=name,mid=mid):
                call = self.store.reserve_attachment_call(topic,mid,name,10,chat_id=source.chat_id)
                self.assertIsNotNone(call)
                self.store.finish_attachment(call,'uploaded')
                with self.assertRaises(RulesHalt):
                    check_connection_before_recovery(self.store.connection)
                self.assert_switch_refused(intent,'upload')
            self.store.finish_attachment(call,'prewrite_error')

    def test_switch_rejects_null_intent_assignment_keys(self):
        _,topic,_,intent = self.posting_create()
        for case,group in ((None,topic),(topic,None),(None,None)):
            with self.subTest(case=case,group=group):
                with self.store.transaction() as db:
                    db.execute('UPDATE rules_creation_intents SET case_key=?,group_key=? WHERE intent_id=?',
                               (case,group,intent))
                self.assert_switch_refused(intent,'case_key or group_key')

    def test_switch_allows_settled_uploads_and_other_cases_uploads(self):
        source,topic,batch,intent = self.posting_create()
        other = self.store.reserve_attachment_call('other-case',source.message_id,'b.png',10,
                                                   chat_id=source.chat_id-1)
        call = self.store.reserve_attachment_call(topic,source.message_id,'a.png',10,chat_id=source.chat_id)
        self.store.finish_attachment(call,'prewrite_error')
        with self.store.transaction() as db:
            self.assertTrue(creation.switch_posting_to_escalation(db,intent))
        self.assertIsNotNone(other)
        self.assertEqual('escalation',self.intent_row(intent)['write_kind'])

    def test_switch_requires_transaction_and_does_not_commit(self):
        source,topic,batch,intent = self.posting_create()
        with self.assertRaisesRegex(RuntimeError,'caller transaction'):
            creation.switch_posting_to_escalation(self.store.connection,intent)
        with self.assertRaisesRegex(RuntimeError,'test rollback'):
            with self.store.transaction() as db:
                self.assertTrue(creation.switch_posting_to_escalation(db,intent))
                raise RuntimeError('test rollback')
        self.assertEqual(('posting','create'),(self.intent_row(intent)['state'],self.intent_row(intent)['write_kind']))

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
