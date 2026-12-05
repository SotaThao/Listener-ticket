from dataclasses import asdict, replace
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from tests.helpers import FAKE_TOKEN, NOW
from tg_triage import code_repro_store as jobs
from tg_triage import rules_creation_store as creation
from tg_triage.code_repro_board import BoardWorker, enqueue_promote
from tg_triage.config import CodeReproBoardConfig, CodeReproConfig
from tg_triage.github_projects import BoardRef, ItemState, ProjectsError, ResolvedBoard
from tg_triage.secret_verify import ProjectsCapability, ProjectsCapabilityProbe
from tg_triage.store import Store

REPO = 'Owner/Repo'
REF = BoardRef('user', 'SotaThao', 1, 'Status', 'Todo', 'Define')
BOARD = ResolvedBoard('project', 'status', {'Todo': 'todo', 'Define': 'define'})
EMPTY = ItemState('item', 'content', False, None, '2026-12-05T01:00:00Z')
DEFINED = replace(EMPTY, option_id='define', field_value_id='value', updated_at='2026-12-05T01:00:01Z')
TODO = replace(DEFINED, option_id='todo', updated_at='2026-12-05T01:00:02Z')


class BoardWorkerTests(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        self.path = Path(self.enterContext(TemporaryDirectory())) / 'projects.sqlite'
        self.store = self.enterContext(self.make_store())
        self.settings = SimpleNamespace(mode='live', code_repro=CodeReproConfig(
            enabled=True, board=CodeReproBoardConfig(enabled=True),
        ))
        self.item = None
        self.state = 'open'
        self.write_targets = []
        self.projects = Mock(spec=['resolve_board', 'locate_item', 'add_item', 'read_item', 'set_status'])
        self.projects.resolve_board.return_value = BOARD
        self.projects.locate_item.side_effect = lambda rb, content: self.item
        self.projects.read_item.side_effect = self.read_item
        self.projects.add_item.side_effect = self.add_item
        self.projects.set_status.side_effect = self.set_status
        self.github = SimpleNamespace(repo=REPO, issue_node=Mock(return_value=EMPTY.content_id),
                                      lifecycle_snapshot=Mock(side_effect=self.lifecycle))
        self.worker = self.make_worker()
        with self.store.transaction() as db:
            creation.insert_intent(db, intent_id='intent', topic_id='topic', caller='single', source_chat_id=-1,
                                   anchor_message_id=1, repo=REPO, plan={}, fingerprint='fp', now=NOW)
            jobs.enqueue_create(db, job_id='create', intent_id='intent', source_refs=[(-1, 1)], now=NOW)
            jobs.claim_next_job(db, worker_epoch='fixture', now=NOW)
            jobs.finish_job(db, 'create', 'fixture', jobs.TerminalRun('created', 'ok'), now=NOW)
            stamp = creation.utc_timestamp(NOW)
            db.execute("UPDATE code_repro_runs SET issue_number=7,published_at=? WHERE job_id='create'", (stamp,))
            db.execute("""INSERT INTO code_repro_board_ops
                (job_id,kind,repo,issue_number,stage,status,board_snapshot,created_at)
                VALUES('create','initial',?,7,'locate','queued',?,?)""",
                (REPO, creation.encode_record(dict(asdict(self.settings.code_repro.board), status_target='Define')),
                 stamp))

    def make_store(self):
        from contextlib import closing
        return closing(Store(self.path, clock=lambda: self.now, recover_pending=False))

    def make_worker(self, store=None):
        return BoardWorker(store or self.store, self.github, self.projects, self.settings)

    def next_stage(self, job='create'):
        row = self.row(job)
        return row['status'], row['stage']

    def row(self, job='create'):
        return self.store.connection.execute('SELECT * FROM code_repro_board_ops WHERE job_id=?', (job,)).fetchone()

    def receipt(self, job='create'):
        return json.loads(self.row(job)['receipt'])

    def recorded_reservation(self, stage, option=None):
        # A different connection can see the reservation during the simulated
        # network call, so the caller has committed it.
        db = sqlite3.connect(self.path)
        try:
            self.assertIsNotNone(db.execute("""SELECT 1 FROM code_repro_board_ops
               WHERE stage=? AND status='reserved' AND (? IS NULL OR option_id=?)
                 AND project_id=? AND field_id=? AND content_id=? AND read_snapshot IS NOT NULL""",
                (stage, option, option, BOARD.project_id, BOARD.field_id, EMPTY.content_id)).fetchone())
        finally:
            db.close()
        self.assertFalse(self.store.connection.in_transaction)

    def add_item(self, rb, content):
        self.recorded_reservation('add')
        self.assertEqual((rb, content), (BOARD, EMPTY.content_id))
        self.item = EMPTY
        return self.item.item_id

    def set_status(self, rb, item, option):
        self.recorded_reservation('set', option)
        self.assertEqual((rb, item), (BOARD, EMPTY.item_id))
        self.write_targets.append(option)
        self.item = {'define': DEFINED, 'todo': TODO}[option]

    def read_item(self, rb, item):
        self.assertEqual((rb, item), (BOARD, EMPTY.item_id))
        if self.item is None:
            raise ProjectsError('not_found', True)
        return self.item

    def lifecycle(self, number):
        self.assertFalse(self.store.connection.in_transaction)
        return dict(repo=REPO, number=number, state=self.state)

    def followup(self, *, board=None, delta=True, target='Todo'):
        run = jobs.TerminalRun('updated', 'ok', delta={'new': True} if delta else None, status_target=target)
        with self.store.transaction() as db:
            jobs.enqueue_followup(db, job_id='followup', repo=REPO, issue_number=7, append_chat_id=-1,
                                  append_message_id=2, source_refs=[(-1, 2)], now=NOW)
            job = jobs.claim_next_job(db, worker_epoch='fixture', now=NOW)
            self.assertEqual(job['job_id'], 'followup')
            self.assertTrue(jobs.finish_job(db, 'followup', 'fixture', run, now=NOW))
            return enqueue_promote(db, job=job, run=run, now=self.now,
                                   board=board or self.settings.code_repro.board)

    def finish_initial(self):
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.next_stage(), ('queued', 'add'))
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.next_stage(), ('queued', 'set'))
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.next_stage(), ('done', 'set'))
        self.assertEqual(self.receipt()['outcome'], 'updated')

    def test_exact_initial_then_promotion(self):
        self.assertTrue(self.followup())
        self.finish_initial()
        self.assertEqual(self.next_stage('followup'), ('queued', 'locate'))
        self.assertEqual(self.receipt()['item'], asdict(DEFINED))
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.next_stage('followup'), ('queued', 'set'))
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.next_stage('followup'), ('done', 'set'))
        self.assertEqual(self.receipt('followup'), dict(outcome='updated', item=asdict(TODO), write_ack=True))
        self.assertFalse(self.worker.tick())
        self.assertEqual(self.write_targets, ['define', 'todo'])
        self.projects.add_item.assert_called_once_with(BOARD, EMPTY.content_id)

    def test_existing_define_is_converged_and_cannot_authorize_promotion(self):
        self.item = DEFINED
        self.assertTrue(self.followup())
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.receipt()['outcome'], 'converged')
        self.assertFalse(self.receipt()['write_ack'])
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.row('followup')['reason_code'], 'define_unproven')
        self.projects.add_item.assert_not_called()
        self.projects.set_status.assert_not_called()

    def test_existing_status_assigned_between_locate_and_mutation_is_preserved(self):
        self.item = EMPTY
        self.assertTrue(self.worker.tick())
        self.item = TODO
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.row()['reason_code'], 'status_preserved')
        self.assertEqual(self.receipt()['item'], asdict(TODO))
        self.projects.set_status.assert_not_called()

    def test_restart_after_add_writes_only_the_never_reserved_set(self):
        self.assertTrue(self.worker.tick())

        def applied_then_crash(rb, content):
            self.add_item(rb, content)
            raise SystemExit()

        self.projects.add_item.side_effect = applied_then_crash
        with self.assertRaises(SystemExit):
            self.worker.tick()
        self.assertEqual(self.next_stage(), ('reserved', 'add'))
        self.now += timedelta(minutes=6)
        with self.make_store() as reopened:
            worker = self.make_worker(reopened)
            self.assertTrue(worker.tick())
            self.assertEqual(self.next_stage(), ('queued', 'set'))
            self.assertEqual(json.loads(self.row()['read_snapshot'])['add_receipt'],
                             dict(item_id='item', write_ack=False))
            self.assertTrue(worker.tick())
            self.assertFalse(worker.tick())
        self.projects.add_item.assert_called_once()
        self.projects.set_status.assert_called_once()

    def test_lost_promotion_response_converges_without_bot_credit(self):
        self.finish_initial()
        self.assertTrue(self.followup())
        self.assertTrue(self.worker.tick())

        def uncertain(rb, item, option):
            self.set_status(rb, item, option)
            raise ProjectsError('ambiguous', False)

        self.projects.set_status.side_effect = uncertain
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.receipt('followup')['outcome'], 'converged')
        self.assertFalse(self.receipt('followup')['write_ack'])
        self.assertFalse(self.worker.tick())
        self.assertEqual(self.write_targets, ['define', 'todo'])
    def test_human_status_change_after_reservation_prevents_promotion(self):
        self.finish_initial()
        self.assertTrue(self.followup())
        self.assertTrue(self.worker.tick())
        changed = replace(DEFINED, updated_at='2026-12-05T01:00:03Z')

        def changed_during_reservation(rb, item):
            self.recorded_reservation('set', 'todo')
            return changed

        self.projects.read_item.side_effect = changed_during_reservation
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.row('followup')['reason_code'], 'status_changed')
        self.assertEqual(self.receipt('followup')['item'], asdict(changed))
        self.assertEqual(self.write_targets, ['define'])

    def test_human_status_after_ack_is_reported_and_never_undone(self):
        self.finish_initial()
        self.assertTrue(self.followup())
        self.assertTrue(self.worker.tick())
        changed = replace(DEFINED, option_id='unowned', updated_at='2026-12-05T01:00:03Z')

        def set_and_then_changed(rb, item, option):
            self.set_status(rb, item, option)
            self.item = changed

        self.projects.set_status.side_effect = set_and_then_changed
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.next_stage('followup'), ('failed', 'set'))
        self.assertEqual(self.row('followup')['reason_code'], 'status_overwritten')
        self.assertEqual(self.receipt('followup')['item'], asdict(changed))
        self.assertFalse(self.worker.tick())
        self.assertEqual(self.write_targets, ['define', 'todo'])

    def test_expired_reservation_claimed_during_read_cannot_send_mutation(self):
        self.finish_initial()
        self.assertTrue(self.followup())
        self.assertTrue(self.worker.tick())
        reclaimed = False

        def delayed_preflight(rb, item):
            nonlocal reclaimed
            if not reclaimed:
                reclaimed = True
                self.now += timedelta(minutes=6)
                self.assertTrue(self.make_worker().tick())
            return DEFINED

        self.projects.read_item.side_effect = delayed_preflight
        self.assertTrue(self.worker.tick())
        self.assertTrue(reclaimed)
        self.assertEqual(self.next_stage('followup'), ('ambiguous', 'set'))
        self.assertEqual(self.row('followup')['reason_code'], 'set_unconfirmed')
        self.assertEqual(self.write_targets, ['define'])

    def test_shutdown_after_last_read_leaves_only_readback_on_restart(self):
        self.finish_initial()
        self.assertTrue(self.followup())
        self.assertTrue(self.worker.tick())
        stop = Event()
        worker = BoardWorker(self.store, self.github, self.projects, self.settings, stopped=stop.is_set)

        def stop_after_read(rb, item):
            self.recorded_reservation('set', 'todo')
            stop.set()
            return DEFINED

        self.projects.read_item.side_effect = stop_after_read
        self.assertTrue(worker.tick())
        self.assertEqual(self.next_stage('followup'), ('reserved', 'set'))
        self.assertFalse(worker.tick())
        self.assertEqual(self.write_targets, ['define'])
        self.now += timedelta(minutes=6)
        self.projects.read_item.side_effect = self.read_item
        with self.make_store() as reopened:
            self.assertTrue(self.make_worker(reopened).tick())
        self.assertEqual(self.next_stage('followup'), ('ambiguous', 'set'))
        self.assertEqual(self.write_targets, ['define'])

    def test_issue_closed_immediately_before_promote_leaves_status_defined(self):
        self.finish_initial()
        self.assertTrue(self.followup())
        self.assertTrue(self.worker.tick())
        self.state = 'closed'
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.row('followup')['reason_code'], 'issue_closed')
        self.assertEqual(self.write_targets, ['define'])

    def test_acknowledged_set_recovers_readonly_while_disabled(self):
        self.item = EMPTY
        self.assertTrue(self.worker.tick())

        def set_and_fail_read(rb, item, option):
            self.set_status(rb, item, option)
            self.projects.read_item.side_effect = SystemExit()

        self.projects.set_status.side_effect = set_and_fail_read
        with self.assertRaises(SystemExit):
            self.worker.tick()
        self.assertEqual(self.next_stage(), ('reserved', 'set'))
        self.assertTrue(self.receipt()['write_ack'])
        self.assertFalse(self.worker.tick())
        self.now += timedelta(minutes=6)
        self.projects.read_item.side_effect = self.read_item
        self.settings.mode = 'dry-run'
        with self.make_store() as reopened:
            self.assertTrue(self.make_worker(reopened).tick())
        self.assertEqual(self.receipt()['outcome'], 'updated')
        self.projects.set_status.assert_called_once()

    def test_pinned_initial_stays_on_original_board_after_config_switch(self):
        self.settings.code_repro = replace(self.settings.code_repro, board=replace(
            self.settings.code_repro.board, owner_type='organization', owner='vlink-group', number=51,
        ))
        self.assertFalse(self.followup())
        self.finish_initial()
        self.assertTrue(all(args.args == (REF,) for args in self.projects.resolve_board.call_args_list))
        self.assertIsNone(self.row('followup'))
        self.assertFalse(self.worker.tick())

    def test_ambiguous_add_disappearance_exhausts_readback_without_readd(self):
        self.assertTrue(self.worker.tick())
        self.projects.add_item.side_effect = ProjectsError('ambiguous', False)
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.next_stage(), ('ambiguous', 'add'))
        self.assertEqual(self.row()['reason_code'], 'add_unconfirmed')
        with self.assertLogs('tg_triage.code_repro_board', level='WARNING') as logs:
            for _ in range(4):
                self.now += timedelta(minutes=5)
                self.assertTrue(self.worker.tick())
        self.assertIsNone(self.row()['next_at'])
        self.assertEqual(self.row()['attempts'], 5)
        self.assertIn('needs Owner review', logs.output[0])
        self.assertFalse(self.worker.tick())
        self.projects.add_item.assert_called_once()
        self.projects.set_status.assert_not_called()

    def test_read_rate_limit_waits_for_retry_after(self):
        self.projects.resolve_board.side_effect = [ProjectsError('rate_limited', True, retry_after_s=120), BOARD]
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.row()['next_at'], creation.utc_timestamp(NOW + timedelta(seconds=120)))
        self.now += timedelta(seconds=119)
        self.assertFalse(self.worker.tick())
        self.now += timedelta(seconds=1)
        self.assertTrue(self.worker.tick())
        self.assertEqual(self.next_stage(), ('queued', 'add'))

    def test_disabled_queued_worker_never_calls_projects_or_issue_read(self):
        self.settings.mode = 'dry-run'
        self.assertFalse(self.worker.tick())
        self.assertEqual(self.next_stage(), ('queued', 'locate'))
        self.assertEqual(self.projects.mock_calls, [])
        self.github.issue_node.assert_not_called()

    def test_lazy_classic_scope_check_reuses_board_read_and_stops_only_board(self):
        factory = Mock()
        scopes = Mock(return_value='repo, read:project')
        probe = ProjectsCapabilityProbe(FAKE_TOKEN, projects_factory=factory, scopes_probe=scopes)
        worker = BoardWorker(self.store, self.github, self.projects, self.settings, capability=probe)
        self.settings.mode = 'dry-run'
        self.assertFalse(worker.tick())
        self.assertIsNone(worker.projects_capability)
        scopes.assert_not_called()
        self.projects.resolve_board.assert_not_called()
        self.settings.mode = 'live'
        self.assertTrue(worker.tick())
        self.assertEqual(worker.projects_capability, ProjectsCapability(True, 'scope_missing', 'read_verified'))
        self.assertEqual(self.row()['reason_code'], 'forbidden')
        self.assertEqual(self.row()['status'], 'failed')
        self.projects.resolve_board.assert_called_once_with(REF)
        factory.assert_not_called()
        scopes.assert_called_once_with(FAKE_TOKEN)
        self.github.issue_node.assert_not_called()
        self.projects.add_item.assert_not_called()
        self.projects.set_status.assert_not_called()

    def test_followup_without_delta_has_no_promotion(self):
        self.assertFalse(self.followup(delta=False))
        self.assertIsNone(self.row('followup'))


