"""Synthetic transport outages and exact accounting across both hosted paths."""
from dataclasses import replace
import unittest
from unittest.mock import Mock, patch

from agentfleet_common.ai_transport import ProviderError
from tg_triage.config import AssistantAppServerConfig
from tg_triage.router_transport import RouterError
from tests import test_assistant_app_server_modes as modes
from tests.test_assistant_image_admission import Admission
from tests.test_assistant_repair_infra import unproven
from tests.test_assistant_provider_usage import Fixture
from tests.test_assistant_app_server_wiring import Binder, reply


class AppServerStalls(Admission):
    def job_for(self, image, repair):
        job = self.decide_job([42], [42]) if image else self.job()
        if repair:
            job['guard_ctx'] = replace(job['guard_ctx'], tool_targets={17: 'open'})
        return job

    def assert_stall(self, runtime, job, sent, *, repair=False):
        groups, run_id, outcome = runtime.decide(job)
        self.assertEqual((groups, outcome), (None, 'infra'))
        self.assertIsNotNone(run_id)
        self.assertEqual(runtime.attempts.status(job['fingerprint']), 'WAIT_INFRA')
        self.assertEqual(self.attempt_failures(runtime, job), 0)
        self.assertFalse(self.quota.decide_waiting)  # a silent provider is not shared quota pressure
        self.assertEqual(self.rows()[-1]['error_class'], 'transient')
        self.assertEqual(job['_sent_calls'], sent)
        calls = self.rows('classification_model_calls')[-sent:]
        self.assertEqual([r['error_class'] for r in calls],
                         ['guard_target', 'transient'] if repair else ['transient'])
        self.assertEqual(len(runtime.breakers['app_server']._failures), 1)

    def test_actual_rpc_image_and_text_watchdog_and_caller_deadline_after_guard_or_first_send(self):
        for image in (False, True):
            for repair in (False, True):
                for expires_first in ('watchdog', 'caller'):
                    with self.subTest(image=image, repair=repair, expiry=expires_first):
                        self.setUp()
                        events = [modes.step(unproven().content)] if repair else []
                        runtime = self.runtime(self.relay(*events, {'hang': True}),
                            app=AssistantAppServerConfig(model='app-model', daily_cap=20))
                        job = self.job_for(image, repair)
                        job['deadline'] = self.clock() + (0.4 if expires_first == 'caller' else 3)
                        with patch('tg_triage.assistant_app_server._TURN_TIMEOUT_S',
                                   2 if expires_first == 'caller' else .2), \
                             patch('tg_triage.router_transport.deepseek_chat',
                                   side_effect=AssertionError('fallback must not run')):
                            self.assert_stall(runtime, job, 2 if repair else 1, repair=repair)
                        count = 2 if repair else 1
                        self.assertEqual(self.turns(), count)
                        self.assertEqual(runtime.cap._calls, count)
                        self.assertEqual(len(self.usage_rows()), count)
                        self.assertEqual(self.usage_rows()[-1]['outcome'], 'transient')
                        if image:
                            self.assertEqual(self.servers[0].sent('turn/start')[-1]['input'][-1]['type'], 'image')

    def test_the_unmodified_55_second_model_watchdog_is_infrastructure(self):
        # The fake relay ACKs the model turn immediately and then never supplies a model result.
        # Keep the real watchdog value and socket deadline for one end-to-end boundary test.
        from tg_triage.assistant_app_server import _TURN_TIMEOUT_S
        self.assertEqual(_TURN_TIMEOUT_S, 55)
        runtime = self.runtime(self.relay({'hang': True}))
        job = self.job()
        job['deadline'] = self.clock() + 120
        self.assert_stall(runtime, job, 1)
        self.assertEqual(self.turns(), 1)

    def test_repeating_sent_stalls_opens_breaker_and_does_not_spend_attempts(self):
        runtime = self.runtime(self.relay({'hang': True}))
        job = self.job()
        fp = job['fingerprint']
        with patch('tg_triage.assistant_app_server._TURN_TIMEOUT_S', .12):
            for index in range(6):
                job['deadline'] = self.clock() + 20
                self.assertEqual(runtime.decide(job)[2], 'infra')
                self.assertEqual(runtime.attempts.status(fp), 'WAIT_INFRA')
                self.assertEqual(self.attempt_failures(runtime, job), 0)
                self.assertTrue(self.quota.repro_may_start(self.clock()))
                if index < 3:
                    self.assertEqual(self.rows()[-1]['error_class'], 'transient')
                self.clock.advance(21)
        self.assertEqual(runtime.breakers['app_server'].state, 'open')
        self.assertEqual(self.turns(), 3)
        self.assertEqual(len(self.usage_rows()), 3)

    def test_handshake_and_thread_start_read_deadlines_are_infrastructure_without_sends(self):
        for method in ('initialize', 'thread/start'):
            with self.subTest(method=method):
                self.setUp()
                original = modes.FakeAppServer.handle

                def silent(server, message):
                    if message.get('method') != method:
                        return original(server, message)
                    server.requests.append((method, message['params']))

                with patch.object(modes.FakeAppServer, 'handle', silent):
                    runtime = self.runtime(self.relay())
                    job = self.job()
                    job['deadline'] = self.clock() + .25
                    self.assertEqual(runtime.decide(job)[2], 'infra')
                self.assertEqual(self.rows()[-1]['error_class'], 'transient')
                self.assertEqual(self.attempt_failures(runtime, job), 0)
                self.assertEqual(self.turns(), 0)
                self.assertEqual(self.usage_rows(), [])
                self.assertEqual(self.rows('classification_model_calls'), [])

    def test_completed_schema_and_refusal_keep_their_codes_at_the_host_deadline(self):
        refusal = RouterError('unsupported')
        refusal.refused = True
        for result, expected in ((replace(reply(), content='not JSON'), 'schema'),
                                 (replace(reply(), finish_reason='length'), 'truncated'),
                                 (refusal, 'model_refused')):
            with self.subTest(expected=expected):
                self.setUp()
                clock = self.clock

                class Late(Binder):
                    def chat(self, model, messages, **kw):
                        clock.advance(181)
                        return super().chat(model, messages, **kw)

                runtime = self.runtime(Late(result))
                job = self.job()
                self.assertEqual(self.decide(runtime, job)[2], 'model_error')
                self.assertEqual(self.rows()[-1]['error_class'], expected)
                self.assertEqual(self.attempt_failures(runtime, job), 1)


