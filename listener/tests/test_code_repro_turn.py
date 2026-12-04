"""Use synthetic case evidence and a fake router for the static turn contract."""

from dataclasses import dataclass
import json
from threading import Event, Timer
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tg_triage.code_repro_turn import run_turn
from tg_triage.code_tools import ALLOWED_REFS, Pin, ReadLedger
from tg_triage.router_transport import RouterError, RouterReply, ToolCall, chat
from tests.test_router_transport import BASE, KEY, Opener, Response, local_server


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
