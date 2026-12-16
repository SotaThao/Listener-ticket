"""Pre-T5. Exercise durable flows with the real Pipeline, temporary store and a closed transport."""
from dataclasses import replace
import json
import unittest
from types import SimpleNamespace

from tests import helpers as fx
from tests import test_editor_cutover as cut, test_rules_extensions as rules, test_lifecycle as life
from tg_triage import editor_publish as host, editor_receipts as e, followups


class Routes(unittest.TestCase):
    actor = cut.ACTOR
    fault = None

    def install(self, pipeline, mid):
        self.store, self.pipe = pipeline.store, pipeline
        self.restored, self.calls = 0, []
        # All original tests use sandbox/triage. Rebase only the synthetic origin before the new event.
        pipeline.config = replace(pipeline.config, gh_repo=cut.REPO)
        with self.store.transaction() as db:
            db.execute("UPDATE messages SET issue_url=replace(issue_url,'sandbox/triage',?)", (cut.REPO,))
            db.execute("UPDATE followup_roots SET context_state=replace(context_state,'sandbox/triage',?)",
                       (cut.REPO,))
        pipeline.github.authenticated_comment_author = lambda: self.actor
        pipeline.github.private_creation_destination_verified = lambda: True
        lifecycle = pipeline.github.lifecycle_snapshot
        pipeline.github.lifecycle_snapshot = lambda n: dict(lifecycle(n), repo=cut.REPO, updated_at="event-v1")
        pipeline.editor = host.EditorHost(self.store, repo=cut.REPO, repo_id=1411467012,
            actor=self.actor, factory=self.session, approved=lambda p: True)
        pipeline.attachments.repo = cut.REPO
        pipeline.attachments.editor = pipeline.editor
        pipeline.attachments.downloader = fx.FakeDownloader({mid: (self.photo(), 'photo.jpg')})
        pipeline.attachments.uploader = None

    def photo(self):
        return fx.JPG

    def session(self, intent):
        return cut.Session(SimpleNamespace(pipe=self.pipe, store=self.store, calls=self.calls, fail=self.fault,
                        restored=0, assertEqual=self.assertEqual, assertFalse=self.assertFalse))

    def message(self, mid, target, text):
        return fx.message(mid, reply_to_id=target, text=text, has_image=True,
                          image_size=len(self.photo()), image_mime="image/jpeg")

    def follow(self, related=False, *, attaches=1, presses=1):
        case = life.LifecycleTests()
        self.addCleanup(case.doCleanups)
        store, model, gh, sent, pipeline = case.setup_lifecycle()
        if related:
            model.value = life.answer('update', lifecycle=dict(kind='evidence',
                knownworking_source_ids=[], recurrence_source_ids=[]))
            case.reply(pipeline, text='Đã in tốt rồi')
            model.value = life.answer('update', lifecycle=dict(kind='recurrence',
                knownworking_source_ids=[10], recurrence_source_ids=[11]),
                case_analysis=life.projection(key_message_ids=[11], details={'actual':'Không in được'}))
            mid, target = 11, 910
        else:
            model.value = life.answer('update')
            gh.lifecycle_snapshot = lambda n: dict(number=n, repo=cut.REPO, state='open',
                                                    observed_at=fx.NOW.isoformat())
            mid, target = 10, 901
        model.supports_vision = True
        before = (len(gh.calls), len(gh.comments))
        self.install(pipeline, mid)
        msg = self.message(mid, target, 'Hôm nay lại lỗi như ảnh')
        store.start_classifying(msg)
        store.enqueue_followup(msg, store.followup_source(msg))
        followups.sweep(pipeline)
        followups.sweep(pipeline)
        self.assertEqual(before, (len(gh.calls), len(gh.comments)), 'unexpected legacy publication')
        op = dict(store.connection.execute("SELECT * FROM followup_operations ORDER BY job_id DESC LIMIT 1").fetchone())
        self.assertEqual(op['kind'], 'related_create' if related else 'comment')
        self.assertEqual(self.calls.count('attach'), attaches)
        self.assertEqual(self.calls.count('press'), presses)
        if hasattr(self, "injection"):
            self.assertEqual(self.injection, [1])
        return msg, op

    def rows(self):
        return {r['issue_number']:json.loads(r['context_state']) for r in
                self.store.connection.execute('SELECT * FROM followup_roots')}

    def check_follow(self, related):
        msg, op = self.follow(related)
        self.assertEqual(op['status'], 'done')
        self.assertNotIn('{{file:', op['payload'])
        number = op['result'] if related else 101
        state = self.rows()[number]
        item = state['media_evidence'][str(msg.message_id)]
        self.assertTrue(item['available'])
        self.assertEqual(len(item['images']), 1)
        link = item['images'][0][1]
        self.assertTrue(link.startswith('https://github.com/user-attachments/assets/'))
        self.assertIn(link, json.loads(op['payload'])['body'])
        if related:
            self.assertIn(link, json.dumps(state['managed_snapshot']['images']))
            self.assertNotIn(link, json.dumps(self.rows()[101]))
        root = self.store.connection.execute("SELECT * FROM followup_roots WHERE issue_number=?", (number,)).fetchone()
        images, documents = self.store.followup_media(root, [msg], cut.REPO)
        self.assertEqual(([u for _,u in images], documents), ([link], []))
        self.assertEqual(self.store.followup_media(root, [replace(msg, chat_id=-998)], cut.REPO), ([], []))
        return link

    def test_followup_photo_comment(self):
        self.check_follow(False)

    def test_followup_recurrence_only_updates_new_root(self):
        self.check_follow(True)

    def test_lost_readback_does_not_record_or_retry(self):
        self.fault = "readback"
        msg, op = self.follow(False)
        self.assertEqual(op['status'], 'ambiguous')
        self.assertNotIn(str(msg.message_id), self.rows()[101].get('media_evidence', {}))

    def test_n9_full_decision_path(self):
        case = rules.ExtensionRulesTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        store, provider, gh, sent, pipeline = case.direct_recurrence_fixture()
        self.install(pipeline, 42)
        msg = self.message(42, 10, "POS worked yesterday; failed today")
        result = pipeline.process(msg)
        self.assertEqual(result.decision, 'issue', result.reason)
        self.assertFalse(gh.calls)
        self.assertIsNone(pipeline.process(msg))
        self.assertEqual((self.calls.count("attach"), self.calls.count("press")), (1, 1))
        self.assertEqual(store.get(msg.chat_id, 10)['issue_number'], 101)
        row = store.connection.execute('SELECT status,issue_number FROM rules_related_episodes').fetchone()
        self.assertEqual(tuple(row), ('done', result.issue_number))
        job = json.loads(store.connection.execute("SELECT data FROM editor_jobs").fetchone()[0])
        self.assertEqual((job["route"], job["media"]), ("n9", "verified"))
        self.assertEqual(job["files"][0]["source"], ["telegram", str(msg.chat_id), 42])

    def test_inconsistent_payload_rolls_back_result_and_does_not_retry(self):
        def tamper(intent):
            session = Routes.session(self, intent)
            call = session.call

            def changed(op, **packet):
                result = call(op, **packet)
                if op == "readback":
                    with self.store.transaction() as db:
                        db.execute("UPDATE followup_operations SET payload='{}' WHERE status='reserved'")
                return result

            session.call = changed
            return session
        self.session = tamper
        msg, op = self.follow(False)
        self.assertEqual(op["status"], "ambiguous")
        self.assertNotIn(str(msg.message_id), self.rows()[101].get("media_evidence", {}))

    def change_during(self, when, statement):
        self.injection = []
        def tamper(intent):
            session = Routes.session(self, intent)
            call = session.call
            def changed(op, **packet):
                result = call(op, **packet)
                if op == when and (op != "inspect" or self.calls.count("inspect") == 2):
                    with self.store.transaction() as db:
                        self.injection.append(db.execute(statement).rowcount)
                return result
            session.call = changed
            return session
        self.session = tamper

    def assert_blocked(self):
        row = self.store.connection.execute("SELECT status FROM followup_jobs ORDER BY id DESC").fetchone()
        self.assertEqual(row[0],"blocked")
        self.assertFalse(any(v.get("media_evidence") for v in self.rows().values()))

    def test_changed_payload_before_press(self):
        self.change_during("inspect","UPDATE followup_operations SET payload='{}' WHERE status='reserved'")
        self.follow(presses=0)
        self.assert_blocked()

    def test_changed_target_before_attach(self):
        self.change_during("open","UPDATE followup_roots SET issue_number=102 WHERE issue_number=101")
        self.follow(attaches=0,presses=0)
        self.assert_blocked()

    def test_lost_reservation_after_readback(self):
        self.change_during("readback","UPDATE followup_operations SET status='ambiguous' WHERE status='reserved'")
        _, op = self.follow()
        self.assertEqual(op["status"],"ambiguous")
        self.assert_blocked()

    def test_ownership_change_before_related_press(self):
        self.change_during("inspect","""INSERT INTO followup_episode_sources
            SELECT chat_id,11,'other' FROM messages WHERE message_id=11""")
        self.follow(True,presses=0)
        self.assert_blocked()
        self.assertEqual(set(self.rows()),{101})

    def test_ownership_change_during_related_readback(self):
        self.change_during("readback","""INSERT INTO followup_episode_sources
            SELECT chat_id,11,'other' FROM messages WHERE message_id=11""")
        msg, op = self.follow(True)
        self.assert_blocked()
        self.assertEqual(op["status"], "ambiguous")
        self.assertEqual(self.store.get(msg.chat_id,msg.message_id)["issue_number"],101)
        self.assertEqual(set(self.rows()),{101})

    def test_no_editor_refresh_when_body_could_race(self):
        from tests import test_followup_enrichment as enrichment
        case = enrichment.EnrichmentTests()
        self.addCleanup(case.doCleanups)
        store, p, api, up, down, sent, _ = case.setup_case()
        prior = dict(api.issue)
        p.editor = host.EditorHost(store, repo=p.config.gh_repo, repo_id=1411467012,
            actor=self.actor, factory=lambda _: self.fail("editor started"), approved=lambda _: True)
        p.attachments.editor = p.editor
        case.photo(p)
        self.assertEqual(api.patches, 0)
        self.assertEqual(api.issue, prior)
        self.assertFalse(up.uploads)
        self.assertEqual(store.connection.execute("SELECT status FROM followup_jobs").fetchone()[0], "blocked")