class ProjectsCapabilityTests(unittest.TestCase):
    def test_probe_reads_board_and_separates_scope_from_write_access(self):
        factory = Mock()
        scopes = Mock(return_value='repo, project')
        probe = ProjectsCapabilityProbe(FAKE_TOKEN, projects_factory=factory, scopes_probe=scopes)
        board = CodeReproBoardConfig(enabled=True)
        self.assertEqual(probe.verify(board), ProjectsCapability(True, 'write_unconfirmed', 'read_verified'))
        self.assertEqual(probe.verify(board), ProjectsCapability(True, 'write_unconfirmed', 'read_verified'))
        factory.assert_called_once_with(FAKE_TOKEN, timeout=10)
        factory.return_value.resolve_board.assert_called_once_with(REF)
        self.assertEqual(len(factory.return_value.mock_calls), 1)
        scopes.assert_called_once_with(FAKE_TOKEN)
        scopes.return_value = 'repo, read:project'
        self.assertEqual(probe.verify(replace(board, number=2)), ProjectsCapability(True, 'scope_missing', 'read_verified'))

    def test_forbidden_projects_has_independent_read_result(self):
        factory = Mock()
        factory.return_value.resolve_board.side_effect = ProjectsError('forbidden', True)
        probe = ProjectsCapabilityProbe(FAKE_TOKEN, projects_factory=factory, scopes_probe=lambda _: None)
        self.assertEqual(probe.verify(CodeReproBoardConfig(enabled=True)),
                         ProjectsCapability(False, 'write_unconfirmed', 'forbidden'))
