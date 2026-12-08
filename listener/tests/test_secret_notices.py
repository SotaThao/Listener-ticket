"""X2 — notices survive bot downtime, and ambiguous sends are never replayed."""

import asyncio
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from tg_triage import secret_ipc, secrets_store
from tg_triage import secret_notices as notices

SENTINEL = "do-not-echo-notice-SENTINEL"


def event(*, name="gh-token", outcome="saved_next_start"):
    return {"event_id": str(uuid4()), "ts": datetime.now(timezone.utc).isoformat(),
            "name": name, "actor": "admin-ui.0123456789ab", "outcome": outcome}


class Fixture:
    def init_outbox(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.outbox = self.root / "outbox"
        self.outbox.mkdir(mode=0o750)
        self.outbox.chmod(0o750)
        self.receipts = self.root / notices.RECEIPT_NAME
        self.audit = self.root / "secrets-audit.log"
        self.cursor = self.root / "cursor.json"
        if os.name == "posix":
            self.enterContext(patch.object(notices, "_ROOT", os.geteuid()))
            self.enterContext(patch.object(notices, "_tglistener_gid", return_value=os.getegid()))

    def audit_rows(self, *rows, tail=b""):
        self.audit.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in rows) + tail)
        self.audit.chmod(0o600)

    def states(self):
        with closing(sqlite3.connect(self.receipts)) as db:
            return db.execute("SELECT state, message_id FROM notice_receipts ORDER BY event_id").fetchall()


