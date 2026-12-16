from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from functools import partial
from threading import Barrier, Thread
from unittest.mock import patch

from tg_triage import codegraph_indexer as graph
from tg_triage.code_tools import ALLOWED_REFS, GITHUB_REPOS, GitTarget
from tg_triage.scenario_enrichment import validate_case
from . import test_scenario_plans as fx, test_code_repro_knowledge as fk


SHA = "a" * 40
PATH = "src/ui/print/Receipt.tsx"
DOC = "docs/printing.md"


def policy():
    return {"actor": "qa-1", "role": "assistant", "policy_ref": "rehearsal-1",
            "methods": {"O1": ["context", "docs_lookup", "source_lookup"]}}


def sync(sha=SHA):
    return SimpleNamespace(repos={repo: SimpleNamespace(refs={ref: sha for ref in ALLOWED_REFS.values()})
                                  for repo in GITHUB_REPOS.values()})


def step(key, method="context", **extra):
    return dict(objective_ref=key, method=method, **extra)


def submit(session, proposal, **override):
    data = session.next(session.job_id, session.version)
    args = {k: data[k] for k in ("job_id", "operation_id", "input_digest")}
    args.update(expected_version=session.version, result_ref=proposal["result_ref"])
    args.update(override)
    return session.submit(**args)


class Reader:
    def __init__(self, conn):
        self.conn = conn
        self.target = GitTarget("fe_webapp", Path("/fixture"), GITHUB_REPOS["fe_webapp"], ALLOWED_REFS["fe_webapp"])

    def verify_commit(self, sha, *, cancel=None):
        assert not self.conn.in_transaction
        return sha

    def read_file(self, sha, path, *, cancel=None):
        assert not self.conn.in_transaction and sha == SHA
        if path == DOC:
            return ["# Máy in", "Chọn mẫu hóa đơn.", "fixture@example.invalid"]
        assert path == PATH
        return ["const render = true", "fixture@example.invalid"]


def ui_case(ref):
    return dict(claim="reported", subject_ref="item", role="owner", environment="rehearsal",
                source_refs=[ref], test_data_ref="seed", mask_policy_ref="mask", expected_basis="reported_only",
                steps=[dict(action=action, target_ref="view", ready_ref="stable", observation_ref=obs)
                       for action, obs in (("capture_masked", "pre"), ("filter_local", "checked"),
                                           ("capture_masked", "post"))],
                comparison=dict(predicate="contains_item", positive_control_ref="control", subject_ref="item",
                                before_ref="pre", after_ref="post", inconclusive_if="missing"))


