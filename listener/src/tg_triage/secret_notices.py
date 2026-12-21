"""Durable, metadata-only secret rotation notices.

Root projects committed audits to the outbox. Only the running Listener opens the
receipt database or calls Telegram. An ambiguous send is never replayed.
"""

import asyncio
import json
import logging
import os
import sqlite3
import stat
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .secret_ipc import OUTCOMES, valid_id
from .codex_model import CODEX_MODEL_NAME
from .workflow_models import ASSISTANT, WORKFLOWS
from .secrets_store import CODEX_NAME, RESOURCE_LABELS, _ACTOR, _audit_model_field

OUTBOX = Path("/var/lib/tg-triage-secret-notices")
RECEIPT_NAME = "secret-notice-receipts.sqlite3"
RETENTION_SECONDS = 30 * 24 * 3600
SWEEP_SECONDS = 5
MAX_NOTICE_BYTES = 1024
MAX_AUDIT_ROWS = 64
MAX_DELIVERIES = 8
LOG = logging.getLogger(__name__)
_ROOT = 0
_FIELDS = frozenset(("v", "event_id", "ts", "name", "actor", "outcome"))
OUTCOME_LABELS = {
    "account_added": "Đã thêm tài khoản Codex",
    "account_signed_in": "Đã đăng nhập lại tài khoản Codex",
    "account_verified": "Đã xác minh tài khoản Codex",
    "account_switched": "Đã chuyển tài khoản Codex",
    "account_removed": "Đã gỡ tài khoản Codex",
    "model_staged": "Đã lưu cấu hình dự kiến",
    "ok_restarted": "Đã lưu và khởi động lại",
    "saved_next_start": "Đã lưu, hiệu lực ở lần khởi động tới",
    "restart_failed_rolled_back": "Đã khôi phục và khởi động lại",
    "rollback_failed": "Không xác nhận được bản khôi phục",
    "recovery_required": "Cần đối soát trên server",
    "restart_interrupted": "Đã khôi phục, restart bị ngắt",
    "rollback_restart_failed": "Đã khôi phục, bot chưa khỏe",
    "bad_format": "Sai định dạng",
    "verify_failed": "Kiểm tra thất bại",
    "config_invalid_rolled_back": "Cấu hình không hợp lệ, đã khôi phục",
    "write_failed_rolled_back": "Không lưu được, bản cũ được giữ",
    "interrupted_no_change": "Bị ngắt, chưa ghi",
    "bot_state_changed": "Trạng thái bot đổi, không giữ bản mới",
    "no_previous": "Không có bản trước",
    "previous_changed": "Bản trước đã đổi",
    "previous_invalid": "Bản trước không dùng được, giữ bản hiện tại",
    "model_changed": "Cấu hình model đã đổi",
    "code_repro_busy": "Phiên Codex đang chạy, chưa đổi gì",
}


class _NoticeConflict(OSError):
    """An event ID is already occupied by a different payload."""


def _event(data):
    """Project known fields rather than serializing any part of an audit verbatim."""
    if not isinstance(data, dict):
        return None
    event_id, name, actor, outcome, stamp = (data.get(k) for k in (
        "event_id", "name", "actor", "outcome", "ts"))
    if (not valid_id(event_id) or not isinstance(name, str) or name not in RESOURCE_LABELS
            or not isinstance(actor, str) or not _ACTOR.fullmatch(actor)
            or not isinstance(outcome, str) or outcome not in OUTCOMES
            or not isinstance(stamp, str) or len(stamp) > 40):
        return None
    try:
        parsed = datetime.fromisoformat(stamp)
        if parsed.tzinfo is None:
            return None
        stamp = parsed.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (ValueError, OverflowError):
        return None
    return {"v": 1, "event_id": event_id, "ts": stamp, "name": name, "actor": actor,
            "outcome": outcome, **_audit_model_field(name, data.get("model"), data.get("effort"))}


def _tglistener_gid():
    import grp

    try:
        return grp.getgrnam("tglistener").gr_gid
    except KeyError:
        raise OSError("Notice group unavailable") from None


def _directory(root):
    info = root.stat(follow_symlinks=False)
    if not stat.S_ISDIR(info.st_mode):
        raise OSError("Invalid notice outbox")
    if os.name == "posix":
        if (info.st_uid != _ROOT or info.st_gid != _tglistener_gid()
                or stat.S_IMODE(info.st_mode) != 0o750):
            raise OSError("Invalid notice outbox permissions")
    return info.st_gid


