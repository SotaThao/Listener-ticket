"""Client and ledger boundary for the offline Webapp socket."""
import base64
import copy
import unittest
from unittest.mock import patch

from tg_triage import gd2_transport as wire, runtime_scenarios as web
from tg_triage.gd2_webapp import PROTOCOL, WebappGateway, validate_webapp
from tests.test_gd2_transport import binding as pos_binding


def binding(key="T01-01", transport="router"):
    s = web._descriptor(key, "5"*64, transport)
    return dict(pos_binding(), input_sha=web.FE, scenario=s, stage=s["module_id"])


def answer(request, producer="d"*32):
    b, op = request["binding"], request["op"]
    stamp = web.digest(b)
    if op == "read":
        raw = dict(binding_sha=stamp, name=request["name"], bytes=base64.b64encode(b"fixture").decode())
    elif op == "stopped":
        raw = {"stopped": request["name"]}
    else:
        raw = dict(host="gw-01", run=producer, binding_sha=stamp, mode="rehearse", publication=False)
        if op == "capture":
            raw.update(uid=966, result="STAGED")
        else:
            raw.update(uid=967, hold="UNKNOWN", action=op, invocation="e"*32)
    return dict(binding=b, op=op, protocol=PROTOCOL, producer=producer, payload=raw)


class WebSocketTests(unittest.TestCase):
    def setUp(self):
        self.gateway = WebappGateway("/fixture-only")
        self.b = binding()

    def test_explicit_protocol_and_webapp_templates(self):
        for key in web.TEMPLATES:
            for t in ("app_server", "router"):
                b = binding(key, t)
                self.assertEqual(validate_webapp(b), b)
                with self.assertRaises(ValueError):
                    wire.validate_binding(b)
        with self.assertRaises(ValueError):
            validate_webapp(pos_binding())

    def test_bad_scope_never_reaches_supervisor(self):
        variants = [dict(self.b, **edit) for edit in (
            {"mode": "live"}, {"attempt": True}, {"stage": "pos-services-catalog"},
            {"input_sha": "1"*40}, {"scenario": None}, {"scenario": {"hold": "SOURCE_MISMATCH"}},
            {"path": "unexpected"}, {"capture_id": "x"*32}, {"token": 7}, {"worker_epoch": "x\n"})]
        for k in self.b["scenario"]:
            variants.append(dict(self.b, scenario=dict(self.b["scenario"], **{k: "tampered"})))
        with patch.object(self.gateway, "_rpc") as send:
            for candidate in variants:
                with self.assertRaises(ValueError):
                    self.gateway("capture", candidate)
            for op, name in (("read", "other"), ("live", None), ("verify", "file"), ("stopped", "render")):
                with self.assertRaises(ValueError):
                    self.gateway._exchange(op, self.b, name)
            send.assert_not_called()

    def test_operations_keep_native_producer_but_expose_ledger_id(self):
        with patch.object(self.gateway, "_rpc", side_effect=answer) as rpc:
            for op in ("capture", "ingest", "verify"):
                r = self.gateway(op, self.b)
                self.assertEqual(r["binding"], self.b)
                self.assertEqual(r["capture" if op == "capture" else "receipt"]["run"], self.b["capture_id"])
                self.assertEqual(rpc.call_args.args[0], dict(binding=self.b, op=op, name=None, protocol=PROTOCOL))
            self.assertEqual(self.gateway.read(self.b, wire.NAMES[0]), (self.b, b"fixture"))

    def test_reply_cannot_rebind_or_downgrade(self):
        for edit in (dict(protocol="pos"), dict(producer="x"), dict(op="verify"),
                     dict(producer=self.b["capture_id"]), dict(extra=True),
                     dict(binding=dict(self.b, worker_epoch="old")), dict(binding=binding("T01-02"))):
            with patch.object(self.gateway, "_rpc", side_effect=lambda q: dict(answer(q), **edit)):
                with self.assertRaises(wire.OperationUncertain):
                    self.gateway("capture", self.b)

    def test_reject_changed_actor_role_or_success_marker(self):
        cases = [(op, changes) for op in ("capture", "verify") for changes in (
            {"uid": 966.0}, {"mode": "live"}, {"host": "other"}, {"publication": 0},
            {"binding_sha": "1"*64}, {"run": "1"*32})]
        cases += [("capture", {"uid": 967}), ("capture", {"case": "ten"}), ("verify", {"hold": "ok"}),
                  ("verify", {"invocation": "d"*32}), ("verify", {"action": "ingest"})]
        for op, changes in cases:
            def invalid(req):
                x = answer(req)
                x["payload"].update(changes)
                return x
            with patch.object(self.gateway, "_rpc", side_effect=invalid):
                with self.assertRaises(wire.OperationUncertain):
                    self.gateway(op, self.b)

    def test_native_id_cannot_change_or_cross_tickets(self):
        with patch.object(self.gateway, "_rpc", side_effect=answer):
            self.gateway("capture", self.b)
            for b in [dict(self.b, capture_id="3"*32), dict(self.b, worker_epoch="other")]:
                with self.assertRaises(wire.OperationUncertain):
                    self.gateway("capture", b)
        with patch.object(self.gateway, "_rpc", side_effect=lambda req: answer(req, "f"*32)):
            with self.assertRaises(wire.OperationUncertain):
                self.gateway("ingest", self.b)

    def test_readback_name_base64_and_stamp(self):
        for edit in ({"name": wire.NAMES[1]}, {"bytes": "!!!!"}, {"bytes": ""}, {"binding_sha": "0"*64}):
            def invalid(req):
                x = answer(req)
                x["payload"].update(edit)
                return x
            with patch.object(self.gateway, "_rpc", side_effect=invalid):
                with self.assertRaises(wire.OperationUncertain):
                    self.gateway.read(self.b, wire.NAMES[0])

    def test_disconnect_after_recovery_cannot_trigger_a_second_capture(self):
        with patch.object(self.gateway, "_rpc", side_effect=answer):
            self.assertTrue(self.gateway.stopped("ingest", self.b, 1))
        with patch.object(self.gateway, "_rpc", side_effect=ConnectionRefusedError):
            for op in ("ingest", "verify"):
                with self.assertRaises(wire.OperationUncertain):
                    self.gateway(op, self.b)
        with patch.object(self.gateway, "_rpc", side_effect=answer):
            self.gateway("verify", self.b)
            self.assertIsNone(self.gateway._handoff)

    def test_explicit_denial_and_unconfirmed_outcome_are_distinct(self):
        with patch.object(self.gateway, "_rpc", return_value={"error": "DENIED"}):
            with self.assertRaises(ValueError):
                self.gateway("capture", self.b)
        with patch.object(self.gateway, "_rpc", return_value={"error": "other"}):
            with self.assertRaises(wire.OperationUncertain):
                self.gateway("capture", self.b)

    def test_reply_is_compared_to_the_original_snapshot(self):
        before = copy.deepcopy(self.b)

        def swap(req):
            out = answer(copy.deepcopy(req))
            self.b["scenario"]["actor"] = "other"
            return out

        with patch.object(self.gateway, "_rpc", side_effect=swap):
            self.assertEqual(self.gateway("capture", self.b)["binding"], before)
