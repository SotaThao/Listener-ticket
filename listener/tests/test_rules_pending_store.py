import json
import tempfile
import sqlite3
import unittest
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from tg_triage import rules_creation_store as creation
from tg_triage.rules_pending_store import (PARENT_PULL_CLAIM, RulesHalt, RulesPendingStore, check_before_recovery,
                                           local_binding_blockers, _check_deferred_receipts)
from tg_triage.decision_rules import Decision, Field
from tg_triage.store import Store
from tg_triage.telegram_io import enqueue_event
from tests.helpers import NOW, message
from tests.test_rules_creation_store import REPO, finish_intent_fixture, park_fixture, posting_fixture


class RulesPendingStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'db.sqlite3'
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.open()

    def open(self):
        self.store = Store(self.path, clock=lambda: self.now)
        self.pending = RulesPendingStore(self.store)
        self.addCleanup(lambda: self.store.close())

    def test_attempts_survive_restart_and_stop_after_three_retries(self):
        p = self.pending
        self.assertTrue(p.create('a', -1, 12))
        self.assertEqual(p.reserve_attempt('a', 3), 1)
        self.store.close()
        self.open(); p = self.pending
        for attempt in (2,3,4):
            self.assertEqual(p.reserve_attempt('a', 3), attempt)
            self.assertTrue(p.finish_attempt('a', attempt))
        self.assertIsNone(p.reserve_attempt('a', 3))
        seq = p.reserve_notice('a', -3, 'escalation')
        self.assertEqual(seq, 1)
        self.assertTrue(p.finish_notice('a', seq, None))
        self.assertIsNone(p.reserve_notice('a', -3, 'escalation'))

    def test_reply_requires_sent_question_and_open_unexpired_topic(self):
        p = self.pending; p.create('a', -1, 12)
        seq = p.reserve_notice('a', -3, 'question', ('object',))
        self.assertIsNone(p.bind_reply(-3, 55, 42, 7))
        self.assertTrue(p.finish_notice('a', seq, 55))
        self.assertEqual(p.bind_reply(-3, 55, 42, 7), ('a', 2))
        self.assertIsNone(p.bind_reply(-4, 55, 42, 7))
        self.assertIsNone(p.reserve_notice('a', -3, 'question', ('object',)))
        self.now += timedelta(days=7)
        self.assertIsNone(p.bind_reply(-3, 55, 42, 7))

    def test_success_ends_failure_streak_for_future_reply(self):
        p = self.pending; p.create('a', -1, 12)
        self.assertEqual(p.reserve_attempt('a',3), 1)
        p.finish_attempt('a',1)
        self.assertEqual(p.reserve_attempt('a',3), 2)
        p.finish_attempt('a',2,success=True)
        self.assertEqual(p.reserve_attempt('a',3), 1)
        p.finish_attempt('a',1,success=True)
        self.assertEqual(p.reserve_attempt('a',3), 1)

    def test_collision_keeps_distinct_real_source_provenance(self):
        p = self.pending
        p.create('a', -1, 12); p.create('b', -2, 12)
        qa = p.reserve_notice('a', -3, 'question', ('object',)); p.finish_notice('a', qa, 30)
        qb = p.reserve_notice('b', -3, 'question', ('object',)); p.finish_notice('b', qb, 31)
        self.assertEqual(p.bind_reply(-3,30,12,7), ('a',2))
        self.assertEqual(p.add_source('a', -3, 12), 2)
        self.assertEqual(p.sources('a'), {1:(-1,12), 2:(-3,12)})
        self.assertEqual(p.sources('b'), {1:(-2,12)})
        self.assertEqual(p.add_source('b', -1, 12), 2)
        self.assertEqual(p.sources('b')[2], (-1,12))
        self.assertIsNone(p.bind_reply(-3,31,12,7))

    def test_journal_stores_real_composite_sources_without_fact_values(self):
        p = self.pending; p.create('a', -1, 12); p.add_source('a', -3, 12)
        decision = Decision('READY','bug','I2','R9',{'object':Field('private content',(1,2))},(),(),'fingerprint')
        p.record_decision('a',decision,0.1)
        row = self.store.connection.execute('SELECT * FROM rules_decisions').fetchone()
        self.assertIn('"chat_id":-1,"message_id":12',row['present_sources'])
        self.assertIn('"chat_id":-3,"message_id":12',row['present_sources'])
        self.assertNotIn('private content',str(tuple(row)))
        bad = Decision('READY','bug','I2','R9',{'object':Field('x',(99,))},(),(),'fingerprint')
        with self.assertRaises(ValueError): p.record_decision('a',bad)

    def test_source_group_title_survives_store_reopen(self):
        self.store.enqueue(message(chat_title='Nhóm vận hành'))
        self.store.close(); self.open()
        self.assertEqual(self.store.queued_messages()[0].chat_title, 'Nhóm vận hành')

    def test_actual_ops_event_requires_successful_question_and_keeps_original_identity(self):
        async def exercise():
            p=self.pending; p.create('a',-10001,12)
            sequence=p.reserve_notice('a',-10003,'question',('object',))
            queue=asyncio.Queue()
            def event(mid, reply):
                return SimpleNamespace(out=False,is_private=False,is_group=True,chat_id=-10003,id=mid,
                    raw_text='màn báo cáo',date=self.now,sender_id=1,reply_to_msg_id=reply,reply_to=None,
                    sticker=None,file=None,photo=None,document=None,fwd_from=None,message=None,
                    get_sender=AsyncMock(return_value=SimpleNamespace(first_name='A',last_name=None)),
                    get_chat=AsyncMock(return_value=SimpleNamespace(title='Ops',username=None)))
            kwargs=dict(ops_chat_id=-10003,rules_pending=p,pending_expiry_days=7)
            await enqueue_event(event(20,None),queue,[-10001],self.store,**kwargs)
            await enqueue_event(event(21,55),queue,[-10001],self.store,**kwargs)
            self.assertTrue(queue.empty())
            p.finish_notice('a',sequence,55)
            await enqueue_event(event(12,55),queue,[-10001],self.store,**kwargs)
            accepted=queue.get_nowait()
            self.assertEqual((accepted.chat_id,accepted.message_id,accepted.reply_to_id),(-10003,12,55))
            self.assertEqual(p.sources('a'),{1:(-10001,12),2:(-10003,12)})
            await enqueue_event(event(12,55),queue,[-10001],self.store,**kwargs)
            self.assertTrue(queue.empty())
        asyncio.run(exercise())

    def test_failed_message_insert_rolls_back_binding(self):
        p=self.pending; p.create('a',-10001,12)
        sequence=p.reserve_notice('a',-10003,'question',('object',)); p.finish_notice('a',sequence,55)
        reply=message(12,chat_id=-10003,reply_to_id=55)
        with patch.object(self.store,'_enqueue_sql',side_effect=OSError('write failed')):
            with self.assertRaises(OSError): p.accept_ops_message(reply,7)
        self.assertFalse(p.is_bound_ops_reply(-10003,12))
        self.assertEqual(p.sources('a'),{1:(-10001,12)})

    def test_m10_intent_reserved_before_rest_survives_both_recovery_passes(self):
        owner=park_fixture(self.store,self.pending,sibling=True)
        source,topic,batch,intent=owner
        self.assertEqual(0,self.pending.block_planned_batch(batch))
        with self.store.transaction():
            self.assertFalse(self.pending.transition_group(batch,0,'REPRO','RESERVED',intent_id='wrong'))
            self.assertFalse(self.pending.transition_group(batch,0,'REPRO','RESERVED',intent_id=intent))
        posting_fixture(self.store,self.pending,owner)
        self.assertFalse(self.pending.unresolved_ambiguity())
        self.store.close()
        check_before_recovery(self.path)
        self.open()
        row=self.store.get(source.chat_id,source.message_id)
        self.assertEqual(('in_case',topic,topic,None),(row['decision'],row['case_key'],row['group_key'],row['github_called_at']))
        self.assertEqual('analyzing',self.store.get_case(topic)['status'])
        self.assertEqual('planned',self.store.get_group(topic)['status'])
        self.assertEqual(['RESERVED','PLANNED'],[state for _,_,state in self.pending.batch(batch)[1]])
        self.assertFalse(self.pending.transition_group(batch,0,'RESERVED','DONE'))
        self.assertEqual('CREATE_CLAIMED',self.store.connection.execute("SELECT phase FROM rules_topics").fetchone()[0])
        with self.store.transaction() as db:
            db.execute("UPDATE rules_batch_groups SET status='RESERVED' WHERE batch_id=? AND ordinal=1",(batch,))
        self.assertTrue(self.pending.unresolved_ambiguity())
        self.store.close()
        with self.assertRaisesRegex(RulesHalt,'Owner inspection'):
            check_before_recovery(self.path)

    def test_intent_does_not_exempt_ambiguous_attachment_or_issue_post(self):
        owner=park_fixture(self.store,self.pending)
        source,topic,_,_=owner
        posting_fixture(self.store,self.pending,owner)
        asset=self.store.reserve_attachment_call(topic,source.message_id,'fixture.png',10,chat_id=source.chat_id)
        self.assertTrue(self.pending.unresolved_ambiguity())
        with self.assertRaises(RulesHalt):
            check_before_recovery(self.path)
        self.store.finish_attachment(asset,'uploaded')
        check_before_recovery(self.path)
        self.assertFalse(self.pending.unresolved_ambiguity())
        self.assertTrue(self.store.reserve_github_call(source,20))
        self.assertTrue(self.pending.unresolved_ambiguity())
        with self.assertRaises(RulesHalt):
            check_before_recovery(self.path)

    def test_m8_atomic_upcoming_receipts_and_done_without_legacy_ticket_number(self):
        target,_,_,intent=park_fixture(self.store,self.pending)
        chat,mid=target.chat_id,41
        batch='upcoming-handoff'
        incoming=message(mid)
        self.store.enqueue(incoming)
        self.pending.create(batch,chat,mid)  # Existing batch header, not a new case topic.
        self.pending.save_batch(batch,'fp',[dict(state='APPEND',authority='decide',source_keys=[[chat,mid]],
            targets=[dict(basis='upcoming',candidate_id='u1')])])
        receipt=creation.DeferredReceipt(chat,mid,NOW,
            dict(kind='upcoming',repo=REPO,batch_id=batch,batch_ordinal=0),bundle_key='bundle',replay_key='replay')
        with self.store.transaction() as db:
            db.execute("UPDATE messages SET decision='pending_review' WHERE chat_id=? AND message_id=?",(chat,mid))
            db.execute("""CREATE TEMP TRIGGER fail_handoff BEFORE UPDATE OF status ON rules_batch_groups
                WHEN NEW.batch_id='upcoming-handoff' AND NEW.status='DONE'
                BEGIN SELECT RAISE(ABORT,'interrupted handoff'); END""")
            with self.assertRaisesRegex(sqlite3.IntegrityError,'interrupted handoff'):
                self.pending.transition_group(batch,0,'PLANNED','DONE',intent_id=intent,handoff_receipts=[receipt])
            self.assertIsNone(db.execute('SELECT * FROM rules_creation_deferred').fetchone())
        self.store.close()
        check_before_recovery(self.path)
        self.open()
        self.assertEqual('PLANNED',self.pending.batch(batch)[1][0][2])
        with self.store.transaction() as db:
            self.assertFalse(self.pending.transition_group(batch,0,'PLANNED','DONE',intent_id=intent))
            self.assertTrue(self.pending.transition_group(batch,0,'PLANNED','DONE',
                                                         intent_id=intent,handoff_receipts=[receipt]))
            self.assertEqual(('waiting',intent),tuple(db.execute('SELECT state,intent_id FROM rules_creation_deferred').fetchone()))
        self.store.close()
        check_before_recovery(self.path)
        self.open()
        self.assertEqual('DONE',self.pending.batch(batch)[1][0][2])
        self.assertIsNone(self.store.get(chat,mid)['github_called_at'])
        self.assertFalse(self.pending.unresolved_ambiguity())
        with self.store.transaction() as db:
            db.execute('DELETE FROM rules_creation_deferred WHERE chat_id=? AND message_id=?',(chat,mid))
        self.store.close()
        with self.assertRaisesRegex(RulesHalt,'missing upcoming handoff receipt'):
            check_before_recovery(self.path)

    def test_parent_pull_claims_are_union_of_legacy_and_intent_before_post(self):
        owner=park_fixture(self.store,self.pending,pulled=(19,))
        chat=owner[0].chat_id
        legacy=f'{chat}:31'
        for mid in (30,31):
            self.store.enqueue(message(mid))
        self.pending.create(legacy,chat,31)
        self.pending.add_source(legacy,chat,30)
        self.pending.save_batch('legacy-pull','fp',[dict(state='READY',source_keys=[[chat,31]],
            pulled_keys=[[chat,30]],pull_claimed=True)])
        with self.store.transaction() as db:
            db.execute("UPDATE messages SET decision='pending_review' WHERE message_id=31")
            db.execute("UPDATE messages SET decision='chat',reason=? WHERE message_id=30",(PARENT_PULL_CLAIM,))
        self.assertTrue(self.pending.transition_group('legacy-pull',0,'PLANNED','RESERVED'))
        self.store.close()
        check_before_recovery(self.path)
        self.open()
        self.assertEqual(PARENT_PULL_CLAIM,self.store.get(chat,19)['reason'])
        self.assertEqual('F2',self.store.get(chat,30)['reason'])
        self.assertEqual('REPRO',self.pending.batch(owner[2])[1][0][2])
        self.assertEqual('PLANNED',self.pending.batch('legacy-pull')[1][0][2])

    def fresh_db(self, name):
        self.store.close()
        self.path = Path(self.temp.name) / f'{name}.sqlite3'
        self.open()

    def draft_group(self, topic):
        """The exact checkpoint prepare_source_followup leaves PLANNED."""
        batch = 'source-followup-confirmation:' + topic
        with self.store.transaction() as db:
            db.execute('INSERT INTO rules_batches VALUES(?,?,?)', (batch, 'fp', self.now.isoformat()))
            db.execute("INSERT INTO rules_batch_groups VALUES(?,0,?,'PLANNED')", (batch, json.dumps(dict(topic=topic))))
        return batch

    def topic_row(self, topic):
        return tuple(self.store.connection.execute(
            'SELECT status,phase,attempts,attempt_reserved FROM rules_topics WHERE topic_id=?', (topic,)).fetchone())

    def decide(self, topic, state):
        self.pending.record_decision(topic, Decision(state, 'bug', 'I2', 'R9', {}, (), (), 'fp'))

    def test_finish_source_confirmations_never_reopens_a_topic_owned_by_a_terminal_intent(self):
        for state, status in (('done', 'CLOSED'), ('escalated', 'ESCALATED')):
            for branch in ('replacement', 'media_only'):
                with self.subTest(state=state, branch=branch):
                    self.fresh_db(f'{state}-{branch}')
                    owner = park_fixture(self.store, self.pending)
                    posting_fixture(self.store, self.pending, owner, kind='create' if state == 'done' else 'escalation')
                    finish_intent_fixture(self.store, self.pending, owner, state)
                    source, topic, _, _ = owner
                    self.decide(topic, 'MEDIA_ONLY' if branch == 'media_only' else 'READY')
                    if branch == 'replacement':
                        replacement = 'batch:' + topic
                        self.assertTrue(self.pending.create(replacement, source.chat_id, source.message_id))
                        self.assertEqual(1, self.pending.reserve_attempt(replacement, 3))
                    batch = self.draft_group(topic)
                    before = self.topic_row(topic)
                    self.assertEqual((status, 'WAITING'), before[:2])
                    self.pending.finish_source_confirmations()
                    self.assertEqual(before, self.topic_row(topic))
                    self.assertEqual('DONE', self.pending.batch(batch)[1][0][2])
                    self.pending.finish_source_confirmations()
                    self.assertEqual(before, self.topic_row(topic))
                    self.store.close()
                    check_before_recovery(self.path)
                    self.open()
                    self.assertEqual([], local_binding_blockers(self.store.connection, limit=None))
                    self.assertEqual(before, self.topic_row(topic))

    def test_finish_source_confirmations_without_any_intent_keeps_old_behaviour(self):
        for branch in ('media_only', 'replacement_restores_new', 'replacement_deletes_scratch'):
            with self.subTest(branch=branch):
                self.fresh_db(branch)
                source = message(20)
                topic = f'{source.chat_id}:20'
                self.store.enqueue(source)
                self.assertEqual(1, self.pending.prepare_source_followup(source, 3, 'fp'))
                batch = 'source-followup-confirmation:' + topic
                if branch != 'replacement_deletes_scratch':
                    self.decide(topic, 'MEDIA_ONLY' if branch == 'media_only' else 'READY')
                if branch != 'media_only':
                    replacement = 'batch:' + topic
                    self.assertTrue(self.pending.create(replacement, source.chat_id, 20))
                    self.assertEqual(1, self.pending.reserve_attempt(replacement, 3))
                self.assertEqual(('OPEN', 'HOLD', 1, 1), self.topic_row(topic))
                self.pending.finish_source_confirmations()
                if branch == 'replacement_deletes_scratch':
                    self.assertIsNone(self.store.connection.execute(
                        'SELECT 1 FROM rules_topics WHERE topic_id=?', (topic,)).fetchone())
                    self.assertIsNone(self.store.connection.execute(
                        'SELECT 1 FROM rules_sources WHERE topic_id=?', (topic,)).fetchone())
                else:
                    self.assertEqual(('OPEN', 'NEW', 0, 0), self.topic_row(topic))
                self.assertEqual('DONE', self.pending.batch(batch)[1][0][2])

    @staticmethod
    def no_json1(action, arg1, arg2, dbname, source):
        # 31 == SQLITE_FUNCTION; the named constant only exists in newer Python.
        return sqlite3.SQLITE_DENY if action == 31 and str(arg2).lower().startswith('json') else sqlite3.SQLITE_OK

    def done_group_with_plan(self, name, plan):
        self.fresh_db(name)
        self.assertTrue(self.pending.save_batch('b', 'fp', [dict(state='APPEND')]))
        with self.store.transaction() as db:
            db.execute("UPDATE rules_batch_groups SET plan=?,status='DONE' WHERE batch_id='b'", (plan,))

    def test_upcoming_receipt_check_parses_plan_in_python_without_sqlite_json1_whole_gate(self):
        """Whole gate on a real file. Only plans the other checks already accept (valid JSON objects)
        can reach the upcoming-receipt check; broken JSON is covered at function level below."""
        real_connect = sqlite3.connect

        def connect(*args, **kwargs):
            connection = real_connect(*args, **kwargs)
            connection.set_authorizer(self.no_json1)
            return connection

        cases = (('[1]', None), ('{"targets":[]}', None), ('{"targets":[1]}', None), ('{"targets":[{}]}', None),
                 ('{"targets":[{"basis":"chat"}]}', None), ('{"targets":[{"basis":NaN}]}', None),
                 (json.dumps(dict(targets=[dict(basis='upcoming')])), 'missing upcoming handoff receipt'))
        for index, (plan, expected) in enumerate(cases):
            with self.subTest(plan=plan):
                self.done_group_with_plan(f'plan-{index}', plan)
                self.store.close()
                with patch('sqlite3.connect', side_effect=connect):
                    if expected is None:
                        check_before_recovery(self.path)
                    else:
                        with self.assertRaisesRegex(RulesHalt, expected):
                            check_before_recovery(self.path)

    def test_upcoming_receipt_check_function_level_handles_broken_json_without_sqlite_json1(self):
        """Broken/empty/non-object plans are rejected earlier by the full gate (MALFORMED_BINDING_RECORD,
        schema check), so exercise the receipt check directly on a real connection with json* denied."""
        cases = (('not json{', None), ('', None), ('"targets"', None), ('[1]', None), ('{"targets":[]}', None),
                 ('{"targets":[1]}', None), ('{"targets":[{}]}', None), ('{"targets":[{"basis":"chat"}]}', None),
                 ('{"targets":[{"basis":"upcoming"}]', None), ('{"targets":[{"basis":NaN}]}', None),
                 (json.dumps(dict(targets=[dict(basis='upcoming')])), 'missing upcoming handoff receipt'))
        for index, (plan, expected) in enumerate(cases):
            with self.subTest(plan=plan):
                self.done_group_with_plan(f'fn-{index}', plan)
                connection = self.store.connection
                connection.set_authorizer(self.no_json1)
                try:
                    if expected is None:
                        _check_deferred_receipts(connection, {'rules_batch_groups'})
                    else:
                        with self.assertRaisesRegex(RulesHalt, expected):
                            _check_deferred_receipts(connection, {'rules_batch_groups'})
                finally:
                    connection.set_authorizer(None)
