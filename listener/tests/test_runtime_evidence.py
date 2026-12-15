"""Offline tests for the host-controlled POS evidence handoff."""

from dataclasses import replace
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from tg_triage import code_repro_store as jobs, evidence_format, legacy_preflight, runtime_evidence as ev
from tg_triage import runtime_pos as pos
from tg_triage.code_repro_board import enqueue_promote
from tg_triage.code_repro_comments import CommentWorker
from tg_triage.code_tools import ALLOWED_REFS
from tg_triage.rules_creation_flow import _next_creation
from tg_triage.store import Store
from tests import test_code_repro_board as board, test_code_repro_worker as workers
from tests.helpers import NOW, config, message


NAMES = ("01-before.png", "02-after.png")
BLOBS = {name: ("synthetic-" + name).encode() for name in NAMES}
REPO = "owner/repo"


def terminal(key, platform="webapp"):
    pin = dict(target="fe_webapp", ref=ALLOWED_REFS["fe_webapp"], sha40="b"*40, stale=False)
    return jobs.TerminalRun("run-" + key, "ok", pins={"fe_webapp": pin},
                            result={"platform": platform}, evidence="summary",
                            delta={"added": True}, status_target="Todo")


def meta(data):
    anchor = [0, 0, 90, 12]
    return dict(size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                clip=dict(x=3, y=2, width=446, height=356), mask=anchor,
                masks=[anchor, [4, 40, 88, 52], [18, 60, 110, 80]])


class Supervisor:
    """Synthetic wire fixture. Real D2 verifies PNG pixels outside Listener."""

    def __init__(self):
        self.calls, self.proofs = [], {}

    def __call__(self, op, binding):
        self.calls.append(op)
        key = binding["capture_id"]
        files = {n: meta(data) for n, data in BLOBS.items()}
        record = dict(host="gw-01", run=key, mode=binding["mode"], publication=False)
        if op == "capture":
            if key in self.proofs:
                raise ValueError("capture reused")
            self.proofs[key] = dict(binding)
            record.update(uid=966, result="STAGED", stage="finish", reason=None,
                          child_exit=0, samples=["pair", "gel"], case="ten",
                          flowVerified=True, matched_shop=True, paired=True, trace=False,
                          persistent_profile=False, captures=files, extra="do-not-store")
            return dict(binding=dict(binding), capture=record, receipt=None)
        record.update(uid=967, invocation=f"{len(self.calls):032x}", action=op,
                      status="STORED" if op == "ingest" else "VERIFIED", hold="UNKNOWN",
                      files={n: {k: row[k] for k in ("size", "sha256")} for n, row in files.items()})
        return dict(binding=dict(self.proofs[key]), receipt=record, capture=None)


