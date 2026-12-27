import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.test_nexora_delivery_proof import Release
from tests.test_nexora_delivery_intake import GROUP, N
from tg_triage import config, delivery_files as files, delivery_gate as gate, delivery_send
from tg_triage.nexora_send import NexoraSender
from tg_triage.delivery_profiles import NEXORA


class Sender(Release):
    automatic = True

    def enable(self):
        super().enable()
        if self.automatic:
            self.command("set_policy", None, key="auto_send", value=True)
            self.tick()

    def setUp(self):
        super().setUp()
        self.gates_file = self.profile.with_name('gates.toml')
        self.gates_file.write_text('github_write=false\nmerge_staging=false\nmerge_master=false\nallowed_issues=[101,102]\n')
        self.telegram = self.env.telegram
        self.telegram.add(GROUP, 1010, 'Ảnh bị lệch trên điện thoại', topic=9)
        self.journal = Path(self.env.tmp) / 'nexora-delivery-send.sqlite3'
        self.sender = NexoraSender(self.telegram, paths=self.paths, journal=self.journal, source_db=self.env.legacy,
                                    profile_path=self.profile, send_enabled=True, clock=self.clock, monotonic=self.clock)
        self.addCleanup(self.sender.close)

    def deliver(self):
        asyncio.run(self.sender.tick())

    def ready(self, *, queue=True):
        self.stage()
        self.approve(target='master')
        self.fe.merge(43)
        self.built(self.fe, 'master')
        self.samples()
        self.assertFalse(list(self.paths.outbox.iterdir()))
        self.live_result()
        self.assertEqual(self.view['state'], 'reply_wait', self.view)
        self.deliver()
        if queue:
            self.tick()

    def test_switch_off_keeps_a_verified_reply_for_manual_approval(self):
        self.automatic = False
        self.ready()
        self.deliver()
        self.tick()
        self.assertFalse(self.telegram.sent)
        self.assertEqual(self.view["state"], "reply_wait")
        self.assertIn("approve_send", self.view["actions"])
        draft = self.view["reply"]
        self.command("approve_send", draft_revision=draft["revision"], draft_sha=draft["draft_sha"],
                     source_sha=self.view["source"]["source_sha"])
        self.tick()
        self.deliver()
        self.assertEqual(len(self.telegram.sent), 1)

    def test_single_reply_and_duplicate_across_activation(self):
        self.ready()
        self.assertEqual(self.view['state'], 'reply_queued')
        self.deliver()
        self.tick()
        self.assertEqual(self.view['state'], 'replied')
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertEqual(self.telegram.sent[0]['reply_to'], 1010)
        self.assertEqual(self.telegram.sent[0]['chat'], GROUP)
        self.assertTrue(self.journal.exists())
        self.assertFalse(self.env.journal.exists())
        self.clock.advance(31)
        permit = next(p for p in map(files.read_json, self.paths.outbox.iterdir()) if p['kind'] == 'send')
        self.assertNotIn('final_sha', permit)
        self.assertEqual(self.sender.identity(permit), self.sender.identity(dict(permit, generation='9'*32, ticket=999)))
        files.write_json(self.paths.outbox / ('a'*32 + '.json'), dict(permit, id='a'*32))
        self.deliver()
        self.assertEqual(len(self.telegram.sent), 1)

    def test_lost_response(self):
        self.ready()
        self.telegram.send_error = TimeoutError()
        self.deliver()
        self.tick()
        self.clock.advance(31)
        self.tick()
        self.deliver()
        self.assertEqual(len(self.telegram.sent), 1)
        self.assertEqual(self.view['state'], 'reply_unknown')

    def test_release_reverted(self):
        self.ready()
        self.fe.refs['master'] = self.fe.commits[self.fe.refs['master']]['parents'][0]
        self.tick()
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_listener_restart_does_not_lose_the_reply(self):
        self.stage()
        self.approve(target='master')
        self.fe.merge(43)
        self.built(self.fe, 'master')
        self.samples()
        self.live_result()
        # Neither the question about the source message nor the reply is taken in time.
        for kind in ('verify', 'send'):
            before = set(self.paths.outbox.iterdir())
            self.clock.advance(70)
            self.tick()
            fresh = [files.read_json(p) for p in set(self.paths.outbox.iterdir()) - before]
            self.assertTrue(any(p['kind'] == kind for p in fresh), (kind, self.view["state"], self.view["reason"], fresh))
            self.deliver()
            self.tick()
        self.assertEqual(self.view['state'], 'replied', self.view)
        self.assertEqual(len(self.telegram.sent), 1)

    def test_removed_from_allowlist_after_claim(self):
        self.ready()
        claim = self.sender._claim
        def remove(p):
            stamp = claim(p)
            self.gates_file.write_text(self.gates_file.read_text().replace('[101,102]', '[102]'))
            return stamp
        with patch.object(self.sender, '_claim', remove):
            self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_missing_gates_prevent_sending(self):
        self.ready()
        self.gates_file.unlink()
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_unreadable_gates_prevent_sending(self):
        self.ready()
        self.gates_file.write_text('bad toml')
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_older_page_before_send_withdraws_master_proof(self):
        self.ready(queue=False)
        self.pages['fe', 'master']['last_modified'] = self.pages['fe', 'staging']['last_modified']
        self.tick()
        self.deliver()
        self.assertFalse(self.telegram.sent)
        self.assertNotIn('master', self.view['live'])
        self.assertIn('bản cũ', self.view['reason'])
        self.assertFalse((self.paths.view / 'releases/101.json').exists())
        self.built(self.fe, 'master')
        self.samples()
        self.assertEqual(self.view['live']['master']['verdict'], 'requested')

    def test_later_page_is_checked_only_when_issuing_a_send(self):
        self.ready(queue=False)
        self.built(self.fe, 'master')
        with patch('tg_triage.nexora_proof.page', wraps=self.page) as page:
            self.tick()
            self.tick()
            self.deliver()
            self.tick()
            page.assert_called_once_with(self.fe.repo, 'master')
        self.assertEqual(len(self.telegram.sent), 1)

    def test_stale_release_view(self):
        self.ready()
        path = self.paths.view / 'releases/101.json'
        files.write_json(path, dict(files.read_json(path), at=int(self.clock())-61))
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_source_moved(self):
        self.ready()
        self.telegram.add(GROUP, 1010, 'khác', topic=10)
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_changed_route(self):
        self.ready()
        self.env.write(self.profile, dict(actor=123, groups=[-33], ops_group=-44))
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_revocation_after_claim(self):
        self.ready()
        claim = self.sender._claim
        def stop(p):
            stamp = claim(p)
            gate.revoke(self.paths, 'ticket', N, dict(actor='admin'), lambda *a:None)
            return stamp
        with patch.object(self.sender, '_claim', stop):
            self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_closed_sender_requires_fresh_approval(self):
        self.sender.send_enabled = False
        self.ready()
        self.deliver()
        self.tick()
        self.sender.send_enabled = True
        self.tick()
        self.deliver()
        self.assertFalse(self.telegram.sent)
        self.assertIn('approve_send', self.view['actions'])
        reply = self.view['reply']
        self.command('approve_send', draft_revision=reply['revision'], draft_sha=reply['draft_sha'],
                     source_sha=self.view['source']['source_sha'])
        self.tick()
        self.deliver()
        self.assertEqual(len(self.telegram.sent), 1)

    def test_verify_required_before_send_and_proofs_cover_every_repo(self):
        self.ready()
        path = self.paths.view / 'releases/101.json'
        view = files.read_json(path)
        permit_path = next(p for p in self.paths.outbox.iterdir() if files.read_json(p)['kind'] == 'send')
        permit = files.read_json(permit_path)
        for source, value in [(permit_path, permit), (path, view)]:
            files.write_json(source, dict(value, versions={'be':'b'*40}))
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_sent_ticket_keeps_receipt_even_if_version_changes(self):
        self.ready()
        self.deliver()
        self.fe.refs['master']=self.fe.pulls[43]['base']['sha']
        self.tick()
        self.assertEqual(self.view['state'], 'replied')
        self.assertIn('đối soát', self.view['reason'])
        self.assertEqual(self.view['receipt']['message_id'], 7001)
        self.tick()
        self.deliver()
        self.assertEqual(len(self.telegram.sent), 1)

    def test_sender_off_until_reapproval_even_if_open_during_verification(self):
        self.gates['telegram_send'] = False
        self.stage()
        self.approve(target='master')
        self.fe.merge(43)
        self.built(self.fe, 'master')
        self.samples()
        self.live_result()
        self.deliver()
        self.gates['telegram_send'] = True
        self.tick()
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_changing_draft_before_merge_requires_original_frame(self):
        self.drafts()
        draft = self.view['reply']
        gate.revoke(self.paths, 'reply', N, dict(actor='admin'), lambda *a:None)
        text = files.frames()['completion'].replace('{mô tả}', 'bộ lọc')
        self.command('edit_draft', draft_revision=draft['revision'], text=text)
        self.tick()
        self.assertEqual(self.view['reply']['text'], text)
        self.assertEqual(self.view['reply']['origin'], 'owner')

    def test_missing_description_still_offers_edit(self):
        self.propose()
        self.report(revision=self.rev, digest=self.digest)
        import json
        report_file = self.env.review / 'issue-101.json'
        data = json.loads(report_file.read_bytes())
        data.pop('reply')
        self.env.write(report_file, data)
        self.tick()
        for target, number in [('staging', 42), ('master', 43)]:
            self.approve(target=target)
            self.fe.merge(number)
            self.built(self.fe, target)
            self.samples()
            self.live_result()
        self.deliver()
        self.tick()
        self.assertIn('edit_draft', self.view['actions'])
        self.assertFalse(self.telegram.sent)
        text = files.frames()['completion'].replace('{mô tả}', 'bộ lọc')
        gate.revoke(self.paths, 'reply', N, dict(actor='admin'), lambda *a:None)
        self.command('edit_draft', draft_revision=self.view['reply']['revision'], text=text)
        self.tick()
        self.deliver()
        self.assertFalse(self.telegram.sent)
        self.assertIn('approve_send', self.view['actions'])
        reply = self.view['reply']
        self.command('approve_send', draft_revision=reply['revision'], draft_sha=reply['draft_sha'],
                     source_sha=self.view['source']['source_sha'])
        self.tick()
        self.deliver()
        self.assertEqual(len(self.telegram.sent), 1)

    def test_edit_while_telegram_verifies_does_not_bypass_manual_approval(self):
        self.stage()
        self.approve(target='master')
        frame = files.frames()['completion']
        # Remove the description before the ticket becomes eligible.
        self.command('edit_draft', draft_revision=self.view['reply']['revision'], text=frame)
        self.tick()
        self.assertEqual(self.view['reply']['text'], frame)
        self.fe.merge(43)
        self.built(self.fe, 'master')
        self.samples()
        self.live_result()
        self.deliver()
        self.command('edit_draft', draft_revision=self.view['reply']['revision'],
                     text=frame.replace('{mô tả}', 'bộ lọc'))
        self.tick()
        self.deliver()
        self.assertFalse(self.telegram.sent)
        self.assertIn('approve_send', self.view['actions'])

    def test_admin_refuses_invalid_draft_without_revoking(self):
        self.drafts()
        before = gate.read_ledger(self.paths)
        status, _ = self.env.admin.command(dict(action='edit_draft', ticket=N, revision=self.view['revision'],
            payload=dict(draft_revision=self.view['reply']['revision'], text='https://host.invalid')), 'admin')
        self.assertEqual(status, 409)
        self.assertEqual(gate.read_ledger(self.paths), before)

    def test_invalid_description(self):
        self.drafts()
        reply = self.view['reply']
        gate.revoke(self.paths, 'reply', N, dict(actor='admin'), lambda *a:None)
        self.command('edit_draft', draft_revision=reply['revision'], text='https://host.invalid')
        self.tick()
        self.assertEqual(self.view['reply']['text'], reply['text'])


