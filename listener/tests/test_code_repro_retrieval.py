"""Bounded host retrieval through the case tools, using synthetic evidence."""

import json
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tg_triage import code_catalog, code_repro_retrieval as retrieval
from tg_triage.code_repro_turn import run_turn
from tg_triage.code_tools import ALLOWED_REFS, CaseTools, Pin, ToolError
from tg_triage.router_transport import RouterReply, ToolCall


QUERY = 'Gift card center fails on /dashboard/pos/gift-card-center.'
PATH = "src/components/dashboard/views/pos/PosGiftCardCenter.tsx"
PIN = "a" * 40


class Reader:
    def __init__(self, *, hit=True, wide=False):
        self.hit = hit
        self.lines = ["// Fixture " + "x" * (600 if wide else 2)] * 100

    def search_code(self, sha, query, prefix, *, matcher, after, budget, cancel=None):
        if self.hit and query == "gift-card-center" and matcher.matches(PATH):
            return [dict(path=PATH, line=30)], None, False
        return [], None, False

    def read_file(self, sha, path, *, cancel=None):
        if path != PATH:
            raise ToolError("not_found")
        return self.lines


class FixtureTools(CaseTools):
    def __init__(self, reader, pins, catalog):
        super().__init__(dict.fromkeys(pins, reader), pins, catalog)
        self.catalog = catalog
        self.pins = pins

    @property
    def selected_modules(self):
        return {target: ids for target, ids in self.catalog.expand_links(self._selected).items()}


class RetrievalTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = code_catalog.load(live=False)

    def tools(self, reader, targets=("fe_webapp", "fe_app")):
        pins = {name: Pin(name, PIN, ALLOWED_REFS[name], False) for name in targets}
        return FixtureTools(reader, pins, self.catalog)

    def test_same_case_selects_webapp_and_proves_the_same_window(self):
        first, second = self.tools(Reader()), self.tools(Reader())
        original = retrieval.run_seed(QUERY, first)
        repeated = retrieval.run_seed(QUERY, second)
        self.assertEqual(original.status, "ok")
        self.assertEqual(original.calls, repeated.calls)
        self.assertEqual(original.host_evidence, repeated.host_evidence)
        self.assertEqual(first.ledger._ranges, second.ledger._ranges)
        main, = original.host_evidence["modules"]
        self.assertEqual((main["target"], main["id"]), ("fe_webapp", "pos-gift-card"))
        read, = original.host_evidence["reads"]
        self.assertEqual((read["path"], read["from"], read["to"]), (PATH, 10, 70))
        self.assertTrue(first.ledger.proven("fe_webapp", PATH, 70))

    def test_empty_search_reads_the_first_file_and_obeys_evidence_cap(self):
        tools = self.tools(Reader(hit=False))
        result = retrieval.run_seed(QUERY, tools)
        self.assertEqual(result.host_evidence["hits"], [])
        read, = result.host_evidence["reads"]
        self.assertEqual((read["path"], read["from"], read["to"]), (PATH, 1, 80))
        clipped_tools = self.tools(Reader(wide=True))
        with patch.object(retrieval, "SEED_MAX_EVIDENCE_BYTES", 2500):
            clipped = retrieval.run_seed(QUERY, clipped_tools)
        self.assertEqual(clipped.status, "partial")
        self.assertLessEqual(retrieval._size(clipped.host_evidence), 2500)
        read, = clipped.host_evidence["reads"]
        self.assertEqual(read["to"] - read["from"] + 1, len(read["lines"]))
        self.assertTrue(clipped_tools.ledger.proven("fe_webapp", PATH, read["to"]))
        self.assertFalse(clipped_tools.ledger.proven("fe_webapp", PATH, read["to"] + 1))
        command, args = clipped.calls[-1]
        self.assertNotIn(clipped_tools.signature(command, args), clipped.signatures)
        self.assertTrue(clipped_tools.call("read_file", args)["ok"])
        self.assertTrue(clipped_tools.ledger.proven("fe_webapp", PATH, read["to"] + 1))

    def test_late_read_failure_does_not_prove_discarded_evidence(self):
        second = PATH.replace("Center", "CheckBalance")

        class FailingReader(Reader):
            def search_code(self, sha, query, prefix, *, matcher, after, budget, cancel=None):
                return [dict(path=path, line=30) for path in (PATH, second)], None, False

            def read_file(self, sha, path, *, cancel=None):
                if path == second:
                    raise ValueError("fixture failure")
                return super().read_file(sha, path, cancel=cancel)

        tools = self.tools(FailingReader())
        result = retrieval.run_seed(QUERY, tools)
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.host_evidence["reads"], [])
        self.assertFalse(tools.ledger.proven("fe_webapp", PATH, 30))
        self.assertEqual(result.replay, [])
        self.assertEqual(result.signatures, [])

    def test_hit_metadata_also_obeys_evidence_cap(self):
        reader = Reader()
        for_target = self.tools(reader)
        oversized_path = "src/fixture/" + "x" * 900
        with patch.object(reader, "search_code", return_value=([dict(path=oversized_path, line=1)], None, False)):
            with patch.object(retrieval, "SEED_MAX_EVIDENCE_BYTES", 500):
                result = retrieval.run_seed(QUERY, for_target)
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.host_evidence["hits"], [])
        self.assertLessEqual(retrieval._size(result.host_evidence), 500)

    def test_unpinned_and_linked_candidates_are_skipped(self):
        no_fe = self.tools(Reader(), targets=("be",))
        self.assertTrue(all(item["target"] == "be" for item in retrieval.run_seed(QUERY, no_fe).host_evidence["modules"]))
        rows = {"fe_webapp": [dict(id="pos-tickets-checkout", score=80)],
                "be": [dict(id="pos-front-desk-tickets", score=50), dict(id="community-pages", score=20)]}
        selected = retrieval.pick_modules(rows, self.catalog, {"fe_webapp", "be"})
        self.assertEqual([row[-1] for row in selected], ["pos-tickets-checkout", "community-pages"])

    def test_cancellation_and_budget_stop_before_more_calls(self):
        stop = Event()
        stop.set()
        cancelled = retrieval.run_seed(QUERY, self.tools(Reader()), cancel=stop)
        self.assertEqual((cancelled.status, cancelled.calls), ("partial", []))
        with patch.object(retrieval, "SEED_MAX_CALLS", 1):
            budgeted = retrieval.run_seed(QUERY, self.tools(Reader()))
        self.assertEqual((budgeted.status, len(budgeted.calls)), ("partial", 1))

    def test_turn_can_conclude_from_host_evidence_and_sees_duplicate(self):
        tools = self.tools(Reader())
        tools.seed = retrieval.run_seed(QUERY, tools)
        case = SimpleNamespace(kind="bug", model_context=lambda: {"facts": {"observed": QUERY}})
        result = dict(contract="code_repro/v1", platform="webapp", platform_reason="Gift card route",
                      modules=[], searched_scope="modules", conclusion="matched", confidence="medium",
                      flow=[dict(target="fe_webapp", path=PATH, line=30, symbol="GiftCard", note="Fixture handler")],
                      cause="Gift card fixture", change_points=[], impact="", excerpts=[],
                      questions=[], needs_runtime_check=True)
        name, args = next((name, args) for name, args in tools.seed.calls if name == "search_code")
        chat = Mock(side_effect=[
            RouterReply(None, (ToolCall("repeat", name, json.dumps(args)),), "tool_calls", 0, 0, None, 0, None, 1),
            RouterReply(json.dumps(result), (), "stop", 0, 0, None, 0, None, 1),
        ])
        outcome = run_turn(case, tools, knowledge=SimpleNamespace(guidance="", mode="pack"), models=("cx/fixture",),
                           timeout_s=1, stall_rounds=3, cancel=Event(), chat=chat)
        self.assertEqual(outcome.outcome, "ok")
        self.assertEqual(outcome.counters["tool_calls"], 0)
        packet = json.loads(chat.call_args_list[0].args[1][1]["content"])
        self.assertEqual(packet["host_evidence"], tools.seed.host_evidence)
        self.assertEqual(json.loads(chat.call_args.args[1][-1]["content"])["error"], "duplicate_call")
