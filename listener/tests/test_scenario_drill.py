import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from tg_triage.scenario_drill import Queue, compile_read, fingerprint, judge


def pins(job):
    return dict(job_id=job, revision=1, target_ref="same", operation_id=job,
                plan_hash="a"*64, domain="rehearsal")


def proof(lease):
    return dict(origin=lease["stage"], lease_hash=fingerprint(lease), domain="rehearsal",
                before_sha256="1"*64, after_sha256="2"*64, sample_hash=fingerprint({}))


class TestQueue(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "db")
        self.now = 0
        self.a, self.b = [Queue(sqlite3.connect(path, check_same_thread=False),
                                clock=lambda: self.now) for _ in range(2)]
        for q in (self.a, self.b):
            self.addCleanup(q.db.close)
        self.a.add(pins("first"))
        self.b.add(pins("second"))

    def finish(self, lease):
        while lease["stage"] != "done":
            stage = self.a.begin(lease)
            self.assertFalse(self.a.db.in_transaction)
            self.a.advance(lease, stage, proof(lease), sample={})

    def test_fifo_race(self):
        barrier = Barrier(2)

        def run(q):
            barrier.wait()
            return q.claim()

        self.b.add(dict(pins("delta"), revision=2, operation_id="append"))
        with ThreadPoolExecutor(2) as pool:
            leases = list(pool.map(run, [self.a, self.b]))
        self.assertEqual(leases.count(None), 1)
        lease = next(filter(None, leases))
        self.assertEqual(lease["binding"]["job_id"], "first")
        self.finish(lease)
        second = self.b.claim()
        self.assertEqual(second["binding"]["job_id"], "second")
        self.finish(second)
        self.assertEqual(self.a.claim()["binding"]["operation_id"], "append")

    def test_resume_and_fencing(self):
        old = self.a.claim()
        self.a.begin(old)
        self.a.advance(old, "play", proof(old))
        self.assertEqual(self.b.recover(stopped_epoch=old["epoch"]), "RESUME")
        new = self.b.claim()
        self.assertEqual(new["stage"], "store")
        self.assertNotEqual(old["epoch"], new["epoch"])
        self.assertEqual(dict(old, epoch=new["epoch"]), new)
        for bad in (old, dict(new, session="swap"), dict(new, runtime="swap")):
            with self.assertRaises(ValueError):
                self.a.begin(bad)
        with self.assertRaises(ValueError):
            self.a.recover(stopped_epoch=old["epoch"])
        self.b.begin(new)
        for bad in (proof(old), dict(proof(new), after_sha256="3"*64),
                    dict(proof(new), domain="other"), dict(proof(new), sample_hash="4"*64)):
            with self.assertRaises(ValueError):
                self.b.advance(new, "store", bad)
        self.assertEqual(self.b.advance(new, "store", proof(new)), "judge")

    def test_uncertain_call_never_replayed(self):
        lease = self.a.claim()
        self.a.begin(lease)
        self.assertEqual(self.b.recover(stopped_epoch=lease["epoch"]), "HOLD")
        self.now = 301
        self.assertIsNone(self.b.claim())
        self.assertEqual(self.a.recover(stopped_epoch=lease["epoch"]), "HOLD")

    def test_expiry_and_unconfirmed_stop(self):
        lease = self.a.claim()
        with self.assertRaises(ValueError):
            self.b.recover()
        self.assertIsNone(self.b.claim())
        self.assertEqual(self.b.recover(stopped_epoch=lease["epoch"]), "RESUME")
        renewed = self.b.claim()
        self.assertEqual(renewed["deadline"], lease["deadline"])
        self.now = 300
        with self.assertRaises(ValueError):
            self.b.begin(renewed)
        self.assertEqual(self.a.recover(stopped_epoch=renewed["epoch"]), "EXPIRED")
        self.now = 900
        self.assertIsNone(self.a.claim())
        self.assertEqual([r["state"] for r in self.b.rows()], ["EXPIRED", "EXPIRED"])

    def test_terminal_receipt_survives_restart(self):
        lease = self.a.claim()
        for stage in ("play", "store"):
            self.a.begin(lease)
            self.a.advance(lease, stage, proof(lease))
        self.a.begin(lease)
        with self.assertRaises(ValueError):
            self.b.advance(lease, "judge", proof(lease), sample={"fake": True})
        self.assertNotEqual(self.a.rows()[0]["state"], "DONE")
        final = dict(lease)
        self.b.advance(lease, "judge", proof(lease), sample={})
        self.b.db.close()
        self.assertEqual(self.a.result(final), "UNKNOWN")
        with self.a.db:
            self.a.db.execute("UPDATE rehearsal SET verdict='OBSERVED' WHERE id=1")
        with self.assertRaises(ValueError):
            self.a.result(final)

    def test_corrupt_receipt(self):
        lease = self.a.claim()
        self.a.begin(lease)
        self.a.advance(lease, "play", proof(lease))
        with self.a.db:
            self.a.db.execute("UPDATE rehearsal SET receipts='[]' WHERE id=1")
        self.assertEqual(self.b.recover(stopped_epoch=lease["epoch"]), "HOLD")

    def test_budget_includes_lock_delay(self):
        observed = []
        self.a.clock = lambda: observed.append(self.a.db.in_transaction) or 900
        self.assertIsNone(self.a.claim())
        self.assertEqual(observed, [True])
        with self.assertRaises(ValueError):
            self.b.claim()

    def test_wrong_domain_and_duplicates(self):
        with self.assertRaises(ValueError):
            self.b.add(dict(pins("x"), domain="live"))
        with self.assertRaises(ValueError):
            self.b.add(pins("first"))
        with self.assertRaises(sqlite3.IntegrityError):
            self.b.add(dict(pins("third"), operation_id="first"))


    def test_rejected_expiry_is_durable(self):
        lease = self.a.claim()
        self.now = 300
        with self.assertRaises(ValueError):
            self.a.begin(lease)
        self.now = 299
        with self.assertRaises(ValueError):
            self.b.begin(lease)

    def test_expired_result_stays_expired(self):
        lease = self.a.claim()
        self.a.begin(lease)
        for self.now in (300, 299):
            with self.assertRaises(ValueError):
                self.b.advance(lease, "play", proof(lease))

    def test_supersession(self):
        self.b.add(dict(pins("first"), revision=2, operation_id="append"))
        self.assertEqual(self.a.rows()[0]["state"], "STALE")
        lease = self.a.claim()
        self.assertEqual(lease["binding"]["job_id"], "second")
        for attempt in range(2):
            with self.assertRaises(ValueError):
                self.b.add(dict(pins("second"), revision=2, operation_id="other"))
            if not attempt:
                self.b.recover(stopped_epoch=lease["epoch"])
        self.finish(self.b.claim())
        self.assertEqual(self.b.claim()["binding"]["revision"], 2)