class Boundaries(unittest.TestCase):
    def setUp(self):
        self.c = cut.Cutover()
        self.addCleanup(self.c.doCleanups)
        self.c.setUp()

    def limit(self, n):
        c = self.c
        c.pipe.config = replace(c.settings, attachments=replace(c.settings.attachments, max_per_hour=n))

    def test_required_shortfall_selects_nothing(self):
        self.limit(1)
        c = self.c
        extra = replace(c.asset, source=("telegram","-1",3))
        draft = replace(c.draft, prefix=c.draft.prefix+"\n{{file:1}}")
        with c.pipe._lock, self.assertRaises(e.Hold):
            c.host.send(c.pipe,draft,[(c.asset,fx.PNG),(extra,fx.PNG)],**c.kw)
        self.assertEqual(c.calls, [])

    def test_optional_first_does_not_steal_last_hourly_slot(self):
        self.limit(1)
        c = self.c
        extra = replace(c.asset, source=("telegram","-1",3), required=False)
        draft = replace(c.draft, prefix=c.draft.prefix+"\n{{file:1}}")
        with c.pipe._lock:
            result = c.host.send(c.pipe,draft,[(extra,fx.PNG),(c.asset,fx.PNG)],**c.kw)
        self.assertEqual(result.links,(None,cut.URL))
        self.assertEqual(c.calls.count("attach"),1)
        data = json.loads(c.store.connection.execute("SELECT data FROM editor_jobs").fetchone()[0])
        self.assertEqual((data["files"][0]["state"],data["files"][0]["reason"]),("skipped","quota"))
        self.assertNotIn("reserved_at",data["files"][0])
        self.assertNotIn("{{file:",result.body)

    def test_text_only_requires_explicit_opt_in(self):
        c = self.c
        c.asset = replace(c.asset,required=False)
        c.host.limits = (0,0)
        with self.assertRaises(e.Hold):
            c.send()
        self.assertEqual(c.calls,[])
        result = c.send(text_allowed=True)
        self.assertEqual(result.links,(None,))
        self.assertIn("Tệp đã giữ lại",result.body)
        self.assertNotIn("attach",c.calls)
        self.assertEqual(c.calls.count("press"),1)

    def test_automatic_edit_stops_before_open(self):
        c = self.c
        c.draft = replace(c.draft,expected=e.sha("previous body"))
        with self.assertRaises(e.Hold):
            c.send(route="refresh",issue=42)
        self.assertEqual(c.calls,[])

    def test_unverified_creation_holds_same_issue_only(self):
        c = self.c
        c.fail = "bytes"
        with self.assertRaises(e.Hold):
            c.send()
        c.fail = "open"
        for mid, number, opens in ((4,42,1), (5,43,2)):
            marker = "<!-- append-%s -->" % mid
            with c.pipe._lock, self.assertRaises(e.Hold):
                c.host.send(c.pipe,e.Draft("", marker+"\n{{file:0}}"),
                    [(replace(c.asset,source=("telegram","-1",mid)),fx.PNG)],
                    key=marker,topic="topic",marker=marker,route="append",issue=number)
            self.assertEqual(c.calls.count("open"),opens)

    def test_wrong_media_blocks_next_append_on_that_issue(self):
        c = self.c
        def append(mid, number):
            marker = "<!-- append-%s -->" % mid
            with c.pipe._lock:
                return c.host.send(c.pipe,e.Draft("",marker+"\n{{file:0}}"),
                    [(replace(c.asset,source=("telegram","-1",mid)),fx.PNG)],
                    key=marker,topic="topic",marker=marker,route="append",issue=number)
        c.fail = "bytes"
        with self.assertRaises(e.Hold):
            append(2,42)
        c.fail = None
        with self.assertRaises(e.Hold):
            append(3,42)
        self.assertEqual(c.calls.count("attach"),1)
        c.fail = "open"
        with self.assertRaises(e.Hold):
            append(4,43)
        self.assertEqual(c.calls.count("open"),2)


