"""Code Repro trace: capture shape, privacy of stored values and best-effort behavior."""
import inspect
import json
import unittest
from datetime import datetime, timedelta, timezone

from tg_triage import classification_log as log
from tg_triage import code_repro_trace as trace
from tg_triage.router_transport import CAPTURE_TEXT_BYTES, RouterReply, ToolCall
from tg_triage.store import Store
from tests.helpers import Clock, message

SENTINEL = 'SENTINEL_NEVER_STORED_7731'
CLOCK_START = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
TABLES = ('classification_runs', 'classification_run_sources', 'classification_model_calls',
          'classification_tool_calls')
JOB = dict(job_id='job-aaaa', worker_epoch='epoch-1', kind='followup', intent_id=None)


def case(*refs):
    return type('Case', (), dict(sources=tuple((ref, message(ref * 10)) for ref in refs or (1, 2))))()


def reply(**changes):
    values = dict(content='ket luan', tool_calls=(), finish_reason='stop', prompt_tokens=10, completion_tokens=5,
                  reasoning_tokens=3, cached_tokens=2, model='gpt-x', latency_ms=150, reasoning_text='suy luan')
    values.update(changes)
    return RouterReply(**values)


class TraceBase(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(CLOCK_START)
        self.store = Store(':memory:', clock=self.clock)
        self.addCleanup(self.store.close)

    def open(self, job=None, source=None):
        opened = trace.ReproTrace.open(self.store, job=job or JOB, case=source or case())
        self.assertIsInstance(opened, trace.ReproTrace)
        return opened

    def rows(self, table, order='1'):
        return [dict(row) for row in self.store.connection.execute(f'SELECT * FROM {table} ORDER BY {order}')]

    def run_row(self):
        row, = self.rows('classification_runs')
        return row

    def tool_rows(self):
        return self.rows('classification_tool_calls', 'run_id, seq')

    def result(self, row):
        return json.loads(row['result_json'])

    def everything(self):
        return json.dumps({table: self.rows(table) for table in TABLES}, ensure_ascii=False)


class TurnKeyTests(unittest.TestCase):
    def test_format_round_trips_and_rejects_foreign_keys(self):
        key = trace.turn_key('job-1', 'abc123')
        self.assertEqual(key, 'code_repro:job-1:abc123')
        self.assertEqual(trace.parse_turn_key(key), ('job-1', 'abc123'))
        self.assertEqual(trace.parse_turn_key('code_repro:a:b:c'), ('a:b', 'c'))
        for value in (None, 7, 'rules:test', 'assistant:abc', 'code_repro:', 'code_repro:job', 'code_repro::e',
                      'code_repro:job:'):
            with self.subTest(value=value):
                self.assertIsNone(trace.parse_turn_key(value))

    def test_phase_and_final_state_are_the_classification_log_constants(self):
        self.assertEqual((log.PHASE_CODE_REPRO, log.FINAL_STATE_CODE_REPRO), ('code_repro', 'CODE_REPRO'))
        self.assertEqual((trace.PHASE_CODE_REPRO, trace.FINAL_STATE_CODE_REPRO), ('code_repro', 'CODE_REPRO'))


class OpenTests(TraceBase):
    def test_open_writes_one_run_with_the_capture_shape(self):
        opened = self.open()
        row = self.run_row()
        self.assertEqual(opened.run_id, row['run_id'])
        self.assertEqual(
            {key: row[key] for key in ('turn_key', 'phase', 'mode', 'id_space', 'message_ids', 'chat_id',
                                       'final_state', 'topic_id', 'attempt_no', 'rules_fingerprint',
                                       'model_calls', 'error_class', 'outcomes_json', 'log_thread_id',
                                       'created_at')},
            dict(turn_key='code_repro:job-aaaa:epoch-1', phase='code_repro', mode='live', id_space='topic_ref',
                 message_ids='[1,2]', chat_id=message().chat_id, final_state='CODE_REPRO', topic_id=None,
                 attempt_no=1, rules_fingerprint='', model_calls=0, error_class=None, outcomes_json='[]',
                 log_thread_id=row['run_id'], created_at=CLOCK_START.timestamp()))
        self.assertEqual([(r['ordinal'], r['input_id'], r['chat_id'], r['message_id'])
                          for r in self.rows('classification_run_sources', 'ordinal')],
                         [(0, 1, message().chat_id, 10), (1, 2, message().chat_id, 20)])

    def test_catalog_digest_is_kept_as_the_rules_fingerprint_when_given(self):
        trace.ReproTrace.open(self.store, job=JOB, case=case(), catalog_sha='c' * 64)
        self.assertEqual(self.run_row()['rules_fingerprint'], 'c' * 64)

    def test_create_job_takes_its_topic_from_the_intent(self):
        with self.store.connection:
            self.store.connection.execute(
                """INSERT INTO rules_creation_intents (intent_id, topic_id, caller, source_chat_id,
                   anchor_message_id, repo, plan, plan_sha, fingerprint, state, created_at)
                   VALUES ('intent-1','topic-9','test',-100,1,'o/r','{}','sha','fp','parked','2026-12-07')""")
        job = dict(JOB, kind='create', intent_id='intent-1')
        self.open(job)
        self.assertEqual(self.run_row()['topic_id'], 'topic-9')

    def test_followup_job_has_no_topic(self):
        self.open(dict(JOB, intent_id='ignored-for-followup'))
        self.assertIsNone(self.run_row()['topic_id'])

    def test_a_later_epoch_of_the_same_job_joins_the_first_run_as_one_thread(self):
        first = self.open()
        second = self.open(dict(JOB, worker_epoch='epoch-2'))
        other = self.open(dict(JOB, job_id='job-bbbb'))
        rows = {row['run_id']: row for row in self.rows('classification_runs')}
        self.assertEqual((rows[first.run_id]['log_thread_id'], rows[first.run_id]['attempt_no']), (first.run_id, 1))
        self.assertEqual((rows[second.run_id]['log_thread_id'], rows[second.run_id]['attempt_no']),
                         (first.run_id, 2))
        self.assertEqual((rows[other.run_id]['log_thread_id'], rows[other.run_id]['attempt_no']),
                         (other.run_id, 1))

    def test_code_repro_runs_never_join_a_classification_thread(self):
        self.open()
        row = self.run_row()
        found = log.find_thread(self.store, row['chat_id'], reply_to_ids=[1, 2], topic_id=row['topic_id'])
        self.assertIsNone(found)

    def test_open_inside_a_transaction_records_nothing_and_returns_the_null_trace(self):
        with self.store.transaction():
            with self.assertLogs('tg_triage.code_repro_trace', 'WARNING'):
                opened = trace.ReproTrace.open(self.store, job=JOB, case=case())
        self.assertIs(opened, trace.NULL_TRACE)
        self.assertEqual(self.rows('classification_runs'), [])

    def test_open_never_raises_for_unusable_inputs(self):
        empty = type('Case', (), dict(sources=()))()
        for job, source in ((JOB, empty), (dict(JOB, worker_epoch=None), case()), (None, case()), (JOB, None)):
            with self.subTest(job=job, source=source), self.assertLogs('tg_triage.code_repro_trace', 'WARNING'):
                self.assertIs(trace.ReproTrace.open(self.store, job=job, case=source), trace.NULL_TRACE)
        self.assertEqual(self.rows('classification_runs'), [])

    def test_open_on_a_closed_store_returns_the_null_trace(self):
        self.store.close()
        with self.assertLogs('tg_triage.code_repro_trace', 'WARNING'):
            self.assertIs(trace.ReproTrace.open(self.store, job=JOB, case=case()), trace.NULL_TRACE)


class StepTests(TraceBase):
    def test_seed_step_is_model_call_zero_with_link_listener_and_its_commands(self):
        opened = self.open()
        opened.seed_step([('find_modules', {'query': 'gift card', 'platform': 'both'}),
                          ('read_file', {'target': 'be', 'path': 'a.cs', 'from': 1, 'to': 40})],
                         started_at=100.0, latency_ms=250, status='partial')
        step, = self.rows('classification_model_calls')
        self.assertEqual({key: step[key] for key in ('run_id', 'seq', 'link', 'model', 'started_at', 'latency_ms',
                                                    'finish_reason', 'content_text', 'prompt_tokens',
                                                    'reasoning_text', 'error_class')},
                         dict(run_id=opened.run_id, seq=0, link='listener', model='Bước 1 · Listener',
                              started_at=100.0, latency_ms=250, finish_reason='tool_calls',
                              content_text='partial', prompt_tokens=0, reasoning_text=None, error_class=None))
        self.assertEqual(json.loads(step['tool_calls_json']), [
            dict(id='seed-1', name='find_modules',
                 arguments=json.dumps(dict(platform='both', query_chars=9), separators=(',', ':'))),
            dict(id='seed-2', name='read_file', arguments=json.dumps(
                {'from': 1, 'path': 'a.cs', 'target': 'be', 'to': 40}, separators=(',', ':')))])
        self.assertEqual(self.run_row()['model_calls'], 0)

    def test_model_calls_are_numbered_from_one_and_counted_on_the_run(self):
        opened = self.open()
        call = ToolCall('call_1', 'read_file', '{"path":"a/b.ts","from":null}')
        opened.model_call('gpt-x', started_at=200.0, latency_ms=999, timeout_s=55,
                          reply=reply(tool_calls=(call,), finish_reason='tool_calls'), provider='app_server')
        opened.model_call('gpt-x', started_at=210.0, latency_ms=40, timeout_s=55, error_class='transient',
                          provider='app_server')
        first, second = self.rows('classification_model_calls', 'seq')
        self.assertEqual((first['seq'], first['link'], first['model'], first['started_at'], first['latency_ms'],
                          first['timeout_s'], first['finish_reason'], first['prompt_tokens'],
                          first['completion_tokens'], first['reasoning_tokens'], first['cached_tokens'],
                          first['content_text'], first['reasoning_text'], first['error_class']),
                         (1, 'app_server', 'gpt-x', 200.0, 150, 55.0, 'tool_calls', 10, 5, 3, 2,
                          None, None, None))
        self.assertEqual(json.loads(first['tool_calls_json']),
                         [dict(id='call_1', name='read_file', arguments='{"from":null,"path":"a/b.ts"}')])
        self.assertEqual((second['seq'], second['error_class'], second['content_text'], second['tool_calls_json'],
                          second['prompt_tokens']), (2, 'transient', None, None, 0))
        self.assertEqual(self.run_row()['model_calls'], 2)

    def test_every_model_call_row_names_the_provider_that_ran_it(self):
        opened = self.open()
        opened.seed_step()
        opened.model_call('gpt-x', started_at=2.0, reply=reply())  # the router transport
        opened.model_call('gpt-x', started_at=3.0, reply=reply(), provider='codex_app_server')
        rows = self.rows('classification_model_calls', 'seq')
        self.assertEqual([(row['link'], row['provider']) for row in rows],
                         [('listener', None), ('router', 'router'), ('codex_app_server', 'app_server')])

    def test_vendor_payment_is_stored_with_the_step_and_the_completed_run(self):
        opened = self.open()
        opened.model_call("gpt-x", started_at=2.0, provider="codex_app_server", error_class="rate_limited")
        opened.model_call("claude:x", started_at=3.0, reply=reply(model="claude:x", auth_kind="login"),
                          provider="claude")
        opened.close("ok")
        failed, step = self.rows("classification_model_calls")
        self.assertIsNone(failed["auth_kind"])
        run = self.run_row()
        self.assertEqual((step["auth_kind"], run["auth_kind"], run["model"], run["provider"]),
                         ("login", "login", "claude:x", "claude"))

    def test_a_model_call_without_a_provider_uses_the_router_link(self):
        self.open().model_call('gpt-x', started_at=1.0, reply=reply())
        self.assertEqual(self.rows('classification_model_calls')[0]['link'], 'router')

    def test_tool_calls_share_one_sequence_across_phases_refused_and_duplicates(self):
        opened = self.open()
        ok = dict(tool='find_modules', ok=True, untrusted_data={'be': []})
        opened.tool_call('seed', 'find_modules', {'query': 'q', 'platform': 'both'}, ok, 1.0, 5)
        opened.tool_call('model', 'list_dir', {'target': 'be'},
                         dict(tool='list_dir', ok=False, error='bad_args', detail='missing_path',
                              hint='Use path "src".'), 2.0, 3, ['drop_null', 'strip_slash'])
        opened.tool_call('model', 'read_file', {'path': 'x'}, dict(tool='read_file', ok=False,
                         error='duplicate_call'), 3.0, 0)
        opened.tool_call('model', 'unavailable_tool', {}, dict(tool='unavailable_tool', ok=False,
                         error='limit_reached'), 4.0, 0)
        rows = self.tool_rows()
        self.assertEqual([(r['seq'], r['tool'], r['error'], r['started_at'], r['latency_ms']) for r in rows],
                         [(0, 'find_modules', None, 1.0, 5), (1, 'list_dir', 'bad_args:missing_path', 2.0, 3),
                          (2, 'read_file', 'duplicate_call', 3.0, 0),
                          (3, 'unavailable_tool', 'limit_reached', 4.0, 0)])
        self.assertEqual([self.result(row) for row in rows], [
            dict(phase='seed', error=None, detail=None, hint=None, normalized=[], summary=dict(modules={'be': []})),
            dict(phase='model', error='bad_args', detail='missing_path', hint='Use path "src".',
                 normalized=['drop_null', 'strip_slash'], summary={}),
            dict(phase='model', error='duplicate_call', detail=None, hint=None, normalized=[], summary={}),
            dict(phase='model', error='limit_reached', detail=None, hint=None, normalized=[], summary={})])

    def test_normalization_codes_may_come_from_the_envelope_when_not_passed(self):
        opened = self.open()
        opened.tool_call('model', 'read_file', {}, dict(tool='read_file', ok=False, error='bad_args',
                         normalized=['alias_key', 'not a code!']), 1.0, 1)
        self.assertEqual(self.result(self.tool_rows()[0])['normalized'], ['alias_key'])

    def test_error_is_a_code_even_when_the_envelope_has_none_or_free_text(self):
        opened = self.open()
        opened.tool_call('model', 'read_file', {}, dict(ok=False), 1.0, 1)
        opened.tool_call('model', 'read_file', {}, dict(ok=False, error=f'free text {SENTINEL}',
                                                         detail=f'free text {SENTINEL}'), 2.0, 1)
        rows = self.tool_rows()
        self.assertEqual([row['error'] for row in rows], ['unknown', 'unknown'])
        self.assertNotIn(SENTINEL, self.everything())

    def test_result_summaries_keep_ids_positions_and_counts_only(self):
        opened = self.open()
        sha = 'a' * 40
        calls = [
            ('find_modules', {'query': 'q', 'platform': 'both'}, {'be': [dict(
                id='be-mod', name_vi=SENTINEL, reason=SENTINEL, score=12)], 'fe_webapp': []}),
            ('get_module', {'target': 'be', 'id': 'be-mod'}, dict(target='be', module=dict(
                id='be-mod', name_vi=SENTINEL, paths=['a', 'b'], routes=[], note=SENTINEL))),
            ('search_code', {'target': 'fe_webapp', 'query': 'gift'}, dict(
                target='fe_webapp', sha=sha, searched_scope='modules', scan_incomplete=False,
                hits=[dict(path=f'src/f{index}.ts', line=index + 1) for index in range(25)], cursor='next')),
            ('read_file', {'target': 'be', 'path': 'src/a.ts'}, dict(
                target='be', sha=sha, path='src/a.ts', lines=[SENTINEL] * 4, cursor=None, **{'from': 5, 'to': 8})),
            ('list_dir', {'target': 'be', 'path': 'src'}, dict(target='be', sha=sha, path='src', cursor=None,
                entries=[dict(path='src/a', kind='dir'), dict(path='src/b', kind='file'),
                         dict(path='src/c', kind='file')])),
            ('file_history', {'target': 'be', 'path': 'src/a.ts'}, dict(target='be', sha=sha, path='src/a.ts',
                commits=[dict(sha=sha, date='2026-01-01', subject=SENTINEL)] * 2)),
            ('get_messages', {'ids': [1, 2]}, [dict(ref=1, text=SENTINEL), dict(ref=2, text=SENTINEL)]),
            ('get_image', {'image_id': '3'}, dict(image_id='3', bytes_base64=SENTINEL)),
            ('get_ticket', {'number': 221}, dict(number=221, state='open', title=SENTINEL, body=SENTINEL)),
        ]
        for index, (name, args, data) in enumerate(calls):
            opened.tool_call('model', name, args, dict(tool=name, ok=True, untrusted_data=data), float(index), 1)
        summaries = {row['tool']: self.result(row)['summary'] for row in self.tool_rows()}
        positions = [[f'src/f{index}.ts', index + 1] for index in range(20)]
        self.assertEqual(summaries, dict(
            find_modules={'modules': {'be': [dict(id='be-mod', score=12)], 'fe_webapp': []}},
            get_module=dict(target='be', id='be-mod', fields=dict(paths=2, routes=0)),
            search_code=dict(target='fe_webapp', scope='modules', hits=25, scan_incomplete=False, has_more=True,
                             positions=positions),
            read_file={'target': 'be', 'path': 'src/a.ts', 'from': 5, 'to': 8, 'lines': 4, 'has_more': False},
            list_dir=dict(target='be', path='src', entries=3, dirs=1, files=2, has_more=False),
            file_history=dict(target='be', path='src/a.ts', commits=2),
            get_messages=dict(count=2, refs=[1, 2]),
            get_image=dict(image_id='3'),
            get_ticket=dict(number=221, state='open')))
        self.assertNotIn(SENTINEL, self.everything())

    def test_malformed_ok_result_gives_an_empty_summary(self):
        opened = self.open()
        opened.tool_call('model', 'search_code', {}, dict(ok=True, untrusted_data=dict(hits='not a list')), 1.0, 1)
        opened.tool_call('model', 'read_file', {}, dict(ok=True, untrusted_data='not a dict'), 2.0, 1)
        rows = self.tool_rows()
        self.assertEqual([self.result(row)['summary'] for row in rows],
                         [dict(hits=0, scan_incomplete=False, has_more=False, positions=[]), {}])

    def test_search_query_is_scrubbed_and_bounded_and_unexpected_fields_are_removed(self):
        opened = self.open()
        query = 'Gift card balance test@example.com 0901234567'
        suffix = ' ' + 'gift card center ' * 40
        long_query = query + suffix
        raw_calls = []
        for index, (name, value) in enumerate(
                [('search_code', query), ('search_code', long_query), ('find_modules', query)], 1):
            args = dict(query=value, target='be', note='leak@example.com password=hunter2hunter2',
                        nested=dict(email='second@example.com', name='api_token', value='fixture-short-value'))
            opened.tool_call('model', name, args, dict(tool=name, ok=False, error='bad_args'), 1.0, 1)
            raw_calls.append(ToolCall(f'call_{index}', name, json.dumps(args)))
        opened.model_call('gpt-x', started_at=2.0, reply=reply(
            content='lien he leak@example.com password=hunter2hunter2',
            reasoning_text='goi 0901234567 token=hunter2hunter2', tool_calls=tuple(raw_calls)))
        text = self.everything()
        for value in ('test@example.com', 'leak@example.com', 'second@example.com', '0901234567',
                      'hunter2hunter2', 'fixture-short-value'):
            self.assertNotIn(value, text)
        stored = [json.loads(row['args_full_json']) for row in self.tool_rows()]
        short, long, module_lookup = stored
        scrubbed = 'Gift card balance [email đã ẩn] [số đã ẩn]'
        self.assertEqual(short, dict(target='be', query=scrubbed, query_chars=len(query)))
        self.assertEqual(long, dict(target='be', query=(scrubbed + suffix)[:79] + '…',
                                    query_chars=len(long_query)))
        self.assertEqual(len(long['query']), 80)
        self.assertEqual(module_lookup, dict(query_chars=len(query)))
        model, = self.rows('classification_model_calls')
        self.assertEqual([json.loads(call['arguments']) for call in json.loads(model['tool_calls_json'])], stored)
        self.assertIsNone(model['content_text'])
        self.assertIsNone(model['reasoning_text'])

    def test_search_query_masks_numeric_identifiers_without_changing_paths_or_ids(self):
        opened = self.open()
        queries = (
            ("4111 1111 1111 1111", "[số đã ẩn]"),
            ("4111-1111-1111-1111", "[số đã ẩn]"),
            ("4111111111111111", "[số đã ẩn]"),
            ("079201001234", "[số đã ẩn]"),
            ("079201001234@example.com", "[email đã ẩn]"),
            ("GiftCardBalance 50", "GiftCardBalance 50"),
            ("GC079201001234X", "GC079201001234X"),
        )
        path = "fixtures/GC079201001234X.cs"
        calls = []
        for index, (query, _) in enumerate(queries):
            args = dict(query=query, prefix=path)
            opened.tool_call("seed", "search_code", args, dict(ok=True), 1.0, 1)
            calls.append(ToolCall(f"call_{index}", "search_code", json.dumps(args)))
        opened.model_call("gpt-x", started_at=2.0, reply=reply(tool_calls=tuple(calls)))

        expected = [dict(query=masked, query_chars=len(raw), prefix=path) for raw, masked in queries]
        self.assertEqual([json.loads(row["args_full_json"]) for row in self.tool_rows()], expected)
        model, = self.rows("classification_model_calls")
        self.assertEqual([json.loads(call["arguments"]) for call in json.loads(model["tool_calls_json"])], expected)
        self.assertEqual(trace._capture_args("get_module", {"id": "079201001234"}), {"id": "079201001234"})
        numeric_path = "fixtures/079201001234"
        self.assertEqual(trace._capture_args("search_code", {"prefix": numeric_path}), {"prefix": numeric_path})

    def test_null_query_is_preserved_in_model_and_tool_steps(self):
        opened = self.open()
        args = {'query': None}
        names = ('search_code', 'find_modules')
        calls = tuple(ToolCall(f'call_{index}', name, json.dumps(args))
                      for index, name in enumerate(names, 1))
        opened.model_call('gpt-x', started_at=1.0, reply=reply(tool_calls=calls))
        for name in names:
            opened.tool_call('model', name, args, dict(tool=name, ok=False, error='bad_args', detail='null_value'),
                             2.0, 1)

        model, = self.rows('classification_model_calls')
        captured_calls = json.loads(model['tool_calls_json'])
        for name, call, row in zip(names, captured_calls, self.tool_rows(), strict=True):
            with self.subTest(tool=name):
                self.assertEqual(call['name'], name)
                self.assertEqual(json.loads(call['arguments']), args)
                self.assertEqual(json.loads(row['args_full_json']), args)
                self.assertEqual(self.result(row)['detail'], 'null_value')

    def test_model_call_arguments_respect_the_total_capture_limit(self):
        opened = self.open()
        calls = tuple(ToolCall(str(i), 'read_file', json.dumps({'path': 'src/' + '\U0001f331' * 400}))
                      for i in range(150))
        opened.model_call('gpt-x', reply=reply(tool_calls=calls))
        stored = self.rows('classification_model_calls')[0]['tool_calls_json']
        self.assertLessEqual(len(stored), 20000)
        self.assertLessEqual(len(stored.encode('utf-8')), CAPTURE_TEXT_BYTES)
        self.assertLess(len(json.loads(stored)), len(calls))

    def test_unserializable_arguments_and_envelopes_do_not_raise(self):
        opened = self.open()
        opened.tool_call('model', 'read_file', {'path': object(), 'cycle': float('nan')},
                         dict(ok=False, error='bad_args', untrusted_data=object()), 1.0, 1)
        row, = self.tool_rows()
        self.assertEqual(json.loads(row['args_full_json']), {})

    def test_latency_on_the_run_increases_with_every_step(self):
        opened = self.open()
        seen = []
        for index in range(4):
            opened.tool_call('model', 'read_file', {}, dict(ok=True), float(index), 1)
            seen.append(self.run_row()['latency_ms'])
        self.assertEqual(seen, sorted(set(seen)))
        self.clock.advance(1)
        opened.tool_call('model', 'read_file', {}, dict(ok=True), 9.0, 1)
        self.assertEqual(self.run_row()['latency_ms'], 60_000)


class CloseTests(TraceBase):
    def test_close_records_totals_and_enums_only(self):
        opened = self.open()
        opened.model_call('gpt-x', started_at=1.0, reply=reply(finish_reason='tool_calls'),
                          provider='app_server', effort='high')
        opened.model_call('gpt-x', started_at=2.0, reply=reply(prompt_tokens=7, completion_tokens=1,
                          reasoning_tokens=None, cached_tokens=0, finish_reason='stop'),
                          provider='app_server', effort='high')
        self.clock.advance(2)
        result = dict(conclusion='matched', confidence='high', platform='fe_webapp', cause=SENTINEL,
                      modules=({'id': 'a'}, {'id': 'b'}), excerpts=[{'note': SENTINEL}], questions=(),
                      needs_runtime_check=False, flow=[SENTINEL])
        opened.close('ok', result, dict(model_calls=2, tool_calls=5, files_read=2, lines_read=80, bad=-1,
                                        **{'free text': 4}))
        row = self.run_row()
        self.assertEqual(
            {key: row[key] for key in ('provider', 'model', 'effort', 'tokens_in', 'tokens_out', 'cache_hit_tokens',
                                       'reasoning_tokens', 'finish_reason', 'error_class', 'model_calls',
                                       'final_state')},
            dict(provider='app_server', model='gpt-x', effort='high', tokens_in=17, tokens_out=6, cache_hit_tokens=2,
                 reasoning_tokens=3, finish_reason='stop', error_class=None, model_calls=2,
                 final_state='CODE_REPRO'))
        self.assertEqual(row['latency_ms'], 120_000)
        self.assertEqual(json.loads(row['outcomes_json']), [dict(
            outcome='ok', conclusion='matched', confidence='high', platform='fe_webapp', modules=2, excerpts=1,
            questions=0, needs_runtime_check=False,
            counters=dict(files_read=2, lines_read=80, model_calls=2, tool_calls=5))])
        self.assertNotIn(SENTINEL, self.everything())

    def test_a_failed_outcome_becomes_the_error_class_and_may_have_no_result(self):
        opened = self.open()
        opened.close('invalid_contract')
        row = self.run_row()
        self.assertEqual((row['error_class'], json.loads(row['outcomes_json'])),
                         ('invalid_contract', [dict(outcome='invalid_contract')]))

    def test_an_outcome_that_is_not_a_code_is_never_stored(self):
        opened = self.open()
        opened.close(f'free text {SENTINEL}')
        self.assertEqual(self.run_row()['error_class'], 'technical_error')
        self.assertNotIn(SENTINEL, self.everything())

    def test_close_is_idempotent_and_later_steps_write_nothing(self):
        opened = self.open()
        opened.close('ok')
        before = self.everything()
        opened.close('router_failure')
        opened.seed_step([('find_modules', {})])
        opened.model_call('gpt-x', reply=reply())
        opened.tool_call('model', 'read_file', {}, dict(ok=True))
        self.assertEqual(self.everything(), before)

    def test_result_may_be_a_dataclass_like_object(self):
        opened = self.open()
        opened.close('ok', type('Result', (), dict(conclusion='located', confidence='low', platform='be',
                                                    modules=(1,), excerpts=(), questions=(1, 2),
                                                    needs_runtime_check=True))())
        self.assertEqual(json.loads(self.run_row()['outcomes_json']), [dict(
            outcome='ok', conclusion='located', confidence='low', platform='be', modules=1, excerpts=0,
            questions=2, needs_runtime_check=True)])


class NullTraceTests(TraceBase):
    def test_null_trace_has_the_same_public_interface_and_records_nothing(self):
        for name in ('seed_step', 'model_call', 'tool_call', 'close'):
            real, null = (inspect.signature(getattr(owner, name)) for owner in (trace.ReproTrace, trace._NullTrace))
            self.assertEqual(list(real.parameters.items()), list(null.parameters.items()), name)
        null = trace.NULL_TRACE
        self.assertIsNone(null.run_id)
        self.assertFalse(null.enabled)
        self.assertTrue(self.open().enabled)
        before = self.everything()
        self.assertEqual([null.seed_step([('x', {})], started_at=1.0), null.model_call('m', reply=reply(), effort='low'),
                          null.tool_call('model', 'read_file', {}, {}, 1.0, 1, []), null.close('ok', {}, {})],
                         [None] * 4)
        self.assertEqual(self.everything(), before)


class BestEffortTests(TraceBase):
    def test_steps_inside_a_transaction_are_skipped_and_logged_not_raised(self):
        opened = self.open()
        with self.store.transaction():
            with self.assertLogs('tg_triage', 'WARNING'):
                opened.seed_step([('find_modules', {})])
                opened.model_call('gpt-x', reply=reply())
                opened.tool_call('model', 'read_file', {}, dict(ok=True))
                opened.close('ok')
        self.assertEqual((self.rows('classification_model_calls'), self.rows('classification_tool_calls')), ([], []))

    def test_a_store_closed_mid_run_does_not_raise(self):
        opened = self.open()
        self.store.close()
        with self.assertLogs('tg_triage', 'WARNING'):
            opened.seed_step([('find_modules', {})])
            opened.model_call('gpt-x', reply=reply())
            opened.tool_call('model', 'read_file', {}, dict(ok=True))
            opened.close('ok')

    def test_hostile_replies_and_arguments_do_not_raise(self):
        opened = self.open()
        with self.assertLogs('tg_triage.code_repro_trace', 'WARNING'):
            opened.model_call('gpt-x', reply=object())
        opened.model_call(None, started_at=float('nan'), latency_ms=-5, timeout_s=float('inf'), reply=reply(
            tool_calls=(ToolCall('call_1', 'x' * 500, '{not json}'),), prompt_tokens=-1, model=None))
        rows = self.rows('classification_model_calls', 'seq')
        self.assertEqual([row['seq'] for row in rows], [2])
        self.assertEqual((rows[0]['prompt_tokens'], rows[0]['timeout_s'], rows[0]['latency_ms']), (0, None, 150))
        self.assertEqual(json.loads(rows[0]['tool_calls_json'])[0]['arguments'], '{}')
        self.assertEqual(rows[0]['started_at'], CLOCK_START.timestamp())


if __name__ == '__main__':
    unittest.main()
