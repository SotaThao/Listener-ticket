"""T4.A behavior with two real Store connections. All editor I/O is synthetic."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock

from tg_triage import editor_receipts as e
from tg_triage.store import Store


PNG = b"\x89PNG\r\n\x1a\nsynthetic"
URL = "https://github.com/user-attachments/assets/12345678-1234-1234-1234-123456789012"
DOC = "https://github.com/user-attachments/files/123/sample.pdf"
MARK = "<!-- tg:-1:12 -->"
MEDIA = (URL, e.sha(PNG), len(PNG))


def asset(data=PNG, source=("runtime", "j1", "r1", 2, "01-before.png"), ext="png", required=True):
    return e.Asset(source, ext, len(data), e.sha(data), required)


def draft(marker=MARK, files=1):
    return e.Draft("Issue", marker + "\n", "Ảnh " + "\n".join("{{file:%s}}" % i for i in range(files)))


def intent(d=None, **fields):
    d = d or draft()
    return replace(e.Intent("i1", "PersonalProjectJob/telegram-agent", 1411467012, "Writer", "private",
                            "issue", None, MARK, ("triage",), (asset(),), 200, 4, 1000,
                            e.fingerprint(d)), **fields)


def guard(p, **fields):
    return replace(e.Guard(e.fingerprint(p), p.repo, p.repo_id, p.actor, p.actor, p.visibility,
                           p.kind, p.issue, True, p.labels, True, "writer-context"), **fields)


def post_guard(p, d, body):
    return guard(p, editor_hash=e.sha(e.compact([d.title, body])))


def receipt(p, req, data=PNG, url=URL):
    return e.Upload(req, guard(p), url, e.sha(data), len(data), True)


class TestLedger(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "cases.db"
        self.now = 100
        self.db, self.ledger = self.open()
        self.aux, self.other = self.open()
        self.p, self.d = intent(), draft()
        self.events = []
        self.io_writes = []
        self.no_call = Mock()
        self.addCleanup(self.no_call.assert_not_called)
        self.body = self.d.prefix + self.d.evidence.replace("{{file:0}}", URL)
        self.db.connection.execute("PRAGMA busy_timeout=150")
        self.aux.connection.execute("PRAGMA busy_timeout=150")

    def write_during_callback(self, stage):
        with self.aux.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS test_callbacks(stage TEXT)")
            db.execute("INSERT INTO test_callbacks VALUES(?)", (stage,))
        self.io_writes.append(stage)

    def open(self):
        store = Store(str(self.path), recover_pending=False)
        self.addCleanup(store.close)
        return store, e.Ledger(store, clock=lambda: self.now)

    def start(self, p=None, d=None):
        self.ledger.plan(p or self.p, d or self.d)
        return self.ledger.claim(p or self.p)

    def attach(self, lease, p=None, index=0, data=PNG, url=URL, fn=None):
        p = p or self.p

        def choose(req, payload):
            self.write_during_callback("choose")
            self.events.append(("attach", req))
            self.assertEqual(self.other.status(p)["files"][index]["state"], "reserved")
            self.assertIs(payload, data)
            return fn(req) if fn else receipt(p, req, payload, url)

        self.ledger.attach(p, lease, index, data, inspect=lambda: guard(p), choose=choose)

    def send(self, lease, p=None, d=None, body=None, fail=False):
        p, d, body = p or self.p, d or self.d, body or self.body

        def press(req):
            self.write_during_callback("press")
            self.events.append(("press", req))
            self.assertEqual(self.other.status(p)["phase"], "reserved")
            if fail:
                raise TimeoutError("secret")

        self.ledger.submit(p, lease, d, inspect=lambda: post_guard(p, d, body), press=press)

    def read(self, p=None, **kw):
        p = p or self.p

        def observe(req):
            self.write_during_callback("observe")
            self.other.status(p)
            return replace(e.Readback(req, "qa", p.repo, p.repo_id, p.visibility, p.actor,
                                      p.kind, 232, None, 1, "Issue", self.body, (MEDIA,)), **kw)

        self.ledger.reconcile(p, observe=observe)
        return self.ledger.status(p)

    def test_commit_before_io(self):
        lease = self.start()
        self.attach(lease)
        self.send(lease)
        self.ledger.stopped(self.p, lease.epoch, confirmed=True)
        s = self.read()
        self.assertEqual((s["phase"], s["media"]), ("done", "verified"))
        self.assertTrue(s["permalink"].endswith("/issues/232"))
        self.assertEqual([k for k, _ in self.events], ["attach", "press"])
        self.assertNotIn(self.body, s.values())
        self.assertEqual(self.io_writes, ["choose", "press", "observe"])
        self.assertRaises(e.Hold, self.other.claim, self.p)

    def test_restart_before_and_after_link(self):
        a = self.start()
        self.other.stopped(self.p, a.epoch, confirmed=True)
        b = self.other.claim(self.p)
        self.assertRaises(e.Hold, self.attach, a)
        self.attach(b)
        _, fresh = self.open()
        fresh.stopped(self.p, b.epoch, confirmed=True)
        fresh.plan(self.p, self.d)
        c = fresh.claim(self.p)
        self.assertRaises(e.Hold, self.attach, c)
        self.assertRaises(e.Hold, fresh.stopped, self.p, b.epoch, confirmed=True)
        self.send(c)
        self.assertEqual(len(self.events), 2)

    def test_204_is_not_a_url(self):
        a = self.start()
        self.assertRaises(e.Hold, self.attach, a, fn=lambda req: 204)
        self.other.stopped(self.p, a.epoch, confirmed=True)
        self.assertRaises(e.Hold, self.other.claim, self.p)
        self.assertRaises(e.Hold, self.other.reconcile, self.p, observe=lambda _: None)
        self.assertEqual(self.other.status(self.p)["files"][0]["state"], "ambiguous")
        self.assertEqual(len(self.events), 1)

    def test_late_worker_and_link_recovery(self):
        a = self.start()

        def interrupted(req):
            self.other.stopped(self.p, a.epoch, confirmed=True)
            return receipt(self.p, req)

        self.assertRaises(e.Hold, self.attach, a, fn=interrupted)
        self.assertRaises(e.Hold, self.other.reconcile, self.p,
                          observe=lambda req: receipt(self.p, "other"))
        self.other.reconcile(self.p, observe=lambda req: receipt(self.p, req))
        self.send(self.other.claim(self.p))
        self.assertEqual(len(self.events), 2)

    def test_lost_submit_and_media(self):
        a = self.start()
        self.attach(a)
        with self.assertRaisesRegex(e.Hold, "^Editor proof unavailable$"):
            self.send(a, fail=True)
        self.assertRaises(e.Hold, self.send, a)
        self.other.stopped(self.p, a.epoch, confirmed=True)
        self.now = 300
        for change in (dict(actor="other"), dict(matches=2), dict(title="edited"), dict(repo="Me/Project"),
                       dict(kind="append"), dict(repo_id=True), dict(visibility="public"),
                       dict(comment=1), dict(body=self.body + " "), dict(session="writer-context"),
                       dict(request="wrong"), dict(issue=False)):
            with self.subTest(bad=list(change)):
                self.assertRaises(e.Hold, self.read, **change)
        s = self.read(media=())
        self.assertEqual((s["phase"], s["media"]), ("done", "unverified"))
        for media in ((URL + "?bad", e.sha(PNG), len(PNG)), (URL, "0"*64, len(PNG)), (URL, e.sha(PNG), True)):
            self.assertEqual(self.read(media=(media,))["media"], "unverified")
        self.assertRaises(e.Hold, self.read, issue=233)
        self.assertEqual(self.read()["media"], "verified")
        self.assertEqual(len(self.events), 2)

    def test_preflight_and_editor_changes(self):
        a = self.start()
        bad = (dict(repo_id=1), dict(reader="reader"), dict(actor="stranger"), dict(approved=1),
               dict(repo="org/other"), dict(kind="feedback"), dict(visibility="unknown"),
               dict(labels=()), dict(intent_hash="bad"))
        for change in bad:
            self.assertRaises(e.Hold, self.ledger.attach, self.p, a, 0, PNG,
                              inspect=lambda: guard(self.p, **change), choose=self.no_call)
        self.assertRaises(e.Hold, self.attach, a, data=PNG[:-1] + b"x")
        self.assertRaises(e.Hold, self.send, a)
        self.attach(a)
        for change in (*bad, dict(session="new"), dict(editor_hash="bad")):
            self.assertRaises(e.Hold, self.ledger.submit, self.p, a, self.d,
                              inspect=lambda: replace(post_guard(self.p, self.d, self.body), **change),
                              press=self.no_call)
        self.assertRaises(e.Hold, self.send, a, d=replace(self.d, title="other"))
        self.now = 200
        self.assertRaises(e.Hold, self.send, a)
        self.assertEqual(len(self.events), 1)

    def test_repository_policy_and_quota(self):
        tg = asset(source=("telegram", "-12", 33))
        for change in (dict(visibility="public"), dict(assets=(tg,)),
                       dict(assets=(tg,), repo_id=1, telegram_allowed=True),
                       dict(assets=(tg,), repo="org/other", telegram_allowed=True),
                       dict(max_files=0), dict(max_bytes=1), dict(assets=(tg, tg)),
                       dict(max_files=True), dict(assets=(replace(tg, ext="exe"),)),
                       dict(assets=(asset(), asset(source=("runtime", "j1", "r2", 1, "after"))))):
            self.assertRaises(e.Hold, self.ledger.plan, intent(**change), self.d)
        self.start(intent(visibility="public", public_runtime=True))

    def test_minimum_bytes_and_hash(self):
        self.assertRaises(e.Hold, e.verify_bytes, asset(b"bad"), b"bad")
        self.assertRaises(e.Hold, e.verify_bytes, asset(), bytearray(PNG))
        self.assertRaises(e.Hold, e.verify_bytes, asset(), PNG[:-1] + b"a")
        self.assertRaises(e.Hold, self.ledger.plan,
                          intent(assets=(replace(asset(), size=10485761),), max_bytes=99999999), self.d)

    def test_required_before_optional(self):
        d = draft(files=2)
        p = intent(d, assets=(asset(source=("telegram", "-2", 3), required=False), asset()),
                   telegram_allowed=True, max_files=1)
        a = self.start(p, d)
        self.assertRaises(e.Hold, self.attach, a, p)
        self.attach(a, p, 1)
        state = self.ledger.status(p)
        self.assertEqual(state["files"][0]["reason"], "quota")
        self.send(a, p, d, e.render(p, d, state["files"]))

    def test_optional_text_requires_grant(self):
        p = intent(visibility="public", assets=(asset(required=False),))
        self.assertRaises(e.Hold, self.ledger.plan, p, self.d)
        p = replace(p, text_allowed=True)
        a = self.start(p)
        s = self.other.status(p)
        self.assertEqual(s["files"][0]["reason"], "policy")
        self.send(a, p, body=e.render(p, self.d, s["files"]))
        self.assertEqual([k for k, _ in self.events], ["press"])

    def test_document_and_runtime(self):
        d = draft(files=2)
        tg = asset(b"doc", ("telegram", "-12", 44), "pdf")
        p = intent(d, assets=(asset(), tg), telegram_allowed=True)
        a = self.start(p, d)
        self.attach(a, p)
        self.assertRaises(e.Hold, self.send, a, p, d)
        self.attach(a, p, 1, b"doc", DOC)
        expected = MARK + "\nẢnh " + URL + "\n" + DOC
        self.send(a, p, d, expected)
        self.assertEqual([x for x, _ in self.events], ["attach", "attach", "press"])

    def test_strict_link_receipt(self):
        a = self.start()
        self.assertRaises(e.Hold, self.attach, a, fn=lambda req: None)
        self.ledger.stopped(self.p, a.epoch, confirmed=True)
        for bad in (dict(url=DOC), dict(url=URL + "?token=1"), dict(url=URL + "/.."),
                    dict(url=URL.replace("github.com", "github.com.example.org")),
                    dict(guard=guard(self.p, actor="other")), dict(digest="a" * 64),
                    dict(size=True), dict(confirmed=1), dict(request="wrong")):
            self.assertRaises(e.Hold, self.other.reconcile, self.p,
                              observe=lambda r: replace(receipt(self.p, r), **bad))
        self.other.reconcile(self.p, observe=lambda r: receipt(self.p, r))
        self.assertEqual(self.ledger.status(self.p)["files"][0]["url"], URL)

    def test_no_url_reuse(self):
        d = draft(files=2)
        p = intent(d, assets=(asset(), asset(source=("runtime", "j1", "r1", 3, "02-after.png"))))
        a = self.start(p, d)
        self.attach(a, p)
        self.assertRaises(e.Hold, self.attach, a, p, 1)
        self.assertEqual(self.ledger.status(p)["phase"], "ambiguous")

    def test_plan_idempotency_and_corruption(self):
        self.ledger.plan(self.p, self.d)
        self.other.plan(self.p, self.d)
        for p in (replace(self.p, actor="Other"), replace(self.p, intent="another"),
                  replace(self.p, deadline=201), replace(self.p, assets=(asset(source=("telegram", "2", 1)),))):
            self.assertRaises(e.Hold, self.other.plan, p, self.d)
        with self.aux.transaction() as db:
            db.execute("UPDATE editor_jobs SET data='{}'")
        self.assertRaises(e.Hold, self.ledger.claim, self.p)

    def test_claim_race(self):
        self.ledger.plan(self.p, self.d)
        barrier = threading.Barrier(2)
        results = []

        def race(ledger):
            barrier.wait(5)
            try:
                results.append(ledger.claim(self.p))
            except e.Hold:
                results.append(None)

        threads = [threading.Thread(target=race, args=(l,)) for l in (self.ledger, self.other)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(6)
        self.assertEqual((len(results), results.count(None)), (2, 1))

    def test_fifo_and_isolation(self):
        pairs = []
        for i, target in enumerate((232, 232, 233)):
            marker = "<!-- tg-evidence-update:j%d -->" % i
            d = e.Draft("", "", marker + "\n{{file:0}}")
            p = intent(d, intent="e%d" % i, issue=target, labels=(), kind="evidence", marker=marker)
            self.ledger.plan(p, d)
            pairs.append((p, d))
        (p, d), (same, _), (other, _) = pairs
        self.assertRaises(e.Hold, self.other.claim, other)
        a = self.ledger.claim(p)
        self.assertRaises(e.Hold, self.other.claim, other)
        self.assertRaises(e.Hold, self.other.stopped, p, a.epoch, confirmed=False)
        self.assertRaises(e.Hold, self.attach, a, p, fn=lambda req: None)
        self.ledger.stopped(p, a.epoch, confirmed=True)
        self.assertRaises(e.Hold, self.other.claim, same)
        self.other.claim(other)

    def test_closed_or_public_comment(self):
        d = e.Draft("", "", MARK + "\n{{file:0}}")
        p = intent(d, kind="evidence", issue=232, labels=())
        self.assertRaises(e.Hold, self.ledger.plan, replace(p, visibility="public", public_runtime=True), d)
        a = self.start(p, d)
        self.attach(a, p)
        body = MARK + "\n" + URL
        self.assertRaises(e.Hold, self.ledger.submit, p, a, d, press=self.no_call,
                          inspect=lambda: replace(post_guard(p, d, body), opened=False))
        self.send(a, p, d, body)
        self.ledger.stopped(p, a.epoch, confirmed=True)
        for change in ({"issue": 233, "comment": 7}, {"comment": True}, {"comment": None}):
            self.assertRaises(e.Hold, self.read, p, body=body, title="", **change)
        s = self.read(p, title="", comment=33, body=body)
        self.assertTrue(s["permalink"].endswith("/232#issuecomment-33"))

    def test_utf8_body_and_evidence(self):
        for d in (replace(self.d, prefix=""), replace(self.d, prefix=MARK * 2),
                  replace(self.d, evidence="á" * 8193 + "{{file:0}}"),
                  replace(self.d, suffix="a" * 65536), replace(self.d, suffix=URL),
                  replace(self.d, evidence="{{file:1}}")):
            self.assertRaises(e.Hold, self.ledger.plan, intent(d), d)
        d = replace(self.d, evidence="á" * 8180 + "{{file:0}}")
        p = intent(d)
        a = self.start(p, d)
        self.attach(a, p)
        self.assertRaises(e.Hold, self.send, a, p, d)
        self.assertEqual(len(self.events), 1)

    def test_cross_row_slot_corruption(self):
        self.start()
        d = draft("<!-- tg:-1:13 -->")
        p = intent(d, intent="i2", marker="<!-- tg:-1:13 -->")
        self.other.plan(p, d)
        with self.aux.transaction() as db:
            db.execute("UPDATE editor_jobs SET slot=NULL, state='reserved' WHERE intent='i1'")
        self.assertRaises(e.Hold, self.other.claim, p)

    def test_cross_row_url_corruption(self):
        a = self.start()
        self.attach(a)
        self.send(a)
        self.ledger.stopped(self.p, a.epoch, confirmed=True)
        self.read()
        d = draft("<!-- tg:-1:13 -->")
        p = intent(d, intent="i2", marker="<!-- tg:-1:13 -->")
        b = self.start(p, d)
        with self.aux.transaction() as db:
            db.execute("DELETE FROM editor_links WHERE url=?", (URL,))
        self.assertRaises(e.Hold, self.attach, b, p)
        self.assertEqual(len(self.events), 2)

    def test_qa_aba(self):
        a = self.start()
        self.attach(a)
        self.send(a)
        self.ledger.stopped(self.p, a.epoch, confirmed=True)
        self.read(media=())

        def stale(req):
            self.read(media=())
            p = self.p
            return e.Readback(req, "oldQA", p.repo, p.repo_id, p.visibility, p.actor, p.kind,
                              232, None, 1, "Issue", self.body, (MEDIA,))

        self.assertRaises(e.Hold, self.other.reconcile, self.p, observe=stale)
        self.assertEqual(self.ledger.status(self.p)["media"], "unverified")

    def test_ambiguous_on_hard_stop(self):
        a = self.start()

        def stop(req):
            raise SystemExit()

        self.assertRaises(SystemExit, self.attach, a, fn=stop)
        self.assertEqual(self.other.status(self.p)["phase"], "reserved")
        _, fresh = self.open()
        fresh.stopped(self.p, a.epoch, confirmed=True)
        self.assertEqual(fresh.status(self.p)["phase"], "ambiguous")
        self.assertRaises(e.Hold, fresh.claim, self.p)
        self.assertEqual(len(self.events), 1)

    def test_previous_writer_is_not_qa(self):
        a = self.start()
        self.attach(a)
        self.ledger.stopped(self.p, a.epoch, confirmed=True)
        b = self.other.claim(self.p)
        self.other.submit(self.p, b, self.d,
                          inspect=lambda: replace(post_guard(self.p, self.d, self.body), session="new-context"),
                          press=lambda _: None)
        self.ledger.stopped(self.p, b.epoch, confirmed=True)
        self.assertRaises(e.Hold, self.read, session="writer-context")
        self.assertRaises(e.Hold, self.read, session="new-context")
        self.assertEqual(self.read()["media"], "verified")

    def test_read_callback_fault(self):
        def leak(*_):
            raise TimeoutError("secret")
        a = self.start()
        self.assertRaisesRegex(e.Hold, "^Editor proof unavailable$", self.ledger.attach,
                               self.p, a, 0, PNG, inspect=leak, choose=self.no_call)
        self.attach(a)
        self.send(a)
        self.ledger.stopped(self.p, a.epoch, confirmed=True)
        self.assertRaises(e.Hold, self.ledger.submit, self.p, a, self.d,
                          inspect=self.no_call, press=self.no_call)
        self.assertRaisesRegex(e.Hold, "^Editor proof unavailable$", self.ledger.reconcile,
                               self.p, observe=leak)
        self.assertEqual(self.read()["media"], "verified")

    def test_document_first_in_body(self):
        d = replace(draft(), evidence="{{file:1}}\n{{file:0}}")
        tg = asset(b"doc", ("telegram", "-12", 44), "pdf")
        p = intent(d, assets=(asset(), tg), telegram_allowed=True)
        a = self.start(p, d)
        self.attach(a, p)
        self.attach(a, p, 1, b"doc", DOC)
        body = d.prefix + DOC + "\n" + URL
        self.send(a, p, d, body)
        self.ledger.stopped(p, a.epoch, confirmed=True)
        s = self.read(p, body=body, media=((DOC, tg.digest, 3), MEDIA))
        self.assertEqual(s["media"], "verified")

    def test_same_lease_nested(self):
        a = self.start()

        def overlap(req):
            self.assertRaises(e.Hold, self.other.attach, self.p, a, 0, PNG,
                              inspect=self.no_call, choose=self.no_call)
            return receipt(self.p, req)

        self.attach(a, fn=overlap)
        self.assertEqual(len(self.events), 1)

    def test_end_to_end_evidence_limit(self):
        d = e.Draft("", "á" * 8200, MARK + "{{file:0}}")
        p = intent(d, kind="evidence", issue=232, labels=())
        self.assertRaises(e.Hold, self.ledger.plan, p, d)

    def test_expiry_after_chooser(self):
        a = self.start()

        def after_deadline(req):
            self.now = 200
            return receipt(self.p, req)

        self.assertRaises(e.Hold, self.attach, a, fn=after_deadline)
        self.other.stopped(self.p, a.epoch, confirmed=True)
        self.other.reconcile(self.p, observe=lambda r: receipt(self.p, r))
        self.assertRaises(e.Hold, self.other.claim, self.p)
        self.assertEqual(self.other.status(self.p)["files"][0]["url"], URL)

    def test_t3c_pair_has_no_write_grant(self):
        from unittest.mock import patch
        from tests import test_runtime_handoff as v2

        handoff = v2.HandoffTests()
        self.addCleanup(handoff.doCleanups)
        handoff.setUp()
        with patch.dict(v2.pos.BLOBS, {n: PNG + n.encode() for n in v2.pos.NAMES}):
            key = handoff.run_web(create=True)
        read_only = handoff.open(read_only=True)
        checkpoint, pairs = e.runtime_files(read_only, key, read=handoff.read)
        self.assertEqual(len(checkpoint), 64)
        self.assertEqual(tuple(a.source for a, _ in pairs),
                         tuple(("runtime", key.job_id, key.runtime_id, i, n)
                               for i, n in enumerate(v2.pos.NAMES, 1)))
        self.assertRaises(e.Hold, e.runtime_files, read_only,
                          replace(key, worker_epoch="wrong"), read=handoff.read)
        self.assertEqual(read_only.connection.total_changes, 0)
        d = draft(files=2)
        p = intent(d, repo=key.repo, repo_id=123, intent=key.intent_id, assets=tuple(a for a, _ in pairs))
        a = self.start(p, d)
        self.assertRaises(e.Hold, self.ledger.attach, p, a, 0, pairs[0][1],
                          inspect=lambda: guard(p, approved=False), choose=self.no_call)
        self.assertRaises(e.Hold, self.attach, a, p, 0, pairs[1][1])
        self.assertFalse(self.events)

    def test_no_grant_from_identical_preview(self):
        self.assertRaises(e.Hold, self.ledger.plan, self.d, self.d)
        self.assertFalse(self.events)
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM editor_jobs").fetchone()[0], 0)