class OutboxTests(Fixture, unittest.TestCase):
    def setUp(self):
        self.init_outbox()

    def test_x2_safe_notice_copy_covers_every_terminal_outcome(self):
        self.assertEqual(set(notices.OUTCOME_LABELS), secret_ipc.OUTCOMES)

    def test_saved_codex_account_applies_at_the_next_app_server_connection(self):
        self.assertIn("áp dụng ở kết nối App Server kế tiếp", notices._text(event(name="codex-auth")))
        self.assertIn("hiệu lực ở lần khởi động tới", notices._text(event()))

    def test_model_choice_survives_audit_reconciliation_for_that_key_only(self):
        model = "gpt-6.2-astra"
        picked = {**event(name="codex-model"), "model": model, "effort": "high"}
        legacy = {**event(name="codex-model"), "model": model}
        invalid_effort = {**event(name="codex-model"), "model": model, "effort": SENTINEL}
        invalid_model = {**event(name="codex-model"), "model": "bad/path", "effort": "high"}
        other = {**event(), "model": SENTINEL, "effort": "high"}
        self.audit_rows(picked, legacy, invalid_effort, invalid_model, other)
        notices.reconcile(self.audit, self.cursor, self.outbox)
        cases = ((picked, model, "high", f"({model} · high)"), (legacy, model, None, f"({model})"),
                 (invalid_effort, model, None, f"({model})"), (invalid_model, None, None, None),
                 (other, None, None, None))
        for original, expected_model, expected_effort, label in cases:
            path = self.outbox / (original["event_id"] + ".json")
            published = notices._read_event(path, notices._tglistener_gid() if os.name == "posix" else None)
            self.assertEqual((published.get("model"), published.get("effort")), (expected_model, expected_effort))
            self.assertNotIn(SENTINEL, notices._text(published))
            self.assertNotIn("bad/path", notices._text(published))
            if label:
                self.assertIn(label, notices._text(published))

    def test_x2_reconcile_legacy_and_durable_event_after_publication_fault(self):
        queued = event(name="admin-password")
        self.audit_rows({"name": "gh-token", "length": 9}, {
            **queued, "value": SENTINEL, "confirm_password": SENTINEL,
            "error_type": SENTINEL, "restart_result": SENTINEL,
        }, tail=b'{"event_id":')
        with patch.object(notices, "_atomic", side_effect=OSError(SENTINEL)):
            with self.assertRaises(OSError):
                notices.reconcile(self.audit, self.cursor, self.outbox)
        self.assertFalse(self.cursor.exists())
        notices.reconcile(self.audit, self.cursor, self.outbox)
        cursor = json.loads(self.cursor.read_text(encoding="ascii"))
        self.assertEqual(cursor["offset"], self.audit.stat().st_size - len(b'{"event_id":'))
        files = list(self.outbox.iterdir())
        self.assertEqual([path.name for path in files], [queued["event_id"] + ".json"])
        payload = files[0].read_text(encoding="ascii")
        self.assertNotIn(SENTINEL, payload)
        self.assertEqual(set(json.loads(payload)), {"v", *queued})
        notices.reconcile(self.audit, self.cursor, self.outbox)
        self.assertEqual(list(self.outbox.iterdir()), files)

    def test_x2_rewinds_replaced_audit_without_republishing_an_event(self):
        queued, fresh = event(), event()
        self.audit_rows(queued)
        notices.reconcile(self.audit, self.cursor, self.outbox)
        before = json.loads(self.cursor.read_text(encoding="ascii"))
        self.audit.rename(self.audit.with_suffix(".older"))
        self.audit_rows(fresh, queued)
        with patch.object(notices, "_atomic", wraps=notices._atomic) as atomic:
            notices.reconcile(self.audit, self.cursor, self.outbox)
        after = json.loads(self.cursor.read_text(encoding="ascii"))
        self.assertNotEqual((after["dev"], after["ino"]), (before["dev"], before["ino"]))
        self.assertEqual(after["offset"], self.audit.stat().st_size)
        self.assertEqual(after["pruned"], before["pruned"])
        fresh_file = self.outbox / (fresh["event_id"] + ".json")
        self.assertEqual([call.args[0] for call in atomic.call_args_list], [fresh_file, self.cursor])
        self.assertEqual(set(self.outbox.iterdir()), {fresh_file, self.outbox / (queued["event_id"] + ".json")})

    def test_x2_rewinds_truncated_audit_on_same_inode(self):
        queued, fresh = event(), event()
        self.audit_rows(queued, {"legacy": "x" * 400})
        notices.reconcile(self.audit, self.cursor, self.outbox)
        before = json.loads(self.cursor.read_text(encoding="ascii"))
        self.audit_rows(fresh, queued)
        self.assertLess(self.audit.stat().st_size, before["offset"])
        with patch.object(notices, "_atomic", wraps=notices._atomic) as atomic:
            notices.reconcile(self.audit, self.cursor, self.outbox)
        after = json.loads(self.cursor.read_text(encoding="ascii"))
        self.assertEqual((after["dev"], after["ino"]), (before["dev"], before["ino"]))
        self.assertEqual(after["offset"], self.audit.stat().st_size)
        fresh_file = self.outbox / (fresh["event_id"] + ".json")
        self.assertEqual([call.args[0] for call in atomic.call_args_list], [fresh_file, self.cursor])
        self.assertEqual(set(self.outbox.iterdir()), {fresh_file, self.outbox / (queued["event_id"] + ".json")})

    def test_x2_device_change_alone_invalidates_saved_offset(self):
        queued = event()
        self.audit_rows({"legacy": True}, queued)
        notices.reconcile(self.audit, self.cursor, self.outbox)
        before = json.loads(self.cursor.read_text(encoding="ascii"))
        self.cursor.write_text(json.dumps({**before, "dev": before["dev"] + 1}), encoding="ascii")
        with patch.object(notices, "publish", wraps=notices.publish) as publish:
            notices.reconcile(self.audit, self.cursor, self.outbox)
        publish.assert_called_once()
        self.assertEqual(publish.call_args.args[0]["event_id"], queued["event_id"])
        self.assertEqual(json.loads(self.cursor.read_text(encoding="ascii")), before)

    def test_x2_output_never_trusts_dotdot_invalid_fields_or_outcome(self):
        for override in ({"event_id": "../other"}, {"name": SENTINEL}, {"outcome": SENTINEL},
                         {"actor": "fake\nnew message"}):
            with self.subTest(field=next(iter(override))):
                with self.assertRaisesRegex(OSError, "^Invalid notice event metadata$"):
                    notices.publish({**event(), **override}, self.outbox)
        self.assertEqual(list(self.outbox.iterdir()), [])

    def test_x2_retention_purges_old_outbox_without_opening_receipts(self):
        queued = event()
        notices.publish(queued, self.outbox)
        old = self.outbox / (queued["event_id"] + ".json")
        cutoff = time.time() - notices.RETENTION_SECONDS - 60
        os.utime(old, (cutoff, cutoff))
        expired = {**queued, "ts": datetime.fromtimestamp(cutoff, timezone.utc).isoformat()}
        self.audit_rows(expired, event())
        notices.reconcile(self.audit, self.cursor, self.outbox)
        self.assertFalse(old.exists())
        self.assertEqual(len(list(self.outbox.iterdir())), 1)
        self.assertFalse(self.receipts.exists())

    @unittest.skipUnless(sys.platform == "linux", "Linux required for outbox UID/GID, mode and O_NOFOLLOW checks")
    def test_x2_linux_real_modes_and_symlink_refusal(self):
        queued = event()
        notices.publish(queued, self.outbox)
        original = self.outbox / (queued["event_id"] + ".json")
        metadata = original.stat()
        self.assertEqual(metadata.st_mode & 0o777, 0o640)
        self.assertEqual((metadata.st_uid, metadata.st_gid), (os.geteuid(), os.getegid()))
        original.chmod(0o660)
        with self.assertRaisesRegex(OSError, "permissions"):
            notices._read_event(original, os.getegid())
        original.unlink()
        original.symlink_to(self.audit)
        with self.assertRaises(OSError):
            notices.publish(queued, self.outbox)
        self.assertTrue(original.is_symlink())
        self.assertFalse(self.audit.exists())


