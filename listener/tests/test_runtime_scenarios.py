"""SQLite/worker contracts for host-reviewed Webapp rehearsals. No browser or live service."""

import hashlib
import json
import sqlite3
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

from tg_triage import code_repro_store as jobs, runtime_evidence as ev, runtime_scenarios as web
from tg_triage.code_tools import ALLOWED_REFS, GITHUB_REPOS
from tg_triage.gd2_transport import OperationUncertain, validate_binding
from tg_triage.runtime_scope import ScopeResult
from tg_triage.store import Store
from tests import test_runtime_evidence as legacy
from tests.helpers import NOW, message


def example(key="T01-01", job="case-1"):
    spec = web.TEMPLATES[key]
    case = NS(job_id=job, kind="bug", facts={}, sources=[(1, message(1, text="fixture"))],
              repo=legacy.REPO, issue_number=1)
    r = web.Review(job, web.case_digest(case), key, web.VERSION, spec.module_id, spec.actor,
                   spec.route, spec.action, spec.flow_sha, key, "router")
    pins = {k: dict(target=k, ref=ALLOWED_REFS[k], sha40=sha, stale=False)
            for k, sha in (("fe_webapp", web.FE), ("be", web.BE))}
    result = dict(platform="webapp", conclusion="matched", confidence="high",
                  modules=[dict(target="fe_webapp", id=spec.module_id)],
                  excerpts=[{"target": "fe_webapp", "path": spec.source, "from": spec.line, "to": spec.line}])
    return case, r, jobs.TerminalRun("run-" + job, "ok", pins=pins, catalog_sha=web.CATALOG,
                                    result=result, evidence="synthetic", delta={"added": True})


def select(case, review, run):
    commits = {"fe_webapp": web.FE, "be": web.BE}
    repos = {GITHUB_REPOS[t]: NS(refs={ALLOWED_REFS[t]: sha}) for t, sha in commits.items()}
    spec = web.TEMPLATES[review.key] if review.key in web.TEMPLATES else web.TEMPLATES["T01-01"]
    catalog = NS(commits=commits, sha256=web.CATALOG, _get_module=lambda t, key: {"fe_paths": [spec.source]},
                 resolve_webapp=lambda **kw: ScopeResult(spec.module_id, "selected", (spec.module_id,)))
    policy = web.TrialPolicy(catalog, [review])
    with patch("tg_triage.codegraph_indexer.read_ready_sync_status", return_value=NS(repos=repos)):
        return policy.choose(case.job_id, "e", case, run, status_path="unused", transport="router")


def sequence(key):
    return [dict(action=a, scope=b, state=c, complete=True, stable=True)
            for a, b, c in web.TEMPLATES[key].steps]


class Service:
    def __init__(self, *, stale=False):
        self.calls, self.stale, self.proofs, self.images = [], stale, {}, {}

    def __call__(self, op, b):
        self.calls.append((op, b["stage"]))
        token = b["capture_id"]
        key = b["scenario"]["key"]
        spec = web.TEMPLATES[key]
        if op == "capture":
            assert token not in self.proofs
            self.proofs[token] = b
            self.images[token] = {n: data + token.encode() for n, data in legacy.BLOBS.items()}
        files = {name: legacy.meta(data) for name, data in self.images[token].items()}
        report = dict(host="gw-01", uid=966 if op == "capture" else 967, mode=b["mode"],
                      publication=False, run=token, binding_sha=web.digest(b))
        if op == "capture":
            hashes = {n: meta["sha256"] for n, meta in files.items()}
            samples = sequence(key)
            if self.stale:
                samples[-1]["state"] = spec.stale
            report.update(result="STAGED", stage="finish", flowVerified=True, paired=True, child_exit=0,
                          trace=False, persistent_profile=False, captures=files,
                          observation=dict(sha256=hashes, sample_id=web.sample_digest(b, hashes, samples, list(spec.replies)),
                                           replies=list(spec.replies), steps=samples))
            return dict(binding=b, capture=report, receipt=None)
        report.update(action=op, status="STORED" if op == "ingest" else "VERIFIED", hold="UNKNOWN",
                      invocation=hashlib.sha256((op + token).encode()).hexdigest()[:32],
                      files={n: {f: v[f] for f in ("sha256", "size")} for n, v in files.items()})
        return dict(binding=self.proofs[token], capture=None, receipt=report)


