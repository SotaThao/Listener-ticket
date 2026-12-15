"""Listener client for one local, supervised, rehearsal-only D2 endpoint."""
import base64
import json
import math
import os
import re
import socket
import struct
import time

REQUEST, RESPONSE = 8192, 360000
OPS = ("capture", "ingest", "verify")
NAMES = ("01-before.png", "02-after.png")
IDS = ("job_id", "run_id", "worker_epoch")
HEX = {"input_sha": 40, "source_sha": 64, "runtime_id": 32, "capture_id": 32, "token": 32}
FIELDS = {*IDS, *HEX, "mode", "stage", "attempt"}


class OperationUncertain(OSError):
    """The original operation may still be running. Keep the SQLite slot."""


def _check(ok):
    if not ok:
        raise ValueError("invalid D2 gateway protocol")


def _hex(value, size):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{%d}" % size, value)


def validate_binding(binding):
    _check(type(binding) is dict and set(binding) == FIELDS)
    _validate_identity(binding)
    _check(binding["stage"] == "pos-services-catalog")
    return binding


def _validate_identity(binding):
    for key in IDS:
        value = binding[key]
        _check(type(value) is str and 0 < len(value) <= 256 and value.isprintable())
    _check(type(binding["attempt"]) is int and binding["attempt"] == 1)
    _check(binding["mode"] == "rehearse")
    for key, size in HEX.items():
        _check(_hex(binding[key], size))
    return binding


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        _check(key not in result)
        result[key] = value
    return result


def _number(value):
    number = float(value)
    _check(math.isfinite(number))
    return number


def _budget(sock, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("D2 gateway deadline")
    sock.settimeout(remaining)


def send_frame(sock, obj, limit, *, deadline):
    _check(type(obj) is dict)
    data = json.dumps(obj, separators=(",", ":"), allow_nan=False).encode()
    _check(0 < len(data) <= limit)
    _budget(sock, deadline)
    sock.sendall(struct.pack("!I", len(data)) + data)


def read_frame(sock, limit, *, deadline):
    def exact(n):
        data = bytearray()
        while len(data) < n:
            _budget(sock, deadline)
            chunk = sock.recv(n - len(data))
            if not chunk:
                raise OSError("incomplete D2 gateway frame")
            data.extend(chunk)
        return bytes(data)

    size, = struct.unpack("!I", exact(4))
    _check(0 < size <= limit)
    try:
        obj = json.loads(exact(size).decode("utf-8"), object_pairs_hook=_pairs,
                         parse_float=_number, parse_constant=_number)
    except RecursionError as exc:
        raise ValueError("gateway JSON too deep") from exc
    _check(type(obj) is dict)
    return obj


def peer(sock):
    data = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return struct.unpack("3i", data)


class Gateway:
    """One instance per Listener worker. Only the supervisor can authorize a retry."""

    def __init__(self, path):
        self.path = os.fspath(path)
        self._handoff = None
        _check(os.path.isabs(self.path))

    def _rpc(self, request):
        deadline = time.monotonic() + (125 if request["op"] == "capture" else 50)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            _budget(sock, deadline)
            sock.connect(self.path)
            pid, uid, _ = peer(sock)
            # When Listener is PID 1 in a child namespace, Linux maps
            # the parent supervisor PID to zero. The UID must still be root.
            _check(uid == 0 and (pid > 0 or (pid == 0 and os.getpid() == 1)))
            try:
                send_frame(sock, request, REQUEST, deadline=deadline)
                reply = read_frame(sock, RESPONSE, deadline=deadline)
            except (OSError, ValueError) as exc:
                raise OperationUncertain("gateway did not confirm completion") from exc
        return reply

    def _exchange(self, op, binding, name=None):
        _check((op in OPS and name is None) or (op == "read" and name in NAMES)
               or (op == "stopped" and name in OPS))
        b = validate_binding(binding).copy()
        request = {"op": op, "binding": b, "name": name}
        reply = self._rpc(request)
        if reply == {"error": "DENIED"}:
            raise ValueError("D2 gateway denied this request")
        _check(set(reply) == {"op", "binding", "producer", "payload"})
        _check(reply["op"] == op and validate_binding(reply["binding"]) == b)
        producer, raw = reply["producer"], reply["payload"]
        _check(_hex(producer, 32))
        if op == "stopped":
            granted = raw == {"stopped": name}
            if granted and name == "ingest":
                self._handoff = b
            return granted
        if op == "read":
            _check(type(raw) is str)
            data = base64.b64decode(raw, validate=True)
            _check(0 < len(data) < 240000 and base64.b64encode(data).decode("ascii") == raw)
            return b, data
        _check(type(raw) is dict and raw.get("run") == producer)
        _check(raw.get("mode") == "rehearse" and type(raw.get("uid")) is int)
        _check(raw.get("host") == "gw-01" and raw.get("publication") is False)
        if op == "capture":
            _check(raw["uid"] == 966 and raw.get("result") == "STAGED" and raw.get("case") == "ten")
        else:
            _check(raw["uid"] == 967 and raw.get("action") == op and raw.get("invocation") != producer)
        # D2 stores by systemd invocation. The root supervisor owns the durable
        # one-to-one mapping, sealed before launch. Adapt a copy for the v1 ledger.
        return b, dict(raw, run=b["capture_id"], producer=producer)

    def __call__(self, op, binding):
        _check(op in OPS)
        try:
            bound, report = self._exchange(op, binding)
        except OperationUncertain:
            raise
        except OSError as exc:
            # A stopped proof for an interrupted ingest is single-use. If
            # the supervisor disappears between connections, keep this job
            # held through verification, even if no request could be sent.
            if op in ("ingest", "verify") and self._handoff == binding:
                raise OperationUncertain("lost the recovery supervisor") from exc
            raise
        if op == "verify" and bound == self._handoff:
            self._handoff = None
        return {"binding": bound, "capture": report if op == "capture" else None,
                "receipt": None if op == "capture" else report}

    def stopped(self, op, binding, tries):
        """Call only during exclusive recovery after the earlier Listener exited."""
        _check(type(tries) is int and 1 <= tries <= 3 and op in OPS)
        return self._exchange("stopped", binding, op)

    def read(self, binding, name):
        return self._exchange("read", binding, name)
