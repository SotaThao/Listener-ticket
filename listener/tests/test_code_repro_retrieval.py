"""Bounded host retrieval through the case tools, using synthetic evidence."""

from datetime import datetime, timezone
import json
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from tg_triage import code_catalog, code_repro_retrieval as retrieval
from tg_triage.code_repro_turn import run_turn
from tg_triage.code_repro_worker_context import ReproCaseTools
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

    def test_evidence_cap_stops_reads_of_remaining_hits(self):
        reader = Reader(wide=True)
        second = PATH.replace("Center", "CheckBalance")
        hits = [dict(path=path, line=30) for path in (PATH, second)]
        with (patch.object(reader, "search_code", return_value=(hits, None, False)),
              patch.object(reader, "read_file", return_value=reader.lines) as read_file,
              patch.object(retrieval, "SEED_MAX_EVIDENCE_BYTES", 2500)):
            result = retrieval.run_seed(QUERY, self.tools(reader, targets=("fe_webapp",)))
        self.assertEqual(result.status, "partial")
        self.assertEqual([hit["path"] for hit in result.host_evidence["hits"]], [PATH, second])
        read, = result.host_evidence["reads"]
        self.assertEqual(read["path"], PATH)
        self.assertTrue(read["truncated"])
        self.assertLessEqual(retrieval._size(result.host_evidence), 2500)
        read_file.assert_called_once_with(PIN, PATH, cancel=None)
        self.assertEqual([args["path"] for name, args in result.calls if name == "read_file"], [PATH])

    def test_model_can_follow_the_seed_cursor_after_an_empty_first_page(self):
        directory = PATH.rsplit("/", 1)[0]
        candidates = [f"{directory}/Fixture{index:03d}.tsx" for index in range(512)] + [PATH]

        class PagedReader(Reader):
            def search_code(self, sha, query, prefix, *, matcher, after, budget, cancel=None):
                paths = [path for path in candidates if matcher.matches(path)]
                if after is None:
                    return [], (paths[511], None), True
                return [dict(path=path, line=30) for path in paths if path > after[0]
                        and path == PATH and query == "gift-card-center"], None, False

        cancel = Event()
        case = SimpleNamespace(kind="bug", images_available=False, issue_number=None, source_map=lambda: {},
                               model_context=lambda: {"facts": {"observed": QUERY}})
        store = MagicMock()
        store.clock.return_value = datetime.now(timezone.utc)
        pins = {"fe_webapp": Pin("fe_webapp", PIN, ALLOWED_REFS["fe_webapp"], False)}
        tools = ReproCaseTools(case, {"fe_webapp": PagedReader()}, pins, self.catalog, cancel=cancel, store=store,
                               job={"job_id": 1, "worker_epoch": 1}, image_loader=None, ticket_loader=None, timeout_s=1)
        result = dict(contract="code_repro/v1", platform="webapp", platform_reason="Gift card route",
                      modules=[], searched_scope="modules", conclusion="matched", confidence="medium",
                      flow=[dict(target="fe_webapp", path=PATH, line=30, symbol="GiftCard", note="Fixture handler")],
                      cause="Gift card fixture", change_points=[], impact="", excerpts=[],
                      questions=[], needs_runtime_check=True)

        def model(_model, messages, **kwargs):
            if messages[-1]["role"] == "tool":
                return RouterReply(json.dumps(result), (), "stop", 0, 0, None, 0, None, 1)
            evidence = json.loads(messages[1]["content"])["host_evidence"]
            search = evidence["searches"][0]
            self.assertRegex(search["cursor"], r"^[0-9a-f]{32}$")
            self.assertEqual(search, dict(target="fe_webapp", query=0, hits=0, more=True,
                                          cursor=search["cursor"], scan_incomplete=True))
            query = evidence["queries"][search["query"]]
            self.assertEqual(query, "gift-card-center")
            args = dict(target=search["target"], query=query, cursor=search["cursor"])
            self.assertNotIn(tools.signature("search_code", args), tools.seed.signatures)
            return RouterReply(None, (ToolCall("continue", "search_code", json.dumps(args)),),
                               "tool_calls", 0, 0, None, 0, None, 1)

        chat = Mock(side_effect=model)
        with (patch.object(self.catalog, "scope_paths", return_value=(directory,)),
              patch("tg_triage.code_repro_worker_context.code_repro_store.record_tool_call", return_value=True)):
            tools.seed = retrieval.run_seed(f'{QUERY} "gift-card-center"', tools)
            searches = [args for name, args in tools.seed.calls if name == "search_code"]
            self.assertEqual(len(searches), len(tools.seed.host_evidence["searches"]))
            self.assertTrue(all("cursor" not in args for args in searches))
            self.assertEqual(tools.seed.host_evidence["hits"], [])
            outcome = run_turn(case, tools, knowledge=SimpleNamespace(guidance="", mode="pack"),
                               models=("cx/fixture",), timeout_s=1, stall_rounds=3, cancel=cancel, chat=chat)
        self.assertEqual(outcome.outcome, "ok")
        self.assertEqual(outcome.counters["tool_calls"], 1)
        response = json.loads(chat.call_args.args[1][-1]["content"])
        self.assertTrue(response["ok"], response)
        self.assertEqual(response["untrusted_data"]["hits"], [dict(path=PATH, line=30)])
        self.assertIsNone(response["untrusted_data"]["cursor"])

    def test_failed_search_keeps_reads_from_other_targets(self):
        rows = {"be": [dict(id="community-pages", score=30)], "fe_webapp": [dict(id="pos-gift-card", score=20)]}

        for error in ("timeout", "git_failed"):
            with self.subTest(error=error), patch.object(self.catalog, "prefilter", return_value=rows):
                tools = self.tools(Reader(), targets=("be", "fe_webapp"))
                tools._readers["be"] = Mock()
                tools._readers["be"].search_code.side_effect = ToolError(error)
                result = retrieval.run_seed(QUERY, tools)
                self.assertEqual(result.status, "partial")
                searches = result.host_evidence["searches"]
                commands = [args for name, args in result.calls if name == "search_code"]
                queries = result.host_evidence["queries"]
                self.assertEqual([(search["target"], queries[search["query"]]) for search in searches],
                                 [(args["target"], args["query"]) for args in commands])
                self.assertEqual([args["query"] for args in commands if args["target"] == "be"], queries[:1])
                self.assertEqual([args["query"] for args in commands if args["target"] == "fe_webapp"], queries)
                self.assertEqual(searches[0], dict(target="be", query=0, hits=0, more=False,
                                                   cursor=None, scan_incomplete=True))
                self.assertIn(dict(target="fe_webapp", query=queries.index("gift-card-center"), hits=1,
                                   more=False, cursor=None, scan_incomplete=False), searches)
                read, = result.host_evidence["reads"]
                self.assertEqual((read["target"], read["path"], read["from"], read["to"]),
                                 ("fe_webapp", PATH, 10, 70))
                self.assertTrue(tools.ledger.proven("fe_webapp", PATH, 30))

    def test_failed_target_skips_remaining_searches_and_keeps_fallback_closed(self):
        for error in ("timeout", "git_failed"):
            reader = Reader()
            with self.subTest(error=error), patch.object(reader, "search_code", side_effect=ToolError(error)) as search:
                result = retrieval.run_seed(QUERY, self.tools(reader, targets=("fe_webapp",)))
                self.assertGreater(len(result.host_evidence["queries"]), 1)
                self.assertEqual(result.status, "partial")
                self.assertEqual([name for name, _ in result.calls], ["find_modules", "get_module", "search_code"])
                self.assertEqual(result.host_evidence["searches"], [
                    dict(target="fe_webapp", query=0, hits=0, more=False, cursor=None, scan_incomplete=True),
                ])
                self.assertEqual(result.host_evidence["reads"], [])
                search.assert_called_once()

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

    def test_packaged_catalog_seeds_the_gift_card_report_from_webapp(self):
        query = ("Trên Webapp, mục POS > Thẻ quà tặng: bán thẻ 50$ cho khách xong, số dư thẻ vẫn hiện 0$, "
                 "phải tải lại trang mới thấy 50$. Mong đợi: số dư cập nhật ngay sau khi bán.")
        tools = self.tools(Reader(), targets=("be", "fe_webapp", "fe_app"))
        result = retrieval.run_seed(query, tools)
        self.assertEqual(result.calls[0], ("find_modules", {"query": query, "platform": "both"}))
        self.assertEqual(result.host_evidence["modules"][0],
                         dict(role="main", target="fe_webapp", id="pos-gift-card", score=12))

    def test_seed_uses_explicit_platform_to_break_score_ties(self):
        for prefix, target in (("Webapp", "fe_webapp"), ("App", "fe_app"), ("", "fe_webapp")):
            with self.subTest(prefix=prefix):
                query = f"{prefix} POS thẻ quà tặng".strip()
                tools = self.tools(Reader(), targets=("be", "fe_webapp", "fe_app"))
                seed = retrieval._Seed(tools, None, lambda: 0)
                picked, _ = seed.modules(query)
                self.assertEqual(seed.result.calls[0], ("find_modules", {"query": query, "platform": "both"}))
                self.assertEqual(picked[0], dict(role="main", target=target, id="pos-gift-card", score=12))

    def test_packaged_catalog_keeps_higher_scoring_modules_across_targets(self):
        cases = (
            ("Ứng dụng web: vòng quay may mắn không quay được", "fe_webapp", "pos-spin-wheel", 24),
            ("Mở trên mobile: vòng quay may mắn không quay được", "fe_webapp", "pos-spin-wheel", 24),
            ("khach dat hen xong nhung tien coc khong tru", "be", "pos-booking", 12),
            ("khong phan quyen duoc cho nhan vien", "be", "pos-roles-access", 15),
            ("diem tich luy va qua khong cong cho khach", "be", "loyalty-rewards", 12),
        )
        for query, target, module, score in cases:
            with self.subTest(query=query):
                tools = self.tools(Reader(), targets=("be", "fe_webapp", "fe_app"))
                seed = retrieval._Seed(tools, None, lambda: 0)
                picked, _ = seed.modules(query)
                self.assertEqual(seed.result.calls[0], ("find_modules", {"query": query, "platform": "both"}))
                self.assertEqual(picked[0], dict(role="main", target=target, id=module, score=score))

    def test_packaged_catalog_keeps_folded_keywords_in_mixed_messages(self):
        cases = (
            ("khach dat hen xong nhung tien coc khong tru, man hinh Đặt lịch", "pos-booking", 21),
            ("khong phan quyen duoc cho nhan vien, vao menu Cài đặt", "pos-roles-access", 15),
            ("diem tich luy va qua khong cong cho khach o tab Khách hàng", "loyalty-rewards", 12),
            ("dat hen xong coc khong tru Đặt lịch", "pos-booking", 21),
        )
        for query, module, score in cases:
            with self.subTest(query=query):
                tools = self.tools(Reader(), targets=("be", "fe_webapp", "fe_app"))
                seed = retrieval._Seed(tools, None, lambda: 0)
                picked, _ = seed.modules(query)
                self.assertEqual(picked[0], dict(role="main", target="be", id=module, score=score))

    def test_detects_platform_phrases_and_ignores_app_hosts_paths_and_store(self):
        cases = (
            ("Ứng dụng web", "webapp"), ("Web App", "webapp"), ("Web-App", "webapp"),
            ("WEBAPP", "webapp"), ("Trình duyệt", "webapp"), ("Trang web", "webapp"),
            ("Trên Web", "webapp"), ("Trên Web App", "webapp"), ("Mở trang web trên mobile", "webapp"),
            ("Mobile mở web-app", "webapp"), ("Mở webapp bằng trình duyệt mobile", "webapp"),
            ("tren web", "webapp"), ("ung dung web", "webapp"),
            ("APP", "app"), ("Ứng Dụng", "app"), ("Mobile", "app"),
            ("ung dung", "app"), ("tren app", "app"), ("Mở app.", "app"),
            ("app.example.com", "both"), ("HTTPS://app.example.com", "both"),
            ("https://example.com/?platform=app", "both"), ("/app/", "both"), ("/app", "both"), ("x.app", "both"),
            ("App Store", "both"), ("Happy POS", "both"),
            ("Webapp và app đều lỗi", "both"), ("trên webapp và mobile", "both"), ("trên web, trên app", "both"),
        )
        for query, platform in cases:
            with self.subTest(query=query):
                self.assertEqual(retrieval._message_platform(query), platform)

    def test_longer_keyword_breaks_score_tie_after_platform(self):
        rows = {"be": [dict(id="community-pages", score=12, matched_keyword_words=1)],
                "fe_webapp": [dict(id="pos-gift-card", score=12, matched_keyword_words=3)],
                "fe_app": [dict(id="pos-gift-card", score=12, matched_keyword_words=2)]}
        for platform, target in (("both", "fe_webapp"), ("app", "fe_app")):
            with self.subTest(platform=platform):
                selected = retrieval.pick_modules(rows, self.catalog, rows.keys(), platform=platform)
                self.assertEqual(selected[0], ("main", 12, target, "pos-gift-card"))

    def test_cancellation_and_budget_stop_before_more_calls(self):
        stop = Event()
        stop.set()
        cancelled = retrieval.run_seed(QUERY, self.tools(Reader()), cancel=stop)
        self.assertEqual((cancelled.status, cancelled.calls), ("partial", []))
        reader = Reader()
        with patch.object(reader, "search_code", side_effect=ToolError("cancelled")):
            cancelled = retrieval.run_seed(QUERY, self.tools(reader))
        self.assertEqual(cancelled.status, "partial")
        self.assertEqual([name for name, _ in cancelled.calls], ["find_modules", "get_module", "search_code"])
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