@contextmanager
def _read(path, *, mode, gid=None):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if os.name != "posix" and path.is_symlink():
        raise OSError("Invalid notice file")
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or (os.name == "posix" and (
            info.st_uid != _ROOT or stat.S_IMODE(info.st_mode) != mode
            or (gid is not None and info.st_gid != gid)
        )):
            raise OSError("Invalid notice file permissions")
        yield stream


def _sync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _atomic(path, data, *, mode, gid=None):
    fd, temporary = tempfile.mkstemp(prefix=".notices-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode("ascii"))
            stream.flush()
            if os.name == "posix":
                if gid is not None:
                    os.fchown(stream.fileno(), _ROOT, gid)
                os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _sync_dir(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _decode(raw):
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        return None


def _read_event(path, gid):
    with _read(path, mode=0o640, gid=gid) as stream:
        raw = stream.read(MAX_NOTICE_BYTES + 1)
    data = _decode(raw) if len(raw) <= MAX_NOTICE_BYTES else None
    if (not isinstance(data, dict) or data.keys() - {"model", "effort"} != _FIELDS
            or type(data["v"]) is not int or data["v"] != 1):
        return None
    event = _event(data)
    return event if (event is not None and event.keys() == data.keys()
                     and event["event_id"] + ".json" == path.name) else None


def publish(event, root=OUTBOX):
    """Called under the secrets writer lock after the audit has been fsynced."""
    payload = _event(event)
    if payload is None:
        raise OSError("Invalid notice event metadata")
    root = Path(root)
    gid = _directory(root)
    target = root / (payload["event_id"] + ".json")
    try:
        already_published = _read_event(target, gid)
    except FileNotFoundError:
        _atomic(target, payload, mode=0o640, gid=gid)
        return
    # A prior atomic replace can have succeeded before directory fsync failed.
    _sync_dir(root)
    if already_published != payload:
        raise _NoticeConflict("Notice event conflict")


def _cursor(path):
    try:
        with _read(path, mode=0o600) as stream:
            data = _decode(stream.read(MAX_NOTICE_BYTES + 1))
    except FileNotFoundError:
        return {}
    if (not isinstance(data, dict) or set(data) != {"dev", "ino", "offset", "pruned"}
            or any(type(value) is not int or value < 0 for value in data.values())):
        raise OSError("Invalid notice audit cursor")
    return data


def _prune(root, cutoff):
    removed = False
    for path in root.iterdir():
        if path.suffix != ".json" or not valid_id(path.stem):
            continue
        try:
            info = path.stat(follow_symlinks=False)
            if stat.S_ISREG(info.st_mode) and info.st_mtime < cutoff:
                path.unlink()
                removed = True
        except FileNotFoundError:
            continue
    if removed:
        _sync_dir(root)


def _event_time(event):
    return datetime.fromisoformat(event["ts"]).timestamp()


def reconcile(audit_path, cursor_path, root=OUTBOX):
    """Project a bounded audit batch. Caller holds the same writer lock as CLI."""
    root, cursor_path = Path(root), Path(cursor_path)
    _directory(root)
    current = _cursor(cursor_path)
    now = int(time.time())
    with _read(Path(audit_path), mode=0o600) as stream:
        info = os.fstat(stream.fileno())
        entry = {"dev": info.st_dev, "ino": info.st_ino, "offset": 0,
                 "pruned": current.get("pruned", 0)}
        if (current and current["dev"] == info.st_dev and current["ino"] == info.st_ino
                and current["offset"] <= info.st_size):
            entry["offset"] = current["offset"]
        # On replacement or truncation, start over. publish() deduplicates by event_id.
        stream.seek(entry["offset"])
        for _ in range(MAX_AUDIT_ROWS):
            line = stream.readline(MAX_NOTICE_BYTES + 1)
            if len(line) > MAX_NOTICE_BYTES:
                raise OSError("Notice audit row exceeds limit")
            if not line.endswith(b"\n"):
                break  # Leave an incomplete row at its original offset.
            payload = _event(_decode(line))
            if payload is not None and _event_time(payload) >= now - RETENTION_SECONDS:
                try:
                    publish(payload, root)
                except _NoticeConflict:
                    # Keep the first outbox payload and advance past the conflict.
                    LOG.warning("secret_notice_event_conflict")
            entry["offset"] = stream.tell()
    if entry["pruned"] <= now - 3600:
        _prune(root, now - RETENTION_SECONDS)
        entry["pruned"] = now
    if entry != current:
        _atomic(cursor_path, entry, mode=0o600)


def _receipts(path):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        info = path.stat(follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or (os.name == "posix" and (
            info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600
        )):
            raise OSError("Invalid notice receipt file") from None
    else:
        os.close(fd)
    db = sqlite3.connect(path, timeout=1)
    try:
        with db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("""CREATE TABLE IF NOT EXISTS notice_receipts (
                event_id TEXT PRIMARY KEY, state TEXT NOT NULL, message_id INTEGER
            )""")
    except sqlite3.Error:
        db.close()
        raise
    return db


def _pending(root, receipts):
    gid = _directory(root)
    cutoff = time.time() - RETENTION_SECONDS
    with closing(_receipts(receipts)) as db:
        result = []
        for path in root.iterdir():
            if path.suffix != ".json" or not valid_id(path.stem):
                continue
            if db.execute("SELECT 1 FROM notice_receipts WHERE event_id=?", (path.stem,)).fetchone():
                continue
            try:
                event = _read_event(path, gid)
            except FileNotFoundError:
                continue  # Can race with retention cleanup.
            except OSError:
                LOG.warning("secret_notice_file_unavailable")
                continue
            if event is not None and _event_time(event) >= cutoff:
                result.append(event)
                if len(result) == MAX_DELIVERIES:
                    break
        return result


def _reserve(receipts, event_id):
    with closing(_receipts(receipts)) as db:
        with db:
            return bool(db.execute(
                "INSERT OR IGNORE INTO notice_receipts VALUES (?, 'ambiguous', NULL)",
                (event_id,)).rowcount)


def _finish(receipts, event_id, state, message_id=None):
    with closing(_receipts(receipts)) as db:
        with db:
            db.execute("UPDATE notice_receipts SET state=?, message_id=? WHERE event_id=?",
                       (state, message_id, event_id))


def _text(event):
    actor = event["actor"].replace("@", "＠")
    name, outcome = event["name"], event["outcome"]
    label = OUTCOME_LABELS[outcome]
    if name == ASSISTANT and outcome == "model_staged":
        label = "Đã lưu lựa chọn model"
    if name in (CODEX_NAME, CODEX_MODEL_NAME) and outcome == "saved_next_start":
        label = "Đã lưu, áp dụng ở kết nối App Server kế tiếp"
    subject = RESOURCE_LABELS[name] if name in (CODEX_MODEL_NAME, *WORKFLOWS) else f"Key {name}"
    if name == CODEX_MODEL_NAME:
        fields = _audit_model_field(name, event.get("model"), event.get("effort"))
        if fields:
            subject += f" ({' · '.join(fields.values())})"
    return f"{subject} · {actor} · {label}"


async def deliver_batch(root, receipts, send, connected, stop, *, timeout):
    """Attempt each pending event at most once, and only while the bot is connected."""
    if stop.is_set() or not connected():
        return
    try:
        pending = await asyncio.to_thread(_pending, root, receipts)
    except (OSError, sqlite3.Error):
        LOG.warning("secret_notice_queue_unavailable")
        return
    for event in pending:
        if stop.is_set() or not connected():
            return
        event_id = event["event_id"]
        try:
            if not await asyncio.to_thread(_reserve, receipts, event_id):
                continue
        except (OSError, sqlite3.Error):
            LOG.warning("secret_notice_reserve_failed")
            return
        if stop.is_set() or not connected():
            return  # A reserved event is ambiguous even if send was interrupted before awaiting.
        try:
            sent = await asyncio.wait_for(send(_text(event)), timeout=timeout)
        except asyncio.CancelledError:
            raise
        except Exception:
            LOG.warning("secret_notice_send_ambiguous")
            continue
        try:
            message_id = sent if type(sent) is int and sent > 0 else None
            await asyncio.to_thread(_finish, receipts, event_id,
                                    "sent" if message_id is not None else "failed", message_id)
            if message_id is None:
                LOG.warning("secret_notice_send_failed")
        except (OSError, sqlite3.Error):
            LOG.warning("secret_notice_receipt_failed")


async def consume(receipts, send, connected, stop, *, root=OUTBOX, timeout=15):
    while not stop.is_set():
        await deliver_batch(root, receipts, send, connected, stop, timeout=timeout)
        try:
            await asyncio.wait_for(stop.wait(), timeout=SWEEP_SECONDS)
        except TimeoutError:
            continue