class RuntimeTests(TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "ledger.db"
        self.now = NOW
        self.service = Supervisor()
        self.open()

    def open(self):
        self.store = Store(self.path, clock=lambda: self.now, recover_pending=False)
        self.addCleanup(self.store.close)
        self.db = self.store.connection

    def issue(self, key="a", number=1, *, plan=ev.Plan("rehearse", "pos-services-catalog")):
        msg = message(number, text="synthetic fixture")
        self.store.enqueue(msg)
        with self.store.transaction() as db:
            jobs.enqueue_followup(db, job_id=key, repo=REPO, issue_number=number,
                                  append_chat_id=msg.chat_id, append_message_id=number,
                                  source_refs=[(msg.chat_id, number)], now=self.now)
            self.assertEqual(jobs.claim_next_job(db, worker_epoch="e", now=self.now)["job_id"], key)
            self.assertFalse(jobs.finish_job(db, key, "stale", terminal(key), now=self.now,
                                             evidence_plan=plan))
            self.assertTrue(jobs.finish_job(db, key, "e", terminal(key), now=self.now,
                                            evidence_plan=plan))

    def row(self, key="a"):
        return self.db.execute("SELECT * FROM code_repro_runtime WHERE job_id=?", (key,)).fetchone()

    def result(self, key="a"):
        return ev.pos_result(self.store, job_id=key, runtime_id=self.row(key)["runtime_id"])

    def fixture(self, tag="gel", change=lambda r: None):
        def sample(query, kind):
            cards = {"wax": ["Wax Demo"], "pair": ["Gel Demo", "Wax Demo"],
                     "gel": ["Gel Demo"], "empty": []}[kind]
            return dict(query=query, selected=True, filter="all", busy=False, error=False,
                        dirty=False, complete=True, cards=cards, empty=not cards)

        def send(op, binding):
            reply = self.service(op, binding)
            if op == "capture":
                r = reply["capture"]
                r.update(samples=["pair", tag], pos=dict(
                    role="owner", capture_id=r["run"], template=pos.TEMPLATE,
                    sha256={k: v["sha256"] for k, v in r["captures"].items()},
                    before=[sample("", "pair") for _ in range(2)],
                    after=[sample("gel", tag) for _ in range(2)]))
                change(r)
            return reply
        return send

    def d2(self, edit=lambda r: None):
        def send(op, binding):
            reply = self.service(op, binding)
            if op == "capture":
                r = reply["capture"]
                counts = dict(signin=1, me=1, business=1, tags=1, progress=1, services=2, categories=1)
                checks = [dict(part=part, phase="checked", reason="OK", idle=True,
                               categoryCount=10, checked=2-i, attempts=1, legacyH=356, visits=[0])
                          for i, part in enumerate(("before", "after"))]
                r.update(producer="f"*32, events={"blocked": 2}, sent=counts,
                         verified=counts.copy(), checks=checks)
                edit(r)
            return reply
        return send

    def test_pos_four_observations_and_read_after_restart(self):
        for i, (tag, verdict, reason) in enumerate([
                ("pair", "REPRODUCED", "WAX_VISIBLE"), ("wax", "REPRODUCED", "WAX_VISIBLE"),
                ("gel", "NOT_REPRODUCED", "GEL_ONLY"), ("empty", "NOT_REPRODUCED", "CONFIRMED_EMPTY")
        ], 1):
            self.issue(tag, i)
            self.assertTrue(ev.step(self.store, self.fixture(tag), rehearsal=True))
            obj = self.result(tag)
            self.assertEqual((verdict, reason, 13), (obj["verdict"], obj["reason"], obj["step"]))
            self.assertEqual("EMPTY_ANOMALY" if tag == "empty" else reason, obj["observation"])
            self.assertIs(obj["publication"], False)
            self.assertEqual("UNKNOWN", self.row(tag)["hold"])
        self.store.close()
        self.open()
        self.assertEqual("EMPTY_ANOMALY", self.result("empty")["observation"])
        self.assertIsNone(ev.pos_result(self.store, job_id="gel", runtime_id=self.row("wax")["runtime_id"]))
        self.assertIsNone(CommentWorker(self.store, Mock(repo=REPO), config())._next_publication())
        self.assertNotIn(b"Gel Demo", self.path.read_bytes())
        self.assertEqual([], ev.blockers(self.db))

    def test_pos_legacy_storage_has_no_retroactive_verdict(self):
        self.issue()
        ev.step(self.store, self.service)
        self.assertTrue(ev.is_verified(self.db, "a"))
        self.assertEqual("OBSERVATION_UNAVAILABLE", self.result()["reason"])
        with self.db:
            self.db.execute("DROP TRIGGER code_repro_runtime_pos")
            for name in ("pos_result", "pos_observation"):
                self.db.execute(f"ALTER TABLE code_repro_runtime DROP COLUMN {name}")
            self.assertIsNone(self.result())
            jobs.init_store(self.db)
            jobs.init_store(self.db)
        self.assertTrue(ev.is_verified(self.db, "a"))
        self.assertIsNone(self.result())
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("UPDATE code_repro_runtime SET pos_result='forged'")

    def test_pos_d2_checked_pair_only(self):
        self.issue()
        ev.step(self.store, self.d2())
        self.assertEqual("d2.gel", self.row()["pos_observation"])
        self.assertEqual("GEL_ONLY", self.result()["reason"])
        for i, edit in enumerate([
                lambda r: r.update(samples=["pair", "wax"]),
                lambda r: r["verified"].update(services=1),
                lambda r: r["sent"].update(signin=True),
                lambda r: r["events"].update(popup=1),
                lambda r: r["checks"][1].update(legacyH=357),
                lambda r: r["checks"][1].update(checked=True),
                lambda r: r["checks"][1].update(categoryCount=2),
                lambda r: r["checks"][1].update(legacyVisibility="BAD"),
                lambda r: r["checks"][1].update(legacy="BAD"),
                lambda r: r["checks"][0].update(legacySearchY=True),
                lambda r: r["checks"][0].update(legacyY=65536),
                lambda r: r["checks"][0].update(extra="secret"),
                lambda r: r.pop("checks"),
        ], 2):
            self.issue(str(i), i)
            ev.step(self.store, self.d2(edit))
            self.assertEqual("BLOCKED", self.result(str(i))["verdict"], i)
            self.assertIsNone(self.row(str(i))["manifest"])

    def test_pos_rehearsal_requires_host_opt_in_role_identity_and_hashes(self):
        for i, edit in enumerate([
                lambda r: None, lambda r: None,
                lambda r: r.update(producer="a"*32),
                lambda r: r["pos"].update(role="merchant"),
                lambda r: r["pos"].update(template="a"*64),
                lambda r: r["pos"].update(capture_id="a"*32),
                lambda r: r["pos"].update(sha256={}),
                lambda r: r["pos"].update(verdict="REPRODUCED"),
                lambda r: r.update(samples=["pair", "pair"]),
                lambda r: r.update(events={}),
        ], 1):
            self.issue(str(i), i, plan=ev.Plan("live" if i == 2 else "rehearse", "pos-services-catalog"))
            ev.step(self.store, self.fixture(change=edit), rehearsal=i != 1)
            self.assertEqual("BLOCKED", self.result(str(i))["verdict"], i)
        self.assertEqual(["capture"] * i, self.service.calls)

    def test_pos_stability_types_and_missing_controls(self):
        for i, (part, change, reason, step) in enumerate([
                ("before", dict(cards=["Gel Demo"]), "MISSING_WAX", 9),
                ("before", dict(cards=["Wax Demo"]), "MISSING_GEL", 7),
                ("before", dict(dirty=True), "INVALID_BASELINE", 7),
                ("after", dict(selected=1), "INVALID_RESULT", 13),
                ("after", dict(complete=False), "INVALID_RESULT", 13),
                ("after", dict(cards=[]), "INVALID_RESULT", 13),
                ("after", dict(cards=["Gel Demo"]*2), "INVALID_RESULT", 13),
                ("after", dict(cards=["unknown"]), "INVALID_RESULT", 13),
                ("after", dict(query=""), "INVALID_RESULT", 13),
                ("after", dict(extra="untrusted-error"), "INVALID_RESULT", 13),
                ("after", None, "INVALID_RESULT", 13),
        ], 1):
            def apply(r):
                samples = r["pos"][part]
                if change is None:
                    samples[1].update(cards=["Wax Demo"])
                else:
                    for sample in samples:
                        sample.update(change)
            self.issue(str(i), i)
            ev.step(self.store, self.fixture(change=apply), rehearsal=True)
            obj = self.result(str(i))
            self.assertEqual(("BLOCKED", reason, step), (obj["verdict"], obj["reason"], obj["step"]))
        self.assertNotIn(b"untrusted-error", self.path.read_bytes())

    def test_pos_early_stop_proves_only_known_stage(self):
        for i, (step, cause, expected) in enumerate([
                (9, "MISSING_WAX", "MISSING_WAX"), (7, "MISSING_WAX", "INVALID_STOP"),
                (True, "REQUEST_DENIED", "INVALID_STOP"), (1, "free-form", "INVALID_STOP")
        ], 1):
            def stopped(op, b):
                return dict(binding=b, receipt=None, capture=dict(
                    host="gw-01", uid=966, mode="rehearse", run=b["capture_id"], publication=False,
                    result="BLOCKED", template=pos.TEMPLATE, step=step, reason=cause))
            self.issue(str(i), i)
            ev.step(self.store, stopped, rehearsal=True)
            decision = self.result(str(i))
            self.assertEqual(expected, decision["reason"])
            self.assertEqual(9 if expected == "MISSING_WAX" else None, decision["step"])
            self.assertIsNone(self.row(str(i))["manifest"])

    def test_pos_recovery_after_missing_verify_reply(self):
        self.issue()
        send = self.fixture("pair")

        def cut(op, b):
            if op == "verify":
                raise SystemExit
            return send(op, b)

        with self.assertRaises(SystemExit):
            ev.step(self.store, cut, rehearsal=True)
        self.assertEqual("stored", self.row()["stage"])
        self.assertIsNone(self.result())
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("UPDATE code_repro_runtime SET pos_observation='fixture.gel'")
        self.store.close()
        self.open()
        self.assertFalse(ev.recover_interrupted(self.store, stopped=lambda *_: False))
        self.assertFalse(ev.step(self.store, send))
        self.assertIsNone(self.result())
        self.assertTrue(ev.recover_interrupted(self.store, stopped=lambda *_: True))
        self.assertTrue(ev.step(self.store, send))
        self.assertEqual(["capture", "ingest", "verify"], self.service.calls)
        self.assertEqual("REPRODUCED", self.result()["verdict"])

    def test_pos_bad_receipt_loses_verdict_and_epoch_change_hides_result(self):
        self.issue()
        send = self.fixture("wax")

        def wrong(op, b):
            reply = send(op, b)
            if op == "verify":
                reply["receipt"]["files"][NAMES[1]]["sha256"] = "0"*64
            return reply
        ev.step(self.store, wrong, rehearsal=True)
        self.assertEqual("STORAGE_UNVERIFIED", self.result()["reason"])
        self.assertIsNone(self.result()["observation"])
        self.issue("b", 2)
        ev.step(self.store, send, rehearsal=True)
        self.assertEqual("REPRODUCED", self.result("b")["verdict"])
        with self.db:
            self.db.execute("UPDATE code_repro_jobs SET worker_epoch='other' WHERE job_id='b'")
        self.assertIsNone(self.result("b"))

    def test_pos_independent_followup_keeps_same_issue_on_hold(self):
        self.issue()
        self.now += timedelta(seconds=1)
        with self.store.transaction() as db:
            jobs.enqueue_followup(db, job_id="later", repo=REPO, issue_number=1, append_chat_id=-2,
                                  append_message_id=2, source_refs=[(-2, 2)], now=self.now)
            self.assertIsNone(jobs.next_eligible_job(db))
        other = Store(self.path, clock=lambda: self.now, recover_pending=False)
        self.addCleanup(other.close)
        order = []
        send = self.fixture()

        def competing(op, b):
            if op == "capture":
                order.append(b["job_id"])
                if b["job_id"] == "a":
                    self.issue("b", 3)
                    self.now += timedelta(seconds=1)
                    self.issue("c", 4)
                    self.assertFalse(ev.step(other, self.service))
            return send(op, b)
        for key in ("a", "b", "c"):
            self.assertTrue(ev.step(self.store, competing, rehearsal=True))
            self.assertEqual("GEL_ONLY", self.result(key)["reason"])
            self.assertIsNone(jobs.next_eligible_job(self.db))
        self.assertEqual(["a", "b", "c"], order)
        self.assertEqual(3, len({self.row(k)["capture_id"] for k in order}))
        self.assertFalse(ev.step(other, competing))

    def test_pos_queue_deadline_is_read_after_sqlite_lock(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        self.issue()
        self.now += timedelta(seconds=899)
        other = Store(self.path, clock=lambda: self.now, recover_pending=False)
        self.addCleanup(other.close)
        entered = Event()
        other.connection.set_trace_callback(lambda sql: entered.set() if sql == "BEGIN IMMEDIATE" else None)
        with ThreadPoolExecutor(1) as pool:
            with self.store.transaction():
                future = pool.submit(ev.step, other, self.service)
                self.assertTrue(entered.wait(3))
                self.now += timedelta(seconds=1)
            self.assertFalse(future.result(timeout=4))
        self.store.close()
        self.open()
        self.assertEqual("QUEUE_TIMEOUT", self.result()["reason"])
        self.assertEqual([], self.service.calls)

    def test_pos_run_deadline_survives_restart(self):
        self.issue()
        send = self.fixture()

        def cut(op, b):
            if op == "ingest":
                raise SystemExit
            return send(op, b)

        with self.assertRaises(SystemExit):
            ev.step(self.store, cut, rehearsal=True)
        self.store.close()
        self.open()
        self.now += timedelta(seconds=300)
        self.assertTrue(ev.recover_interrupted(self.store, stopped=lambda *_: True))
        self.assertEqual("RUN_TIMEOUT", self.result()["reason"])
        self.assertEqual(["capture"], self.service.calls)

    def test_migration_from_legacy_db_twice_preserves_v1(self):
        self.issue(plan=None)
        with self.db:
            self.db.execute("DROP TABLE code_repro_runtime")
            self.db.execute("ALTER TABLE code_repro_jobs DROP COLUMN runtime_required")
            self.assertEqual([], ev.blockers(self.db))
            jobs.init_store(self.db)
            jobs.init_store(self.db)
        self.assertEqual(0, self.db.execute("SELECT runtime_required FROM code_repro_jobs").fetchone()[0])
        self.assertIsNone(self.row())
        self.assertFalse(ev.step(self.store, self.service))
        self.assertEqual("ok", self.db.execute("PRAGMA integrity_check").fetchone()[0])

    def test_savepoint_rolls_back_v1_even_if_caller_catches_error(self):
        with self.store.transaction() as db:
            jobs.enqueue_followup(db, job_id="a", repo=REPO, issue_number=1, append_chat_id=-1,
                                  append_message_id=1, source_refs=[(-1, 1)], now=self.now)
            jobs.claim_next_job(db, worker_epoch="e", now=self.now)
            for bad in (terminal("a", "app"), replace(terminal("a"), pins={})):
                with self.assertRaises((ValueError, KeyError)):
                    jobs.finish_job(db, "a", "e", bad, now=self.now, evidence_plan=ev.Plan("rehearse", "pos-services-catalog"))
        self.assertEqual(("running", 0), tuple(self.db.execute(
            "SELECT status,runtime_required FROM code_repro_jobs").fetchone()))
        self.assertIsNone(self.db.execute("SELECT 1 FROM code_repro_runs").fetchone())
        self.assertIsNone(self.row())

    def test_two_identical_pairs_distinct_bindings_restart_and_publication_hold(self):
        self.issue()
        self.issue("b", 2)
        self.assertTrue(ev.step(self.store, self.service))
        self.assertTrue(ev.step(self.store, self.service))
        self.assertFalse(ev.step(self.store, self.service))
        self.store.close()
        self.open()
        a, b = self.row(), self.row("b")
        self.assertEqual(a["manifest"], b["manifest"])
        for field in ("capture_id", "runtime_id", "run_id", "source_sha", "verify_id"):
            self.assertNotEqual(a[field], b[field])
        self.assertTrue(all(ev.is_verified(self.db, k) for k in ("a", "b")))
        self.assertEqual("UNKNOWN", a["hold"])
        self.assertEqual([], ev.blockers(self.db))
        self.assertNotIn("do-not-store", self.path.read_bytes().decode(errors="ignore"))
        self.assertNotIn(BLOBS[NAMES[0]], self.path.read_bytes())
        self.assertIsNone(CommentWorker(self.store, Mock(repo=REPO), config())._next_publication())
        summary = legacy_preflight.inspect(self.path)
        self.assertEqual(2, summary["inventory"]["code_repro_runtime"]["terminal"])
        self.assertEqual(0, summary["unsupported_history"]["nonempty_tables"])
        self.assertNotIn("INVALID_RUNTIME_BINDING", summary["binding_codes"])

    def test_missing_or_changed_link_never_reopens_or_overtakes(self):
        self.issue()
        with self.store.transaction() as db:
            db.execute("UPDATE code_repro_jobs SET source_refs='{}'")
            self.assertIn("INVALID_RUNTIME_BINDING", ev.blockers(db))
            db.execute("DELETE FROM code_repro_runtime")
            self.assertIn("MISSING_RUNTIME", ev.blockers(db))
            jobs.enqueue_followup(db, job_id="b", repo=REPO, issue_number=1, append_chat_id=-2,
                                  append_message_id=2, source_refs=[(-2, 2)], now=self.now)
            self.assertIsNone(jobs.next_eligible_job(db))
        self.assertIsNone(CommentWorker(self.store, Mock(repo=REPO), config())._next_publication())
        self.assertIn("MISSING_RUNTIME", legacy_preflight.inspect(self.path)["binding_codes"])

    def test_competing_connection_cannot_capture_or_reclaim_by_time_alone(self):
        self.issue()
        self.issue("b", 2)
        other = Store(self.path, clock=lambda: self.now, recover_pending=False)
        self.addCleanup(other.close)
        seen = []

        def concurrent(op, binding):
            seen.append((self.db.in_transaction, ev.step(other, self.service)))
            return self.service(op, binding)

        self.assertTrue(ev.step(self.store, concurrent))
        self.assertEqual([(False, False)] * 3, seen)
        # Frozen clocks make the queue times identical. The durable runtime
        # identifier, not the label assigned by the test, orders this tie.
        first, second = sorted(("a", "b"), key=lambda key: self.row(key)["runtime_id"])
        self.assertEqual("verified", self.row(first)["stage"])
        self.assertEqual(second, ev._claim(other)["job_id"])
        self.now += timedelta(seconds=301)
        self.assertFalse(ev.step(self.store, self.service))
        self.assertFalse(ev.recover_interrupted(self.store, stopped=lambda *_: False))
        self.assertTrue(ev.recover_interrupted(self.store, stopped=lambda *_: True))
        self.assertEqual("expired", self.row(second)["stage"])

    def test_interrupted_ingest_or_verify_never_repeats_capture(self):
        for i, op in enumerate(("ingest", "verify"), 1):
            key = str(i)
            self.issue(key, i)
            service = self.service

            def interrupted(stage, binding):
                reply = service(stage, binding)
                if stage == op:
                    raise SystemExit
                return reply

            with self.assertRaises(SystemExit):
                ev.step(self.store, interrupted)
            self.store.close()
            self.open()
            self.assertFalse(ev.step(self.store, service))
            self.assertTrue(ev.recover_interrupted(self.store, stopped=lambda *_: True))
            self.assertTrue(ev.step(self.store, service))
            self.assertTrue(ev.is_verified(self.db, key))
            self.assertEqual(i, service.calls.count("capture"))

    def _stop_at_ingest(self):
        self.issue()
        def stop(op, binding):
            if op == "ingest":
                raise ev.OperationUncertain("no reply")
            return self.service(op, binding)
        with self.assertRaises(ev.OperationUncertain):
            ev.step(self.store, stop)
        self.assertEqual(("staged", 1, 1), tuple(self.row()[k] for k in ("stage","busy","tries")))
        self.issue("b", 2)

    def test_recovery_crash_after_commit_never_exposes_an_idle_slot(self):
        self._stop_at_ingest()
        observer = Store(self.path, clock=lambda: self.now, recover_pending=False)
        self.addCleanup(observer.close)
        def proof(op, binding, tries):
            self.assertEqual(("ingest", "a", 1), (op, binding["job_id"], tries))
            self.assertFalse(self.db.in_transaction)
            self.assertFalse(ev.step(observer, self.service))
            return True
        self.assertTrue(ev.recover_interrupted(self.store, stopped=proof))
        self.assertEqual((1, 2), tuple(observer.connection.execute(
            "SELECT busy,tries FROM code_repro_runtime WHERE job_id='a'").fetchone()))
        self.assertFalse(ev.step(observer, self.service))
        self.store.close()
        self.open()
        before = [dict(self.row(k)) for k in ("a", "b")]
        self.assertFalse(ev.step(self.store, self.service))
        self.assertFalse(ev.recover_interrupted(self.store, stopped=lambda *_: False))
        self.assertEqual(before, [dict(self.row(k)) for k in ("a", "b")])
        self.assertEqual(["capture"], self.service.calls)

    def test_recovery_reservation_belongs_to_one_worker_and_no_second_proof(self):
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        self._stop_at_ingest()
        proof = Mock(return_value=True)
        self.assertTrue(ev.recover_interrupted(self.store, stopped=proof))
        self.assertFalse(ev.recover_interrupted(self.store, stopped=proof))
        proof.assert_called_once()
        with ThreadPoolExecutor(max_workers=1) as pool:
            self.assertFalse(pool.submit(ev.step, self.store, self.service).result(timeout=3))
        with patch.object(ev.os, "getpid", return_value=0):
            self.assertFalse(ev.step(self.store, self.service))
        self.assertEqual(["capture"], self.service.calls)
        self.assertTrue(ev.step(self.store, self.service))
        self.assertTrue(ev.is_verified(self.db, "a"))
        self.assertEqual((2, 0), (self.row()["tries"], self.row("b")["tries"]))
        self.assertEqual(["capture", "ingest", "verify"], self.service.calls)
        self.assertTrue(ev.step(self.store, self.service))
        self.assertTrue(ev.is_verified(self.db, "b"))

    def test_recovery_bound_supervisor_and_expired_reservation(self):
        self._stop_at_ingest()
        class Owner:
            def stopped(self, *_):
                return True

            def __call__(self, *_):
                raise AssertionError("expired grant")
        owner = Owner()
        self.assertTrue(ev.recover_interrupted(self.store, stopped=owner.stopped))
        self.assertFalse(ev.step(self.store, self.service))
        self.assertEqual(["capture"], self.service.calls)
        self.now += timedelta(seconds=60)
        self.assertFalse(ev.step(self.store, owner))
        self.assertEqual((1, 2), (self.row()["busy"], self.row()["tries"]))
        self.assertEqual("queued", self.row("b")["stage"])

    def test_recovery_rechecks_snapshot_and_never_runs_a_replacement(self):
        self._stop_at_ingest()
        self.assertTrue(ev.recover_interrupted(self.store, stopped=lambda *_: True))
        with self.store.transaction() as db:
            db.execute("UPDATE code_repro_runtime SET tries=3 WHERE job_id='a'")
        self.assertFalse(ev.step(self.store, self.service))
        self.assertEqual(["capture"], self.service.calls)
        self.assertEqual((1, 0), (self.row()["busy"], self.row("b")["tries"]))

    def test_recovery_two_claimants_cannot_consume_the_same_proof(self):
        self._stop_at_ingest()
        other = Store(self.path, clock=lambda: self.now, recover_pending=False)
        self.addCleanup(other.close)
        def race(*_):
            self.assertTrue(ev.recover_interrupted(other, stopped=lambda *_: True))
            return True
        self.assertFalse(ev.recover_interrupted(self.store, stopped=race))
        self.assertFalse(ev.step(self.store, self.service))
        self.assertTrue(ev.step(other, self.service))
        self.assertEqual(["capture", "ingest", "verify"], self.service.calls)
        self.assertTrue(ev.is_verified(self.db, "a"))
        self.assertEqual(2, self.row()["tries"])

    def test_deadline_boundary_for_queue_and_run(self):
        self.issue()
        self.now += timedelta(seconds=900)
        self.assertFalse(ev.step(self.store, self.service))
        self.assertEqual("expired", self.row()["stage"])
        self.issue("b", 2)

        def late(op, binding):
            self.now += timedelta(seconds=300)
            return self.service(op, binding)

        ev.step(self.store, late)
        self.assertEqual("expired", self.row("b")["stage"])
        self.assertEqual(["capture"], self.service.calls)

    def test_late_receipt_retries_same_stage_and_never_accepts_late_proof(self):
        self.issue()
        late = ["ingest", "verify"]

        def slow(op, binding):
            result = self.service(op, binding)
            if late and op == late[0]:
                late.pop(0)
                self.now += timedelta(seconds=61)
            elif op == "ingest":
                result["receipt"]["status"] = "REPLAY"
            return result

        for expected in ("staged", "stored", "verified"):
            self.assertTrue(ev.step(self.store, slow))
            self.assertEqual(expected, self.row()["stage"])
        self.assertEqual(["capture", "ingest", "ingest", "verify", "verify"], self.service.calls)
        self.assertEqual(3, self.row()["tries"])

    def test_lost_responses_have_a_hard_limit(self):
        self.issue()

        def offline(op, binding):
            reply = self.service(op, binding)
            if op == "verify":
                raise ConnectionError
            return reply

        for _ in range(3):
            self.assertTrue(ev.step(self.store, offline))
        self.assertFalse(ev.step(self.store, offline))
        self.assertEqual("failed", self.row()["stage"])
        self.assertEqual(1, self.service.calls.count("capture"))
        self.assertEqual(1, self.service.calls.count("ingest"))

    def test_clock_rollback_during_handoff_is_terminal(self):
        self.issue()

        def skew(op, binding):
            self.now = NOW + timedelta(seconds={"capture": 120, "ingest": 90, "verify": 91}[op])
            return self.service(op, binding)

        ev.step(self.store, skew)
        self.assertEqual("failed", self.row()["stage"])
        self.assertNotIn("verify", self.service.calls)

    def test_recovery_losing_the_claim_reports_false(self):
        self.issue()
        claimed = ev._claim(self.store)

        def stopped(*_):
            value = ev._attest(claimed, self.service("capture", ev._binding(claimed)))
            ev._advance(self.store, claimed, value)
            return True

        self.assertFalse(ev.recover_interrupted(self.store, stopped=stopped))
        self.assertEqual("staged", self.row()["stage"])

    def test_malformed_attestations_rejected_and_never_retried(self):
        cases = [
            ("capture", lambda p: p["binding"].update(job_id="another")),
            ("capture", lambda p: p["binding"].update(attempt=True)),
            ("capture", lambda p: p["capture"].update(uid=967)),
            ("capture", lambda p: p["capture"]["captures"][NAMES[0]].update(size=240000)),
            ("capture", lambda p: p["capture"].update(mode="live")),
            ("capture", lambda p: p["capture"].update(matched_shop=False)),
            ("capture", lambda p: p["capture"]["captures"][NAMES[0]].update(masks=[])),
            ("capture", lambda p: p["capture"]["captures"][NAMES[1]]["mask"].__setitem__(2, 900)),
            ("ingest", lambda p: p["receipt"].update(status="VERIFIED")),
            ("verify", lambda p: p["receipt"].update(invocation=self.row(p["binding"]["job_id"])["ingest_id"])),
            ("verify", lambda p: p["receipt"].update(publication=True)),
            ("verify", lambda p: p["receipt"]["files"][NAMES[0]].update(size=True)),
            ("verify", lambda p: p["receipt"]["files"][NAMES[1]].update(sha256="0"*64)),
        ]
        for i, (stage, corrupt) in enumerate(cases, 1):
            key = str(i)
            self.issue(key, i)

            def malformed(op, binding):
                result = self.service(op, binding)
                if op == stage:
                    corrupt(result)
                return result

            ev.step(self.store, malformed)
            self.assertEqual("failed", self.row(key)["stage"], (i, stage))
            self.assertFalse(ev.is_verified(self.db, key))

    def test_cross_ticket_invocation_collision_is_detected_on_read(self):
        self.issue()
        self.issue("b", 2)
        ev.step(self.store, self.service)
        first = self.db.execute("SELECT * FROM code_repro_runtime WHERE stage='verified'").fetchone()

        def interrupted(op, binding):
            if op == "verify":
                raise SystemExit
            return self.service(op, binding)

        with self.assertRaises(SystemExit):
            ev.step(self.store, interrupted)
        with self.db:
            self.db.execute("""UPDATE code_repro_runtime SET verify_id=?,stage='verified',busy=0,
                lease_until=NULL WHERE stage='stored'""", (first["ingest_id"],))
        self.assertIn("INVALID_RUNTIME_BINDING", ev.blockers(self.db))
        for key in ("a", "b"):
            self.assertFalse(ev.is_verified(self.db, key))

    def test_offline_reconciliation_rejects_spoofed_runtime_trigger(self):
        from tg_triage.legacy_reconciliation import _reject_triggers
        from tg_triage.rules_pending_store import RulesHalt
        _reject_triggers(self.db)
        self.db.execute("DROP TRIGGER code_repro_runtime_binding")
        self.db.execute("""CREATE TRIGGER code_repro_runtime_binding
            BEFORE UPDATE ON code_repro_runtime BEGIN SELECT 1; END""")
        with self.assertRaises(RulesHalt):
            _reject_triggers(self.db)
        with self.assertRaises(ValueError):
            jobs.init_store(self.db)

    def test_read_checks_pair_identity_and_returned_bytes(self):
        self.issue()
        ev.step(self.store, self.service)
        rid = self.row()["runtime_id"]

        def read(name=NAMES[0], key="a", data=BLOBS[NAMES[0]], swapped=False):
            def reader(binding, _):
                if swapped:
                    binding["job_id"] = "b"
                return binding, data
            return ev.get_screenshot(self.store, job_id=key, runtime_id=rid, name=name, read=reader)

        self.assertEqual(BLOBS[NAMES[0]], read())
        for params in (dict(key="b"), dict(name="../file.png"), dict(data=b"tampered"), dict(swapped=True)):
            with self.assertRaises(ValueError):
                read(**params)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE code_repro_runtime SET manifest='{}'")


class IntegrationTests(TestCase):
    def fixture(self, cls):
        fixture = cls()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        return fixture

    def test_router_and_app_server_hold_creation_and_wait_accounting(self):
        for transport in ("router", "app_server"):
            with self.subTest(transport=transport):
                f = self.fixture(workers.WorkerTests)
                path = "src/components/dashboard/views/pos/PosServicesView.tsx"

                class WebReader(workers.Reader):
                    def read_file(self, sha, requested, *, cancel):
                        if (sha, requested) != ("b" * 40, path):
                            raise AssertionError("unexpected source")
                        return ["function listServices() {}", "fixture"]

                def web_turn(case, tools, **kwargs):
                    loc = dict(target="fe_webapp", path=path)
                    self.assertTrue(tools.call("get_module", dict(target="fe_webapp",
                                                                  id="pos-services-catalog"))["ok"])
                    span = dict(loc, **{"from": 1, "to": 2})
                    self.assertTrue(tools.call("read_file", dict(span, scope="modules"))["ok"])
                    result = evidence_format.ReproResult(
                        evidence_format.CONTRACT, "webapp", "POS services", (), "modules", "matched", "high",
                        (dict(loc, line=1, symbol="listServices", note="Catalog load"),),
                        "Fixture filter", (), "", (span,), (), False)
                    return SimpleNamespace(outcome="ok", result=result, prompt_sha="d"*64, counters={})

                worker = f.worker(web_turn)
                worker._reader_factory = WebReader
                worker.config = replace(f.config, code_repro=replace(f.config.code_repro, transport=transport))
                selected = []

                def policy(job_id, run_id):
                    selected.append((job_id, run_id, f.store.connection.in_transaction))
                    return ev.Plan("rehearse", "pos-services-catalog")

                worker._evidence_policy = policy
                self.assertTrue(worker._work_once("e"))
                self.assertEqual("ok", f.run_record()["outcome"])
                self.assertEqual([(f.job()["job_id"], f.run_record()["run_id"], False)], selected)
                self.assertTrue(f.job()["runtime_required"])
                self.assertIsNone(_next_creation(f.pipeline, set(), None))
                chat = f.store.connection.execute("SELECT source_chat_id FROM rules_creation_intents").fetchone()[0]
                f.pipeline._observe_creation_wait({chat})
                self.assertIsNone(f.store.connection.execute("SELECT eligible_since FROM rules_creation_intents").fetchone()[0])
                self.assertTrue(ev.step(f.store, Supervisor()))
                self.assertTrue(ev.is_verified(f.store.connection, f.job()["job_id"]))
                self.assertIsNone(_next_creation(f.pipeline, set(), None))
                f.github.assert_not_called()

    def test_non_webapp_bypasses_policy(self):
        f = self.fixture(workers.WorkerTests)
        worker = f.worker(f.matched)
        worker._execute = Mock(return_value=terminal("a", "be"))
        worker._evidence_policy = Mock()
        self.assertTrue(worker._work_once("e"))
        worker._evidence_policy.assert_not_called()
        self.assertFalse(f.job()["runtime_required"])

    def test_followup_promotion_blocked_even_after_storage(self):
        f = self.fixture(board.BoardWorkerTests)
        run = terminal("append")
        with f.store.transaction() as db:
            jobs.enqueue_followup(db, job_id="a", repo=board.REPO, issue_number=7, append_chat_id=-1,
                                  append_message_id=2, source_refs=[(-1, 2)], now=NOW)
            job = jobs.claim_next_job(db, worker_epoch="fixture", now=NOW)
            jobs.finish_job(db, "a", "fixture", run, now=NOW, evidence_plan=ev.Plan("rehearse", "pos-services-catalog"))
        self.assertTrue(ev.step(f.store, Supervisor()))
        with f.store.transaction() as db:
            self.assertFalse(enqueue_promote(db, job=job, run=run, now=NOW, board=f.settings.code_repro.board))
        self.assertIsNone(f.row("a"))
