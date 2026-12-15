"""Listener editor cutover. All decisions run against the real Store and a closed fake editor."""
import base64
from dataclasses import replace
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from tg_triage import editor_publish as h, editor_receipts as e, evidence_v2 as v2, evidence_format as fmt
from tg_triage import published_evidence as pub
from tg_triage.attachments import AttachmentResult
from tg_triage.pipeline import Pipeline
from tg_triage.rules_pending_store import RulesHalt, check_before_recovery
from tg_triage.store import Store
from tests import helpers as fx

REPO = "PersonalProjectJob/telegram-agent"
ACTOR = "offline-qa"
MARK = "<!-- tg:-1:2 -->"
URL = "https://github.com/user-attachments/assets/11111111-2222-4333-8444-555555555555"


class Session:
    def __init__(self, case):
        self.case = case
        self.title = self.body = ""
        self.media = []
        self.p = None

    def call(self, op, **q):
        c = self.case
        c.calls.append(op)
        c.assertFalse(c.pipe._lock._is_owned())
        c.assertFalse(c.store.connection.in_transaction)
        if c.fail == op:
            raise IOError()
        if op=="open":
            self.p = q
            self.media = [tuple(r) for r in q["restored"]]
            c.restored += len(self.media)
        if op in ("open","inspect","fill"):
            if op=="fill":
                self.title, self.body = q["title"], q["body"]
            p = dict(self.p)
            if c.fail == "actor":
                p["actor"] = "different"
            if c.fail == "expired" and op=="inspect":
                c.clock += 310
            return dict(p, ok=True, opened=True, title=self.title, body=self.body)
        intent = c.store.connection.execute("SELECT state FROM editor_jobs ORDER BY seq DESC LIMIT 1").fetchone()
        if op in ("attach","press"):
            c.assertEqual(intent[0],"reserved")
        if op=="attach":
            data=base64.b64decode(q["data"])
            link=URL if c.fail!="missing" else ""
            self.media.append((link,e.sha(data),len(data)))
            return dict(ok=True,request=q["request"],url=link,digest=e.sha(data),size=len(data))
        if op=="press":
            c.body=self.body
            return dict(ok=True)
        c.assertEqual(op,"readback")
        issue=self.p["issue"]
        return dict(ok=True,request=q["request"],repo=REPO,repo_id=1411467012,
            visibility="private",actor=ACTOR,issue=issue or 42,
            comment=101 if issue and self.p["kind"]!="refresh" else None,matches=1,
            title=self.title,body=self.body,media=[] if c.fail=="bytes" else self.media)

    def close(self):
        return self.case.fail != "orphan"


