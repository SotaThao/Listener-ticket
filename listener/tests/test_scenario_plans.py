import json
import unittest
from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import Mock, patch
from dataclasses import replace
from types import SimpleNamespace

from tg_triage.scenario_plans import latest_plan, record_append

from . import test_rules_intake as fixtures


OPS = -1009876543210
BUG = {"object": "POS", "observed": "không in được receipt"}
TASK = {"object": "function này", "work": "gán lại function"}
FEEDBACK = {"problem": "khó tìm giao dịch", "proposal": "thêm bộ lọc ngày"}


class ScenarioPlanTests(unittest.TestCase):
    def _run_case(self, facts, text, *, enabled=True, reply=False, second=False, again=False, knowledge=None, reply_text="vẫn bị"):
        store = fixtures.Store(":memory:")
        self.addCleanup(store.close)
        bootstrap = fixtures.RulesBootstrapTests()
        bootstrap.setUp()
        self.addCleanup(bootstrap.doCleanups)
        base = fixtures.config()
        settings = replace(base, mode="live", gh_repo="sandbox/triage", autonomous_enabled=True,
                           decision_rules_enabled=True, telegram=replace(base.telegram, ops_chat_id=OPS))

        if knowledge is not None:
            settings = replace(settings, code_repro=knowledge)

        class Provider:
            settings = SimpleNamespace(model="test")
            think = False
            supports_vision = False

            def _ask(self, body, parse, attempts):
                mid = json.loads(body["messages"][1]["content"])["source_ids"][0]
                chosen = {"intent": "bug", **BUG} if second and mid == 52 else facts
                group = {"message_ids": [mid], "facts": {
                    k: {"value": v, "source_ids": [mid]} for k, v in chosen.items()
                }}
                return parse(json.dumps({"groups": [group]}))

        calls, comments, sent = [], [], []

        class GitHub:
            def create_issue(self, issue):
                calls.append(issue)
                return (42 if len(calls) == 1 else 52), None

            def lifecycle_snapshot(self, n):
                return {"number": n, "repo": "sandbox/triage", "state": "open", "observed_at": "2026-01-01"}

            def add_comment(self, n, body):
                comments.append((n, body))
                return 100 + len(comments)

        pipeline = fixtures.Pipeline(settings, store, Provider(), GitHub(), rules_snapshot=bootstrap.snapshot(),
                                     notice_sender=lambda *a: sent.append(a) or 100 + len(sent), scenario_plans=enabled)
        self.pipeline = pipeline
        item = fixtures.message(42, text=text, chat_title="Nhóm POS")
        pipeline.process(item)
        posted = len(calls)
        pipeline.process(item)
        self.assertEqual(len(calls), posted)
        if not enabled:
            self.assertIsNone(pipeline.scenario_context("unknown"))
        else:
            for topic in store.connection.execute("SELECT topic_id FROM rules_scenario_plans"):
                context = pipeline.scenario_context(topic[0])
                self.assertEqual(context.schemas(), ())
                self.assertEqual(context.inspect_case()["plan"], latest_plan(store.connection, topic[0]))
        if second:
            pipeline.process(fixtures.message(52, text="POS không in được receipt", chat_title="Nhóm POS"))
            second_row = store.connection.execute("""
                SELECT p.topic_id, p.payload FROM rules_scenario_plans p JOIN rules_sources s USING(topic_id)
                WHERE s.message_id=52 AND p.revision=1""").fetchone()
            self.assertIsNotNone(second_row)
            self.assertEqual(json.loads(second_row[1])["intent"], "bug")
        if reply:
            posted_before_reply = len(calls)
            followup = fixtures.message(53 if second else 43, text=reply_text, reply_to_id=42, chat_title="Nhóm POS")
            self.assertEqual(pipeline.process(followup).decision, "followup")
            pipeline.process(followup)
            self.assertEqual(len(comments), 1)
            self.assertEqual(len(calls), posted_before_reply)
            if again:
                topic = store.connection.execute(
                    "SELECT topic_id FROM rules_scenario_plans WHERE revision=2").fetchone()[0]
                old = pipeline.scenario_context(topic)
                more = fixtures.message(54, text="vẫn bị sau khi khởi động lại", reply_to_id=42,
                                        chat_title="Nhóm POS")
                self.assertEqual(pipeline.process(more).decision, "followup")
                pipeline.process(more)
                self.assertEqual(len(comments), 2)
                self.assertEqual(len(calls), posted_before_reply)
                with self.assertRaisesRegex(ValueError, "Stale"):
                    old.inspect_case()
                with self.assertRaisesRegex(ValueError, "Stale"):
                    old.search_source("O2")
        if second:
            self.assertEqual(latest_plan(store.connection, second_row[0]), json.loads(second_row[1]))
            self.assertEqual(len(calls), 2)
        return store.connection, calls

    def _one(self, conn):
        rows = conn.execute("SELECT topic_id FROM rules_scenario_plans").fetchall()
        self.assertEqual(len(rows), 1)
        return rows[0][0], latest_plan(conn, rows[0][0])

    def test_tc27_ready_is_immediate_and_idempotent(self):
        cases = [("feedback", {"problem": "khó tìm giao dịch"}, "khó tìm giao dịch", 1),
                 ("feedback", {"proposal": "thêm bộ lọc ngày"}, "thêm bộ lọc ngày", 1),
                 ("task", {"object": "giao dịch", "work": "thêm bộ lọc ngày"},
                  "thêm bộ lọc ngày cho giao dịch", 1),
                 ("bug", BUG, "POS không in được receipt", 1),
                 ("task", TASK, "gán lại function này", 1),
                 ("feedback", FEEDBACK, "khó tìm giao dịch, thêm bộ lọc ngày", 2),
                 ("feedback", {"proposal": "thêm bộ lọc ngày"}, "/feature thêm bộ lọc ngày", 1)]
        for intent, facts, text, count in cases:
            with self.subTest(text=text):
                conn, calls = self._run_case({"intent": intent, **facts}, text)
                _, plan = self._one(conn)
                self.assertEqual((plan["intent"], plan["output_template"]), (intent, intent + ".md"))
                self.assertEqual((plan["revision"], plan["state"], plan["write_owner"]), (1, "READY", "Listener"))
                self.assertEqual(len(plan["objectives"]), count)
                self.assertEqual(len({o["text"] for o in plan["objectives"]}), count)
                self.assertTrue(plan["decision_ref"] and plan["binding_digest"] and plan["source_refs"])
                self.assertTrue(plan["scenarios"])
                self.assertTrue(all(f["untrusted"] for f in plan["facts"]))
                ids = {o["id"] for o in plan["objectives"]}
                self.assertEqual(ids, {s["objective_ref"] for s in plan["scenarios"]})
                for s in plan["scenarios"]:
                    self.assertEqual(s["status"], "planned")
                    self.assertTrue(s["basis_refs"] and set(s["basis_refs"]) <= set(plan["source_refs"]))
                    self.assertTrue(s["question"] and s["completion_criteria"] and s["required_tools"])
                if text.startswith("/feature"):
                    self.assertIn("capability", [f["name"] for f in plan["facts"]])
                self.assertEqual(len(calls), 1)

    def test_tc28_append_reuses_original_without_v1(self):
        conn, _ = self._run_case({"intent": "feedback", **FEEDBACK}, "khó tìm giao dịch, thêm bộ lọc ngày", reply=True)
        rows = conn.execute("SELECT topic_id, payload FROM rules_scenario_plans ORDER BY revision").fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][0], rows[1][0])
        before, after = [json.loads(r[1]) for r in rows]
        self.assertEqual(after["revision"], 2)
        self.assertEqual(after["intent"], "feedback")
        for field in ("topic_ref", "decision_ref", "intent", "output_template"):
            self.assertEqual(before[field], after[field])
        self.assertLess(set(before["source_refs"]), set(after["source_refs"]))
        self.assertNotEqual(before["binding_digest"], after["binding_digest"])
        self.assertEqual(after["objectives"][:2], before["objectives"])
        self.assertEqual(latest_plan(conn, rows[0][0]), after)

    def test_wrong_target_or_incomplete_receipt_cannot_revise(self):
        conn, _ = self._run_case({"intent": "feedback", **FEEDBACK}, "khó tìm giao dịch, thêm bộ lọc ngày", reply=True)
        args = tuple(conn.execute("SELECT chat_id,message_id,topic_id FROM rules_append_completions "
                                  "WHERE message_id=43").fetchone())
        conn.execute("DELETE FROM rules_scenario_plans WHERE revision=2")
        for sql in ("UPDATE messages SET issue_number=999 WHERE message_id=43",
                    "UPDATE messages SET case_key='unrelated' WHERE message_id=43",
                    "UPDATE rules_comments SET result=NULL WHERE message_id=43",
                    "UPDATE rules_notices SET notice_id=NULL"):
            with self.subTest(sql=sql):
                conn.execute("SAVEPOINT invalid")
                try:
                    conn.execute(sql)
                    record_append(conn, *args, OPS)
                    self.assertEqual(self._one(conn)[1]["revision"], 1)
                finally:
                    conn.execute("ROLLBACK TO invalid")
                    conn.execute("RELEASE invalid")
        record_append(conn, *args, OPS + 1)
        self.assertEqual(self._one(conn)[1]["revision"], 1)
        record_append(conn, *args, OPS)
        record_append(conn, *args, OPS)
        self.assertEqual(conn.execute("SELECT count(*) FROM rules_scenario_plans").fetchone()[0], 2)

    def test_disabled_does_not_create_plan_schema(self):
        conn, _ = self._run_case({"intent": "bug", **BUG}, "POS không in được receipt", enabled=False)
        self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='rules_scenario_plans'").fetchone())

    def test_non_ready_has_no_plan(self):
        conn, _ = self._run_case({"intent": "bug", "object": "POS"}, "POS")
        self.assertEqual(conn.execute("SELECT count(*) FROM rules_scenario_plans").fetchone()[0], 0)

    def test_tc28_second_topic_remains_unchanged(self):
        conn, _ = self._run_case({"intent": "feedback", **FEEDBACK}, "khó tìm giao dịch, thêm bộ lọc ngày", reply=True, second=True)
        rows = conn.execute("SELECT payload FROM rules_scenario_plans ORDER BY revision").fetchall()
        self.assertEqual(len(rows), 3)
        plans = [json.loads(r[0]) for r in rows]
        self.assertEqual(sorted((p["intent"], p["revision"]) for p in plans),
                         [("bug", 1), ("feedback", 1), ("feedback", 2)])
        before = next(p for p in plans if p["intent"] == "feedback" and p["revision"] == 1)
        after = plans[-1]
        self.assertEqual(after["previous_digest"], before["binding_digest"])
        self.assertEqual(after["topic_ref"], before["topic_ref"])
        self.assertEqual(after["facts"][-1]["text"], "vẫn bị")
        self.assertTrue(after["facts"][-1]["untrusted"])

    def test_bound_context_loads_pinned_skill_and_uses_existing_tools(self):
        from tg_triage.code_tools import CaseTools
        from . import test_code_repro_knowledge as fk

        fx = fk.ReproKnowledgeTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        ref = fx.fixture["route"]["must_read"][0]
        ref["kind"] = "skill"
        for page in fx.fixture["documents"][0]:
            page.update(kind="skill", part="SKILL.md")
        fx.prepare_pack()
        fx.settings.enabled = False
        conn, _ = self._run_case({"intent": "feedback", **FEEDBACK}, "khó tìm giao dịch, thêm bộ lọc ngày",
                                 knowledge=fx.settings)
        topic, plan = self._one(conn)
        plain = self.pipeline.scenario_context(topic)
        self.assertEqual(plain.schemas(), ())
        self.assertIsNone(plain.inspect_case()["guidance"])
        with self.assertRaises(ValueError):
            plain.call("find_modules", {})
        context = self.pipeline.scenario_context(topic, readers={}, pins={})
        case = context.inspect_case()
        self.assertEqual(case["plan"], plan)
        self.assertIn("".join(fk.PAGES), case["guidance"])
        self.assertIn("find_modules", {schema["name"] for schema in context.schemas()})
        bundle = fx.knowledge()
        self.assertEqual(case["knowledge_sha"], bundle.sha)
        self.assertEqual(bundle.mode, "pack")
        args = {"query": "Máy in", "platform": "both"}
        self.assertEqual(context.search_source("O2"), CaseTools({}, {}, bundle.catalog).call(
            "find_modules", {"query": FEEDBACK["proposal"], "platform": "both"}))
        with self.assertRaises(ValueError):
            context.search_source("O1")
        result = context.call("find_modules", args)
        self.assertEqual(result, CaseTools({}, {}, bundle.catalog).call("find_modules", args))
        self.assertIn("printer", str(result))
        for name in ("get_skill", "create_issue", "add_comment"):
            with self.assertRaises(ValueError):
                context.call(name, {})

    def test_tc28_multiple_appends_keep_verifiable_history(self):
        conn, _ = self._run_case({"intent": "feedback", **FEEDBACK}, "khó tìm giao dịch, thêm bộ lọc ngày",
                                 reply=True, again=True)
        topic = conn.execute("SELECT topic_id FROM rules_scenario_plans WHERE revision=1").fetchone()[0]
        ctx = self.pipeline.scenario_context(topic)
        history = list(ctx.supplements())
        self.assertEqual([r["revision"] for r in history], [3, 2])
        self.assertEqual([r["facts"][0]["text"] for r in history],
                         ["vẫn bị sau khi khởi động lại", "vẫn bị"])
        self.assertEqual(len(ctx.inspect_case()["plan"]["facts"]), 3)

    def test_context_rejects_payload_drift(self):
        conn, _ = self._run_case({"intent": "feedback", **FEEDBACK}, "khó tìm giao dịch, thêm bộ lọc ngày")
        topic, plan = self._one(conn)
        ctx = self.pipeline.scenario_context(topic)
        ctx.inspect_case()["plan"]["intent"] = "bug"
        self.assertEqual(ctx.inspect_case()["plan"]["intent"], "feedback")
        plan["intent"] = "task"
        conn.execute("UPDATE rules_scenario_plans SET payload=?", (json.dumps(plan),))
        with self.assertRaisesRegex(ValueError, "Invalid scenario binding"):
            ctx.inspect_case()

    def test_tc27_parked_ready_plan_precedes_repro_result(self):
        from tg_triage import rules_intake
        from .test_code_repro_mcp_e2e import OPS_CHAT_ID, ReadyProvider

        store = fixtures.Store(":memory:")
        self.addCleanup(store.close)
        bootstrap = fixtures.RulesBootstrapTests()
        bootstrap.setUp()
        self.addCleanup(bootstrap.doCleanups)
        base = fixtures.config(mode="live")
        settings = replace(base, decision_rules_enabled=True, autonomous_enabled=True,
                           telegram=replace(base.telegram, ops_chat_id=OPS_CHAT_ID),
                           code_repro=replace(base.code_repro, enabled=True))
        github = Mock()
        pipeline = fixtures.Pipeline(settings, store, ReadyProvider(), github,
                                     rules_snapshot=bootstrap.snapshot(), notice_sender=Mock(), scenario_plans=True)
        source = fixtures.message(42, text="POS kẹt giấy, fixture@example.invalid", sender_id=12)
        self.assertTrue(store.start_classifying(source))
        with self._before_route(True) as drafts:
            self.assertEqual(rules_intake._process_batch(pipeline, [source]).reason, "rules_repro_parked")
        github.create_issue.assert_not_called()
        topic, plan = self._one(store.connection)
        self._same_draft(drafts, plan)
        self.assertEqual((plan["state"], plan["intent"]), ("READY", "bug"))
        self.assertEqual(pipeline.scenario_context(topic).inspect_case()["plan"], plan)
        self.assertEqual({s["status"] for s in plan["scenarios"]}, {"planned"})
        self.assertEqual(store.connection.execute("SELECT status FROM code_repro_jobs").fetchone()[0], "queued")
        self.assertEqual(store.connection.execute("SELECT count(*) FROM code_repro_runs").fetchone()[0], 0)

    def test_failure_to_persist_rolls_back_decision(self):
        with patch("tg_triage.scenario_plans._save", side_effect=ValueError("fixture rollback")):
            with self.assertRaisesRegex(ValueError, "fixture rollback"):
                self._run_case({"intent": "bug", **BUG}, "POS không in được receipt")
        conn = self.pipeline.store.connection
        self.assertEqual(conn.execute("SELECT count(*) FROM rules_scenario_plans").fetchone()[0], 0)
        self.assertEqual(conn.execute("SELECT count(*) FROM rules_decisions WHERE state='READY'").fetchone()[0], 0)

    @contextmanager
    def _before_route(self, parked):
        from tg_triage import rules_creation_flow as flow, scenario_plans as plans

        compose, route = plans.compose_plan, flow.should_park
        drafts, decisions = [], []

        def build(*args, **kwargs):
            draft = compose(*args, **kwargs)
            drafts.append(deepcopy(draft))
            return draft

        def choose(*args, **kwargs):
            self.assertTrue(drafts, "no plan before should_park")
            draft = drafts[-1]
            self.assertIsNone(draft["decision_ref"])
            self.assertTrue(draft["facts_ref"] and draft["objectives"] and draft["scenarios"])
            self.assertTrue(all(s["status"] == "planned" for s in draft["scenarios"]))
            result = route(*args, **kwargs)
            decisions.append(bool(result))
            return result

        with patch.object(plans, "compose_plan", build), patch.object(flow, "should_park", choose):
            yield drafts
        self.assertEqual(set(decisions), {parked})

    def _same_draft(self, drafts, plan):
        self.assertEqual(len(drafts), 1)
        self.assertTrue(plan["decision_ref"] and plan["journal_ref"] and plan["event_ref"])
        for key in drafts[0].keys() - {"decision_ref", "binding_digest"}:
            self.assertEqual(drafts[0][key], plan[key])

    def test_tc27_direct_plan_precedes_routing(self):
        with self._before_route(False) as drafts:
            conn, calls = self._run_case({"intent": "bug", **BUG}, "POS không in được receipt")
        _, plan = self._one(conn)
        self._same_draft(drafts, plan)
        self.assertEqual(len(calls), 1)
        self.assertTrue(any(g["reason"] == "missing_field" and g["field"] == "expected"
                            and g["objective_ref"] == "O1" and g["optional"] for g in plan["gaps"]))

    def test_receipt_drift_and_broken_history_block_existing_context(self):
        conn, _ = self._run_case({"intent": "feedback", **FEEDBACK}, "khó tìm giao dịch, thêm bộ lọc ngày",
                                 reply=True, again=True)
        topic = conn.execute("SELECT topic_id FROM rules_scenario_plans WHERE revision=1").fetchone()[0]
        ctx = self.pipeline.scenario_context(topic)
        for sql in ("UPDATE rules_comments SET result=999 WHERE message_id=43",
                    "UPDATE messages SET text='đã sửa' WHERE message_id=43",
                    "UPDATE rules_notices SET notice_id=notice_id+888",
                    "UPDATE rules_decisions SET fingerprint='changed' WHERE state='READY'",
                    "UPDATE rules_scenario_plans SET event_ref='changed' WHERE revision=2",
                    "DELETE FROM rules_scenario_plans WHERE revision=2"):
            with self.subTest(sql=sql):
                conn.execute("SAVEPOINT drift")
                try:
                    conn.execute(sql)
                    with self.assertRaises(ValueError):
                        ctx.inspect_case()
                finally:
                    conn.execute("ROLLBACK TO drift")
                    conn.execute("RELEASE drift")
        self.assertEqual(ctx.inspect_case()["plan"]["revision"], 3)

    def test_conflicting_member_cannot_cross_topics(self):
        conn, _ = self._run_case({"intent": "feedback", **FEEDBACK}, "khó tìm giao dịch, thêm bộ lọc ngày",
                                 reply=True, second=True)
        chat, mid, topic = conn.execute("SELECT chat_id,message_id,topic_id FROM rules_append_completions "
                                        "WHERE message_id=53").fetchone()
        conn.execute("DELETE FROM rules_scenario_plans WHERE revision=2")
        conn.execute("INSERT INTO rules_sources VALUES (?,?,?,?)", (topic, 900, chat, 52))
        record_append(conn, chat, mid, topic, OPS, member_refs=[(chat, mid), (chat, 52)])
        self.assertEqual(conn.execute("SELECT count(*) FROM rules_scenario_plans").fetchone()[0], 2)

    def test_rollback_keeps_comment_receipt_without_claiming_completed_append(self):
        from tg_triage import scenario_plans

        save = scenario_plans._save

        def fail_write(conn, topic_id, decision_id, event, plan, proof=None):
            if proof:
                raise ValueError("append rollback")
            return save(conn, topic_id, decision_id, event, plan)

        with patch.object(scenario_plans, "_save", fail_write):
            with self.assertRaisesRegex(ValueError, "append rollback"):
                self._run_case({"intent": "feedback", **FEEDBACK}, "khó tìm giao dịch, thêm bộ lọc ngày", reply=True)
        conn = self.pipeline.store.connection
        self.assertEqual(conn.execute("SELECT status FROM rules_append_completions").fetchone()[0], "reserved")
        self.assertEqual(conn.execute("SELECT status FROM rules_comments").fetchone()[0], "done")
        self.assertEqual(self._one(conn)[1]["revision"], 1)

    def test_supplement_and_source_fact_mask_contact_details(self):
        from tg_triage.scenario_plans import _fact

        contact = "fixture@example.invalid"
        conn, _ = self._run_case({"intent": "feedback", **FEEDBACK}, "khó tìm giao dịch, thêm bộ lọc ngày",
                                 reply=True, reply_text="vẫn bị " + contact)
        topic = conn.execute("SELECT topic_id FROM rules_scenario_plans WHERE revision=1").fetchone()[0]
        self.assertNotIn(contact, json.dumps(self.pipeline.scenario_context(topic).inspect_case()))
        self.assertNotIn(contact, _fact("work", "thêm bộ lọc ngày " + contact, ["source"])["text"])

    def test_tc28_batch_keeps_objectives_and_image_sources_separate(self):
        from tg_triage import rules_intake
        from tg_triage.scenario_plans import _ref

        store = fixtures.Store(":memory:")
        self.addCleanup(store.close)
        bootstrap = fixtures.RulesBootstrapTests()
        bootstrap.setUp()
        self.addCleanup(bootstrap.doCleanups)
        base = fixtures.config()
        settings = replace(base, mode="live", gh_repo="sandbox/triage", autonomous_enabled=True,
                           decision_rules_enabled=True, telegram=replace(base.telegram, ops_chat_id=OPS))

        def group(intent, ids, fields):
            facts = {k: {"value": value, "source_ids": [mid]} for k, (value, mid) in fields.items()}
            facts["intent"] = {"value": intent, "source_ids": [ids[0]]}
            return {"message_ids": ids, "facts": facts}

        groups = [group("feedback", [41, 42], {"problem": (FEEDBACK["problem"], 41),
                                               "proposal": (FEEDBACK["proposal"], 42)}),
                  group("bug", [51], {k: (v, 51) for k, v in BUG.items()}),
                  group("task", [61], {k: (v, 61) for k, v in TASK.items()})]

        class Provider:
            settings = SimpleNamespace(model="test")
            think = False
            supports_vision = False

            def _ask(self, body, parse, attempts):
                return parse(json.dumps({"groups": groups}))

        github = Mock()
        github.create_issue.side_effect = [(80, None), (81, None), (82, None)]
        pipeline = fixtures.Pipeline(settings, store, Provider(), github, rules_snapshot=bootstrap.snapshot(),
                                     notice_sender=Mock(side_effect=range(90, 120)), scenario_plans=True)
        messages = [fixtures.message(41, text=FEEDBACK["problem"]), fixtures.message(42, text=FEEDBACK["proposal"]),
                    fixtures.message(51, text="POS không in được receipt", has_image=True),
                    fixtures.message(61, text="gán lại function này")]
        for message in messages:
            self.assertTrue(store.start_classifying(message))
        result = rules_intake._process_batch(pipeline, messages)
        plans = [json.loads(row[0]) for row in store.connection.execute("SELECT payload FROM rules_scenario_plans")]
        self.assertEqual(len(plans), 3, result.reason)
        by_intent = {p["intent"]: p for p in plans}
        self.assertEqual(set(by_intent), {"bug", "feedback", "task"})
        source = {m.message_id: _ref("source", m.chat_id, m.message_id) for m in messages}
        fb = by_intent["feedback"]
        self.assertEqual([o["basis_refs"] for o in fb["objectives"]], [[source[41]], [source[42]]])
        self.assertEqual([o["fact_refs"] for o in fb["objectives"]], [["F1"], ["F2"]])
        self.assertEqual(by_intent["bug"]["source_refs"], [source[51]])
        self.assertEqual(by_intent["task"]["source_refs"], [source[61]])
        self.assertNotIn(source[51], json.dumps(fb))
        self.assertLessEqual(github.create_issue.call_count, 3)

    def test_one_append_receipt_for_multiple_members_on_same_target(self):
        conn, _ = self._run_case({"intent": "feedback", **FEEDBACK}, "khó tìm giao dịch, thêm bộ lọc ngày",
                                 reply=True)
        chat, mid, topic = conn.execute("SELECT chat_id,message_id,topic_id FROM rules_append_completions "
                                        "WHERE message_id=43").fetchone()
        conn.execute("DELETE FROM rules_scenario_plans WHERE revision=2")
        extra = fixtures.message(44, text="thêm bộ lọc theo giờ", reply_to_id=42, chat_title="Nhóm POS")
        self.assertTrue(self.pipeline.store.start_classifying(extra))
        conn.execute("""UPDATE messages SET (decision,case_key,issue_number,issue_url,group_key) =
            (SELECT decision,case_key,issue_number,issue_url,group_key FROM messages WHERE chat_id=? AND message_id=?)
            WHERE chat_id=? AND message_id=44""", (chat, mid, chat))
        conn.execute("INSERT INTO rules_sources VALUES (?,?,?,?)", (topic, 900, chat, 44))
        record_append(conn, chat, mid, topic, OPS)
        self.assertEqual(self._one(conn)[1]["revision"], 1)
        for _ in range(2):
            record_append(conn, chat, mid, topic, OPS, member_refs=[(chat, mid), (chat, 44)])
        root = conn.execute("SELECT topic_id FROM rules_scenario_plans WHERE revision=2").fetchone()[0]
        ctx = self.pipeline.scenario_context(root)
        [supplement] = ctx.supplements()
        self.assertEqual([f["text"] for f in supplement["facts"]], ["vẫn bị", extra.text])
        self.assertEqual(conn.execute("SELECT count(*) FROM rules_comments").fetchone()[0], 1)
        conn.execute("UPDATE messages SET issue_number=404 WHERE chat_id=? AND message_id=44", (chat,))
        with self.assertRaisesRegex(ValueError, "APPEND receipt"):
            ctx.supplements()