class BoardFence(unittest.TestCase):
    def setUp(self):
        from tests import test_code_repro_board as board
        self.b = board.BoardWorkerTests()
        self.addCleanup(self.b.doCleanups)
        self.b.setUp()

    def test_missing_receipt_prevents_claim(self):
        b = self.b
        with b.store.transaction() as db:
            db.execute("UPDATE code_repro_runs SET published_at=NULL")
        self.assertFalse(b.worker.tick())
        self.assertFalse(b.projects.mock_calls)

    def test_queued_item_cannot_follow_rebound_destination(self):
        b = self.b
        with b.store.transaction() as db:
            db.execute("UPDATE code_repro_board_ops SET issue_number=99")
        self.assertFalse(b.worker.tick())
        self.assertFalse(b.projects.mock_calls)

    def test_runtime_reservation_after_last_read_blocks_write(self):
        b = self.b
        self.assertTrue(b.worker.tick())
        def change_binding(*_):
            with b.store.transaction() as db:
                db.execute("UPDATE code_repro_jobs SET runtime_required=1 WHERE job_id='create'")
            return None
        b.projects.locate_item.side_effect = change_binding
        self.assertTrue(b.worker.tick())
        b.projects.add_item.assert_not_called()
        b.projects.set_status.assert_not_called()

    def test_target_state_must_match_run(self):
        b = self.b
        with b.store.transaction() as db:
            db.execute("UPDATE code_repro_board_ops SET board_snapshot=json_set(board_snapshot,'$.status_target','Todo')")
        self.assertFalse(b.worker.tick())
        self.assertFalse(b.projects.mock_calls)

    def test_project_id_changed_during_preflight(self):
        b = self.b
        self.assertTrue(b.worker.tick())
        def change(*_):
            with b.store.transaction() as db:
                db.execute("UPDATE code_repro_board_ops SET project_id='other'")
            return None
        b.projects.locate_item.side_effect = change
        self.assertTrue(b.worker.tick())
        b.projects.add_item.assert_not_called()