class DeepSeekRequests(Fixture):
    def fake_transport(self, phase, *, watchdog=False):
        """Patch DNS/TLS edges only. Both production HTTP adapters still drive the request."""
        conn = Mock()
        timer = Mock()
        callbacks = []

        def make_timer(seconds, callback):
            self.assertGreater(seconds, 0)
            callbacks.append(callback)
            return timer

        def read():
            if watchdog:
                callbacks[-1]()  # deterministic real watchdog action at the outstanding read
            raise TimeoutError()

        if phase == 'connect':
            conn.connect.side_effect = TimeoutError
        if phase == 'write':
            conn.request.side_effect = TimeoutError
        conn.getresponse.side_effect = read
        self.enterContext(patch('tg_triage.thinking_transport._addresses',
            side_effect=ProviderError('dns_timeout') if phase == 'dns' else None,
            return_value=['192.0.2.1']))
        self.enterContext(patch('tg_triage.thinking_transport.DeadlineHTTPS', return_value=conn))
        self.enterContext(patch('threading.Timer', side_effect=make_timer))
        self.enterContext(patch('tg_triage.assistant_extractor.read_key', return_value='synthetic'))
        return conn, timer

    def test_deepseek_no_reply_after_repair_keeps_q1_q2_and_capture(self):
        conn, timer = self.fake_transport('read', watchdog=True)
        runtime = self.runtime(self.relay(modes.step(unproven().content), modes.failed('usageLimitExceeded')),
                               hosted=True)
        job = self.job()
        job['guard_ctx'] = replace(job['guard_ctx'], tool_targets={17: 'open'})
        for _ in range(3):
            self.assertEqual(self.decide(runtime, job)[2], 'infra')
            self.assertEqual(runtime.attempts.status(job['fingerprint']), 'WAIT_INFRA')
            self.assertEqual(self.attempt_failures(runtime, job), 0)
            self.assertTrue(self.quota.decide_waiting)
            self.clock.advance(21)
        self.assertEqual(conn.request.call_count, 3)
        self.assertEqual(conn.sock.shutdown.call_count, 3)
        self.assertEqual(timer.cancel.call_count, 3)
        self.assertEqual(runtime.breakers['deepseek'].state, 'open')
        self.assertEqual(runtime.deepseek_cap._calls, 3)
        for table, outcome_column in (('classification_model_calls', 'error_class'), ('model_usage', 'outcome')):
            self.assertEqual([row[outcome_column] for row in self.rows(table) if row['provider'] == 'deepseek'],
                             ['transient'] * 3)

    def test_deepseek_read_cut_by_the_callers_short_absolute_deadline_remains_infra(self):
        conn, _ = self.fake_transport('read', watchdog=True)
        runtime = self.runtime(self.relay(modes.failed('serverOverloaded')), hosted=True)
        job = self.job()
        job['deadline'] = self.clock() + 1
        self.assertEqual(runtime.decide(job)[2], 'infra')
        self.assertEqual(self.attempt_failures(runtime, job), 0)
        self.assertEqual(runtime.attempts.status(job['fingerprint']), 'WAIT_INFRA')
        self.assertFalse(self.quota.decide_waiting)
        conn.request.assert_called_once()
        conn.sock.shutdown.assert_called_once()
        from threading import Timer
        self.assertLessEqual(Timer.call_args.args[0], 1)

    def test_decide_and_propose_only_capture_proven_deepseek_sends(self):
        for authority in ('decide', 'propose'):
            for phase in ('dns', 'connect', 'write', 'read'):
                with self.subTest(authority=authority, phase=phase):
                    fixture = DeepSeekRequests()
                    self.addCleanup(fixture.doCleanups)
                    fixture.setUp()
                    fixture.fake_transport(phase)
                    log = fixture.enterContext(patch('tg_triage.assistant_extractor.LOG'))
                    runtime = fixture.runtime(fixture.relay(modes.failed('serverOverloaded')), hosted=True,
                                              authority=authority)
                    if authority == 'decide':
                        job = fixture.job()
                        self.assertEqual(fixture.decide(runtime, job)[2], 'infra')
                    else:
                        sources = [modes.message(42, text='POS fixture fault')]
                        bodies = []
                        snapshot = fixture.job()['snapshot']
                        modes.partition_and_extract(modes.Provider(), snapshot, sources, body_out=bodies)
                        job = dict(provider=modes.Provider(), snapshot=snapshot, sources=sources, body=bodies[0],
                                   data=dict(images={}, documents=[], read_context=()),
                                   deadline=fixture.clock()+180)
                        self.assertTrue(runtime.run(job).infra)
                    expected = int(phase == 'read')
                    self.assertEqual(runtime.deepseek_cap._calls, expected)
                    for table in ('classification_model_calls', 'model_usage'):
                        self.assertEqual(len([row for row in fixture.rows(table) if row['provider'] == 'deepseek']),
                                         expected)
                    self.assertEqual(fixture.rows()[-1]['error_class'], 'transient')
                    calls = [call.args[0] for call in log.warning.call_args_list]
                    self.assertEqual('Assistant DeepSeek request send status=unknown' in calls, phase == 'write')


if __name__ == '__main__':
    unittest.main()
