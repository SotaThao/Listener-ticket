"""Projection against the GĐ1 fixture and the same submission ledger used by Listener."""
import hashlib
import json
import sqlite3
import time
import unittest
from dataclasses import replace
from unittest.mock import patch

from tg_triage import admin_journey as ui, classification_log as cl
from tg_triage.editor_publish import EditorHost
from . import test_scenario_plans as base, test_editor_cutover as editor


def with_editor(case, *, fault=None):
    raw = base.fixtures.message
    case.calls, case.restored, case.fail = [], 0, fault

    def source(mid, *args, **kwargs):
        if mid == 42:
            kwargs.update(has_image=True, image_size=len(editor.fx.PNG))
        return raw(mid, *args, **kwargs)

    def pipeline(settings, store, model, github, **options):
        case.store = store
        settings = replace(settings, gh_repo=editor.REPO)
        github.authenticated_comment_author = lambda:editor.ACTOR
        github.private_creation_destination_verified = lambda:True
        lifecycle = github.lifecycle_snapshot
        github.lifecycle_snapshot = lambda n:dict(lifecycle(n), repo=editor.REPO)
        # Share the scenario fixture's in-memory issue list across editor and text cases.
        submit = github.create_issue
        class EditorSession(editor.Session):
            def call(self, op, **params):
                if op == "press":
                    issue = editor.e.Draft(self.title, self.body)
                    case.assertEqual(submit(issue)[0],42)
                return super().call(op, **params)
        host = EditorHost(store, repo=editor.REPO, repo_id=1411467012, actor=editor.ACTOR,
                          factory=lambda _:EditorSession(case), approved=lambda _:True)
        case.pipe = editor.Pipeline(settings, store, model, github, editor=host,
            downloader=editor.fx.FakeDownloader({42:(editor.fx.PNG,"demo.png")}), **options)
        return case.pipe

    with patch.object(base.fixtures,"Pipeline",pipeline), patch.object(base.fixtures,"message",source):
        return case._run_case({"intent":"feedback", **base.FEEDBACK},
                              "khó tìm giao dịch, thêm bộ lọc ngày", second=True)


def run_row(db, ids, final="MULTI", topic=None):
    chat = db.execute("SELECT chat_id FROM messages WHERE message_id=?", (ids[0],)).fetchone()[0]
    keys = [[chat, mid] for mid in ids]
    fp = hashlib.sha256(cl._json(sorted(keys)).encode("utf8")).hexdigest()
    run = cl._insert_run(db,dict(created_at=time.time(),turn_key="ui-test-"+final,topic_id=topic,
        phase="assistant_decide",batch_fingerprint=fp,chat_id=chat,message_ids=json.dumps(ids),
        id_space="message",rules_fingerprint="offline",model="offline",provider="fixture",
        model_calls=1,latency_ms=340,final_state=final,
        proposal_json=json.dumps([{"intent":"feedback","prompt":"secret-canary"}]),
        code_precheck_json=json.dumps({"handled_by_code":False}),
        _source_keys=[(mid,chat,mid) for mid in ids]))
    return db.execute("SELECT * FROM classification_runs WHERE run_id=?",(run,)).fetchone()


class AdminJourney(unittest.TestCase):
    def setUp(self):
        self.fx=base.ScenarioPlanTests()
        self.addCleanup(self.fx.doCleanups)

    def test_editor_receipt_stays_on_its_source_and_revision(self):
        db,_=with_editor(self.fx)
        self.assertEqual(self.fx.calls.count("press"),1)
        row=run_row(db,[42,52])
        before=db.total_changes
        data=ui.journey(db,row)
        self.assertEqual(db.total_changes,before)
        self.assertEqual(len(data["topics"]),2)
        versions={t["intent"]:t["versions"][0] for t in data["topics"]}
        self.assertEqual(versions["bug"]["history"],[])
        post,=versions["feedback"]["history"]
        self.assertEqual((post["kind"],post["issue"],post["verified"]),("feedback",42,True))
        self.assertEqual(post["files"],[dict(origin="telegram",reason=None,state="verified")])
        for value in ("github.com","secret-canary","demo.png","binding_digest","khó tìm","/home/","cookie"):
            self.assertNotIn(value,json.dumps(data,ensure_ascii=False))

    def test_supplements_do_not_overwrite_prior_receipts(self):
        db,_=with_editor(self.fx)
        for mid in (53,54):
            m=base.fixtures.message(mid,text="vẫn bị",reply_to_id=42,chat_title="Nhóm POS")
            self.assertEqual(self.fx.pipeline.process(m).decision,"followup")
        data=ui.journey(db,run_row(db,[54],"APPEND"))
        topic,=data["topics"]
        self.assertEqual([v["state"] for v in topic["versions"]],["READY","APPEND","APPEND"])
        self.assertEqual([len(v["history"]) for v in topic["versions"]],[1,0,0])

    def test_corrupted_link_fails_closed(self):
        db,_=with_editor(self.fx)
        row=run_row(db,[42])
        db.execute("UPDATE editor_jobs SET data='{}'")
        data=ui.journey(db,row)
        self.assertTrue(data["partial"])
        self.assertNotIn('"issue": 42',json.dumps(data))

    def test_forged_source_and_missing_history(self):
        db,_=self.fx._run_case({"intent":"task", **base.TASK},"gán lại function")
        row=dict(run_row(db,[42],"READY"))
        self.assertEqual(ui.journey(db,row)["topics"][0]["intent"],"task")
        for k,v in (("chat_id",123),("message_ids","[52]"),("batch_fingerprint","0"*64)):
            data=ui.journey(db,dict(row,**{k:v}))
            self.assertTrue(data["partial"])
            self.assertEqual(data["topics"],[])

    def test_precheck_and_legacy_no_assumptions(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        for known in (True,False,None):
            row=dict(run_id=7,code_precheck_json=json.dumps(dict(handled_by_code=known)),
                     final_state="HOLD",proposal_json='[{"intent":"bug"},{"intent":"private"}]')
            data=ui.journey(db,row)
            self.assertIs(data["precheck"],known)
            self.assertEqual(data["proposal"],["bug"])
            self.assertEqual(data["decision"],"HOLD")
            self.assertTrue(data["partial"])
            self.assertEqual(data["topics"],[])

    def test_media_failure_does_not_erase_issue_proof(self):
        entry=ui._publication(dict(kind="issue",phase="done",verified=True,issue=7,comment=None,
            files=[dict(origin="runtime",state="verified",url="secret-canary")],media="unverified"))
        self.assertEqual((entry["issue"],entry["media"]),(7,"unverified"))
        self.assertNotIn("secret-canary",str(entry))
        held=ui._publication(dict(entry,phase="ambiguous"))
        self.assertFalse(held["verified"])
        self.assertIsNone(held["issue"])
