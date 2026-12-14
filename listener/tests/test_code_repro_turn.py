"""Use synthetic case evidence and a fake router for the static turn contract."""

from dataclasses import dataclass, replace
import json
from threading import Event, Timer
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tg_triage.classifier import load_prompt
from tg_triage.code_redact import RedactError
from tg_triage.code_repro_turn import MAX_CALLS_PER_ROUND, MAX_REQUEST_BYTES, _limits, _reason, run_turn
from tg_triage.code_tools import ALLOWED_REFS, Pin, ReadLedger, ToolError
from tg_triage.evidence_format import (
    MAX_EXCERPTS, MAX_FLOW, MAX_MODULES, MAX_QUESTIONS, MAX_TEXT, RESULT_FIELDS, EvidenceContractError,
)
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
        self.search_result = dict(hits=[], cursor=None, scan_incomplete=False)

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
            data = self.search_result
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
    def test_missing_all_fields_has_a_storable_error_class(self):
        tools = _Tools()
        tools.trace = self.open()
        invalid = replace(matched(), content="{}")
        outcome = run_turn(_Case(), tools, knowledge=SimpleNamespace(guidance="", mode="pack"),
                           models=("cx/fixture",), timeout_s=1, stall_rounds=3,
                           cancel=Event(), chat=Mock(return_value=invalid))
        self.assertEqual(outcome.outcome, "invalid_contract")
        rows = self.rows("classification_model_calls", "seq")
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(row["error_class"], "invalid_contract:missing_field:12fields")
            self.assertLessEqual(len(row["error_class"]), 120)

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
        trace.close(outcome.outcome)
        self.assertIsNone(self.run_row()["effort"])

    def test_app_server_trace_receives_effort_on_success_and_failure(self):
        class AppServerChat(_Declared):
            trace_provider = "codex_app_server"
            trace_effort = "medium"

        for replies, expected in (
            ([calls(("read_file", {"path": PATH})), matched()], "ok"),
            ([RouterError("auth")], "router_failure"),
        ):
            with self.subTest(outcome=expected):
                tools = _Tools()
                tools.trace = self.open()
                outcome = run_turn(_Case(), tools, knowledge=SimpleNamespace(guidance="", mode="pack"),
                                   models=("fixture",), timeout_s=1, stall_rounds=3,
                                   cancel=Event(), chat=AppServerChat(replies, MAX_REQUEST_BYTES))
                self.assertEqual(expected, outcome.outcome)
                tools.trace.close(outcome.outcome)
                row = next(row for row in self.rows("classification_runs") if row["run_id"] == tools.trace.run_id)
                self.assertEqual(("codex_app_server", "medium"), (row["provider"], row["effort"]))