class ReceiptProjection(unittest.TestCase):
    def fixture(self, fault):
        from tests import test_admin_journey as view
        from tg_triage.rules_pending_store import RulesHalt
        case = view.base.ScenarioPlanTests()
        self.addCleanup(case.doCleanups)
        with self.assertRaises(RulesHalt):
            view.with_editor(case, fault=fault)
        db = case.store.connection
        topic = db.execute("SELECT topic_id FROM rules_sources WHERE message_id=42").fetchone()[0]
        row = view.run_row(db,[42],"READY",topic)
        def read():
            changes = db.total_changes
            data = view.ui.journey(db,row)
            self.assertEqual(db.total_changes,changes)
            self.assertNotIn("github.com",json.dumps(data))
            return data["topics"][0]["versions"][0]["history"]
        return db,read

    def test_editor_without_url_has_no_ticket(self):
        _, read = self.fixture("missing")
        event, = read()
        self.assertEqual((event["phase"],event["issue"],event["verified"]),("ambiguous",None,False))
        self.assertEqual(event["files"][0]["state"],"ambiguous")

    def test_unreadable_file_preserves_proved_ticket_only(self):
        db, read = self.fixture("bytes")
        event, = read()
        self.assertEqual((event["issue"],event["media"],event["verified"]),(42,"unverified",True))
        self.assertEqual(tuple(db.execute("SELECT decision,issue_number FROM messages").fetchone()),("error",None))
        db.execute("UPDATE messages SET issue_number=99")
        self.assertEqual(read(),[])

    def test_missing_permalink_receipt_stays_unknown(self):
        db, read = self.fixture("bytes")
        db.execute("DELETE FROM editor_links WHERE url LIKE '%/issues/42'")
        self.assertEqual(read(),[])
