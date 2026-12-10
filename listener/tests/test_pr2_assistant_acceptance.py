"""PR-2 release gate tested with the production adapter and a fake relay over socketpair."""
from contextlib import contextmanager, redirect_stdout
from dataclasses import replace
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import io
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

from tg_triage.codex_app_server import _handshake
from tg_triage.config import AssistantAppServerConfig
from tests import helpers
from tests.test_app_server_smoke_decide import decision
from tests.test_assistant_app_server_modes import step
from tests.test_codex_app_server import ACCOUNT, FakeAppServer

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'scripts/pr2-assistant-acceptance.py'


class SyntheticGateTests(unittest.TestCase):
    def setUp(self):
        spec = spec_from_file_location('pr2_acceptance_under_test', SCRIPT)
        self.gate = module_from_spec(spec)
        with patch('sys.path', [str(SCRIPT.parent), *sys.path]):
            spec.loader.exec_module(self.gate)
        base = helpers.config('live')
        self.config = replace(base, decision_rules_enabled=True,
                              model=replace(base.model, cloud_consent=True, cloud_image_consent=True),
                              assistant=replace(base.assistant, enabled=True, mode='live', authority='decide',
                                                pack_mode='core', app_server=AssistantAppServerConfig(model='approved-model')),
                              code_repro=replace(base.code_repro, app_server=replace(
                                  base.code_repro.app_server, socket='/run/reviewed.sock', workspace='/srv/reviewed')))
        self.servers = []
        self.account = hashlib.sha256(json.dumps([ACCOUNT['email'], None], separators=(',', ':')).encode()).hexdigest()

    @staticmethod
    def _replies():
        def ready(observed):
            return decision(state='READY', rule='R9', template='bug',
                issue={'title': 'Synthetic report', 'fields': {
                    'object': {'value': 'synthetic screen', 'source_ids': [1]},
                    'observed': {'value': observed, 'source_ids': [1]}}})
        return ([ready('confirmed error')] * 3
                + [decision(state='NEED_INFO', rule='R12', template='bug')] * 3
                + [decision(state='APPEND', rule='R6', target={'basis': 'reply', 'number': n})
                   for n in (801, 802, 803)]
                + [ready(code) for code in ('E101', 'E202', 'E303')]
                + [decision()] * 3)

    def _argv(self, account=None, *, confirmed=True):
        argv = ['--stage', 'unused', '--builder', 'unused.py', '--config', 'unused.toml',
                '--commit', '1' * 40, '--manifest-sha256', '2' * 64, '--wheel-sha256', '3' * 64,
                '--source-sha256', '4' * 64, '--config-sha256', '5' * 64,
                '--account-sha256', account or self.account]
        if confirmed:
            argv.append('--confirm-synthetic-remote')
        return argv

    def _main(self, script=None, account=None, *, verify=None, preflight=lambda: None, confirmed=True):
        remaining = iter(self._replies() if script is None else script)

        @contextmanager
        def connect(path, cancel, timeout, *, not_after=None):
            self.assertEqual(path, '/run/reviewed.sock')
            client, server = socket.socketpair()
            answer = next(remaining)
            payload = {'hang': True} if answer is None else step(json.dumps(answer))
            relay = FakeAppServer(server, [payload])
            self.servers.append(relay)
            relay.start()
            try:
                yield _handshake(client, cancel, timeout, not_after)
            finally:
                relay.release.set()
                client.close()
                server.close()
                relay.join(2)

        out = io.StringIO()
        with redirect_stdout(out), \
             patch('tg_triage.router_transport.deepseek_chat', side_effect=AssertionError('fallback forbidden')), \
             patch('tg_triage.assistant_extractor.read_key', side_effect=AssertionError('key read forbidden')):
            status = self.gate.main(self._argv(account, confirmed=confirmed),
                verify=verify or (lambda args: self.config), preflight=preflight, connector=connect)
        return status, json.loads(out.getvalue())

    def test_exact_config_and_fifteen_cases_through_real_adapter_with_negative_consent(self):
        code, report = self._main()
        self.assertEqual(code, 0, report)
        self.assertEqual((report['passed'], report['total'], report['consent_negatives'], report['sent_calls']),
                         (15, 15, 2, 15))
        self.assertTrue(all(item == {'total': 3, 'run': 3, 'passed': 3}
                            for item in report['categories'].values()))
        self.assertEqual(len(self.servers), 15)  # consent negatives never create a relay connection
        for relay in self.servers:
            thread, = relay.sent('thread/start')
            self.assertEqual((thread['cwd'], thread['model']), ('/srv/reviewed', 'approved-model'))
            turn, = relay.sent('turn/start')
            self.assertEqual(turn['sandboxPolicy'], {'type': 'readOnly', 'networkAccess': False})
            self.assertIn('RULE INDEX', turn['input'][0]['text'])
        for relay in self.servers[9:12]:
            self.assertEqual([part['type'] for part in relay.sent('turn/start')[0]['input']], ['text', 'image'])
        self.assertEqual(len({r.sent('turn/start')[0]['input'][1]['url'] for r in self.servers[9:12]}), 3)

    def test_incorrect_decisions_missing_pixel_evidence_and_timeout_cannot_pass(self):
        replies = self._replies()
        replies[0] = decision()  # valid but wrong classification
        replies[9] = self._replies()[0]  # valid READY without the pixel-only code
        replies[14] = None
        with patch('tg_triage.assistant_app_server._TURN_TIMEOUT_S', .25):
            code, report = self._main(replies)
        self.assertEqual(code, 3)
        self.assertEqual((report['passed'], report['sent_calls']), (12, 15))
        self.assertEqual(len(self.servers), 15)
        self.assertTrue(all(value['run'] == 3 for value in report['categories'].values()))

    def test_wrong_chatgpt_identity_cannot_send_a_turn(self):
        code, report = self._main(account='f' * 64)
        self.assertEqual(code, 3)
        self.assertEqual((report['passed'], report['sent_calls']), (0, 0))
        self.assertGreaterEqual(len(self.servers), 1)
        self.assertTrue(all(not relay.sent('turn/start') for relay in self.servers))

    def test_confirm_artifact_and_maintenance_checks_fail_closed_before_binding(self):
        def fail_artifact(args):
            raise self.gate.GateError('wrong_artifact')

        def fail_maintenance():
            raise self.gate.GateError('relay_session_active')

        for options, reason in (({'confirmed': False}, 'synthetic_permission_required'),
                                ({'verify': fail_artifact}, 'wrong_artifact'),
                                ({'preflight': fail_maintenance}, 'relay_session_active')):
            with self.subTest(reason=reason):
                self.assertEqual(self._main(**options), (2, {'outcome': 'fail', 'reason': reason}))
        self.assertEqual(self.servers, [])

    def test_maintenance_preflight_requires_quiet_clients_socket_and_zero_active_sessions(self):
        for bad, reason in ((self.gate.HELPER, 'client_services_active'), (self.gate.SOCKET, 'socket_inactive'),
                            ('relay', 'relay_session_active'), (None, None)):
            def show(action, *args):
                if action == 'list-units':
                    return 'one' if bad == 'relay' else ''
                unit = args[0]
                active = unit == self.gate.SOCKET
                if unit == bad:
                    active = not active
                return 'active' if active else 'inactive'

            with self.subTest(reason=reason), patch.object(self.gate, '_systemctl', side_effect=show):
                if reason:
                    with self.assertRaisesRegex(self.gate.GateError, reason):
                        self.gate._check_units()
                else:
                    self.gate._check_units()

    def test_config_without_image_consent_cannot_pass_the_positive_gate(self):
        self.config = replace(self.config, model=replace(self.config.model, cloud_image_consent=False))
        self.assertEqual(self._main(), (2, {'outcome': 'fail', 'reason': 'positive_consent_missing'}))
        self.assertEqual(self.servers, [])


if __name__ == '__main__':
    unittest.main()