class Config(unittest.TestCase):
    def test_isolation(self):
        self.assertFalse(config._parse_delivery({})['delivery_nexora_enabled'])
        with self.assertRaises(config.ConfigError):
            config._parse_delivery(dict(delivery_nexora=dict(enabled=1)))
        cfg = SimpleNamespace(db_path='/tmp/never.db', delivery_nexora_enabled=False)
        with patch('tg_triage.delivery_send.Sender.__init__', side_effect=AssertionError) as init:
            self.assertIsNone(delivery_send.start(None, cfg, profile=NEXORA))
            init.assert_not_called()


class IndependentTasks(unittest.IsolatedAsyncioTestCase):
    async def test_nexora_start_error_does_not_cancel_microbig(self):
        from dataclasses import replace
        from tests.test_round3_settings import config as base
        from tests.test_delivery_service import Listener
        from unittest.mock import Mock
        active = Mock()
        def start(client, cfg, **options):
            if options.get('profile') == NEXORA:
                raise OSError('closed')
            return active, asyncio.create_task(asyncio.sleep(60))
        harness = Listener()
        try:
            with patch('tests.test_round3_settings.config', return_value=replace(base(), delivery_nexora_enabled=True)):
                started, alive = await harness.run_listener(enabled=True, start=start)
            self.assertTrue(alive)
            self.assertEqual(started.call_count, 2)
            active.close.assert_called_once()
        finally:
            harness.doCleanups()