class TestRead(unittest.TestCase):
    def test_controls(self):
        b = dict(action="select_tab", role="reader", domain="rehearsal", publication=False)
        before = dict(active=False, subject=True, control=True, ready=True)
        after = dict(before, active=True)
        sample = dict(before=before, after=after, role="reader", safe=True, action="select_tab")
        self.assertEqual(judge(b, sample), "OBSERVED")
        self.assertEqual(judge(b, dict(sample, after=dict(after, subject=False))), "NOT_OBSERVED")
        for key in ("control", "active", "ready"):
            self.assertEqual(judge(b, dict(sample, after=dict(after, **{key: False}))), "UNKNOWN")
        for change in (dict(safe=False), dict(role="owner"), dict(action="other"),
                       dict(before=dict(before, subject=1)), dict(before={})):
            self.assertEqual(judge(b, dict(sample, **change)), "UNKNOWN")

    def test_independent_source_and_permission(self):
        view = dict(title="Archive", role="reader", tab="Blue", search="Query", query="Sky",
                    items=["Rose", "Sky"], route="/lab", component="Demo", id="a")
        plan = dict(intent="bug", facts=[dict(name="observed", text="Archive chọn thẻ Blue vẫn còn Rose và Sky")], objectives=[dict(id="O1")],
                    binding_digest="digest")
        action = dict(action="select_tab", target="Blue", role="reader", subject="Rose", control="Sky")
        ev = dict(ref="source", location=dict(target="fe_webapp", method="source_lookup"),
                  untrusted_lines=[json.dumps(view)])
        settings = dict(view=view, enabled=True, roles=["reader"], proof=ev)
        grant = compile_read(plan, action, **settings)
        self.assertEqual(grant["case_contract"]["expected_basis"], "reported_only")
        for change in (dict(enabled=False), dict(roles=[]), dict(roles=["reader", "other"]),
                       dict(view=dict(view, id="b")), dict(view=dict(view, route="https://invalid"))):
            with self.assertRaises(ValueError):
                compile_read(plan, action, **(settings | change))
        for change in (dict(command="click"), dict(target="other"), dict(action="post"), dict(role="owner")):
            with self.assertRaises(ValueError):
                compile_read(plan, action | change, **settings)
        search = dict(action, action="filter_local", target="Query")
        for message in ("Archive chọn thẻ Blue Rose Sky", "Archive Rose lọc Skyline",
                        "Archive Rose chọn Blue rồi lọc Sky", "Archive Rose chọn BlueSky"):
            altered = dict(plan, facts=[dict(name="observed", text=message)])
            with self.assertRaises(ValueError):
                compile_read(altered, search, **settings)
        with self.assertRaises(ValueError):
            compile_read(dict(plan, facts=[dict(name="observed", text="Archive Rose chọn"),
                                          dict(name="object", text="Blue")]), action, **settings)
        for text in ("Archive chọn thẻ Blue, Rose đã ẩn, Sky vẫn còn.", "Archive không chọn Blue vẫn còn Rose", 'Archive chọn "Blue Lake" vẫn thấy Rose',
                     "Archive chọn Blue rồi Rose biến mất", "Archive chọn Blue, Rose đã mất"):
            with self.assertRaises(ValueError):
                compile_read(dict(plan, facts=[dict(name="observed", text=text)]), action, **settings)
        for intent in ("task", "feedback"):
            with self.assertRaises(ValueError):
                compile_read(dict(plan, intent=intent), action, **settings)
