"""Rehearsal handoff. The storage actor validates pixels, this boundary checks identity and bytes."""
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tg_triage import code_repro_store as jobs, runtime_evidence as ev, runtime_handoff as v2
from tg_triage import rules_creation_store as intents, runtime_scenarios as web
from tg_triage.store import Store
from tests import test_runtime_scenarios as cases, test_runtime_evidence as pos
from tests.helpers import NOW, message


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        self.path = Path(self.enterContext(TemporaryDirectory())) / "preview.db"
        self.store = self.open()
        self.db = self.store.connection
        self.gateway = cases.Service()
        self.reads = []

    def open(self, **kw):
        store = Store(self.path, clock=lambda: self.now, recover_pending=False, **kw)
        self.addCleanup(store.close)
        return store

    def prepare(self, n=1, *, create=False, template="T01-01", hold=False, code_delta=True):
        job, intent = f"job-{n}", f"intent-{n}" if create else None
        msg = message(n, text="fixture")
        self.store.enqueue(msg)
        with self.store.transaction() as db:
            common = dict(job_id=job, source_refs=[(msg.chat_id, n)], now=self.now)
            if create:
                intents.insert_intent(db, intent_id=intent, topic_id=f"topic-{n}", caller="single",
                                      source_chat_id=msg.chat_id, anchor_message_id=n, repo=pos.REPO,
                                      plan={}, fingerprint="test", now=self.now)
                jobs.enqueue_create(db, intent_id=intent, **common)
            else:
                jobs.enqueue_followup(db, repo=pos.REPO, issue_number=n, append_chat_id=msg.chat_id,
                                      append_message_id=n, **common)
            self.assertEqual(jobs.claim_next_job(db, worker_epoch="e", now=self.now)["job_id"], job)
            if template:
                case, review, run = cases.example(template, job)
                case.sources, case.issue_number = [(1, msg)], None if create else n
                review = replace(review, case_sha=web.case_digest(case))
                if not code_delta:
                    run = replace(run, evidence=None, delta=None)
                plan = cases.select(case, replace(review, case_sha="0" * 64) if hold else review, run)
            else:
                run = pos.terminal(job)
                plan = ev.Plan("rehearse", "pos-services-catalog")
            self.assertTrue(jobs.finish_job(db, job, "e", run, now=self.now, evidence_plan=plan))
        row = ev._row(self.db, job)
        return v2.Key(job, run.run_id, row["runtime_id"], "e", pos.REPO,
                      intent_id=intent, issue_number=None if create else n)

    def run_web(self, **kwargs):
        key = self.prepare(**kwargs)
        self.assertTrue(ev.step(self.store, self.gateway, rehearsal=True))
        return key

    def read(self, b, name):
        self.assertFalse(self.db.in_transaction)
        self.reads.append(name)
        return self.gateway.proofs[b["capture_id"]], self.gateway.images[b["capture_id"]][name]

    def test_only_verified_create_reopens_as_an_internal_preview(self):
        k = self.prepare(create=True)
        self.assertIsNone(v2.preview(self.store, k, read=self.read))
        self.assertFalse(self.reads)
        self.assertTrue(ev.step(self.store, self.gateway, rehearsal=True))
        ro = self.open(read_only=True)
        d = v2.preview(ro, k, read=self.read)
        self.assertEqual(d.schema, "code_repro/v2")
        self.assertEqual((d.operation, d.v1_run_id, d.runtime_id), ("CREATE", k.run_id, k.runtime_id))
        self.assertEqual(d.decision.verdict, "NOT_OBSERVED")
        self.assertEqual(d.decision.actor, "public")
        self.assertFalse(d.publication)
        self.assertEqual(tuple(self.reads), tuple(pos.NAMES))
        self.assertEqual(tuple(i.name for i in d.images), tuple(pos.NAMES))
        self.assertEqual(ro.connection.total_changes, 0)
        self.assertIsNone(self.db.execute("SELECT published_at FROM code_repro_runs").fetchone()[0])
        self.assertNotIn(ev._row(self.db, k.job_id)["token"], repr(d))
        self.assertNotIn("synthetic-", repr(d))

    def test_append_without_source_delta_still_has_observable_changes(self):
        first = self.run_web(code_delta=False)
        self.gateway.stale = True
        second = self.run_web(n=2, code_delta=False)
        a, b = [v2.preview(self.store, k, read=self.read) for k in (first, second)]
        self.assertEqual((a.operation, b.operation), ("APPEND", "APPEND"))
        self.assertFalse(b.publication or b.code_changed)
        self.assertIsNone(b.evidence_sha)
        self.assertEqual(v2.semantic_changes(a.decision, b.decision), ("verdict", "observation"))
        self.assertEqual(v2.semantic_changes(a.decision, replace(a.decision, version="later")), ())
        self.assertEqual(v2.semantic_changes(a.decision, replace(a.decision, actor="staff", step=0)),
                         ("actor", "step"))

    def test_equivalent_observation_ignores_job_sample_and_image_hash(self):
        a, b = [v2.preview(self.store, self.run_web(n=n), read=self.read) for n in (1, 2)]
        self.assertNotEqual(a.images[0].sha256, b.images[0].sha256)
        self.assertNotEqual(a.checkpoint, b.checkpoint)
        self.assertEqual(v2.semantic_changes(a.decision, b.decision), ())

    def test_wrong_target_epoch_or_job_never_reads_storage(self):
        k = self.run_web()
        other = self.run_web(n=2, template="T04-01")
        for patch in (dict(job_id=other.job_id), dict(run_id=other.run_id), dict(runtime_id=other.runtime_id),
                      dict(worker_epoch="stale"), dict(repo="another/repo"), dict(intent_id="override"),
                      dict(issue_number=2), dict(issue_number=True), dict(issue_number=1.0)):
            self.assertIsNone(v2.preview(self.store, replace(k, **patch), read=self.read), patch)
        self.assertFalse(self.reads)

    def test_wrong_create_intent_or_cross_kind(self):
        k = self.run_web(create=True)
        for bad in (replace(k, intent_id="another"), replace(k, issue_number=1),
                    replace(k, issue_number=1, intent_id=None)):
            self.assertIsNone(v2.preview(self.store, bad, read=self.read))
        self.assertFalse(self.reads)

    def test_reader_must_return_both_bound_originals(self):
        k = self.run_web()
        other = self.run_web(n=2)
        foreign = ev._binding(ev._row(self.db, other.job_id))
        def swapped(b, n):
            return b, self.read(b, next(f for f in pos.NAMES if f != n))[1]
        def missing(b, n):
            if n == pos.NAMES[1]:
                raise OSError("sensitive path")
            return self.read(b, n)
        for read in (swapped, missing, lambda b, n: (foreign, self.read(b, n)[1]),
                     lambda b, n: (b, self.read(b, n)[1] + b"!")):
            self.assertIsNone(v2.preview(self.store, k, read=read))

    def test_mismatched_v1_content_not_exposed(self):
        k = self.run_web()
        with self.store.transaction() as db:
            db.execute("UPDATE code_repro_runs SET evidence='untrusted'")
        self.assertIsNone(v2.preview(self.store, k, read=self.read))
        self.assertFalse(self.reads)

    def test_missing_runtime_does_not_reopen_v1(self):
        k = self.run_web()
        with self.store.transaction() as db:
            db.execute("DELETE FROM code_repro_runtime")
        self.assertIsNone(v2.preview(self.store, k, read=self.read))
        self.assertIsNone(self.db.execute(f"SELECT 1 FROM code_repro_jobs j WHERE {jobs.V1_READY}").fetchone())
        self.assertFalse(self.reads)

    def test_edit_via_another_connection_during_last_read_discards_pair(self):
        k = self.run_web()
        writer = self.open()
        def edit(b, n):
            answer = self.read(b, n)
            if n == pos.NAMES[1]:
                with writer.transaction() as db:
                    db.execute("UPDATE code_repro_runs SET evidence='tampered'")
            return answer
        self.assertIsNone(v2.preview(self.store, k, read=edit))
        self.assertEqual(tuple(self.reads), tuple(pos.NAMES))

    def test_new_message_during_storage_read_does_not_block_an_independent_job(self):
        k = self.run_web()
        writer = self.open()
        def receive(b, n):
            if n == pos.NAMES[0]:
                writer.enqueue(message(91, text="other"))
            return self.read(b, n)
        self.assertEqual(v2.preview(self.store, k, read=receive).decision.verdict, "NOT_OBSERVED")

    def test_trigger_loss_never_restores_permission(self):
        k = self.run_web()
        with self.store.transaction() as db:
            db.execute("DROP TRIGGER code_repro_runtime_attestation")
        self.assertIsNone(v2.preview(self.store, k, read=self.read))
        self.assertFalse(self.reads)

    def test_timeout_never_uses_storage(self):
        k = self.prepare(template="T02-02")
        self.now += timedelta(minutes=15)
        ev.step(self.store, self.gateway, rehearsal=True)
        d = v2.preview(self.store, k, read=self.read)
        self.assertEqual((d.decision.verdict, d.decision.reason), ("BLOCKED", "QUEUE_TIMEOUT"))
        self.assertEqual(d.images, ())
        self.assertFalse(self.reads or d.publication)

    def test_unreviewed_does_not_assume_pos(self):
        k = self.prepare(hold=True)
        d = v2.preview(self.store, k, read=self.read)
        self.assertEqual((d.decision.verdict, d.decision.reason), ("BLOCKED", "REVIEW_REQUIRED"))
        self.assertIsNone(d.decision.module_id)
        self.assertFalse(d.images or d.publication or self.reads)

    def test_pos_observation_and_legacy_sentinel(self):
        k = self.prepare(template=None)
        helper = pos.RuntimeTests()
        helper.service = pos.Supervisor()
        self.assertTrue(ev.step(self.store, helper.fixture("gel"), rehearsal=True))
        d = v2.preview(self.store, k, read=lambda b, n: (b, pos.BLOBS[n]))
        self.assertEqual(d.decision.verdict, "NOT_REPRODUCED")
        self.assertFalse(d.publication)
        self.assertEqual(d.decision.module_id, "pos-services-catalog")
        self.assertEqual(len(d.images), 2)


    def test_preview_never_starts_the_v1_creation_wait_clock(self):
        from types import SimpleNamespace as NS
        from tg_triage.pipeline import Pipeline
        from tg_triage.rules_creation_flow import _next_creation

        k = self.run_web(create=True)
        pipeline = NS(store=self.store, github=object(), notice_sender=object(), _creation_busy_skips={},
                      config=NS(mode="live", code_repro=NS(enabled=True), max_issues_per_hour=10))
        self.assertIsNotNone(v2.preview(self.store, k, read=self.read))
        for _ in range(6):
            self.assertIsNone(Pipeline._observe_creation_wait(pipeline, {message(1).chat_id}))
        self.assertFalse(pipeline._creation_busy_skips)
        self.assertIsNone(_next_creation(pipeline, set(), None))
        self.assertIsNone(self.db.execute("SELECT eligible_since FROM rules_creation_intents").fetchone()[0])

    def test_preview_does_not_queue_a_comment_or_promote_a_real_board(self):
        from types import SimpleNamespace as NS
        from tg_triage.code_repro_board import enqueue_promote
        from tg_triage.code_repro_comments import CommentWorker
        from tests import test_code_repro_board as board

        f = board.BoardWorkerTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        msg = message(79, text="fixture")
        f.store.enqueue(msg)
        case, review, run = cases.example("T02-02", "follow")
        case.sources, case.issue_number, case.repo = [(1, msg)], 7, board.REPO.lower()
        run = replace(run, status_target="Todo")
        plan = cases.select(case, replace(review, case_sha=web.case_digest(case)), run)
        with f.store.transaction() as db:
            jobs.enqueue_followup(db, job_id="follow", repo=board.REPO, issue_number=7,
                                  append_chat_id=msg.chat_id, append_message_id=79,
                                  source_refs=[(msg.chat_id, 79)], now=NOW)
            job = jobs.claim_next_job(db, worker_epoch="e", now=NOW)
            self.assertTrue(jobs.finish_job(db, "follow", "e", run, evidence_plan=plan, now=NOW))
        self.assertTrue(ev.step(f.store, self.gateway, rehearsal=True))
        row = ev._row(f.store.connection, "follow")
        key = v2.Key("follow", run.run_id, row["runtime_id"], "e", job["repo"], issue_number=7)
        self.assertIsNotNone(v2.preview(f.store, key, read=self.read))
        worker = CommentWorker(f.store, NS(repo=job["repo"]), f.settings)
        self.assertIsNone(worker._next_publication())
        with f.store.transaction() as db:
            self.assertFalse(enqueue_promote(db, job=job, run=run, now=NOW, board=f.settings.code_repro.board))
            self.assertIsNone(db.execute("SELECT 1 FROM code_repro_board_ops WHERE kind='promote'").fetchone())

    def test_held_append_preserves_order_but_other_issue_can_proceed(self):
        k = self.run_web()
        self.assertFalse(v2.preview(self.store, k, read=self.read).publication)
        for n, number in [(91, 1), (92, 2)]:
            msg = message(n, text="new follow-up")
            self.store.enqueue(msg)
            with self.store.transaction() as db:
                jobs.enqueue_followup(db, job_id=str(n), repo=k.repo, issue_number=number,
                                      append_chat_id=msg.chat_id, append_message_id=n,
                                      source_refs=[(msg.chat_id, n)], now=NOW + timedelta(seconds=n))
        self.assertEqual(jobs.next_eligible_job(self.db)["job_id"], "92")
