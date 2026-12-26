import asyncio
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.test_nexora_delivery_proof import Release
from tests.test_nexora_delivery_intake import GROUP, N, P
from tg_triage import config, delivery_files as files, delivery_gate as gate, delivery_send
from tg_triage.nexora_send import NexoraSender
from tg_triage.delivery_profiles import NEXORA


class Sender(Release):
    def setUp(self):
        super().setUp()
        self.telegram = self.env.telegram
        self.telegram.add(GROUP,1010,'Ảnh bị lệch trên điện thoại',topic=9)
        self.journal = Path(self.env.tmp) / 'nexora-delivery-send.sqlite3'
        self.sender = NexoraSender(self.telegram, paths=self.paths, journal=self.journal, source_db=self.env.legacy,
                                    profile_path=self.profile, send_enabled=True, clock=self.clock, monotonic=self.clock)
        self.addCleanup(self.sender.close)

    def deliver(self):
        asyncio.run(self.sender.tick())

    def ready(self):
        self.stage()
        self.approve(target='master')
        self.fe.merge(43)
        self.built(self.fe,'master')
        self.samples()
        self.assertFalse(list(self.paths.outbox.iterdir()))
        self.live_result()
        self.assertEqual(self.view['state'],'reply_wait',self.view)
        self.deliver()
        self.tick()

    def test_single_reply_and_duplicate_across_activation(self):
        self.ready()
        self.assertEqual(self.view['state'],'reply_queued')
        self.deliver()
        self.tick()
        self.assertEqual(self.view['state'],'replied')
        self.assertEqual(len(self.telegram.sent),1)
        self.assertEqual(self.telegram.sent[0]['reply_to'],1010)
        self.assertEqual(self.telegram.sent[0]['chat'],GROUP)
        self.assertTrue(self.journal.exists())
        self.assertFalse(self.env.journal.exists())
        self.clock.advance(31)
        permit = next(p for p in map(files.read_json,self.paths.outbox.iterdir()) if p['kind']=='send')
        self.assertNotIn('final_sha',permit)
        self.assertEqual(self.sender.identity(permit), self.sender.identity(dict(permit,generation='9'*32,ticket=999)))
        files.write_json(self.paths.outbox / ('a'*32+'.json'),dict(permit,id='a'*32))
        self.deliver()
        self.assertEqual(len(self.telegram.sent),1)

    def test_lost_response(self):
        self.ready()
        self.telegram.send_error = TimeoutError()
        self.deliver()
        self.tick()
        self.clock.advance(31)
        self.tick()
        self.deliver()
        self.assertEqual(len(self.telegram.sent),1)
        self.assertEqual(self.view['state'],'reply_unknown')

    def test_release_reverted(self):
        self.ready()
        self.fe.refs['master'] = self.fe.pulls[43]['base']['sha']
        self.tick()
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_stale_release_view(self):
        self.ready()
        path = self.paths.view / 'releases/101.json'
        files.write_json(path,dict(files.read_json(path),at=int(self.clock())-61))
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_source_moved(self):
        self.ready()
        self.telegram.add(GROUP,1010,'khác',topic=10)
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_changed_route(self):
        self.ready()
        self.env.write(self.profile,dict(actor=123,groups=[-33],ops_group=-44))
        self.deliver()
        self.assertFalse(self.telegram.sent)

    def test_revocation_after_claim(self):
        self.ready()
        claim = self.sender._claim
        def stop(p):
            stamp = claim(p)
            gate.revoke(self.paths,'ticket',N,dict(actor='admin'),lambda *a:None)
            return stamp
        with patch.object(self.sender,'_claim',stop):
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
        self.assertIn('approve_send',self.view['actions'])
        reply = self.view['reply']
        self.command('approve_send',draft_revision=reply['revision'],draft_sha=reply['draft_sha'],
                     source_sha=self.view['source']['source_sha'])
        self.tick()
        self.deliver()
        self.assertEqual(len(self.telegram.sent),1)

    def test_invalid_description(self):
        self.drafts()
        reply = self.view['reply']
        gate.revoke(self.paths,'reply',N,dict(actor='admin'),lambda *a:None)
        self.command('edit_draft',draft_revision=reply['revision'],text='https://host.invalid')
        self.tick()
        self.assertEqual(self.view['reply']['text'],reply['text'])


class Config(unittest.TestCase):
    def test_isolation(self):
        self.assertFalse(config._parse_delivery({})['delivery_nexora_enabled'])
        with self.assertRaises(config.ConfigError):
            config._parse_delivery(dict(delivery_nexora=dict(enabled=1)))
        cfg = SimpleNamespace(db_path='/tmp/never.db',delivery_nexora_enabled=False)
        with patch('tg_triage.delivery_send.Sender.__init__', side_effect=AssertionError) as init:
            self.assertIsNone(delivery_send.start(None,cfg,profile=NEXORA))
            init.assert_not_called()