class EnrichmentTests(unittest.TestCase):
    def setUp(self):
        self.gd1 = fx.ScenarioPlanTests()
        self.addCleanup(self.gd1.doCleanups)
        self.access = policy()
        self.status = self.enterContext(patch.object(graph, "read_ready_sync_status", return_value=sync()))

    def ready(self, intent="bug", facts=None, text=None, knowledge=False):
        fields, default = {"feedback": (fx.FEEDBACK, "khó tìm giao dịch, thêm bộ lọc ngày"),
                           "task": (fx.TASK, "gán lại function này"), "bug": (fx.BUG, "POS không in được receipt")}[intent]
        self.knowledge = None
        if knowledge:
            pack = fk.ReproKnowledgeTests()
            pack.setUp()
            self.addCleanup(pack.doCleanups)
            pack.prepare_pack()
            self.knowledge = pack.settings
            self.knowledge.enabled = False
        self.conn, self.calls = self.gd1._run_case({"intent": intent, **(fields if facts is None else facts)},
                                                    text or default, knowledge=self.knowledge)
        self.pipeline = self.gd1.pipeline
        self.topic, self.plan = self.gd1._one(self.conn)
        if len(self.plan["objectives"]) == 2:
            self.access["methods"]["O2"] = ["context", "source_lookup"]

    def session(self, **kwargs):
        if self.knowledge:
            kwargs.setdefault("readers", {"fe_webapp": Reader(self.conn)})
            kwargs.setdefault("status_path", "fake-status")
        return self.pipeline.scenario_session(self.topic, authorize=lambda: self.access, **kwargs)

    def read(self, session, key="O1"):
        self.assertTrue(session.search_source(key, "get_module", {"target": "fe_webapp", "id": "printer"})["ok"])
        return session.search_source(key, "read_file", {"target": "fe_webapp", "scope": "modules",
                                                       "path": PATH, "from": 1, "to": 2})

    def append(self):
        reply = fx.fixtures.message(43, text="vẫn bị", reply_to_id=42, chat_title="Nhóm POS")
        self.assertEqual(self.pipeline.process(reply).decision, "followup")
        self.pipeline.process(reply)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM rules_comments").fetchone()[0], 1)

    def test_all_templates_without_v1_or_ui(self):
        for intent, title in (("bug", "Các bước tái hiện"), ("task", "Việc cần làm"),
                              ("feedback", "Vấn đề / nhu cầu")):
            with self.subTest(intent=intent):
                self.ready(intent)
                s = self.session()
                info = s.next(s.job_id, s.version)
                data = submit(s, s.propose_case([step(k) for k in info["objectives"]]))
                self.assertEqual(data["output_template"], intent + ".md")
                self.assertIn(title, data["body"])
                self.assertIsNone(data["v1"])
                self.assertEqual(data["route"], "analysis")
                self.assertFalse(data["publication"])
                self.assertEqual(data["items"][0]["runtime"], "not_applicable")
                self.assertEqual(len(self.calls), 1)

    def test_feature_not_found_keeps_uncertainty(self):
        self.ready("feedback", {"proposal": "thêm bộ lọc ngày"}, "/feature thêm bộ lọc ngày")
        s = self.session()
        result = submit(s, s.propose_case([step("O1", "source_lookup", acceptance="Lọc theo ngày")]))
        self.assertEqual(result["items"][0]["gaps"], ["not_searched"])
        self.assertIn("thêm bộ lọc ngày", result["body"])
        self.assertNotIn("trong phạm vi", result["body"])
        self.assertNotIn("tái hiện", result["body"])
        self.assertNotIn("chưa có tính năng", result["body"])

    def test_tc29_append_revises_only_affected_and_preserves_other_goal(self):
        self.ready("feedback")
        s = self.session()
        proposal = s.propose_case([step("O1"), step("O2")])
        before = submit(s, proposal)
        self.append()
        with self.assertRaisesRegex(ValueError, "stale_plan"):
            submit(s, proposal)
        self.access["methods"]["O3"] = ["context"]
        later = self.session(affected=["O2"])
        info = later.next(later.job_id, later.version)
        self.assertEqual((info["carried"], info["objectives"]), (["O1"], ["O2", "O3"]))
        after = submit(later, later.propose_case([step("O2"), step("O3")]))
        self.assertEqual(after["items"][0], dict(before["items"][0], reused_from=1))
        self.assertEqual(after["revision"], 2)
        self.assertIn("vẫn bị", after["body"])
        self.assertEqual(len(self.calls), 1)
        again = self.session(affected=["O2"])
        self.assertEqual(again.next(again.job_id, again.version)["preview"], after)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM rules_scenario_rounds").fetchone()[0], 2)
        self.conn.execute("UPDATE rules_comments SET result=901")
        self.conn.commit()
        with self.assertRaisesRegex(ValueError, "APPEND receipt"):
            later.inspect_case()

    def test_tc29_late_submission_cannot_create_result(self):
        self.ready("feedback")
        s = self.session()
        order = s.next(s.job_id, 1)
        old = s.propose_case([step("O1"), step("O2")])
        self.append()
        with self.assertRaisesRegex(ValueError, "stale_plan"):
            s.submit(s.job_id, 1, order["operation_id"], order["input_digest"], old["result_ref"])
        self.assertEqual(self.conn.execute("SELECT count(preview) FROM rules_scenario_rounds").fetchone()[0], 0)

    def test_tc30_one_seal_no_republication(self):
        self.ready()
        a, b = self.session(), self.session()
        p = a.propose_case([step("O1")])
        q = b.propose_case([step("O1", assessment="giả thuyết khác")])
        p["preview"]["publication"] = True
        result = submit(a, p)
        self.assertFalse(result["publication"])
        self.assertEqual(submit(a, p), result)
        with self.assertRaisesRegex(ValueError, "already_sealed"):
            submit(b, q)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.conn.execute("SELECT count(preview) FROM rules_scenario_rounds").fetchone()[0], 1)

    def test_only_bound_operations_and_no_agent_verdict(self):
        self.ready()
        s = self.session()
        for steps in ([], [step("O2")], [step("O1", "publish")], [step("O1", verdict="pass")],
                      [step("O1", refs=["invented"])], [step("O1", case_contract={})]):
            with self.assertRaises(ValueError):
                s.propose_case(steps)
        p = s.propose_case([step("O1")])
        for key in ("operation_id", "job_id", "expected_version", "input_digest", "result_ref"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                submit(s, p, **{key: "wrong"})
        self.assertEqual(self.conn.execute("SELECT count(preview) FROM rules_scenario_rounds").fetchone()[0], 0)

    def test_actual_tools_distinguish_hints_docs_and_pinned_code(self):
        self.ready(knowledge=True)
        docs = [dict(target="fe_webapp", path=DOC, terms=["in ấn", "máy in"], approved=True)]
        s = self.session(documents=docs)
        data = s.inspect_case()
        self.assertEqual(data["source_pins"], {"fe_webapp": SHA})
        self.assertIn("".join(fk.PAGES), data["guidance"])
        hint = s.search_source("O1", "find_modules", {"query": "Máy in", "platform": "both"})
        self.assertIn("printer", str(hint))
        self.assertNotIn("ref", hint)
        doc = s.search_source("O1", "docs_lookup", {"query": "in ấn"})
        self.assertEqual(doc["location"]["path"], DOC)
        self.assertNotIn("fixture@", str(doc))
        proof = self.read(s)
        self.assertEqual(proof["location"]["sha"], SHA)
        self.assertNotIn("fixture@", str(proof))
        with self.assertRaisesRegex(ValueError, "wrong_evidence"):
            s.propose_case([step("O1", "docs_lookup", refs=[proof["ref"]])])
        proposal = s.propose_case([step("O1", "source_lookup", refs=[proof["ref"]])])
        item = submit(s, proposal)["items"][0]
        self.assertEqual(item["status"], "located")
        self.assertIn(PATH, item["citations"][0])
        self.assertNotIn("const render", json.dumps(item))

    def test_tc30_document_only_does_not_queue_browser(self):
        self.ready("feedback", {"problem": "khó tìm giao dịch"}, "khó tìm giao dịch", knowledge=True)
        s = self.session(documents=[dict(target="fe_webapp", path=DOC, terms=[], approved=False)])
        proof = s.search_source("O1", "docs_lookup", {"query": "hoa don"})
        p = s.propose_case([step("O1", "docs_lookup", refs=[proof["ref"]])])
        result = submit(s, p)
        self.assertEqual(result["route"], "analysis")
        self.assertEqual(result["items"][0]["gaps"], ["unapproved_document"])
        self.assertNotIn("**Đề xuất", result["body"])
        self.assertNotIn("không chạy", result["body"])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM code_repro_jobs").fetchone()[0], 0)

    def test_tc30_no_handoff_has_no_session(self):
        conn, _ = self.gd1._run_case({"intent": "bug", "object": "POS"}, "POS")
        pipeline = self.gd1.pipeline
        topic = conn.execute("SELECT topic_id FROM rules_topics LIMIT 1").fetchone()[0]
        with self.assertRaisesRegex(ValueError, "no_handoff"):
            pipeline.scenario_session(topic, authorize=policy)
        self.assertIsNone(conn.execute(
            "SELECT name FROM sqlite_master WHERE name='rules_scenario_rounds'").fetchone())
        self.gd1._run_case({"intent": "bug", **fx.BUG}, "POS không in được receipt", enabled=False)
        self.assertIsNone(self.gd1.pipeline.scenario_session(topic, authorize=policy))

    def test_revoked_role_version_and_read_only_budget(self):
        self.ready()
        s = self.session()
        p = s.propose_case([step("O1")])
        with self.assertRaisesRegex(ValueError, "unsupported_tool"):
            s.search_source("O1", "create_issue", {})
        self.access["role"] = "writer"
        with self.assertRaisesRegex(ValueError, "authority_changed"):
            s.inspect_case()
        with self.assertRaisesRegex(ValueError, "unauthorized"):
            self.session()
        self.access["role"] = "assistant"
        self.access["policy_ref"] = "new-approval"
        with self.assertRaisesRegex(ValueError, "replace_requires_version"):
            self.session()
        fresh = self.session(expected_version=1)
        self.assertEqual(fresh.version, 2)
        with self.assertRaises(ValueError):
            submit(s, p)
        self.access["policy_ref"] = "rehearsal-1"
        with self.assertRaisesRegex(ValueError, "stale_version"):
            s.inspect_case()

    def test_bounded_lookup_and_expiration_across_reopen(self):
        self.ready(knowledge=True)
        s = self.session()
        for _ in range(12):
            s.search_source("O1", "find_modules", {"query": "Máy in", "platform": "both"})
        with self.assertRaisesRegex(ValueError, "read_budget"):
            self.session().search_source("O1", "find_modules", {"query": "Máy in", "platform": "both"})
        now = self.pipeline.store.clock()
        self.pipeline.store.clock = lambda: now + timedelta(seconds=301)
        with self.assertRaisesRegex(ValueError, "expired"):
            s.next(s.job_id, 1)
        self.assertEqual(self.session().version, 2)

    def test_cross_goal_citation_and_stale_sync_are_rejected(self):
        self.ready("feedback", knowledge=True)
        s = self.session()
        proof = self.read(s)
        with self.assertRaisesRegex(ValueError, "unbound_evidence"):
            s.propose_case([step("O1"), step("O2", "source_lookup", refs=[proof["ref"]])])
        with self.assertRaisesRegex(ValueError, "read_denied"):
            s.search_source("O2", "docs_lookup", {"query": "ui"})
        candidate = s.propose_case([step("O1", "source_lookup", refs=[proof["ref"]]), step("O2")])
        self.status.return_value = sync("b"*40)
        with self.assertRaisesRegex(ValueError, "source_changed"):
            submit(s, candidate)
        self.assertEqual(self.conn.execute("SELECT count(preview) FROM rules_scenario_rounds").fetchone()[0], 0)

    def test_tc30_unavailable_ui_optional_vs_required(self):
        self.ready("task")
        s = self.session()
        for optional, route in ((True, "analysis"), (False, "hold")):
            result = s.propose_case([step("O1", "ui_read", optional=optional)])["preview"]
            self.assertEqual(result["route"], route)
            self.assertIn("permission_denied", result["items"][0]["gaps"])
            self.assertNotIn("case_contract", result["items"][0])
            self.assertNotIn("tái hiện", result["body"])

    def test_rehearsal_ui_requires_host_case_and_readback(self):
        self.ready(knowledge=True)
        self.access["methods"]["O1"].append("ui_read")
        s = self.session()
        ref = self.read(s)["ref"]
        c = ui_case(ref)
        request = [step("O1", "ui_read", refs=[ref], case_contract=c)]
        self.assertEqual(s.propose_case(request)["preview"]["route"], "hold")
        self.access["grants"] = {"O1": dict(plan_digest=self.plan["binding_digest"], objective_ref="O1",
                                            platform="Webapp", read_only=True, source_refs=[ref],
                                            case_contract=deepcopy(c))}
        armed = self.session(expected_version=1)
        with self.assertRaisesRegex(ValueError, "unbound_evidence"):
            armed.propose_case(request)
        self.assertEqual(self.read(armed)["ref"], ref)
        rejected = deepcopy(request)
        rejected[0]["case_contract"]["steps"][0]["action"] = "click"
        with self.assertRaises(ValueError):
            armed.propose_case(rejected)
        result = submit(armed, armed.propose_case(request))
        self.assertEqual(result["route"], "ui_review")
        self.assertEqual(result["items"][0]["status"], "awaiting_ui")
        self.assertFalse(result["publication"])
        self.assertNotIn("verdict", result["items"][0])

    def test_invalid_ui_step_or_control_rejected_even_when_precompiled(self):
        self.ready()
        ref = "evidence:test"
        for update in ({"selector": "#raw"}, {"action": "save"}, {"target_ref": "https://example.invalid"},
                       {"action": "read_value"}):
            case = ui_case(ref)
            case["steps"][0].update(update)
            grant = dict(plan_digest=self.plan["binding_digest"], objective_ref="O1", platform="Webapp",
                         read_only=True, source_refs=[ref], case_contract=deepcopy(case))
            with self.assertRaises(ValueError):
                validate_case(case, grant=grant, plan=self.plan, objective=self.plan["objectives"][0],
                              source_refs=[ref])

    def test_unknown_and_passthrough_states_never_create_m2_job(self):
        from tg_triage.scenario_plans import record_ready
        self.ready()
        for state in ("CHAT", "NEED_INFO", "HOLD", "MEDIA_ONLY", "ANALYZE", "STATUS", "UNKNOWN", "READY"):
            record_ready(self.conn, 999, SimpleNamespace(state=state, intent="unknown" if state == "READY" else "task"), {})
            with self.assertRaisesRegex(ValueError, "no_handoff"):
                self.pipeline.scenario_session("unrouted", authorize=policy)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM rules_scenario_plans").fetchone()[0], 1)
        self.assertIsNone(self.conn.execute("SELECT name FROM sqlite_master WHERE name='rules_scenario_rounds'").fetchone())

    def test_receipts_do_not_disappear_from_preview_after_two_appends(self):
        self.ready("feedback")
        self.append()
        next_message = fx.fixtures.message(54, text="lỗi còn sau khi đăng nhập", reply_to_id=42, chat_title="Nhóm POS")
        self.assertEqual(self.pipeline.process(next_message).decision, "followup")
        self.access["methods"]["O3"] = ["context"]
        s = self.session()
        outcome = submit(s, s.propose_case([step("O1"), step("O2"), step("O3")]))
        body = outcome["body"]
        self.assertEqual(outcome["revision"], 3)
        self.assertEqual(body.count("vẫn bị"), 1)
        self.assertEqual(body.count(next_message.text), 1)
        self.assertLess(body.index("vẫn bị"), body.index(next_message.text))

    def test_append_carries_unverified_gap_and_rejects_corrupted_previous_round(self):
        self.ready("feedback")
        s = self.session()
        old = submit(s, s.propose_case([step("O1", "source_lookup"), step("O2")]))
        self.append()
        self.access["methods"]["O3"] = ["context"]
        newer = self.session(affected=["O2"])
        proposal = newer.propose_case([step("O2"), step("O3")])
        self.assertEqual(proposal["preview"]["items"][0], dict(old["items"][0], reused_from=1))
        with self.conn:
            self.conn.execute("UPDATE rules_scenario_rounds SET input_digest='invalid' WHERE version=1")
        with self.assertRaisesRegex(ValueError, "invalid_receipt"):
            self.session(affected=["O2"])

    def test_no_implicit_access_and_no_evidence_laundering(self):
        self.ready("feedback", knowledge=True)
        s = self.session()
        ref = self.read(s, "O2")["ref"]
        for extra in (dict(refs=[ref]), dict(assessment="unknown"), dict(acceptance="anything")):
            with self.assertRaisesRegex(ValueError, "forbidden_payload"):
                s.propose_case([step("O1"), step("O2", "docs_lookup", **extra)])
        self.access["methods"] = {}
        with self.assertRaisesRegex(ValueError, "topic_access_incomplete"):
            self.session()
        self.access["methods"] = {"O1": ["context"], "O2": ["context"]}
        readonly = self.session(expected_version=1)
        info = readonly.inspect_case()
        self.assertFalse(info["guidance"] or info["reads"] or info["v1"] or info["graph_hints"])
        with self.assertRaisesRegex(ValueError, "read_denied"):
            readonly.search_source("O1", "get_module", {})

    def test_search_scope_does_not_say_feature_absent(self):
        self.ready("feedback", {"proposal": "thêm bộ lọc ngày"}, "/feature thêm bộ lọc ngày", knowledge=True)
        s = self.session(documents=[dict(target="fe_webapp", path=DOC, terms=[], approved=False)])
        self.assertEqual(s.search_source("O1", "docs_lookup", {"query": "filterByTime"}), {"gap": "limited_search"})
        result = submit(s, s.propose_case([step("O1", "docs_lookup")]))
        self.assertIn("trong phạm vi", result["body"])
        self.assertNotIn("chưa có tính năng", result["body"])
        self.assertEqual(result["items"][0]["status"], "unverified")

    def test_two_sqlite_connections_cannot_both_seal(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import Mock

        self.ready()
        root = self.enterContext(TemporaryDirectory())
        writers = []
        for n in range(2):
            db = fx.fixtures.Store(str(Path(root) / "shared.db"), recover_pending=False)
            self.addCleanup(db.close)
            if n == 0:
                self.conn.backup(db.connection)
            pipe = fx.fixtures.Pipeline(self.pipeline.config, db, Mock(), Mock(),
                                        rules_snapshot=self.pipeline.rules_snapshot,
                                        notice_sender=Mock(), scenario_plans=True)
            s = pipe.scenario_session(self.topic, authorize=policy)
            writers.append((s, s.next(s.job_id, 1), s.propose_case([step("O1", assessment=str(n))])))
        barrier, results = Barrier(2), []

        def run(s, data, proposal):
            try:
                barrier.wait(5)
                s.submit(s.job_id, 1, data["operation_id"], data["input_digest"], proposal["result_ref"])
                results.append("ok")
            except Exception as exc:
                results.append(str(exc))

        threads = [Thread(target=run, args=w) for w in writers]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(sorted(results), ["already_sealed", "ok"])
        self.assertEqual(db.connection.execute("SELECT count(preview) FROM rules_scenario_rounds").fetchone()[0], 1)

    def test_real_worker_result_refreshes_without_reclassifying(self):
        from . import test_code_repro_worker as workers
        from tg_triage.code_tools import pin_targets

        worker_case = workers.WorkerTests()
        self.addCleanup(worker_case.doCleanups)
        with patch.object(workers, "Pipeline", partial(workers.Pipeline, scenario_plans=True)):
            worker_case.setUp()
        store = worker_case.store
        topic, _ = self.gd1._one(store.connection)
        self.enterContext(patch("tg_triage.code_repro_knowledge.load_knowledge", return_value=worker_case.bundle))
        self.status.return_value = sync("b" * 40)
        reader = workers.Reader(GitTarget("be", Path("/fixture"), GITHUB_REPOS["be"], ALLOWED_REFS["be"]))
        reader.verify_commit = lambda sha: sha
        readers = {"be": reader}
        pins = pin_targets(readers, {"be": "b" * 40})

        def open_session(**kwargs):
            return worker_case.pipeline.scenario_session(topic, authorize=policy, readers=readers,
                                                         status_path="fake-sync", **kwargs)

        before = open_session()
        self.assertIsNone(before.inspect_case()["v1"])
        worker = worker_case.worker(worker_case.matched)
        with patch.object(worker, "_readers_and_pins", return_value=(readers, pins)):
            worker.start(recover_orphans=True)
            self.assertTrue(worker_case.terminal.wait(4))
            self.assertTrue(worker.close())
        run = worker_case.run_record()
        self.assertEqual(run["outcome"], "ok")
        with self.assertRaisesRegex(ValueError, "v1_changed"):
            before.inspect_case()
        after = open_session(expected_version=1)
        data = after.inspect_case()
        self.assertEqual(data["v1"]["v1_run_id"], run["run_id"])
        self.assertEqual((after.version, data["plan"]["revision"], data["plan"]["intent"]), (2, 1, "bug"))
        worker_case.github.create_issue.assert_not_called()

    def test_integrated_webapp_worker_and_existing_qa_preview(self):
        from . import test_code_repro_worker as workers, test_runtime_scope as scope
        from tg_triage import evidence_format
        from tg_triage.code_tools import pin_targets

        target = "fe_webapp"
        sample = scope.TerminalScopeTests
        sample.setUpClass()
        fixture = workers.WorkerTests()
        self.addCleanup(fixture.doCleanups)
        with patch.object(workers, "Pipeline", partial(workers.Pipeline, scenario_plans=True)):
            fixture.setUp()
        fixture.bundle.catalog = sample.catalog
        self.enterContext(patch("tg_triage.code_repro_knowledge.load_knowledge", return_value=fixture.bundle))
        report = sync()
        report.repos[GITHUB_REPOS["be"]].refs[ALLOWED_REFS["be"]] = sample.expected["be"]
        self.status.return_value = report
        location = dict(target=target, path=sample.path)

        class WebReader(workers.Reader):
            def verify_commit(self, sha):
                return sha if sha == sample.expected[self.target.name] else None

            def read_file(self, sha, path, *, cancel=None):
                assert (sha, path) == (sample.expected[target], sample.path)
                return ["function showCalendar() {}", "fixture"]

        def turn(case, tools, **kwargs):
            self.assertTrue(tools.call("get_module", dict(target=target, id="public-booking"))["ok"])
            span = dict(location, **{"from": 1, "to": 2})
            self.assertTrue(tools.call("read_file", dict(span, scope="modules"))["ok"])
            result = evidence_format.ReproResult(
                evidence_format.CONTRACT, "webapp", "Public booking", (sample.fe,), "modules", "matched",
                "high", (dict(location, line=1, symbol="showCalendar", note="Load calendar"),),
                "Fixture filter", (), "", (span,), (), True)
            return SimpleNamespace(outcome="ok", result=result, prompt_sha="d"*64, counters={})

        readers = {k: WebReader(GitTarget(k, Path("/fixture"), GITHUB_REPOS[k], ALLOWED_REFS[k]))
                   for k in sample.expected}
        pins = pin_targets(readers, sample.expected)
        worker = fixture.worker(turn)
        with patch.object(worker, "_readers_and_pins", return_value=(readers, pins)):
            self.assertTrue(worker._work_once("scope-test"))
        self.assertEqual(fixture.run_record()["outcome"], "ok")
        self.access["qa_scope"] = {"actor": "public", "route": "/b/fixture"}
        self.access["methods"]["O1"].append("ui_read")
        topic, plan = self.gd1._one(fixture.store.connection)

        def open_for(version):
            return fixture.pipeline.scenario_session(topic, authorize=lambda: self.access, readers=readers,
                                                     status_path="fixture", expected_version=version)

        def proof(session):
            self.assertTrue(session.search_source("O1", "get_module", {"target": target, "id": "public-booking"})["ok"])
            request = dict(location, scope="modules", **{"from": 1, "to": 2})
            return session.search_source("O1", "read_file", request)["ref"]

        view = open_for(0)
        qa = view.inspect_case()["qa_draft"]
        self.assertEqual((qa["reason"], qa["candidates"]), ("template_review", ("public-booking",)))
        self.assertIsNone(qa["actual"])
        ref = proof(view)
        contract = dict(ui_case(ref), role="public", module_hint="public-booking")
        self.access["grants"] = {"O1": dict(plan_digest=plan["binding_digest"], objective_ref="O1",
                                            platform="Webapp", read_only=True, source_refs=[ref],
                                            case_contract=deepcopy(contract))}
        session = open_for(1)
        self.assertEqual(proof(session), ref)
        steps = [step("O1", "ui_read", refs=[ref], case_contract=contract)]
        result = submit(session, session.propose_case(steps))
        self.assertEqual(result["route"], "ui_review")
        self.assertEqual(result["v1"]["v1_run_id"], fixture.run_record()["run_id"])
        self.access["qa_scope"]["actor"] = "staff"
        wrong = open_for(2)
        self.assertEqual(proof(wrong), ref)
        self.assertEqual(wrong.propose_case(steps)["preview"]["route"], "hold")
        fixture.github.create_issue.assert_not_called()

    def test_conflicting_actor_holds_even_without_v1(self):
        self.ready(knowledge=True)
        self.access["methods"]["O1"].append("ui_read")
        self.access["qa_scope"] = {"actor": "staff", "route": "/fixture"}
        s = self.session()
        ref = self.read(s)["ref"]
        contract = ui_case(ref)
        self.access["grants"] = {"O1": dict(plan_digest=self.plan["binding_digest"], objective_ref="O1",
                                            platform="Webapp", read_only=True, source_refs=[ref],
                                            case_contract=deepcopy(contract))}
        armed = self.session(expected_version=1)
        self.assertEqual(self.read(armed)["ref"], ref)
        p = armed.propose_case([step("O1", "ui_read", refs=[ref], case_contract=contract)])
        self.assertEqual(p["preview"]["route"], "hold")
        self.assertNotIn("case_contract", p["preview"]["items"][0])

    def test_retry_never_restores_spent_reads(self):
        self.ready(knowledge=True)
        s = self.session()
        s.search_source("O1", "find_modules", {"query": "Máy in", "platform": "both"})
        clock = self.pipeline.store.clock()
        for offset in (301, 602):
            self.pipeline.store.clock = lambda: clock + timedelta(seconds=offset)
            s = self.session()
            self.assertEqual(s.next(s.job_id, s.version)["reads_left"], 11)
        self.pipeline.store.clock = lambda: clock + timedelta(seconds=903)
        with self.assertRaisesRegex(ValueError, "retry_budget"):
            self.session()
