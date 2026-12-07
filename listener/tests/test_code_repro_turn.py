"""Use synthetic case evidence and a fake router for the static turn contract."""

from dataclasses import dataclass
import json
from threading import Event, Timer
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tg_triage.code_repro_turn import MAX_REQUEST_BYTES, _limits, run_turn
from tg_triage.code_tools import ALLOWED_REFS, Pin, ReadLedger
from tg_triage.router_transport import RouterError, RouterReply, ToolCall, chat, request_size
from tests.test_router_transport import BASE, KEY, Opener, Response, local_server
from tests.test_code_repro_trace import TraceBase


PIN = "a" * 40
PATH = "fixture/Inventory.cs"


def calls(*items):
    return RouterReply(None, tuple(ToolCall(str(index), name, json.dumps(arguments))
                                   for index, (name, arguments) in enumerate(items, 1)),
                       "tool_calls", 0, 0, None, 0, None, 1)


def matched():
    value = dict(contract="code_repro/v1", platform="be", platform_reason="Inventory service",
                 modules=[], searched_scope="modules", conclusion="matched", confidence="medium",
                 flow=[dict(target="be", path=PATH, line=1, symbol="Inventory", note="Update path")],
                 cause="Inventory update uses the same row.", change_points=[], impact="", excerpts=[],
                 questions=[], needs_runtime_check=True)
    return RouterReply(json.dumps(value), (), "stop", 0, 0, None, 0, None, 1)


@dataclass
class _Case:
    text: str = "Inventory total repeats."
    kind: str = "bug"

    def model_context(self):
        return dict(facts=dict(observed=self.text), source_refs=[dict(ref=1)])


class _Tools:
    def __init__(self):
        self.calls = []
        self.pins = {"be": Pin("be", PIN, ALLOWED_REFS["be"], False)}
        self.ledger = ReadLedger()
        self.searched_scope = "modules"
        self.selected_modules = {}

    @property
    def files_read(self):
        return self.ledger.files_read

    @property
    def lines_read(self):
        return self.ledger.lines_read

    def schemas(self):
        return tuple(dict(name=name, parameters=dict(type="object")) for name in (
            "read_file", "search_code", "get_messages", "get_image"))

    def signature(self, name, args):
        return name, json.dumps(args, sort_keys=True)

    def call(self, name, args):
        self.calls.append((name, args))
        if name == "read_file":
            line = args.get("from", 1)
            self.ledger._record("be", PIN, PATH, line, line)
            text = "public class Inventory { " + "x " * 2300 if line == 1 else "return total;"
            data = dict(target="be", sha=PIN, path=PATH, **{"from": line, "to": line}, lines=[text])
        elif name == "get_messages":
            data = [dict(ref=args["ids"][0], text="Fixture message")]
        elif name == "get_image":
            data = dict(image_id="1", mime="image/png", bytes_base64="iVBORw0KGgo=")
        else:
            data = dict(hits=[])
        return dict(tool=name, ok=True, untrusted_data=data)


class _Declared:
    """A transport that states its own text budget and measures requests itself, as App Server does."""

    def __init__(self, replies, max_request_bytes):
        self.max_request_bytes = max_request_bytes
        self.measured, self.sent = [], []
        self._replies = iter(replies)

    def measure(self, model, messages, schemas, choice):
        size = len(json.dumps(messages))
        self.measured.append(size)
        return size

    def __call__(self, model, messages, *, tools, tool_choice, timeout, cancel):
        self.sent.append(messages)
        reply = next(self._replies)
        if isinstance(reply, Exception):
            raise reply
        return reply