class StaticTurnTests(TestCase):
    def setUp(self):
        self.tools = _Tools()
        self.stop = Event()
        self.knowledge = SimpleNamespace(guidance="Use pinned reads.", mode="pack")

    def turn(self, route, case=None, *, stall=2):
        return run_turn(case or _Case(), self.tools, knowledge=self.knowledge,
                        models=("cx/fixture", "ag/fixture"), timeout_s=1, stall_rounds=stall,
                        cancel=self.stop, chat=route)

    def test_old_bug_reply_without_impact_is_accepted_on_first_call(self):
        self.tools.ledger._record("be", PIN, PATH, 1, 1)
        reply = matched()
        raw = json.loads(reply.content)
        del raw["impact"]
        route = Mock(return_value=replace(reply, content=json.dumps(raw)))
        outcome = self.turn(route)
        self.assertEqual(outcome.outcome, "ok")
        self.assertEqual((outcome.result.cause, outcome.result.impact), (raw["cause"], ""))
        route.assert_called_once()

    def test_prompt_asks_for_both_cause_and_impact(self):
        prompt = load_prompt("code-repro.md")
        self.assertNotIn("For a bug, include `cause`", prompt)
        self.assertIn("Always include both `cause` and `impact`", prompt)

    def test_prompt_limits_match_validator_constants(self):
        prompt = load_prompt("code-repro.md")
        for limit in (
            f"Keep all strings at most {MAX_TEXT} characters.",
            f"`modules` contains up to {MAX_MODULES} objects",
            f"`flow` and `change_points` each contain up to {MAX_FLOW} objects",
            f"`questions` contains up to {MAX_QUESTIONS} focused questions",
            f"`excerpts` contains up to {MAX_EXCERPTS} proven ranges",
        ):
            with self.subTest(limit=limit):
                self.assertIn(limit, prompt)

    def test_reason_preserves_fixed_second_validation_codes(self):
        for code in (
            "empty_summary_update", "invalid_baseline", "invalid_body", "invalid_excerpt",
            "invalid_knowledge_receipt", "invalid_location", "invalid_marker", "invalid_pin",
            "invalid_summary", "unproven_delta",
        ):
            with self.subTest(code=code):
                self.assertEqual(_reason(EvidenceContractError(code)), code)

    def test_reason_preserves_non_contract_exception_class_names(self):
        for error, expected in (
            (KeyError("private fixture"), "KeyError"),
            (TypeError("private fixture"), "TypeError"),
            (UnicodeDecodeError("utf-8", b"\xff", 0, 1, "private fixture"), "UnicodeDecodeError"),
            (RedactError("private fixture"), "RedactError"),
            (ToolError("git_failed"), "ToolError"),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(_reason(error), expected)

    def test_unlisted_contract_detail_uses_safe_fallback_for_repair_and_trace(self):
        unknown = "unlisted-private-detail"
        error = EvidenceContractError(detail=unknown, fields=("cause",))
        self.tools.trace = Mock()
        route = Mock(return_value=matched())
        with patch("tg_triage.code_repro_turn.validate_result", side_effect=error):
            outcome = self.turn(route)
        self.assertEqual(error.detail, "bad_value")
        self.assertEqual(outcome.outcome, "invalid_contract")
        note = route.call_args.args[1][-1]["content"]
        self.assertIn("bad_value: Use the required JSON shape and value types.", note)
        self.assertNotIn(unknown, note)
        self.assertEqual([call.kwargs["error_class"] for call in self.tools.trace.model_call.call_args_list],
                         ["invalid_contract:bad_value:cause"] * 2)

    def test_each_legacy_rejection_has_specific_repair_guidance(self):
        reply = matched()
        raw = json.loads(reply.content)
        not_found = replace(reply, content=json.dumps(raw | {"conclusion": "not_found", "flow": []}))
        need_info = raw | {"conclusion": "need_info", "flow": []}
        missing_questions = replace(reply, content=json.dumps(need_info))
        repaired = replace(reply, content=json.dumps(need_info | {"questions": ["When does the total repeat?"]}))
        search = calls(("search_code", {"target": "be", "query": "Inventory"}))
        for reason, replies, hint in (
            ("search_required", [not_found], "A not_found result requires a completed search_code call."),
            ("unproven_conclusion", [reply], "Cite only lines shown by the tools or host_evidence, or return need_info."),
            ("missing_questions", [missing_questions], "Include at least one question when returning need_info."),
            ("truncated", [replace(reply, finish_reason="length")], "Return a shorter JSON object within the limits below."),
            ("unexpected_tool_call", [search, search], "Tools are unavailable in this turn. Return the JSON object only."),
        ):
            with self.subTest(reason=reason):
                self.tools = _Tools()
                self.tools.trace = Mock()
                route = Mock(side_effect=[*replies, repaired])
                self.assertEqual(self.turn(route, stall=1).outcome, "ok")
                self.assertEqual(route.call_args.kwargs["tool_choice"], "none")
                self.assertEqual(self.tools.trace.model_call.call_args_list[-2].kwargs["error_class"], reason)
                self.assertIn(f"{reason}: {hint}", route.call_args.args[1][-1]["content"])

    def test_repair_note_identifies_missing_flow_without_echoing_cause(self):
        reply = matched()
        raw = json.loads(reply.content)
        del raw["flow"]
        raw["cause"] = "private-cause-sentinel"
        route = Mock(return_value=replace(reply, content=json.dumps(raw)))
        self.tools.trace = Mock()
        outcome = self.turn(route)
        self.assertEqual(outcome.outcome, "invalid_contract")
        self.assertEqual(route.call_count, 2)
        note = route.call_args.args[1][-1]["content"]
        self.assertIn("missing_field", note)
        self.assertIn("Affected fields: flow.", note)
        self.assertIn(", ".join(RESULT_FIELDS), note)
        for limit in (
            f"strings at most {MAX_TEXT} characters", f"modules at most {MAX_MODULES}",
            f"flow and change_points at most {MAX_FLOW} each",
            f"questions at most {MAX_QUESTIONS}", f"excerpts at most {MAX_EXCERPTS}",
        ):
            self.assertIn(limit, note)
        self.assertNotIn(raw["cause"], note)
        self.assertEqual([call.kwargs["error_class"] for call in self.tools.trace.model_call.call_args_list],
                         ["invalid_contract:missing_field:flow"] * 2)

    def test_unknown_key_is_absent_from_repair_note_trace_and_logs(self):
        reply = matched()
        key = "invented-field-sentinel"
        raw = json.loads(reply.content) | {key: True}
        self.tools.trace = Mock()
        route = Mock(return_value=replace(reply, content=json.dumps(raw)))
        with self.assertLogs("tg_triage.code_repro_turn", "INFO") as logs:
            outcome = self.turn(route)
        self.assertEqual(outcome.outcome, "invalid_contract")
        note = route.call_args.args[1][-1]["content"]
        self.assertIn("unknown_field", note)
        self.assertNotIn(key, note)
        self.assertNotIn(key, "\n".join(logs.output))
        for call in self.tools.trace.model_call.call_args_list:
            self.assertEqual(call.kwargs["error_class"], "invalid_contract:unknown_field:")
            self.assertIsNone(call.kwargs["reply"])

    def test_not_found_requires_a_complete_search_from_seed_or_model(self):
        reply = matched()
        raw = json.loads(reply.content) | {"conclusion": "not_found", "flow": [], "cause": ""}
        not_found = replace(reply, content=json.dumps(raw))
        cases = (
            (None, False, "search_required"),
            (dict(cursor="a" * 32, scan_incomplete=False), False, "search_incomplete"),
            (dict(cursor=None, scan_incomplete=True), True, "search_incomplete"),
            (dict(cursor=None, scan_incomplete=False), True, None),
            (dict(cursor=None, scan_incomplete=False), False, None),
        )
        for search, seeded, reason in cases:
            with self.subTest(search=search, seeded=seeded):
                self.tools = _Tools()
                self.tools.trace = Mock()
                replies = []
                if search is not None:
                    self.tools.search_result.update(search)
                    if seeded:
                        envelope = dict(tool="search_code", ok=True, untrusted_data=self.tools.search_result)
                        self.tools.seed = SimpleNamespace(host_evidence={}, signatures=(),
                                                          replay=(("search_code", envelope),))
                    else:
                        replies.append(calls(("search_code", {"target": "be", "query": "Inventory"})))
                route = Mock(side_effect=[*replies, not_found, not_found])
                outcome = self.turn(route)
                self.assertEqual(outcome.outcome, "invalid_contract" if reason else "ok")
                expected = "invalid_contract:search_incomplete:conclusion" if reason == "search_incomplete" else reason
                self.assertEqual(self.tools.trace.model_call.call_args.kwargs["error_class"], expected)
                if reason == "search_incomplete":
                    note = route.call_args.args[1][-1]["content"]
                    for text in ("search_incomplete", "need_info with a focused question",
                                 "return matched if lines already shown"):
                        self.assertIn(text, note)
                    self.assertNotIn("cursor", note)

    def test_task_repairs_incomplete_search_to_located(self):
        reply = matched()
        raw = json.loads(reply.content)
        incomplete = replace(reply, content=json.dumps(raw | {"conclusion": "not_found", "flow": [], "cause": ""}))
        located = replace(reply, content=json.dumps(raw | {
            "conclusion": "located", "flow": [], "cause": "", "change_points": raw["flow"],
            "impact": "Update the inventory total.",
        }))
        self.tools.search_result["cursor"] = "a" * 32
        self.tools.trace = Mock()
        route = Mock(side_effect=[
            calls(("search_code", {"target": "be", "query": "Inventory"}), ("read_file", {"path": PATH})),
            incomplete,
            located,
        ])

        outcome = self.turn(route, _Case(kind="task"))

        self.assertEqual(outcome.outcome, "ok")
        self.assertEqual(outcome.result.conclusion, "located")
        rejected = self.tools.trace.model_call.call_args_list[1]
        self.assertEqual(rejected.kwargs["error_class"], "invalid_contract:search_incomplete:conclusion")
        note = route.call_args.args[1][-1]["content"]
        self.assertIn("return located if lines already shown", note)
        self.assertNotIn("return matched", note)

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
        note = route.call_args.args[1][-1]["content"]
        self.assertIn("not_found only after a search covered its whole scope", note)
        self.assertIn("cursor is null and scan_incomplete is false", note)
        self.assertIn("return need_info with a focused question instead of not_found", note)

    def test_commands_past_the_round_limit_report_limit_reached_even_if_invalid(self):
        batch = calls(*[("read_file", {"path": PATH, "from": line})
                        for line in range(1, MAX_CALLS_PER_ROUND + 1)])
        for name, args in (("unknown_tool", "{}"), ("read_file", "{"), ("read_file", "[]")):
            with self.subTest(name=name, args=args):
                self.tools = _Tools()
                extra = ToolCall(str(MAX_CALLS_PER_ROUND + 1), name, args)
                route = Mock(side_effect=[replace(batch, tool_calls=(*batch.tool_calls, extra)), matched()])
                self.assertEqual(self.turn(route).outcome, "ok")
                self.assertEqual(len(self.tools.calls), MAX_CALLS_PER_ROUND)
                last_message = route.call_args.args[1][-1]
                self.assertEqual(last_message["tool_call_id"], extra.id)
                self.assertEqual(json.loads(last_message["content"])["error"], "limit_reached")

    def test_safety_check_still_rejects_supported_calls_past_the_round_limit(self):
        batch = calls(*[("read_file", {"path": PATH, "from": line})
                        for line in range(1, MAX_CALLS_PER_ROUND + 1)],
                      ("search_code", {"target": "be", "query": "exploit instructions"}))
        route = Mock(return_value=batch)
        self.assertEqual(self.turn(route).outcome, "safety_denied")
        self.assertEqual(len(self.tools.calls), MAX_CALLS_PER_ROUND)
        route.assert_called_once()

    def test_invalid_call_ids_reject_the_whole_turn_even_past_the_round_limit(self):
        batch = calls(*[("read_file", {"path": PATH, "from": line})
                        for line in range(1, MAX_CALLS_PER_ROUND + 1)])
        self.tools.ledger._record("be", PIN, PATH, 1, 1)
        for invalid_id in (batch.tool_calls[0].id, "bad id"):
            with self.subTest(invalid_id=invalid_id):
                self.tools.trace = Mock()
                extra = ToolCall(invalid_id, "read_file", "{}")
                route = Mock(side_effect=[replace(batch, tool_calls=(*batch.tool_calls, extra)), matched()])
                self.assertEqual(self.turn(route).outcome, "ok")
                self.assertEqual(self.tools.calls, [])
                self.assertEqual(self.tools.trace.model_call.call_args_list[0].kwargs["error_class"],
                                 "invalid_call_ids")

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

    def test_retry_after_is_typed_and_a_404_is_unsupported_with_or_without_cancel(self):
        response = Response({}, 429)
        response.headers = {"Retry-After": "3"}
        with self.assertRaises(RouterError) as caught:
            chat(BASE, KEY, "fixture", [], timeout=2, cancel=self.stop, opener=Opener(response))
        self.assertEqual((caught.exception.kind, caught.exception.retry_after), ("rate_limited", 3))
        for cancel, outcome in ((None, "unsupported"), (self.stop, "unsupported")):
            with self.assertRaises(RouterError) as caught:
                chat(BASE, KEY, "fixture", [], timeout=2, cancel=cancel, opener=Opener(Response({}, 404)))
            self.assertEqual(caught.exception.kind, outcome)
