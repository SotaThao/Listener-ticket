"""Wire-level checks for the isolated D2 rehearsal."""
from pathlib import Path
import socket
import struct
from time import monotonic
import unittest
from unittest.mock import patch

from tg_triage import gd2_transport as wire, runtime_evidence as runtime


def binding():
    return dict(job_id="ticket-1", run_id="v1-1", worker_epoch="epoch",
                runtime_id="a"*32, capture_id="b"*32, input_sha="1"*40, source_sha="2"*64,
                token="c"*32, mode="rehearse", stage="pos-services-catalog", attempt=1)


@unittest.skipUnless(hasattr(socket, "SO_PEERCRED"), "Linux local peer credentials")
class TransportTests(unittest.TestCase):
    def setUp(self):
        self.client = wire.Gateway(Path("/run/test.sock"))
        self.a, self.b = socket.socketpair()
        self.addCleanup(self.b.close)
        self.addCleanup(self.a.close)

    def test_exact_framing_and_schema(self):
        obj = dict(op="capture", name=None, binding=binding())
        wire.send_frame(self.a, obj, wire.REQUEST, deadline=monotonic()+1)
        self.assertEqual(obj, wire.read_frame(self.b, wire.REQUEST, deadline=monotonic()+1))
        with self.assertRaises(TimeoutError):
            wire.read_frame(self.b, 10, deadline=monotonic()-1)

    def test_duplicate_keys_nonfinite_truncated_and_oversized(self):
        for body in (b'{"n":0,"n":1}', b'{"n":NaN}', b'{"n":1e999}', b'[]', b'{}{}'):
            self.a.sendall(struct.pack("!I", len(body))+body)
            with self.assertRaises(ValueError):
                wire.read_frame(self.b, wire.REQUEST, deadline=monotonic()+1)
        self.a.sendall(struct.pack("!I", wire.REQUEST+1))
        with self.assertRaises(ValueError):
            wire.read_frame(self.b, wire.REQUEST, deadline=monotonic()+1)
        self.a.sendall(b"\x00\x00\x00\x04{}")
        self.a.close()
        with self.assertRaises(OSError):
            wire.read_frame(self.b, wire.REQUEST, deadline=monotonic()+1)

    def test_no_live_mode_lookalikes_paths_or_raw_operations(self):
        for bad in (dict(attempt=True), dict(mode="live"), dict(capture_id="../"),
                    dict(extra=True), dict(worker_epoch=42), dict(source_sha="a"*40),
                    dict(stage="unknown"), dict(token="A"*32)):
            with self.assertRaises(ValueError):
                wire.validate_binding(dict(binding(), **bad))
        for op in ("read", "shell", "live", "render"):
            with self.assertRaises(ValueError):
                self.client(op, binding())
        with self.assertRaises(ValueError):
            self.client.read(binding(), "../01-before.png")

    def test_cannot_send_to_untrusted_socket(self):
        with patch.object(wire.socket, "socket"), patch.object(wire, "peer", return_value=(4,994,0)), \
                patch.object(wire, "send_frame") as send:
            with self.assertRaises(ValueError):
                self.client("capture", binding())
            with patch.object(wire, "peer", return_value=(0, 0, 0)), \
                    patch.object(wire.os, "getpid", return_value=3):
                with self.assertRaises(ValueError):
                    self.client("capture", binding())
            send.assert_not_called()

    def test_producer_must_match_native_id_before_translation(self):
        raw = dict(uid=966, host="gw-01", case="ten", mode="rehearse", result="STAGED",
                   publication=False, run="e"*32)
        reply = dict(op="capture", binding=binding(), producer=raw["run"], payload=raw)
        with patch.object(wire.socket, "socket"), patch.object(wire, "peer", return_value=(4,0,0)), \
                patch.object(wire, "read_frame", return_value=reply):
            result = self.client("capture", binding())
            self.assertEqual(binding()["capture_id"], result["capture"]["run"])
            self.assertEqual("e"*32, raw["run"])
            reply["producer"] = "d"*32
            with self.assertRaises(ValueError):
                self.client("capture", binding())
            reply["producer"] = raw["run"]
            reply["binding"]["job_id"] = "other"
            with self.assertRaises(ValueError):
                self.client("capture", binding())

    def test_uncertain_response_cannot_free_the_slot(self):
        row = dict(binding(), stage="staged", scenario="pos-services-catalog")
        with patch.object(runtime, "_claim", return_value=row), patch.object(runtime, "_advance") as advance, \
                patch.object(wire.socket, "socket"), patch.object(wire, "peer", return_value=(4,0,0)), \
                patch.object(wire, "read_frame", side_effect=ConnectionError):
            with self.assertRaises(wire.OperationUncertain):
                runtime.step(None, self.client)
            advance.assert_not_called()

    def _grant_ingest(self, b, allowed=True):
        response = dict(op="stopped", binding=b.copy(), producer="e"*32,
                        payload={"stopped": "ingest" if allowed else "verify"})
        with patch.object(wire.socket, "socket"), patch.object(wire, "peer", return_value=(4,0,0)), \
                patch.object(wire, "read_frame", return_value=response):
            self.assertIs(self.client.stopped("ingest", b, 1), allowed)

    def test_handoff_disconnect_before_replay_and_verification_keeps_slot(self):
        b = binding()
        self._grant_ingest(b)
        for op, stage in (("ingest", "staged"), ("verify", "stored")):
            for failure in (ConnectionRefusedError, FileNotFoundError, TimeoutError):
                with self.subTest(op=op, failure=failure), \
                        patch.object(runtime, "_claim", return_value=dict(b, stage=stage, scenario=b["stage"])), \
                        patch.object(runtime, "_advance", return_value=(True, None)) as advance, \
                        patch.object(wire.socket, "socket") as sock:
                    sock.return_value.__enter__.return_value.connect.side_effect = failure
                    with self.assertRaises(wire.OperationUncertain) as caught:
                        runtime.step(None, self.client)
                    self.assertIsInstance(caught.exception.__cause__, failure)
                    advance.assert_not_called()
            if op == "ingest":
                report = self._store_reply(b, op)
                self.assertEqual(report["receipt"]["action"], "ingest")

    def _store_reply(self, b, op):
        raw = dict(uid=967, host="gw-01", mode="rehearse", action=op,
                   invocation="f"*32, publication=False, run="e"*32)
        response = dict(op=op, binding=b.copy(), producer=raw["run"], payload=raw)
        with patch.object(wire.socket, "socket"), patch.object(wire, "peer", return_value=(4,0,0)), \
                patch.object(wire, "read_frame", return_value=response):
            return self.client(op, b)

    def test_handoff_guard_is_scoped_to_the_accepted_ingest_and_binding(self):
        def refused(b):
            with patch.object(wire.socket, "socket") as sock:
                sock.return_value.__enter__.return_value.connect.side_effect = ConnectionRefusedError
                with self.assertRaises(ConnectionRefusedError):
                    self.client("ingest", b)

        b = binding()
        refused(b)
        self._grant_ingest(b, allowed=False)
        refused(b)
        self._grant_ingest(b)
        refused(dict(b, job_id=b["job_id"]+"-other"))
        self._store_reply(b, "ingest")
        self._store_reply(b, "verify")
        refused(b)