class OperatorDocsTests(unittest.TestCase):
    def test_admin_password_legacy_docs_point_to_audited_rotation(self):
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        legacy_note = next((note for note in readme.split("\n- ")
                            if note.startswith("`admin-passwd --out`")), "")
        for expected in ("lệnh legacy", "không tạo audit", "không gửi tin ops",
                         "`sudo tg-triage secrets set admin-password`", "Lệnh này tạo audit và xếp tin ops"):
            self.assertIn(expected, legacy_note)


class ConsumerTests(Fixture, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.init_outbox()
        self.stop = asyncio.Event()

    async def drain(self, send, connected=True):
        await notices.deliver_batch(self.outbox, self.receipts, send, lambda: connected,
                                    self.stop, timeout=1)

    async def test_round_e_audit_cutover_replays_cursor_without_resending_or_losing_pending_notice(self):
        sent, pending, new = event(name="tg-api-id"), event(name="tg-api-hash"), event(name="router-key")
        send = AsyncMock(return_value=819)
        self.audit_rows(sent)
        notices.reconcile(self.audit, self.cursor, self.outbox)
        await self.drain(send)
        send.assert_awaited_once_with(notices._text(notices._event(sent)))
        old_cursor = json.loads(self.cursor.read_text(encoding="ascii"))
        self.audit_rows(sent, pending)  # An old writer's last completed audit has no outbox yet.
        old_data = self.audit.read_bytes()
        active = self.root / "var/lib/tg-triage-audit/secrets-audit.log"
        store = secrets_store.SecretsStore(secrets_store.SecretPaths(self.root / "secrets", active),
                                           platform=secrets_store.Platform(unix=False))

        @contextmanager
        def legacy_reader(path):
            self.assertEqual(path, self.audit)
            with path.open("rb") as source:
                yield source, secrets_store._audit_fingerprint(os.fstat(source.fileno())), lambda: None

        with patch.object(secrets_store, "DEFAULT_AUDIT_LOG", active), \
                patch.object(secrets_store, "LEGACY_AUDIT_LOG", self.audit), \
                patch.object(secrets_store, "_legacy_audit_reader", legacy_reader), \
                patch.object(secrets_store, "_legacy_audit_fingerprint",
                             side_effect=lambda path: secrets_store._audit_fingerprint(path.lstat())):
            store.migrate_audit()
            with store.writer() as fd:
                self.assertEqual(active.read_bytes(), old_data)
                store.audit(fd, action="set", name=new["name"], actor=new["actor"], source="ui",
                            restart_result="not_requested", event_id=new["event_id"])
        notices.reconcile(active, self.cursor, self.outbox)
        new_cursor = json.loads(self.cursor.read_text(encoding="ascii"))
        self.assertNotEqual((new_cursor["dev"], new_cursor["ino"]), (old_cursor["dev"], old_cursor["ino"]))
        self.assertEqual(new_cursor["offset"], active.stat().st_size)
        await self.drain(send)
        await self.drain(send)
        self.assertCountEqual([call.args[0] for call in send.await_args_list], [
            notices._text(notices._event(item)) for item in (sent, pending, new)])
        self.assertEqual(len(self.states()), 3)
        self.assertEqual(self.audit.read_bytes(), old_data)

    async def test_round_d_conflicting_audit_row_is_skipped_and_later_notice_delivered(self):
        first = event(name="tg-api-id")
        conflict = {**first, "outcome": "recovery_required", "value": SENTINEL}
        later = event(name="router-key")
        self.audit_rows(first, conflict, later)
        with self.assertLogs(notices.LOG, "WARNING") as logs:
            notices.reconcile(self.audit, self.cursor, self.outbox)
        self.assertEqual([record.getMessage() for record in logs.records], ["secret_notice_event_conflict"])
        self.assertEqual(json.loads(self.cursor.read_text(encoding="ascii"))["offset"], self.audit.stat().st_size)
        first_file = self.outbox / (first["event_id"] + ".json")
        self.assertEqual(json.loads(first_file.read_text(encoding="ascii")), notices._event(first))
        with self.assertNoLogs(notices.LOG, "WARNING"):
            notices.reconcile(self.audit, self.cursor, self.outbox)
        send = AsyncMock(return_value=819)
        await self.drain(send)
        await self.drain(send)
        self.assertCountEqual([call.args[0] for call in send.await_args_list],
                              [notices._text(notices._event(first)), notices._text(notices._event(later))])

    async def test_x2_when_bot_is_down_leave_pending_then_send_once_after_restart(self):
        queued = event(name="tg-api-hash")
        notices.publish(queued, self.outbox)
        send = AsyncMock(return_value=819)
        await self.drain(send, connected=False)
        send.assert_not_awaited()
        self.assertFalse(self.receipts.exists())
        await self.drain(send)
        await self.drain(send)  # Opens SQLite afresh as after restart.
        send.assert_awaited_once_with("Key tg-api-hash · admin-ui.0123456789ab · Đã lưu, hiệu lực ở lần khởi động tới")
        self.assertEqual(self.states(), [("sent", 819)])

    async def test_x2_crash_after_reserve_does_not_replay(self):
        queued = event()
        notices.publish(queued, self.outbox)
        self.assertTrue(notices._reserve(self.receipts, queued["event_id"]))
        send = AsyncMock(return_value=999)
        await self.drain(send)
        send.assert_not_awaited()
        self.assertEqual(self.states(), [("ambiguous", None)])

    async def test_x2_ambiguous_send_logs_fixed_marker_and_never_retries(self):
        notices.publish(event(), self.outbox)
        send = AsyncMock(side_effect=RuntimeError(SENTINEL))
        with self.assertLogs(notices.LOG, "WARNING") as logs:
            await self.drain(send)
        await self.drain(send)
        send.assert_awaited_once()
        self.assertEqual(self.states(), [("ambiguous", None)])
        self.assertNotIn(SENTINEL, " ".join(logs.output))
        self.assertNotIn(SENTINEL, send.await_args.args[0])

    async def test_x2_corrupt_spool_cannot_send_or_block_bot(self):
        # Valid UUID filename but event body belongs to somebody else.
        raw = {"v": 1, **event(), "value": SENTINEL}
        target = self.outbox / (str(uuid4()) + ".json")
        target.write_text(json.dumps(raw), encoding="utf-8")
        target.chmod(0o640)
        send = AsyncMock()
        await self.drain(send)
        send.assert_not_awaited()
        self.assertEqual(self.states(), [])

    @unittest.skipUnless(sys.platform == "linux", "Linux required for durable receipt filesystem mode")
    async def test_x2_linux_receipt_mode_is_0600(self):
        notices.publish(event(), self.outbox)
        await self.drain(AsyncMock(return_value=1))
        self.assertEqual(self.receipts.stat().st_mode & 0o777, 0o600)