class ScenarioTests(unittest.TestCase):
    def test_no_implicit_pos(self):
        with self.assertRaises(TypeError):
            ev.Plan("rehearse")

    def test_selection_and_holds(self):
        for key in web.TEMPLATES:
            c, r, run = example(key)
            self.assertEqual(web.decode(select(c, r, run).record)["key"], key)
            for field in vars(r):
                bad = replace(r, **{field: "not-this-job"})
                self.assertIn("hold", web.decode(select(c, bad, run).record), field)
            with self.assertRaises(ValueError):
                web.TrialPolicy(None, [r, r])
            c.facts["observed"] = "changed"
            self.assertIn("hold", web.decode(select(c, r, run).record))

    def test_source_drift_and_missing_action(self):
        c, r, run = example()
        for target in ("be", "fe_webapp"):
            for changes in (dict(stale=True), dict(sha40="c"*40), dict(ref="other")):
                pins = run.pins | {target: run.pins[target] | changes}
                self.assertIn("hold", web.decode(select(c, r, replace(run, pins=pins)).record))
        excerpt = run.result["excerpts"][0]
        for edit in ({"conclusion": "need_info"}, {"conclusion": "not_found"}, {"confidence": "low"},
                     {"excerpts": []}, {"excerpts": [excerpt | {"from": 1, "to": 1}]},
                     {"excerpts": [excerpt | {"target": "be"}]}, {"platform": "app"}):
            self.assertIn("hold", web.decode(select(c, r, replace(run, result=run.result | edit)).record))
        self.assertIn("hold", web.decode(select(c, r, replace(run, catalog_sha="1"*64)).record))

    def test_controls_must_discriminate_before_final_action(self):
        for key, spec in web.TEMPLATES.items():
            samples, replies = sequence(key), list(spec.replies)
            self.assertEqual(web.observe(key, samples, replies), "expected")
            samples[-1]["state"] = spec.stale
            self.assertEqual(web.observe(key, samples, replies), "stale")
            for edit in (dict(scope="wrong"), dict(action="wrong"), dict(complete=1), dict(stable=False),
                         dict(state="other"), dict(extra="REPRODUCED")):
                with self.assertRaises(ValueError):
                    web.observe(key, [*samples[:-1], samples[-1] | edit], replies)
            with self.assertRaises(ValueError):
                web.observe(key, samples[::-1], replies)
            with self.assertRaises(ValueError):
                web.observe(key, samples, replies + ["a"])
        with self.assertRaises(ValueError):
            web.observe("T04-01", sequence("T04-01"), ["a", "b"])
        incomplete = sequence("T01-01")
        incomplete[1]["state"] = "pair"
        with self.assertRaises(ValueError):
            web.observe("T01-01", incomplete, [])


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        self.path = Path(self.enterContext(TemporaryDirectory())) / "test.db"
        self.store = self.open()
        self.service = Service()

    def open(self):
        store = Store(self.path, clock=lambda: self.now, recover_pending=False)
        self.addCleanup(store.close)
        return store

    def prepare(self, key="T01-01", n=1):
        job = "job-" + str(n)
        case, review, run = example(key, job)
        msg = message(n, text="fixture")
        self.store.enqueue(msg)
        with self.store.transaction() as db:
            jobs.enqueue_followup(db, job_id=job, repo=legacy.REPO, issue_number=n,
                                  append_chat_id=msg.chat_id, append_message_id=n,
                                  source_refs=[(msg.chat_id, n)], now=self.now)
            self.assertEqual(jobs.claim_next_job(db, worker_epoch="e", now=self.now)["job_id"], job)
        return job, run, select(case, review, run)

    def finish(self, job, run, plan):
        with self.store.transaction() as db:
            self.assertTrue(jobs.finish_job(db, job, "e", run, now=self.now, evidence_plan=plan))
            self.assertFalse(jobs.finish_job(db, job, "e", run, now=self.now, evidence_plan=plan))
            self.assertIsNone(db.execute(f"SELECT 1 FROM code_repro_jobs j WHERE j.job_id=? AND {jobs.V1_READY}",
                                         (job,)).fetchone())

    def row(self, job):
        return ev._row(self.store.connection, job)

    def result(self, job):
        return ev.trial_result(self.store, job_id=job, runtime_id=self.row(job)["runtime_id"])

    def test_rollback_if_plan_swapped_after_source_check(self):
        job, run, plan = self.prepare()
        other = select(*example("T01-02", job))
        with self.store.transaction() as db:
            for bad in (replace(plan, record=other.record), other, ev.Plan("rehearse", "anything")):
                with self.assertRaises(ValueError):
                    jobs.finish_job(db, job, "e", run, now=self.now, evidence_plan=bad)
                self.assertFalse(db.execute("SELECT 1 FROM code_repro_runs").fetchone())
                self.assertEqual(tuple(db.execute("SELECT status,runtime_required FROM code_repro_jobs").fetchone()),
                                 ("running", 0))
        self.finish(job, run, plan)

    def test_held_case_blocks_both_execution_and_publication(self):
        job, run, _ = self.prepare()
        c, r, _ = example(job=job)
        hold = select(c, replace(r, actor="staff"), run)
        self.finish(job, run, hold)
        self.assertFalse(ev.step(self.store, self.service, rehearsal=True))
        self.assertFalse(self.service.calls)
        self.assertEqual(self.result(job)["reason"], "SCOPE_MISMATCH")
        self.assertFalse(ev.is_verified(self.store.connection, job))
        self.assertEqual(ev.blockers(self.store.connection), [])

    def test_full_sequence_and_internal_reads(self):
        for n, key in enumerate(web.TEMPLATES, 1):
            job, run, plan = self.prepare(key, n)
            self.finish(job, run, plan)
            self.service.stale = n % 2 == 0
            self.assertTrue(ev.step(self.store, self.service, rehearsal=True))
            answer = self.result(job)
            self.assertEqual(answer["verdict"], "OBSERVED" if self.service.stale else "NOT_OBSERVED")
            self.assertFalse(answer["publication"])
            self.assertEqual(answer["scenario"]["key"], key)
            row = self.row(job)
            self.assertIsNone(ev.pos_result(self.store, job_id=job, runtime_id=row["runtime_id"]))
            self.assertTrue(ev.is_verified(self.store.connection, job))
            self.assertIsNone(ev.trial_result(self.store, job_id=job, runtime_id="0"*32))
            self.assertFalse(self.store.connection.execute(f"SELECT 1 FROM code_repro_jobs j WHERE {jobs.V1_READY}").fetchone())
            binding = ev._binding(row)
            with self.assertRaises(ValueError):
                validate_binding(binding)  # old POS socket cannot run a generic Webapp plan
            def read(b, name):
                return b, self.service.images[b["capture_id"]][name]
            opts = dict(job_id=job, runtime_id=row["runtime_id"], name="02-after.png")
            self.assertEqual(ev.get_screenshot(self.store, read=read, **opts), read(binding, opts["name"])[1])
            with self.assertRaises(ValueError):
                ev.get_screenshot(self.store, read=lambda b, n: (b, b"wrong"), **opts)
        self.assertEqual(ev.blockers(self.store.connection), [])

    def test_wrong_proof_no_verdict(self):
        for n, field in enumerate(("flow_sha", "module_id", "case_sha", "actor", "version",
                                  "binding_sha", "sample_id", "sha256", "receipt", "mode", "epoch"), 1):
            job, run, plan = self.prepare(n=n)
            self.finish(job, run, plan)
            def wrong(op, b):
                reply = self.service(op, b)
                if field == "receipt":
                    if op == "verify":
                        reply["receipt"]["binding_sha"] = "e"*64
                elif field in ("sample_id", "sha256"):
                    reply["capture"]["observation"][field] = "bad"
                elif field in ("mode", "binding_sha"):
                    reply["capture"][field] = "bad"
                elif field == "epoch":
                    reply["binding"]["worker_epoch"] = "previous"
                else:
                    reply["binding"]["scenario"][field] = "unexpected"
                return reply
            self.assertTrue(ev.step(self.store, wrong, rehearsal=True))
            self.assertEqual(self.result(job)["verdict"], "BLOCKED", field)
            self.assertFalse(ev.is_verified(self.store.connection, job))

    def test_crash_after_save_then_competing_stores(self):
        for i, key in enumerate(("T01-01", "T02-02", "T04-01"), 1):
            self.finish(*self.prepare(key, i))
            self.now += timedelta(seconds=1)
        other = self.open()
        def crash(op, b):
            self.assertFalse(ev.step(other, self.service, rehearsal=True))
            if op == "verify":
                raise OperationUncertain()
            return self.service(op, b)
        with self.assertRaises(OperationUncertain):
            ev.step(self.store, crash, rehearsal=True)
        self.assertFalse(ev.step(other, self.service, rehearsal=True))
        self.store.close()
        self.store = self.open()
        self.assertFalse(ev.recover_interrupted(self.store, stopped=lambda *a: False))
        self.assertTrue(ev.recover_interrupted(self.store, stopped=lambda *a: True))
        self.assertFalse(ev.step(other, self.service, rehearsal=True))
        for i in (1, 2, 3):
            self.assertTrue(ev.step(self.store, self.service, rehearsal=True))
            self.assertEqual(self.result("job-"+str(i))["verdict"], "NOT_OBSERVED")
        self.assertEqual([key for op, key in self.service.calls if op == "capture"],
                         ["public-booking", "staff-work-orders-calendar", "staff-work-orders-calendar"])
        self.assertFalse(ev.step(self.store, self.service, rehearsal=True))

    def test_no_implicit_rehearsal_and_expiry(self):
        self.finish(*self.prepare())
        self.assertTrue(ev.step(self.store, self.service))
        self.assertFalse(self.service.calls)
        self.assertEqual(self.result("job-1")["verdict"], "BLOCKED")
        self.finish(*self.prepare(n=2))
        self.now += timedelta(minutes=16)
        self.assertFalse(ev.step(self.store, self.service, rehearsal=True))
        self.assertEqual(self.result("job-2")["reason"], "QUEUE_TIMEOUT")

    def test_metadata_and_row_cannot_be_rebound(self):
        self.finish(*self.prepare())
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.connection.execute("UPDATE code_repro_runtime SET scenario=NULL")
        self.store.connection.rollback()
        self.store.connection.execute("DROP TRIGGER code_repro_runtime_scenario")
        self.store.connection.execute("UPDATE code_repro_runtime SET scenario=replace(scenario,'clear-search','fake')")
        self.store.connection.commit()
        self.assertEqual(ev.blockers(self.store.connection), ["INVALID_RUNTIME_BINDING"])
        self.assertTrue(ev.step(self.store, self.service, rehearsal=True))
        self.assertFalse(self.service.calls)
        self.assertIsNone(self.result("job-1"))

    def test_failed_queue_insert_rolls_back_even_if_caller_commits(self):
        job, run, plan = self.prepare()
        with self.store.transaction() as db:
            db.execute("""CREATE TRIGGER reject_trial BEFORE INSERT ON code_repro_runtime
                          BEGIN SELECT RAISE(ABORT,'reject test row'); END""")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "reject test row"):
                jobs.finish_job(db, job, "e", run, now=self.now, evidence_plan=plan)
        self.store.close()
        self.store = self.open()
        with self.store.transaction() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM code_repro_runs").fetchone())
            self.assertIsNone(db.execute("SELECT 1 FROM code_repro_runtime").fetchone())
            self.assertEqual(tuple(db.execute("SELECT status,runtime_required FROM code_repro_jobs").fetchone()),
                             ("running", 0))
            db.execute("DROP TRIGGER reject_trial")
        with self.store.transaction() as db:
            self.assertEqual(jobs.recover_orphan(db, job, "e", now=self.now), "requeued")
            self.assertIsNone(jobs.recover_orphan(db, job, "e", now=self.now))
            row = jobs.claim_next_job(db, worker_epoch="next", now=self.now)
            self.assertEqual((row["job_id"], row["crash_attempts"]), (job, 1))
            self.assertFalse(jobs.finish_job(db, job, "e", run, now=self.now, evidence_plan=plan))
            fresh = replace(plan, proof=web.run_digest(job, "next", run, plan.record))
            self.assertTrue(jobs.finish_job(db, job, "next", run, now=self.now, evidence_plan=fresh))
            self.assertFalse(jobs.finish_job(db, job, "next", run, now=self.now, evidence_plan=fresh))
            self.assertEqual(db.execute("SELECT count(*) FROM code_repro_runs").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM code_repro_runtime").fetchone()[0], 1)
        self.assertTrue(ev.step(self.store, self.service, rehearsal=True))
        self.assertFalse(ev.step(self.store, self.service, rehearsal=True))
        self.assertEqual([op for op, stage in self.service.calls], ["capture", "ingest", "verify"])
        self.assertEqual(self.result(job)["verdict"], "NOT_OBSERVED")

    def test_legacy_pos_cannot_override_a_webapp_match(self):
        job, run, plan = self.prepare()
        with self.store.transaction() as db:
            with self.assertRaises(ValueError):
                jobs.finish_job(db, job, "e", run, now=self.now,
                                evidence_plan=ev.Plan("rehearse", "pos-services-catalog"))
        self.finish(job, run, plan)

    def test_source_message_change_before_first_claim(self):
        self.finish(*self.prepare())
        with self.open().transaction() as db:
            db.execute("UPDATE messages SET text='edited after review'")
        self.assertTrue(ev.step(self.store, self.service, rehearsal=True))
        self.assertFalse(self.service.calls)
        self.assertIsNone(self.result("job-1"))
        self.assertEqual(ev.blockers(self.store.connection), ["INVALID_RUNTIME_BINDING"])

    def test_swapped_pair_with_corresponding_hashes_cannot_reuse_sample(self):
        self.finish(*self.prepare())

        def swap(op, binding):
            packet = self.service(op, binding)
            if op == "capture":
                capture = packet["capture"]
                pair = capture["captures"]
                a, b = legacy.NAMES
                pair[a], pair[b] = pair[b], pair[a]
                capture["observation"]["sha256"] = {n: data["sha256"] for n, data in pair.items()}
            return packet

        self.assertTrue(ev.step(self.store, swap, rehearsal=True))
        self.assertEqual([op for op, stage in self.service.calls], ["capture"])
        self.assertEqual(self.result("job-1")["verdict"], "BLOCKED")

    def test_terminal_result_rescored_on_reopen(self):
        self.finish(*self.prepare())
        self.assertTrue(ev.step(self.store, self.service, rehearsal=True))
        self.assertEqual(self.result("job-1")["verdict"], "NOT_OBSERVED")
        sql = """UPDATE code_repro_runtime SET
                 web_observation=replace(web_observation,'"expected"','"stale"'),
                 web_result=replace(replace(web_result,'"expected"','"stale"'),'NOT_OBSERVED','OBSERVED')"""
        with self.store.transaction() as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(sql)
            # Simulate corrupted on-disk labels even in the absence of the two SQL constraints.
            db.execute("DROP TRIGGER code_repro_runtime_scenario")
            db.execute("DROP TRIGGER code_repro_runtime_attestation")
            db.execute(sql)
        self.store.close()
        self.store = self.open()
        self.assertFalse(ev.is_verified(self.store.connection, "job-1"))
        self.assertIsNone(self.result("job-1"))
        self.assertEqual(ev.blockers(self.store.connection), ["INVALID_RUNTIME_BINDING"])

    def test_pos_public_and_staff_share_one_queue_without_cross_read(self):
        job, _, _ = self.prepare()
        self.finish(job, legacy.terminal(job), ev.Plan("rehearse", "pos-services-catalog"))
        for i, key in enumerate(("T01-01", "T02-02"), 2):
            self.now += timedelta(seconds=1)
            self.finish(*self.prepare(key, i))
        pos = legacy.Supervisor()
        self.assertTrue(ev.step(self.store, pos, rehearsal=True))
        self.assertEqual(pos.calls, ["capture", "ingest", "verify"])
        self.assertTrue(ev.is_verified(self.store.connection, job))
        self.assertIsNone(self.result(job))
        for i, key in enumerate(("T01-01", "T02-02"), 2):
            self.assertTrue(ev.step(self.store, self.service, rehearsal=True))
            self.assertEqual(self.result(f"job-{i}")["scenario"]["key"], key)
        self.assertEqual(ev.blockers(self.store.connection), [])
        self.assertFalse(ev.step(self.store, self.service, rehearsal=True))
