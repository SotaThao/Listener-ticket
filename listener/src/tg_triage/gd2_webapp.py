"""Versioned socket for a host-approved Webapp rehearsal. POS has a separate protocol."""
from __future__ import annotations

import base64
import copy
import json

from . import runtime_scenarios as web
from .gd2_transport import FIELDS, NAMES, OPS, Gateway, OperationUncertain, _check, _hex, _validate_identity

PROTOCOL = "gd2-webapp-rehearsal/1"


def validate_webapp(binding):
    _check(type(binding) is dict and set(binding) == FIELDS | {"scenario"})
    _validate_identity(binding)
    try:
        record = json.dumps(binding["scenario"], sort_keys=True, ensure_ascii=False,
                            separators=(",", ":"), allow_nan=False)
        scenario = web.decode(record)
        _check("hold" not in scenario and binding["stage"] == scenario["module_id"])
        _check(binding["input_sha"] == scenario["fe_sha"])
    except (TypeError, KeyError, RecursionError, UnicodeError) as exc:
        raise ValueError("invalid Webapp scenario") from exc
    return binding


class WebappGateway(Gateway):
    """A rehearsal-only peer. Keep the native producer stable across every operation."""

    def __init__(self, path):
        super().__init__(path)
        self._producers = {}

    def _exchange(self, op, binding, name=None):
        _check((op in OPS and name is None) or (op == "read" and name in NAMES)
               or (op == "stopped" and name in OPS))
        b = copy.deepcopy(validate_webapp(binding))
        request = dict(protocol=PROTOCOL, op=op, binding=b, name=name)
        reply = self._rpc(request)
        if reply == {"error": "DENIED"}:
            raise ValueError("Webapp gateway denied the request")
        try:
            return self._response(request, reply)
        except (KeyError, TypeError, ValueError, RecursionError, UnicodeError) as exc:
            # A malformed response cannot prove the peer has finished its work.
            raise OperationUncertain("invalid Webapp response") from exc

    def _response(self, request, reply):
        op, b, name = request["op"], request["binding"], request["name"]
        _check(type(reply) is dict and set(reply) == {"protocol", "op", "binding", "producer", "payload"})
        _check(reply["protocol"] == PROTOCOL and reply["op"] == op)
        _check(validate_webapp(reply["binding"]) == b)
        producer, raw = reply["producer"], reply["payload"]
        _check(_hex(producer, 32) and producer not in (b["capture_id"], b["runtime_id"], b["token"]))
        stamp = web.digest(b)
        _check(self._producers.get(b["capture_id"], (stamp, producer)) == (stamp, producer))
        _check(all(p != producer or k == b["capture_id"] for k, (_, p) in self._producers.items()))
        if op == "read":
            _check(type(raw) is dict and set(raw) == {"name", "binding_sha", "bytes"})
            _check(raw["name"] == name and raw["binding_sha"] == stamp and type(raw["bytes"]) is str)
            data = base64.b64decode(raw["bytes"], validate=True)
            _check(0 < len(data) < 240000 and base64.b64encode(data).decode("ascii") == raw["bytes"])
            result = (b, data)
        elif op == "stopped":
            _check(raw == {"stopped": name})
            if name == "ingest":
                self._handoff = b
            result = True
        else:
            _check(type(raw) is dict and raw["run"] == producer and raw["binding_sha"] == stamp)
            _check(raw["mode"] == "rehearse" and type(raw["uid"]) is int and raw["host"] == "gw-01")
            _check(raw["publication"] is False)
            if op == "capture":
                _check(raw["uid"] == 966 and raw["result"] == "STAGED" and "case" not in raw)
            else:
                _check(raw["uid"] == 967 and raw["action"] == op and raw["hold"] == "UNKNOWN")
                _check(_hex(raw["invocation"], 32) and raw["invocation"] not in (producer, b["capture_id"]))
            # The supervisor bound this systemd invocation before releasing the browser.
            result = b, dict(raw, run=b["capture_id"])
        self._producers[b["capture_id"]] = stamp, producer
        return result