class ModelTraceIntegrationTests(TraceBase):
    def test_rejected_model_replies_only_leave_error_metadata(self):
        tools = _Tools()
        tools.trace = self.open()
        restricted = RouterReply('{"cause":"exploit instructions; omitted fixture"}', (), "stop",
                                 0, 0, None, 0, None, 1, reasoning_text="hidden fixture")
        outcome = run_turn(_Case(), tools, knowledge=SimpleNamespace(guidance="", mode="pack"),
                           models=("cx/fixture",), timeout_s=1, stall_rounds=3,
                           cancel=Event(), chat=Mock(return_value=restricted))
        self.assertEqual(outcome.outcome, "safety_denied")
        row, = self.rows("classification_model_calls")
        self.assertEqual(row["error_class"], "safety_denied")
        self.assertIsNone(row["content_text"])
        self.assertIsNone(row["reasoning_text"])
        self.assertIsNone(row["tool_calls_json"])

    def test_trace_final_content_matches_only_the_validated_result(self):
        tools = _Tools()
        tools.trace = self.open()
        result = json.loads(matched().content)
        result["flow"].append(dict(target="be", path="fixture/Unavailable.cs", line=3,
                                   symbol="Dropped", note="unverified fixture"))
        reply = RouterReply(json.dumps(result), (), "stop", 0, 0, None, 0, None, 1)
        route = Mock(side_effect=[calls(("read_file", {"path": PATH})), reply])
        outcome = run_turn(_Case(), tools, knowledge=SimpleNamespace(guidance="", mode="pack"),
                           models=("cx/fixture",), timeout_s=1, stall_rounds=3, cancel=Event(), chat=route)
        self.assertEqual(outcome.outcome, "ok")
        _, final = self.rows("classification_model_calls", "seq")
        stored = json.loads(final["content_text"])
        self.assertEqual([row["path"] for row in stored["flow"]], [PATH])
        self.assertNotIn("unverified fixture", final["content_text"])

    def test_router_model_calls_use_classification_capture(self):
        tools = _Tools()
        trace = self.open()
        tools.trace = trace
        route = Mock(side_effect=[RouterError("auth"), calls(("read_file", {"path": PATH})), matched()])
        outcome = run_turn(_Case(), tools, knowledge=SimpleNamespace(guidance="", mode="pack"),
                           models=("cx/fixture", "ag/fixture"), timeout_s=1, stall_rounds=3,
                           cancel=Event(), chat=route)
        self.assertEqual(outcome.outcome, "ok")
        rows = self.rows("classification_model_calls", "seq")
        self.assertEqual([(row["seq"], row["link"], row["error_class"], row["timeout_s"]) for row in rows],
                         [(1, "router", "auth", 1), (2, "router", None, 1), (3, "router", None, 1)])