class Cutover(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"cases.sqlite"
        self.calls=[]
        self.fail=None
        self.clock=10000
        self.restored=0
        self.store=Store(str(self.path))
        self.addCleanup(self.store.close)
        self.settings=replace(fx.config("live"),gh_repo=REPO)
        self.github=fx.FakeGitHub()
        self.github.authenticated_comment_author=lambda: ACTOR
        self.github.private_creation_destination_verified=lambda: True
        self.make_host()
        self.asset=e.Asset(("telegram","-1",2),"png",len(fx.PNG),e.sha(fx.PNG))
        self.draft=e.Draft("Test", MARK+"\n\n![Test]({{file:0}})")
        self.kw=dict(key="action",topic="topic",marker=MARK,labels=("triage",))

    def make_host(self):
        self.host=h.EditorHost(self.store,repo=REPO,repo_id=1411467012,actor=ACTOR,factory=lambda _:Session(self),
                               approved=lambda p: True, clock=lambda:self.clock)
        self.pipe=Pipeline(self.settings,self.store,fx.FakeCaseModel(fx.ticket((1,))),self.github,
                           editor=self.host,downloader=fx.FakeDownloader({1:(fx.PNG,"private.png")}))

    def send(self, **overrides):
        with self.pipe._lock:
            return self.host.send(self.pipe,self.draft,[(self.asset,fx.PNG)],**(self.kw | overrides))

    def test_pipeline_creates_once_without_cli_or_rest(self):
        decision=self.pipe.process(fx.message(1,has_image=True,image_size=100))
        self.assertEqual((decision.decision,decision.issue_number,decision.images),("issue",42,1))
        self.assertEqual(self.github.calls,[])
        self.assertNotIn("{{file:",self.body)
        self.assertIn(URL,self.body)
        self.assertEqual(self.calls.count("press"),1)

    def test_deadline_after_inspection_stops_before_selection(self):
        self.fail="expired"
        with self.assertRaises(e.Hold):
            self.send()
        self.assertNotIn("attach",self.calls)

    def test_expired_prewrite_does_not_starve_same_target(self):
        self.fail="open"
        self.draft=e.Draft("",self.draft.prefix)
        self.kw.update(labels=(),issue=83,route="append",lead=(-1,2))
        with self.assertRaises(e.Hold):
            self.send()
        self.clock+=310
        self.fail=None
        other="<!-- tg:-1:3 -->"
        self.draft=replace(self.draft,prefix=self.draft.prefix.replace(MARK,other))
        self.asset=replace(self.asset,source=("telegram","-1",3))
        self.assertEqual(self.send(key="other",marker=other,lead=(-1,3)).comment,101)

    def test_restart_after_attach_restores_exact_bytes(self):
        self.fail="fill"
        with self.assertRaises(e.Hold):
            self.send()
        self.fail=None
        self.make_host()
        result=self.send()
        self.assertEqual(self.send(),result)
        self.assertEqual((result.issue,self.restored,self.calls.count("attach"),self.calls.count("press")),(42,1,1,1))
        check_before_recovery(self.path,rules_mode=False)

    def test_unconfirmed_exit_keeps_slot(self):
        self.fail="orphan"
        with self.assertRaises(e.Hold):
            self.send()
        self.assertEqual(self.store.connection.execute("SELECT slot FROM editor_jobs").fetchone()[0],1)
        with self.assertRaises(e.Hold):
            self.send()
        self.assertEqual(self.calls.count("press"),1)

    def test_204_does_not_trigger_retry(self):
        self.fail="missing"
        for _ in range(2):
            with self.assertRaises(e.Hold):
                self.send()
        self.assertEqual(self.calls.count("attach"),1)
        self.assertNotIn("press",self.calls)

    def test_lost_post_holds(self):
        self.fail="press"
        for _ in range(2):
            with self.assertRaises(e.Hold):
                self.send()
        self.assertEqual(self.calls.count("press"),1)
        self.assertEqual(self.github.calls,[])

    def test_post_and_display_status_are_separate(self):
        self.fail="bytes"
        for _ in range(2):
            with self.assertRaises(e.Hold):
                self.send()
        s=json.loads(self.store.connection.execute("SELECT data FROM editor_jobs").fetchone()[0])
        self.assertEqual((s["phase"],s["media"]),("done","unverified"))
        self.assertEqual(self.calls.count("press"),1)

    def test_mismatched_actor_and_denied_policy(self):
        self.fail="actor"
        with self.assertRaises(e.Hold):
            self.send()
        self.assertNotIn("attach",self.calls)
        self.host.approved=lambda _:None
        with self.assertRaises(e.Hold):
            self.send()
        self.assertEqual(self.calls.count("open"),1)

    def test_tamper_blocks_startup_and_historical_reuse(self):
        self.send()
        root={"issue_number":42}
        message=fx.message(2,chat_id=-1,has_image=True)
        self.assertEqual(h.previous_media(self.store.connection,root,[message],REPO),([("Ảnh",URL)],[]))
        self.assertEqual(h.previous_media(self.store.connection,{"issue_number":43},[message],REPO),([],[]))
        with self.store.transaction() as db:
            db.execute("DELETE FROM editor_links WHERE url=?",(URL,))
        with self.assertRaises(RulesHalt):
            check_before_recovery(self.path,rules_mode=False)
        with self.assertRaises(e.Hold):
            h.previous_media(self.store.connection,root,[message],REPO)

    def test_shared_legacy_quota(self):
        self.store.reserve_attachment_call("x",5,"old",10)
        self.pipe.config=replace(self.settings,attachments=replace(self.settings.attachments,max_per_hour=1))
        with self.assertRaises(e.Hold):
            self.send()
        self.assertNotIn("attach",self.calls)

    def test_payload_and_destination_bound(self):
        with self.assertRaises(e.Hold):
            self.send(check=lambda:False)
        self.assertEqual(self.calls,[])
        self.send(route="feedback")
        with self.assertRaises(e.Hold):
            self.send(route="n9")
        self.assertEqual(self.calls.count("press"),1)

    def test_two_staged_messages_get_different_tags(self):
        left=AttachmentResult(images=[("A","{{file:0}}")],staged=[(self.asset,fx.PNG)])
        right=AttachmentResult(documents=[("B","{{file:0}}")],staged=[(self.asset,fx.PNG)])
        h.combine(left,right)
        self.assertEqual(left.documents,[("B","{{file:1}}")])
        self.assertNotIn("PNG",repr(left))

    def test_evidence_v2_preserves_prior_summary_and_exact_refresh(self):
        run="run-01"
        old=fmt.render_creation_summary(None,run_id=run)
        block=v2.render(old,run,"OBSERVED",[URL])
        self.assertTrue(v2.verify(block,run))
        self.assertFalse(v2.verify(block,run+"x"))
        self.assertFalse(v2.verify(block.replace(URL,URL+"?key=hidden"),run))
        self.assertFalse(v2.verify(v2.render(None,run,"UNKNOWN",["{{file:0}}"]),run))
        body,fields=pub.compose_creation_body(MARK+"\nBase",block,run)
        proof=pub.PublishedEvidence.from_snapshot(dict(fields,repo=REPO,issue_number=42,body_sha=pub.digest(body)))
        proof.require_summary_for_write()
        proof.verify_body(body)
        updated=proof.append_to(MARK+"\nChanged")
        proof.verify_body(updated,current=False)
        self.assertTrue(updated.endswith(block))
        with self.assertRaises(pub.PublishedEvidenceError):
            proof.verify_body(updated.replace(URL,"untrusted"),current=False)

    def test_evidence_update_and_budget(self):
        block=v2.render(None,"job-1","NOT_OBSERVED",[URL],update=True)
        self.assertTrue(v2.verify(block,"job-1",update=True))
        self.assertFalse(v2.verify(block,"job-1"))
        with self.assertRaises(fmt.EvidenceTooLarge):
            v2.render(None,"job-1","NOT_OBSERVED",[URL],update=True,limit=len(block.encode())-1)