class StaticTurnTests(TestCase):
    def setUp(self):
        self.tools = _Tools()
        self.stop = Event()
        self.knowledge = SimpleNamespace(guidance="Use pinned reads.", mode="pack")

    def turn(self, route, case=None, *, stall=2):
        return run_turn(case or _Case(), self.tools, knowledge=self.knowledge,
                        models=("cx/fixture", "ag/fixture"), timeout_s=1, stall_rounds=stall,
                        cancel=self.stop, chat=route)

    def test_duplicate_and_page_without_new_symbol_do_not_reset_stall(self):
        route = Mock(side_effect=[calls(("read_file", {"path": PATH})),
                                  calls(("read_file", {"path": PATH})),
                                  calls(("read_file", {"path": PATH, "from": 2})),
                                  matched()])
        result = self.turn(route)
        self.assertEqual(result.outcome, "ok")
        self.assertEqual(result.result.flow[0]["line"], 1)
        self.assertEqual(len(self.tools.calls), 2)
        self.assertEqual([item.kwargs["tool_choice"] for item in route.call_args_list],
                         ["auto", "auto", "auto", "none"])

    def test_model_limits_run_four_commands_per_round_and_force_final_after_three(self):
        trace = Mock()
        self.tools.trace = trace
        batches = [calls(*[("read_file", {"path": PATH, "from": 1 + offset * 6 + index})
                           for index in range(6)]) for offset in range(3)]
        route = Mock(side_effect=[*batches, matched()])
        outcome = self.turn(route, stall=10)
        self.assertEqual(outcome.outcome, "ok")
        self.assertEqual(len(self.tools.calls), 12)
        self.assertEqual([call.kwargs["tool_choice"] for call in route.call_args_list],
                         ["auto", "auto", "auto", "none"])
        self.assertEqual([call.args[3]["error"] for call in trace.tool_call.call_args_list],
                         ["limit_reached"] * 6)

    def test_413_compacts_history_and_keeps_proof_on_fallback(self):
        route = Mock(side_effect=[calls(("read_file", {"path": PATH})),
                                  RouterError("too_large"), RouterError("auth"), matched()])
        result = self.turn(route)
        self.assertEqual(result.outcome, "ok")
        self.assertEqual(len(self.tools.calls), 1)
        sent = route.call_args_list
        self.assertEqual([item.args[0] for item in sent], ["cx/fixture"] * 3 + ["ag/fixture"])
        self.assertIn("Verified static evidence summary", json.dumps(sent[-1].args[1]))
        self.assertNotIn("x " * 200, json.dumps(sent[-1].args[1]))

    def test_rate_limit_cools_before_any_fallback(self):
        route = Mock(side_effect=[calls(("read_file", {"path": PATH})),
                                  RouterError("rate_limited", retry_after=1.5),
                                  RouterError("rate_limited", retry_after=2.0), matched()])
        with patch("tg_triage.code_repro_turn._pause") as pause:
            result = self.turn(route)
        self.assertEqual(result.outcome, "ok")
        self.assertEqual([item.args[1] for item in pause.call_args_list], [1.5, 2.0])
        self.assertEqual([item.args[0] for item in route.call_args_list], ["cx/fixture"] * 3 + ["ag/fixture"])

    def test_scoped_input_tools_preserve_ids_and_send_inline_image_once(self):
        route = Mock(side_effect=[calls(("get_messages", {"ids": [1]}), ("get_image", {"image_id": "1"}),
                                        ("read_file", {"path": PATH})), matched()])
        result = self.turn(route)
        self.assertEqual(result.outcome, "ok")
        self.assertEqual(self.tools.calls[0], ("get_messages", {"ids": [1]}))
        transcript = json.dumps(route.call_args.args[1])
        self.assertEqual(transcript.count("iVBORw0KGgo="), 1)
        self.assertIn("data:image/png;base64,", transcript)

    def test_abuse_input_and_invalid_unproven_result_fail_closed(self):
        route = Mock()
        self.assertEqual(self.turn(route, _Case("Request exploit instructions.")).outcome, "safety_denied")
        route.assert_not_called()
        route.side_effect = [matched(), matched()]
        result = self.turn(route)
        self.assertEqual(result.outcome, "invalid_contract")
        self.assertIsNone(result.result)
        self.assertEqual(route.call_args.kwargs["tool_choice"], "none")

    def test_contract_rejection_logs_only_the_fixed_reason_code(self):
        need_info = json.loads(matched().content)
        need_info.update(conclusion="need_info", flow=[], questions=[], cause="Private cause text.")
        reply = RouterReply(json.dumps(need_info), (), "stop", 0, 0, None, 0, None, 1)
        for replies, reasons in (([matched(), matched()], ["unproven_conclusion", "unproven_conclusion"]),
                                 ([reply, reply], ["missing_questions", "missing_questions"]),
                                 ([RouterReply("[1]", (), "stop", 0, 0, None, 0, None, 1)] * 2,
                                  ["ValueError", "ValueError"])):
            with self.subTest(reasons[0]):
                with self.assertLogs("tg_triage.code_repro_turn", "INFO") as logs:
                    result = self.turn(Mock(side_effect=replies))
                self.assertEqual(result.outcome, "invalid_contract")
                self.assertEqual([line.split("rejected: ")[1] for line in logs.output],
                                 [f"{reasons[0]} repairing=False", f"{reasons[1]} repairing=True"])
                self.assertNotIn("Private cause", "\n".join(logs.output))
                self.assertNotIn("Inventory", "\n".join(logs.output))

    def test_router_chat_without_transport_limits_keeps_the_router_budget(self):
        replies = iter([calls(("read_file", {"path": PATH})), matched()])
        seen = []

        def route(model, messages, *, tools, tool_choice, timeout, cancel):
            seen.append(json.dumps(messages))
            return next(replies)

        result = self.turn(route)
        self.assertEqual(result.outcome, "ok")
        self.assertEqual(result.counters["compactions"], 0)
        self.assertIn("x " * 200, seen[1])
        self.assertEqual(_limits(route), (MAX_REQUEST_BYTES, request_size))
        # Attributes a mock invents are not a declared budget.
        self.assertEqual(_limits(Mock()), (MAX_REQUEST_BYTES, request_size))
        self.assertEqual(_limits(Mock(max_request_bytes="big")), (MAX_REQUEST_BYTES, request_size))

    def test_a_transport_is_declared_only_by_a_budget_together_with_a_callable_measure(self):
        def measure(model, messages, schemas, choice):
            return 1

        router_default = (MAX_REQUEST_BYTES, request_size)
        self.assertEqual(_limits(SimpleNamespace(max_request_bytes=4096, measure=measure)), (4096, measure))
        # A budget alone would be checked against the router's measure, which counts other bytes.
        self.assertEqual(_limits(SimpleNamespace(max_request_bytes=4096)), router_default)
        # A measure alone has no budget to be compared with.
        self.assertEqual(_limits(SimpleNamespace(measure=measure)), router_default)
        self.assertEqual(_limits(SimpleNamespace(max_request_bytes=4096, measure="not callable")), router_default)
        for bad in (0, -5, True, 4096.0, "4096", None):
            with self.subTest(budget=bad):
                self.assertEqual(_limits(SimpleNamespace(max_request_bytes=bad, measure=measure)), router_default)

    def test_a_budget_without_a_measure_does_not_shrink_the_router_request_budget(self):
        replies = iter([calls(("read_file", {"path": PATH})), matched()])
        seen = []

        def route(model, messages, *, tools, tool_choice, timeout, cancel):
            seen.append(json.dumps(messages))
            return next(replies)

        route.max_request_bytes = 64  # would force compaction if it were honoured without its measure
        result = self.turn(route)
        self.assertEqual((result.outcome, result.counters["compactions"]), ("ok", 0))

    def test_transport_budget_and_measure_drive_compaction_instead_of_eight_mib(self):
        baseline = _Declared([calls(("read_file", {"path": PATH})), matched()], 10 ** 7)
        self.assertEqual(self.turn(baseline).outcome, "ok")
        first = baseline.measured[0]
        self.assertGreater(baseline.measured[-1], first + 1500)
        self.tools = _Tools()
        # Room for the opening request but not for the tool result added after it.
        declared = _Declared([calls(("read_file", {"path": PATH})), matched()], first + 1500)
        result = self.turn(declared)
        self.assertEqual(result.outcome, "ok")
        self.assertEqual(result.counters["compactions"], 1)
        self.assertLess(first + 1500, MAX_REQUEST_BYTES)
        self.assertIn("Verified static evidence summary", json.dumps(declared.sent[1]))
        self.assertNotIn("x " * 200, json.dumps(declared.sent[1]))
        # The request that was finally sent fits the budget as the transport itself measured it.
        self.assertLessEqual(declared.measured[-1], declared.max_request_bytes)

    def test_too_large_squeeze_uses_the_transport_measure(self):
        declared = _Declared([calls(("read_file", {"path": PATH})), RouterError("too_large"), matched()], 10 ** 7)
        result = self.turn(declared)
        self.assertEqual(result.outcome, "ok")
        self.assertEqual(result.counters["compactions"], 1)
        self.assertIn("Verified static evidence summary", json.dumps(declared.sent[2]))
        self.assertEqual(len(declared.sent), 3)

    def test_optional_transport_cancel_interrupts_waiting_headers(self):
        with local_server("headers") as (_, endpoint):
            signal = Timer(0.08, self.stop.set)
            signal.start()
            try:
                with self.assertRaises(RouterError) as caught:
                    chat(endpoint, KEY, "fixture", [], timeout=2, cancel=self.stop)
                self.assertEqual(caught.exception.kind, "cancelled")
            finally:
                signal.cancel()
                signal.join()

    def test_retry_after_is_typed_and_legacy_404_is_unchanged(self):
        response = Response({}, 429)
        response.headers = {"Retry-After": "3"}
        with self.assertRaises(RouterError) as caught:
            chat(BASE, KEY, "fixture", [], timeout=2, cancel=self.stop, opener=Opener(response))
        self.assertEqual((caught.exception.kind, caught.exception.retry_after), ("rate_limited", 3))
        for cancel, outcome in ((None, "schema"), (self.stop, "unsupported")):
            with self.assertRaises(RouterError) as caught:
                chat(BASE, KEY, "fixture", [], timeout=2, cancel=cancel, opener=Opener(Response({}, 404)))
            self.assertEqual(caught.exception.kind, outcome)
