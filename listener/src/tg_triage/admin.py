"""Admin HTTP service. Only the local helper can write Listener credentials."""

import base64
import getpass
import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import secrets
import select
import socket
import sqlite3
import stat
import threading
import time
import warnings
from collections import deque
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import classification_log, pricing_catalog, secret_ipc, workflow_models as workflows
from .assistant_contract import PHASE_DECIDE
from .codex_app_relay import EFFORT_VALUES
from .codex_model import CLEAR_BACKUP, CODEX_MODEL_NAME, MODEL_CHECK_FAILURES, format_route, parse_route
from .code_repro_trace import PHASE_CODE_REPRO, parse_turn_key
from .config import MODEL_RE, ConfigError, SUPPORTED_PROVIDERS, _validate_admin_secret_stat
from .secrets_store import AUDIT_BLOCK_MESSAGES, CODEX_NAME, RESOURCE_LABELS, SecretError, SecretsStore, STATUS_LABELS


POLL_SECONDS = 1
PING_SECONDS = 15
LOCK_SECONDS = 600
GLOBAL_FAILURE_LIMIT = 50
STREAM_SECONDS = 600
UPDATE_WINDOW = 1800
PAGE_SIZE = 50
THREAD_ROUND_LIMIT = 50
MAX_INPUTS = 1000
MAX_STEPS_PER_KIND = 256
MAX_SQLITE_ID = 2**63 - 1
MAX_LOGIN_BYTES = 8192
MAX_CONFIRM_BYTES = 1024
GD2_USAGE_PATH = Path(os.environ.get("GD2_USAGE_FILE", "/var/lib/tg-gd2/usage.jsonl"))
GD2_TICKETS_ROOT = Path(os.environ.get("GD2_TICKETS_ROOT", "/data/agentfleet/gd2"))
GD2_STATE_PATH = Path(os.environ.get("GD2_STATE_FILE", "/var/lib/tg-gd2/native-state.json"))
GD2_PROGRESS_DIR = Path(os.environ.get("GD2_PROGRESS_DIR", "/var/lib/tg-gd2/progress"))
COST_RECENT_LIMIT = 100
COST_RECENT_MAX = 300
SECRET_BODY_SECONDS = 5
SECRET_PREFIX = "/api/secrets/"
CODEX_AUTH = CODEX_NAME
SECRET_ERRORS = {
    "bad_request": 400, "bad_format": 400, "unknown_secret": 404,
    "job_not_found": 404, "job_expired": 410, "no_previous": 409,
    "previous_changed": 409, "previous_invalid": 409, "model_changed": 409, "idempotency_conflict": 409,
    "busy": 409, "code_repro_busy": 409, "bot_state_changed": 409, "rate_limited": 429,
    "helper_unavailable": 503, "helper_incompatible": 503, "write_not_ready": 503,
    "history_unavailable": 503, "submission_unknown": 503,
    **dict.fromkeys(AUDIT_BLOCK_MESSAGES, 503),
}
SUMMARY_FIELDS = (
    "run_id created_at phase mode chat_id provider model model_calls latency_ms "
    "final_state decision_rule template ticket_ref error_class fallback_reason attempt_no"
).split()
DETAIL_FIELDS = (
    "tokens_in tokens_out reasoning_tokens cache_hit_tokens finish_reason retry_at "
    "circuit_state batch_fingerprint topic_id id_space"
).split()
UPDATE_FIELDS = "final_state model_calls provider error_class ticket_ref latency_ms".split()
RULE_NAMES = {
    "F1": "Nhờ review PR/issue", "F2": "Giao việc nội bộ", "F3": "Tin chỉ có link",
    "F4": "Tin xã giao", "F5": "Tin đùa", "F6": "Trả lời tin xã giao",
    "R1": "Lệnh hỏi", "R2": "Lệnh trống", "R3": "Ảnh không có chữ", "R4": "Lỗi xử lý",
    "R5": "Xã giao trong ticket", "R6": "Bổ sung ticket đang mở", "R7": "Tin trò chuyện",
    "R8": "Câu hỏi không kèm việc", "R9": "Báo lỗi đủ dữ kiện", "R10": "Công việc đủ dữ kiện",
    "R11": "Góp ý đủ dữ kiện", "R12": "Thiếu dữ kiện", "R13": "Chưa xác định yêu cầu",
    "I1": "Câu hỏi có việc", "I2": "Ý định từ trợ lý", "I3": "Ý định từ lệnh",
}
MODEL_FIELDS = (
    "seq started_at link model latency_ms timeout_s finish_reason prompt_tokens "
    "completion_tokens reasoning_tokens reasoning_text content_text error_class schema_error_kind"
).split()
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def _scrypt(password, salt, n, r, p):
    return hashlib.scrypt(password, salt=salt, n=n, r=r, p=p, dklen=32, maxmem=128 * 1024**2)


def _parse_password_hash(encoded):
    try:
        if len(encoded) > 1024:
            raise ValueError()
        encoded = encoded.strip()
        scheme, n, r, p, salt, digest = encoded.split(b"$")
        n, r, p = int(n), int(r), int(p)
        salt, digest = (base64.b64decode(value, validate=True) for value in (salt, digest))
        if (scheme != b"scrypt" or not 2 <= n <= 2**20 or n & (n - 1)
                or not 1 <= r <= 32 or not 1 <= p <= 16
                or 128 * n * r >= 128 * 1024**2 or n * r * p > 2**20
                or not 8 <= len(salt) <= 64 or len(digest) != 32):
            raise ValueError()
        return salt, n, r, p, digest
    except ValueError:
        raise SecretError("admin-password", "bad_format") from None


def _read_password_hash(path):
    try:
        if path is None:
            raise SecretError("admin-password", "missing")
        _validate_admin_secret_stat(path.stat(follow_symlinks=False))
        with path.open("rb") as stream:
            _validate_admin_secret_stat(os.fstat(stream.fileno()))
            return _parse_password_hash(stream.read(1025))
    except FileNotFoundError:
        raise ConfigError(str(SecretError("admin-password", "missing"))) from None
    except OSError:
        raise ConfigError("admin-password: bad_mode") from None
    except SecretError as error:
        raise ConfigError(str(error)) from None


def _encode_password_hash(password):
    """Shared scrypt format. Only the old admin-passwd writer remains exclusive-create."""
    salt = secrets.token_bytes(16)
    n, r, p = 2**16, 8, 1
    digest = _scrypt(password.encode("utf-8"), salt, n, r, p)
    params = f"scrypt${n}${r}${p}".encode("ascii")
    return b"$".join((params, base64.b64encode(salt), base64.b64encode(digest))) + b"\n"


def write_password_hash(path):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("Admin password: ")
            confirmation = getpass.getpass("Confirm admin password: ")
    except (EOFError, getpass.GetPassWarning):
        raise ConfigError("admin-passwd: a private terminal is required") from None
    if not password or password != confirmation:
        raise ConfigError("admin-passwd: passwords must be non-empty and match")
    encoded = _encode_password_hash(password)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        try:
            try:
                if os.write(fd, encoded) != len(encoded):
                    raise OSError("incomplete password hash write")
                if os.name != "nt":
                    import grp
                    try:
                        group = grp.getgrnam("tglistener")
                    except KeyError:
                        group = None
                    if group is not None:
                        try:
                            os.fchown(fd, -1, group.gr_gid)
                        except PermissionError:
                            raise ConfigError("admin-passwd: cannot give group tglistener access; run with sudo") from None
                        os.fchmod(fd, 0o640)
            finally:
                os.close(fd)
        except BaseException:
            Path(path).unlink(missing_ok=True)
            raise
    except OSError:
        raise ConfigError("admin-passwd: cannot write password hash file") from None


class _Sessions:
    def __init__(self, password_hash, lifetime, clock):
        self.password_hash = password_hash
        self.lifetime = lifetime
        self.clock = clock
        self.sessions = {}
        self.failures = {}
        self.recent_failures = deque(maxlen=GLOBAL_FAILURE_LIMIT)
        self.lock = threading.Lock()
        self.login_lock = threading.Lock()

    def login(self, password, source):
        with self.login_lock:
            correct, retry = self._verify_password(password, source)
            if not correct:
                return None, retry
            with self.lock:
                now = self.clock()
                self.sessions = {sid: entry for sid, entry in self.sessions.items() if entry[0] > now}
                sid = secrets.token_hex(32)
                self.sessions[sid] = (now + self.lifetime, secrets.token_hex(32),
                                      "admin-ui." + secrets.token_hex(6))
            return sid, 0

    def reauthenticate(self, password, source):
        with self.login_lock:
            return self._verify_password(password, source)

    def _verify_password(self, password, source):
        """Caller holds login_lock for the shared counter and serialized scrypt."""
        now = self.clock()
        cutoff = now - LOCK_SECONDS
        self.failures = {ip: attempts for ip, attempts in self.failures.items() if attempts[-1] > cutoff}
        failures = self.failures.get(source, deque())
        if len(failures) == 5:
            return False, math.ceil(failures[-1] + LOCK_SECONDS - now)
        while failures and failures[0] <= cutoff:
            failures.popleft()
        while self.recent_failures and self.recent_failures[0] <= cutoff:
            self.recent_failures.popleft()
        salt, n, r, p, digest = self.password_hash
        if password and hmac.compare_digest(_scrypt(password, salt, n, r, p), digest):
            self.failures.pop(source, None)
            return True, 0
        now = self.clock()
        failures.append(now)
        self.failures[source] = failures
        self.recent_failures.append(now)
        if len(failures) == 5:
            return False, LOCK_SECONDS
        # Apply the aggregate retry signal only after checking the password.
        if len(self.recent_failures) == GLOBAL_FAILURE_LIMIT:
            return False, max(1, math.ceil(self.recent_failures[0] + LOCK_SECONDS - now))
        return False, 0

    def context(self, sid):
        with self.lock:
            entry = self.sessions.get(sid)
            if entry is None:
                return None
            expiry, csrf, actor = entry
            if expiry <= self.clock():
                del self.sessions[sid]
                return None
            return csrf, actor

    def valid(self, sid):
        return self.context(sid) is not None

    def logout(self, sid):
        with self.lock:
            self.sessions.pop(sid, None)


@contextmanager
def _read_database(path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=0)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        yield db
    finally:
        db.close()


def _parse_json(value, *, invalid=None):
    try:
        return json.loads(value) if value is not None else None
    except (ValueError, RecursionError):
        return invalid


def _list_json(value):
    decoded = _parse_json(value)
    return decoded if isinstance(decoded, list) else []


def _columns(db, table):
    return {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}


def _thread_key(columns):
    if "log_thread_id" not in columns:
        return "run_id"
    if not {"chat_id", "topic_id", "batch_fingerprint", "message_ids", "mode", "phase", "id_space"} <= set(columns):
        return "COALESCE(log_thread_id, run_id)"
    # Historical live extraction retries have no explicit thread. Resolve their
    # first run before pagination, without altering any audit row or topic ref.
    return """COALESCE(log_thread_id, CASE WHEN mode='live' AND id_space='message'
        AND phase IN ('assistant_live','extract') AND TRIM(topic_id)<>''
        AND TRIM(batch_fingerprint)<>''
        AND CASE WHEN json_valid(message_ids) THEN json_array_length(message_ids)>0 ELSE 0 END
        THEN (SELECT MIN(p.run_id) FROM classification_runs p
              WHERE p.batch_fingerprint=classification_runs.batch_fingerprint
                AND p.chat_id=classification_runs.chat_id AND p.topic_id=classification_runs.topic_id
                AND p.message_ids=classification_runs.message_ids AND p.id_space='message'
                AND p.mode='live' AND p.phase IN ('assistant_live','extract') AND p.log_thread_id IS NULL)
        END, run_id)"""


def _thread_members(key):
    if "batch_fingerprint" not in key:
        return f"{key}=?1"
    # Use the thread and batch indexes to bound the candidates before resolving
    # implicit membership. Otherwise every row on a page rescans the audit log.
    return f"""(COALESCE(log_thread_id,run_id)=?1 OR batch_fingerprint=(
        SELECT batch_fingerprint FROM classification_runs WHERE run_id=?1)) AND {key}=?1"""


def _thread_root(db, run_id, key):
    row = db.execute(f"SELECT {key} FROM classification_runs WHERE run_id=?", (run_id,)).fetchone()
    return row[0] if row else run_id


def _authority(phase):
    return "Trợ lý" if phase == PHASE_DECIDE or phase.startswith("assistant_") else "Code"


def _messages(db, run, ids, *, include_text=False):
    if run["id_space"] == "topic_ref":
        return _indexed_messages(db, run, include_text=include_text)
    ids = list(dict.fromkeys(value for value in ids[:MAX_INPUTS]
                             if type(value) is int and 0 < value <= MAX_SQLITE_ID))
    if not ids:
        return []
    columns = _columns(db, "messages")
    if not columns:
        return []
    label = "chat_username" if "chat_username" in columns else "NULL AS chat_username"
    fields = "message_id, issue_url, " + label
    if include_text:
        fields += ", chat_id, received_at, sender_name, text, decision"
    placeholders = ",".join("?" for _ in ids)
    rows = db.execute(f"SELECT {fields} FROM messages WHERE chat_id=? AND message_id IN ({placeholders})",
                      (run["chat_id"], *ids))
    by_id = {row["message_id"]: dict(row) for row in rows}
    return [by_id[value] for value in ids if value in by_id]


def _indexed_messages(db, run, *, include_text=True):
    columns = _columns(db, "messages")
    if not columns or not _columns(db, "classification_run_sources"):
        return []
    label = "m.chat_username" if "chat_username" in columns else "NULL AS chat_username"
    fields = "s.message_id,m.issue_url," + label
    if include_text:
        fields += ",s.chat_id,m.received_at,m.sender_name,m.text,m.decision"
        if run["id_space"] == "topic_ref":
            fields += ",s.input_id AS input_ref"
    return [dict(source) for source in db.execute(f"""
        SELECT {fields}
        FROM classification_run_sources s
        JOIN messages m ON m.chat_id=s.chat_id AND m.message_id=s.message_id
        WHERE s.run_id=? ORDER BY s.ordinal LIMIT ?""", (run["run_id"], MAX_INPUTS))]


def _https_url(value):
    if not isinstance(value, str):
        return False
    try:
        parts = urlsplit(value)
        return parts.scheme == "https" and bool(parts.hostname) and parts.username is None
    except ValueError:
        return False


def _repro_running(db, run):
    """A Code Repro run is live until it records its outcome, while its own job epoch is running."""
    if run["phase"] != PHASE_CODE_REPRO or (run["outcomes_json"] or "[]") != "[]":
        return False
    owner = parse_turn_key(run["turn_key"])
    if owner is None or not _columns(db, "code_repro_jobs"):
        return False
    return db.execute(
        "SELECT 1 FROM code_repro_jobs WHERE job_id=? AND worker_epoch=? AND status='running'", owner
    ).fetchone() is not None


def _row_get(row, key, default=None):
    return row[key] if key in row.keys() else default


def _run_cost(row):
    return pricing_catalog.estimate_cost(
        _row_get(row, "provider"),
        _row_get(row, "model"),
        _row_get(row, "tokens_in") or 0,
        _row_get(row, "tokens_out") or 0,
        cache_hit=_row_get(row, "cache_hit_tokens") or 0,
        reasoning_tokens=_row_get(row, "reasoning_tokens") or 0,
        ts=_row_get(row, "created_at"),
    )


def _summary(db, run, now, *, ids=None, messages=None):
    if ids is None:
        ids = _list_json(run["message_ids"])
    if messages is None:
        messages = _messages(db, run, ids)
    result = {key: run[key] for key in SUMMARY_FIELDS}
    tool_count = db.execute("SELECT COUNT(*) FROM classification_tool_calls WHERE run_id=?", (run["run_id"],))
    _, activity_key, activity_label = pricing_catalog.activity_info(run["phase"])
    result.update(
        chat_label=next((row["chat_username"] for row in messages if row["chat_username"]), None),
        message_count=len(ids),
        image_count=len(_list_json(run["image_ids"])),
        tool_calls=tool_count.fetchone()[0],
        ticket_url=next((row["issue_url"] for row in messages if _https_url(row["issue_url"])), None),
        activity_key=activity_key,
        activity_label=activity_label,
        cost_estimate=_run_cost(run),
        in_progress=(run["phase"].startswith("assistant_") and run["provider"] is None
                     and run["model_calls"] == 0 and run["error_class"] == "infra"
                     and now - 600 <= run["created_at"] <= now) or _repro_running(db, run),
    )
    return result


def _bounded_int(value, minimum=1, maximum=MAX_SQLITE_ID):
    if len(value) > 20:
        raise ValueError()
    number = int(value)
    if not minimum <= number <= maximum:
        raise ValueError()
    return number


def _thread_summary(db, latest, now, key):
    thread_id = _thread_root(db, latest["run_id"], key)
    members = _thread_members(key)
    round_count, updated_at = db.execute(
        f"SELECT COUNT(*), MAX(created_at) FROM classification_runs WHERE {members}", (thread_id,)
    ).fetchone()
    # Message IDs and topic references are distinct namespaces.
    message_count = db.execute(
        f"""SELECT COUNT(*) FROM (
            SELECT DISTINCT chat_id, id_space, item.value
            FROM classification_runs, json_each(CASE
                WHEN json_valid(message_ids) THEN
                    CASE WHEN json_type(message_ids)='array' THEN message_ids ELSE '[]' END
                ELSE '[]' END) AS item
            WHERE {members} AND item.type IN ('integer','text'))""", (thread_id,)
    ).fetchone()[0]
    result = _summary(db, latest, now)
    if round_count > 1:
        round_rows = db.execute(
            f"SELECT provider, model, tokens_in, tokens_out, cache_hit_tokens, reasoning_tokens, created_at "
            f"FROM classification_runs WHERE {members}", (thread_id,)
        ).fetchall()
        estimates = [_run_cost(r) for r in round_rows]
        known = [e["cost_usd"] for e in estimates if e["cost_usd"] is not None]
        modes = {e["billing_mode"] for e in estimates if e["billing_mode"] != "zero"}
        result["cost_estimate"] = {
            **result["cost_estimate"],
            "cost_usd": round(sum(known), 8) if known else None,
            "billing_mode": next(iter(modes)) if len(modes) == 1 else ("mixed" if modes else "zero"),
            "billing_label": (
                pricing_catalog.BILLING_LABELS.get(next(iter(modes)), "Hỗn hợp")
                if len(modes) == 1 else ("Nhiều nền tảng" if modes else pricing_catalog.BILLING_LABELS["zero"])
            ),
        }
    result.update(run_id=thread_id, latest_run_id=latest["run_id"], round_count=round_count,
                  message_count=message_count, updated_at=updated_at,
                  decided_by=_authority(latest["phase"]))
    if not result["ticket_ref"]:
        ticket = db.execute(
            f"SELECT ticket_ref FROM classification_runs WHERE {members} AND ticket_ref<>'' "
            "ORDER BY run_id DESC LIMIT 1", (thread_id,)
        ).fetchone()
        result["ticket_ref"] = ticket[0] if ticket else None
    return result


def _runs(db, query, now):
    params = parse_qs(query, keep_blank_values=True, max_num_fields=16)
    predicates, values = [], []
    if "before" in params:
        predicates.append("run_id < ?")
        values.append(_bounded_int(params["before"][0]))
    if "state" in params:
        predicates.append("final_state = ?")
        values.append(params["state"][0])
    if "model" in params:
        predicates.append("instr(lower(model), lower(?)) > 0")
        values.append(params["model"][0])
    if "chat" in params:
        predicates.append("chat_id = ?")
        values.append(_bounded_int(params["chat"][0], minimum=-(2**63)))
    if params.get("errors") == ["1"]:
        predicates.append("(error_class IS NOT NULL OR error IS NOT NULL)")
    limit = _bounded_int(params.get("limit", [str(PAGE_SIZE)])[0])
    limit = min(limit, PAGE_SIZE)
    where = " WHERE " + " AND ".join(predicates) if predicates else ""
    key = _thread_key(_columns(db, "classification_runs"))
    # Filter the current round of each thread. Apply the cursor after grouping so
    # older rounds cannot reappear as separate entries on the next page.
    rows = db.execute(
        f"SELECT * FROM classification_runs{where}"
        f"{' AND' if where else ' WHERE'} run_id IN (SELECT MAX(run_id) FROM classification_runs GROUP BY {key})"
        " ORDER BY run_id DESC LIMIT ?", (*values, limit + 1)
    ).fetchall()
    return {
        "runs": [_thread_summary(db, row, now, key) for row in rows[:limit]],
        "next_before": rows[limit - 1]["run_id"] if len(rows) > limit else None,
    }


def _step_rows(db, run_id):
    models = db.execute(
        "SELECT * FROM classification_model_calls WHERE run_id=? ORDER BY seq LIMIT ?",
        (run_id, MAX_STEPS_PER_KIND),
    ).fetchall() if _columns(db, "classification_model_calls") else []
    tools = db.execute(
        "SELECT * FROM classification_tool_calls WHERE run_id=? ORDER BY seq LIMIT ?",
        (run_id, MAX_STEPS_PER_KIND),
    ).fetchall()
    return models, tools


def _steps(models, tools):
    steps = []
    for row in models:
        raw_calls = row["tool_calls_json"]
        # `provider` is absent from a database that was never migrated, and NULL on older rows: derive a label.
        stored = row["provider"] if "provider" in row.keys() else None
        cached = row["cached_tokens"] if "cached_tokens" in row.keys() else 0
        prov_label = classification_log.call_provider_label(stored, row["link"])
        step_cost = None if row["link"] == "listener" else pricing_catalog.estimate_cost(
            stored or prov_label,
            row["model"],
            row["prompt_tokens"] or 0,
            row["completion_tokens"] or 0,
            cache_hit=cached or 0,
            reasoning_tokens=row["reasoning_tokens"] or 0,
            ts=row["started_at"],
        )
        steps.append(dict({key: row[key] for key in MODEL_FIELDS},
                          cached_tokens=cached,
                          provider=prov_label,
                          cost_estimate=step_cost,
                          kind="model", tool_calls=_parse_json(raw_calls, invalid=raw_calls)))
    for row in tools:
        tool = dict(row)
        full_args = tool.get("args_full_json")
        raw_result = tool.get("result_json")
        args = _parse_json(tool["args_json"])
        if full_args is not None:
            args = _parse_json(full_args, invalid=args)
        result = _parse_json(raw_result, invalid=raw_result)
        steps.append(dict(kind="tool", seq=tool["seq"], started_at=tool.get("started_at"),
                          tool=tool["tool"], args=args,
                          result=result, result_bytes=tool["result_bytes"],
                          latency_ms=tool["latency_ms"], error=tool["error"]))
    return sorted(steps, key=lambda step: (
        step["started_at"] is None, step["started_at"] or 0, step["kind"] != "model", step["seq"]
    ))


def _timestamp(value):
    if isinstance(value, (int, float)):
        return float(value)
    try:
        dt = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None
    return (dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)).timestamp()


def _gd2_read_state(state_path=GD2_STATE_PATH):
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data.get("done") or {}, data.get("failed") or {}
    except (OSError, ValueError):
        pass
    return {}, {}


def _gd2_ticket_progress(ticket_dir, key, done_map, failed_map):
    logs_dir = ticket_dir / "logs"
    ev_dir = ticket_dir / "evidence"
    evidence_count = 0
    if ev_dir.exists():
        try:
            evidence_count = sum(
                1 for p in ev_dir.iterdir()
                if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
            )
        except OSError:
            evidence_count = 0

    progress_file = logs_dir / "progress.json"
    record = None
    if progress_file.exists():
        try:
            loaded = json.loads(progress_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                record = loaded
        except (OSError, ValueError):
            record = None

    if record is None:
        m = re.search(r"ticket-(\d+)$", ticket_dir.name)
        issue_num = int(m.group(1)) if m else None
        task_file = ticket_dir / "TASK.md"
        repo = None
        if task_file.exists():
            try:
                t_text = task_file.read_text(encoding="utf-8", errors="replace")
                rm = re.search(r"^\s*-\s*\*\*Repo:\*\*\s*`?([^`\s]+)`?", t_text, re.M)
                if rm:
                    repo = rm.group(1).strip()
            except OSError:
                pass
        result_file = ticket_dir / "RESULT.md"
        uploaded_file = logs_dir / "uploaded-images.json"
        flash_log = logs_dir / "flash-native.log"
        codex_log = logs_dir / "codex-native.log"
        started_at = int(task_file.stat().st_mtime) if task_file.exists() else None
        latest_mtime = started_at or 0
        for candidate in (result_file, uploaded_file, flash_log, codex_log, ev_dir):
            if candidate.exists():
                try:
                    latest_mtime = max(latest_mtime, int(candidate.stat().st_mtime))
                except OSError:
                    pass
        fail_info = failed_map.get(key)
        is_done = key in done_map
        if is_done:
            status, stage = "published" if uploaded_file.exists() or result_file.exists() else "done", "done"
            last_action, last_detail = "done", "Đã hoàn tất & đăng kết quả lên GitHub"
        elif fail_info:
            status, stage = "failed", "failed"
            last_action, last_detail = "error", str(fail_info.get("lastError") or "Lỗi GĐ2")
        elif logs_dir.exists() and (flash_log.exists() or codex_log.exists() or evidence_count > 0):
            status, stage = "running", "agent"
            last_action, last_detail = "running", f"Đang kiểm chứng ({evidence_count} ảnh evidence)"
        else:
            status, stage = "queued", "queued"
            last_action, last_detail = "queued", "Đang chờ worker GĐ2 tiếp nhận"
        turns = 0
        provider = None
        model = None
        fallback_usage = {"model_calls": 0, "tokens_in": 0, "cache_hit_tokens": 0, "tokens_out": 0, "reasoning_tokens": 0}
        if flash_log.exists():
            try:
                ft = flash_log.read_text(encoding="utf-8", errors="replace")
                tm = re.search(r"turns=(\d+)", ft)
                if tm:
                    turns = int(tm.group(1))
                    fallback_usage["model_calls"] = turns
                um = re.search(r"^usage=(\{.*\})$", ft, re.M)
                if um:
                    parsed_u = json.loads(um.group(1))
                    if isinstance(parsed_u, dict):
                        fallback_usage.update(parsed_u)
                provider, model = "deepseek", "deepseek-flash"
            except (OSError, ValueError):
                pass
        elif codex_log.exists():
            provider, model = "codex", "gpt-6.3-astra"
        record = {
            "ticket_key": key,
            "ticket_ref": f"{repo}#{issue_num}" if repo and issue_num else (f"#{issue_num}" if issue_num else key),
            "issue_number": issue_num,
            "intent": key.split("/", 1)[0] if "/" in key else None,
            "status": status,
            "stage": stage,
            "provider": provider,
            "model": model,
            "started_at": started_at,
            "updated_at": latest_mtime or started_at,
            "finished_at": latest_mtime if status in ("published", "done", "failed") else None,
            "turn": turns,
            "last_action": last_action,
            "last_detail": last_detail,
            "evidence_count": evidence_count,
            "recent_steps": [],
            "usage": fallback_usage,
            "publish": None,
            "error": fail_info.get("lastError") if isinstance(fail_info, dict) else None,
        }
    else:
        record = dict(record)
        record["evidence_count"] = max(int(record.get("evidence_count") or 0), evidence_count)

    _, label, url = pricing_catalog.normalize_ticket_ref(record.get("ticket_ref") or "")
    record["ticket_label"] = label or (f"#{record['issue_number']}" if record.get("issue_number") else key)
    record["ticket_url"] = url
    usage = record.get("usage") if isinstance(record.get("usage"), dict) else {}
    record["cost_estimate"] = pricing_catalog.estimate_cost(
        record.get("provider"),
        record.get("model"),
        usage.get("tokens_in") or 0,
        usage.get("tokens_out") or 0,
        cache_hit=usage.get("cache_hit_tokens") or 0,
        reasoning_tokens=usage.get("reasoning_tokens") or 0,
        ts=record.get("updated_at") or record.get("started_at"),
    )
    return record


def _gd2_enrich_record(record, key=""):
    record = dict(record)
    _, label, url = pricing_catalog.normalize_ticket_ref(record.get("ticket_ref") or "")
    issue_num = record.get("issue_number")
    if issue_num is None and label and label.startswith("#") and label[1:].isdigit():
        issue_num = int(label[1:])
        record["issue_number"] = issue_num
    record["ticket_label"] = label or (f"#{issue_num}" if issue_num else key)
    record["ticket_url"] = record.get("ticket_url") or url
    usage = record.get("usage") if isinstance(record.get("usage"), dict) else {}
    record["cost_estimate"] = pricing_catalog.estimate_cost(
        record.get("provider"),
        record.get("model"),
        usage.get("tokens_in") or 0,
        usage.get("tokens_out") or 0,
        cache_hit=usage.get("cache_hit_tokens") or 0,
        reasoning_tokens=usage.get("reasoning_tokens") or 0,
        ts=record.get("updated_at") or record.get("started_at"),
    )
    return record


def _gd2_progress_index(root=GD2_TICKETS_ROOT, state_path=GD2_STATE_PATH, progress_dir=GD2_PROGRESS_DIR):
    by_issue = {}
    items = []
    # 1. Primary source: /var/lib/tg-gd2/progress/*.json (accessible inside Admin's systemd sandbox)
    if progress_dir and progress_dir.exists():
        try:
            files = sorted(progress_dir.glob("*.json"))
        except OSError:
            files = []
        for pfile in files:
            try:
                loaded = json.loads(pfile.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(loaded, dict):
                continue
            rec = _gd2_enrich_record(loaded, pfile.stem)
            if rec.get("issue_number") is not None:
                by_issue[int(rec["issue_number"])] = rec
            items.append(rec)

    # 2. Secondary fallback: scan GD2_TICKETS_ROOT when accessible (non-sandboxed or dev environments)
    if root and root.exists():
        done_map, failed_map = _gd2_read_state(state_path)
        for kind in ("bug", "task", "feedback"):
            kind_dir = root / kind
            if not kind_dir.exists():
                continue
            try:
                entries = sorted(kind_dir.iterdir())
            except OSError:
                continue
            for tdir in entries:
                if not tdir.is_dir() or not (tdir / "TASK.md").exists():
                    continue
                rec = _gd2_ticket_progress(tdir, f"{kind}/{tdir.name}", done_map, failed_map)
                issue_num = rec.get("issue_number")
                if issue_num is not None and int(issue_num) in by_issue:
                    continue
                items.append(rec)
                if issue_num is not None:
                    by_issue[int(issue_num)] = rec

    # 3. Tertiary fallback: usage.jsonl entries not already represented
    for rec in _load_gd2_usage(GD2_USAGE_PATH, None):
        _, label, url = pricing_catalog.normalize_ticket_ref(rec.get("ticket_ref") or "")
        if not label or not label.startswith("#") or not label[1:].isdigit():
            continue
        issue_num = int(label[1:])
        if issue_num in by_issue:
            continue
        synth = _gd2_enrich_record({
            "ticket_key": rec.get("ticket_ref") or label,
            "ticket_ref": rec.get("ticket_ref"),
            "issue_number": issue_num,
            "intent": rec.get("decision_rule"),
            "status": "published" if rec.get("final_state") == "PUBLISHED" else "done",
            "stage": "done",
            "provider": rec.get("provider"),
            "model": rec.get("model"),
            "started_at": int(rec["ts"] - (rec.get("latency_ms") or 0) / 1000.0) if rec.get("ts") else None,
            "updated_at": int(rec["ts"]) if rec.get("ts") else None,
            "finished_at": int(rec["ts"]) if rec.get("ts") else None,
            "turn": rec.get("model_calls") or 0,
            "last_action": "done",
            "last_detail": "Đã hoàn tất & đăng kết quả lên GitHub",
            "evidence_count": 0,
            "recent_steps": [],
            "usage": {
                "model_calls": rec.get("model_calls") or 0,
                "tokens_in": rec.get("tokens_in") or 0,
                "cache_hit_tokens": rec.get("cache_hit_tokens") or 0,
                "tokens_out": rec.get("tokens_out") or 0,
                "reasoning_tokens": rec.get("reasoning_tokens") or 0,
            },
            "publish": None,
            "verdict": None,
            "result_summary": None,
            "error": None,
        }, label)
        by_issue[issue_num] = synth
        items.append(synth)

    items.sort(key=lambda r: (r.get("status") not in ("running", "publishing", "queued"), -(r.get("updated_at") or 0)))
    return by_issue, items


def _gd2_progress_for_ref(ref, root=GD2_TICKETS_ROOT, state_path=GD2_STATE_PATH):
    if not ref:
        return None
    _, label, _ = pricing_catalog.normalize_ticket_ref(ref)
    if not label or not label.startswith("#") or not label[1:].isdigit():
        return None
    issue_num = int(label[1:])
    by_issue, _ = _gd2_progress_index(root, state_path)
    return by_issue.get(issue_num)


def _round_detail(db, row, now, *, messages=None):
    ids = _list_json(row["message_ids"])
    if messages is None:
        messages = _messages(db, row, ids, include_text=True)
    run = _summary(db, row, now, ids=ids, messages=messages)
    run.update({key: row[key] for key in DETAIL_FIELDS})
    if run["phase"] == "code_repro" and "effort" in row.keys() and row["effort"] in EFFORT_VALUES:
        run["effort"] = row["effort"]
    if row["id_space"] == "topic_ref":
        run["message_refs"] = ids
    if "code_precheck_json" in row.keys():
        run["code_precheck"] = _parse_json(row["code_precheck_json"])
    if _columns(db, "classification_run_sources"):
        from .admin_journey import journey
        run["journey"] = journey(db, row)
    gd2_ref = run.get("ticket_ref") or run.get("ticket_url")
    if gd2_ref:
        run["gd2_progress"] = _gd2_progress_for_ref(gd2_ref)
    return run, messages, row["proposal_json"], row["outcomes_json"], _step_rows(db, row["run_id"])


def _detail(db, run_id, now):
    key = _thread_key(_columns(db, "classification_runs"))
    rows = db.execute(
        f"SELECT *, COUNT(*) OVER() AS total_rounds FROM classification_runs "
        f"WHERE {_thread_members(key)} ORDER BY run_id DESC LIMIT ?",
        (_thread_root(db, run_id, key), THREAD_ROUND_LIMIT),
    ).fetchall()
    if rows:
        return ([_round_detail(db, row, now) for row in reversed(rows)],
                rows[0]["total_rounds"] - len(rows))
    return None


_BATCH_SUMMARY = """SELECT b.batch_id,b.chat_id,b.chat_label,b.started_at,b.status,
    (SELECT COUNT(*) FROM collection_batch_messages m WHERE m.batch_id=b.batch_id) AS message_count
    FROM collection_batches b"""


def _batches(db):
    if not _columns(db, "collection_batches"):
        return {"batches": []}
    by_activity = _BATCH_SUMMARY + """
        WHERE (b.status IN ('collecting','queued','processing')) = ?
        ORDER BY b.started_at DESC,b.batch_id DESC"""
    batches = [dict(row) for row in db.execute(by_activity, (1,))]
    batches.extend(dict(row) for row in db.execute(by_activity + " LIMIT ?", (0, PAGE_SIZE)))
    return {"batches": batches}


def _batch_detail(db, batch_id):
    if not batch_id or len(batch_id) > 128 or not _columns(db, "collection_batches"):
        return None
    batch = db.execute(_BATCH_SUMMARY + " WHERE b.batch_id=?", (batch_id,)).fetchone()
    if batch is None:
        return None
    chat_id = batch["chat_id"]
    rows = db.execute("""SELECT bm.message_id,m.received_at,m.sender_name,m.text,m.decision,m.issue_url
        FROM collection_batch_messages bm
        LEFT JOIN messages m ON m.chat_id=? AND m.message_id=bm.message_id
        WHERE bm.batch_id=? ORDER BY bm.ordinal""", (chat_id, batch_id))
    messages = {}
    batch_ticket_refs = []
    for row in rows:
        message = dict(row, run_ids=[])
        issue_url = message.pop("issue_url", None)
        if issue_url:
            batch_ticket_refs.append(issue_url)
        message["received_at"] = _timestamp(message["received_at"])
        messages[row["message_id"]] = message
    batch_run_ids = set()
    if _columns(db, "classification_run_sources"):
        # Drive the lookup from batch members so polling never scans a chat's history.
        links = db.execute("""SELECT DISTINCT bm.message_id,s.run_id
            FROM collection_batch_messages bm
            CROSS JOIN classification_run_sources s ON s.chat_id=? AND s.message_id=bm.message_id
            JOIN classification_runs r ON r.run_id=s.run_id
            WHERE bm.batch_id=? ORDER BY s.run_id""", (chat_id, batch_id))
        for row in links:
            messages[row["message_id"]]["run_ids"].append(row["run_id"])
            batch_run_ids.add(row["run_id"])
    cost_summary = {
        "cost_usd": 0.0, "tokens_in": 0, "tokens_out": 0, "cache_hit_tokens": 0,
        "runs_count": len(batch_run_ids), "billing_mode": "zero",
        "billing_label": pricing_catalog.BILLING_LABELS["zero"],
        "gd1_cost_usd": 0.0, "gd1_runs": 0, "gd1_tokens_in": 0, "gd1_cache_hit_tokens": 0, "gd1_tokens_out": 0,
        "gd2_cost_usd": 0.0, "gd2_tickets": [], "gd2_tokens_in": 0, "gd2_cache_hit_tokens": 0, "gd2_tokens_out": 0,
        "total_cost_usd": 0.0, "total_tokens_in": 0, "total_cache_hit_tokens": 0, "total_tokens_out": 0,
        "cache_hit_rate": 0.0,
    }
    modes = set()
    if batch_run_ids:
        placeholders = ",".join("?" for _ in batch_run_ids)
        run_rows = db.execute(
            f"SELECT provider, model, tokens_in, tokens_out, cache_hit_tokens, reasoning_tokens, created_at, ticket_ref "
            f"FROM classification_runs WHERE run_id IN ({placeholders})",
            tuple(batch_run_ids),
        ).fetchall()
        gd1_cost = 0.0
        for r in run_rows:
            if r["ticket_ref"]:
                batch_ticket_refs.append(r["ticket_ref"])
            est = _run_cost(r)
            if est["cost_usd"] is not None:
                gd1_cost += est["cost_usd"]
            if est["billing_mode"] != "zero":
                modes.add(est["billing_mode"])
                cost_summary["gd1_runs"] += 1
            cost_summary["gd1_tokens_in"] += int(r["tokens_in"] or 0)
            cost_summary["gd1_tokens_out"] += int(r["tokens_out"] or 0)
            cost_summary["gd1_cache_hit_tokens"] += int(r["cache_hit_tokens"] or 0)
        cost_summary["gd1_cost_usd"] = round(gd1_cost, 8)

    gd2_issues = []
    seen_issues = set()
    for ref in batch_ticket_refs:
        _, label, _ = pricing_catalog.normalize_ticket_ref(ref)
        if label and label.startswith("#") and label[1:].isdigit():
            num = int(label[1:])
            if num not in seen_issues:
                seen_issues.add(num)
                gd2_issues.append(num)
    if gd2_issues:
        by_issue, _ = _gd2_progress_index()
        gd2_cost = 0.0
        for num in gd2_issues:
            prog = by_issue.get(num)
            if not prog:
                continue
            cost_summary["gd2_tickets"].append(f"#{num}")
            usage = prog.get("usage") if isinstance(prog.get("usage"), dict) else {}
            cost_summary["gd2_tokens_in"] += int(usage.get("tokens_in") or 0)
            cost_summary["gd2_cache_hit_tokens"] += int(usage.get("cache_hit_tokens") or 0)
            cost_summary["gd2_tokens_out"] += int(usage.get("tokens_out") or 0)
            est = prog.get("cost_estimate") if isinstance(prog.get("cost_estimate"), dict) else {}
            if est.get("cost_usd") is not None:
                gd2_cost += float(est["cost_usd"])
            if est.get("billing_mode") and est["billing_mode"] != "zero":
                modes.add(est["billing_mode"])
        cost_summary["gd2_cost_usd"] = round(gd2_cost, 8)

    cost_summary["total_cost_usd"] = round(cost_summary["gd1_cost_usd"] + cost_summary["gd2_cost_usd"], 8)
    cost_summary["total_tokens_in"] = cost_summary["gd1_tokens_in"] + cost_summary["gd2_tokens_in"]
    cost_summary["total_cache_hit_tokens"] = cost_summary["gd1_cache_hit_tokens"] + cost_summary["gd2_cache_hit_tokens"]
    cost_summary["total_tokens_out"] = cost_summary["gd1_tokens_out"] + cost_summary["gd2_tokens_out"]
    cost_summary["cache_hit_rate"] = round(
        (cost_summary["total_cache_hit_tokens"] / cost_summary["total_tokens_in"]) * 100.0, 1
    ) if cost_summary["total_tokens_in"] > 0 else 0.0
    cost_summary["cost_usd"] = cost_summary["total_cost_usd"]
    cost_summary["tokens_in"] = cost_summary["total_tokens_in"]
    cost_summary["cache_hit_tokens"] = cost_summary["total_cache_hit_tokens"]
    cost_summary["tokens_out"] = cost_summary["total_tokens_out"]
    if len(modes) == 1:
        mode = next(iter(modes))
        cost_summary["billing_mode"] = mode
        cost_summary["billing_label"] = pricing_catalog.BILLING_LABELS.get(mode, mode)
    elif modes:
        cost_summary["billing_mode"] = "mixed"
        cost_summary["billing_label"] = "Nhiều nền tảng"
    return {"batch": dict(batch), "messages": list(messages.values()), "cost_summary": cost_summary}


def _load_gd2_usage(path, cutoff):
    records = []
    if not path or not path.exists():
        return records
    try:
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                ts = _timestamp(entry.get("ts"))
                if ts is None:
                    continue
                if cutoff is not None and ts < cutoff:
                    continue
                records.append({
                    "id": f"gd2:{entry.get('ticket_key') or entry.get('ticket_ref') or int(ts)}:{int(ts)}",
                    "run_id": None,
                    "ts": ts,
                    "stage": "gd2",
                    "phase": entry.get("phase") or "gd2_qa",
                    "provider": entry.get("provider"),
                    "model": entry.get("model"),
                    "model_calls": int(entry.get("model_calls") or 0),
                    "latency_ms": entry.get("latency_ms"),
                    "final_state": "PUBLISHED" if entry.get("published") else "DONE",
                    "decision_rule": entry.get("intent"),
                    "ticket_ref": entry.get("ticket_ref") or entry.get("ticket_key"),
                    "tokens_in": int(entry.get("tokens_in") or 0),
                    "cache_hit_tokens": int(entry.get("cache_hit_tokens") or 0),
                    "tokens_out": int(entry.get("tokens_out") or 0),
                    "reasoning_tokens": int(entry.get("reasoning_tokens") or 0),
                })
    except OSError:
        return []
    return records


def _costs(db, query, now, *, gd2_usage_path=GD2_USAGE_PATH):
    params = parse_qs(query, keep_blank_values=True, max_num_fields=16)
    days_raw = params.get("days", ["7"])[0]
    days = _bounded_int(days_raw, minimum=0, maximum=3650)
    stage_filter = params.get("stage", ["all"])[0].strip().lower()
    if stage_filter not in ("all", "gd1", "gd2"):
        raise ValueError()
    limit = _bounded_int(params.get("limit", [str(COST_RECENT_LIMIT)])[0], minimum=1, maximum=COST_RECENT_MAX)
    cutoff = None if days == 0 else now - days * 86400

    turns = []
    if stage_filter in ("all", "gd1") and _columns(db, "classification_runs"):
        where = " WHERE created_at >= ?" if cutoff is not None else ""
        sql_params = (cutoff,) if cutoff is not None else ()
        rows = db.execute(
            "SELECT run_id, created_at, phase, mode, provider, model, model_calls, latency_ms, "
            "final_state, decision_rule, ticket_ref, tokens_in, cache_hit_tokens, tokens_out, reasoning_tokens "
            f"FROM classification_runs{where} ORDER BY created_at DESC, run_id DESC",
            sql_params,
        ).fetchall()
        for r in rows:
            turns.append({
                "id": f"gd1:{r['run_id']}",
                "run_id": r["run_id"],
                "ts": float(r["created_at"]) if r["created_at"] is not None else 0.0,
                "stage": "gd1",
                "phase": r["phase"],
                "provider": r["provider"],
                "model": r["model"],
                "model_calls": int(r["model_calls"] or 0),
                "latency_ms": r["latency_ms"],
                "final_state": r["final_state"],
                "decision_rule": r["decision_rule"],
                "ticket_ref": r["ticket_ref"],
                "tokens_in": int(r["tokens_in"] or 0),
                "cache_hit_tokens": int(r["cache_hit_tokens"] or 0),
                "tokens_out": int(r["tokens_out"] or 0),
                "reasoning_tokens": int(r["reasoning_tokens"] or 0),
            })

    if stage_filter in ("all", "gd2"):
        turns.extend(_load_gd2_usage(gd2_usage_path, cutoff))

    turns.sort(key=lambda item: (item["ts"], item["run_id"] or 0), reverse=True)

    summary = {
        "days": days,
        "stage": stage_filter,
        "total_cost_usd": 0.0,
        "api_cost_usd": 0.0,
        "oauth_equivalent_usd": 0.0,
        "total_turns": len(turns),
        "model_turns": 0,
        "zero_token_turns": 0,
        "unknown_model_turns": 0,
        "tokens_in": 0,
        "cache_hit_tokens": 0,
        "tokens_out": 0,
        "reasoning_tokens": 0,
        "cache_hit_rate": 0.0,
        "avg_cost_per_model_turn": 0.0,
    }
    by_stage = {}
    for st_key in (("gd1", "gd2") if stage_filter == "all" else (stage_filter,)):
        by_stage[st_key] = {
            "stage": st_key,
            "stage_label": pricing_catalog.STAGE_LABELS[st_key],
            "turns": 0,
            "model_turns": 0,
            "zero_token_turns": 0,
            "tokens_in": 0,
            "cache_hit_tokens": 0,
            "tokens_out": 0,
            "reasoning_tokens": 0,
            "cost_usd": 0.0,
            "api_cost_usd": 0.0,
            "oauth_equivalent_usd": 0.0,
        }
    by_activity = {}
    by_model = {}
    by_ticket = {}
    recent_turns = []

    for turn in turns:
        stage, act_key, act_label = pricing_catalog.activity_info(turn["phase"], turn["stage"])
        est = pricing_catalog.estimate_cost(
            turn["provider"],
            turn["model"],
            turn["tokens_in"],
            turn["tokens_out"],
            cache_hit=turn["cache_hit_tokens"],
            reasoning_tokens=turn["reasoning_tokens"],
            ts=turn["ts"],
        )
        cost = est["cost_usd"]
        mode = est["billing_mode"]
        is_zero = mode == "zero"

        summary["tokens_in"] += turn["tokens_in"]
        summary["cache_hit_tokens"] += turn["cache_hit_tokens"]
        summary["tokens_out"] += turn["tokens_out"]
        summary["reasoning_tokens"] += turn["reasoning_tokens"]
        if is_zero:
            summary["zero_token_turns"] += 1
        else:
            summary["model_turns"] += 1
        if mode == "unknown":
            summary["unknown_model_turns"] += 1
        if cost is not None:
            summary["total_cost_usd"] += cost
            if mode == "api":
                summary["api_cost_usd"] += cost
            elif mode == "oauth_equivalent":
                summary["oauth_equivalent_usd"] += cost

        st_row = by_stage.get(stage)
        if st_row is not None:
            st_row["turns"] += 1
            if is_zero:
                st_row["zero_token_turns"] += 1
            else:
                st_row["model_turns"] += 1
            st_row["tokens_in"] += turn["tokens_in"]
            st_row["cache_hit_tokens"] += turn["cache_hit_tokens"]
            st_row["tokens_out"] += turn["tokens_out"]
            st_row["reasoning_tokens"] += turn["reasoning_tokens"]
            if cost is not None:
                st_row["cost_usd"] += cost
                if mode == "api":
                    st_row["api_cost_usd"] += cost
                elif mode == "oauth_equivalent":
                    st_row["oauth_equivalent_usd"] += cost

        t_key, t_label, t_url = pricing_catalog.normalize_ticket_ref(turn["ticket_ref"])
        if t_key is not None:
            trow = by_ticket.get(t_key)
            if trow is None:
                trow = {
                    "ticket_key": t_key,
                    "ticket_label": t_label,
                    "ticket_url": t_url,
                    "latest_ts": turn["ts"],
                    "latest_run_id": turn["run_id"],
                    "gd1_turns": 0,
                    "gd1_cost_usd": 0.0,
                    "gd1_tokens_in": 0,
                    "gd1_tokens_out": 0,
                    "gd2_turns": 0,
                    "gd2_cost_usd": 0.0,
                    "gd2_tokens_in": 0,
                    "gd2_tokens_out": 0,
                    "total_turns": 0,
                    "total_tokens_in": 0,
                    "total_cache_hit_tokens": 0,
                    "total_tokens_out": 0,
                    "total_cost_usd": 0.0,
                    "api_cost_usd": 0.0,
                    "oauth_equivalent_usd": 0.0,
                }
                by_ticket[t_key] = trow
            if t_url and not trow["ticket_url"]:
                trow["ticket_url"] = t_url
            if turn["ts"] > trow["latest_ts"]:
                trow["latest_ts"] = turn["ts"]
            if turn["run_id"] is not None and (trow["latest_run_id"] is None or turn["run_id"] > trow["latest_run_id"]):
                trow["latest_run_id"] = turn["run_id"]
            trow["total_turns"] += 1
            trow["total_tokens_in"] += turn["tokens_in"]
            trow["total_cache_hit_tokens"] += turn["cache_hit_tokens"]
            trow["total_tokens_out"] += turn["tokens_out"]
            if stage == "gd2":
                trow["gd2_turns"] += 1
                trow["gd2_tokens_in"] += turn["tokens_in"]
                trow["gd2_tokens_out"] += turn["tokens_out"]
                if cost is not None:
                    trow["gd2_cost_usd"] += cost
            else:
                trow["gd1_turns"] += 1
                trow["gd1_tokens_in"] += turn["tokens_in"]
                trow["gd1_tokens_out"] += turn["tokens_out"]
                if cost is not None:
                    trow["gd1_cost_usd"] += cost
            if cost is not None:
                trow["total_cost_usd"] += cost
                if mode == "api":
                    trow["api_cost_usd"] += cost
                elif mode == "oauth_equivalent":
                    trow["oauth_equivalent_usd"] += cost

        act = by_activity.get(act_key)
        if act is None:
            act = {
                "activity_key": act_key,
                "activity_label": act_label,
                "stage": stage,
                "turns": 0,
                "model_turns": 0,
                "zero_token_turns": 0,
                "tokens_in": 0,
                "cache_hit_tokens": 0,
                "tokens_out": 0,
                "reasoning_tokens": 0,
                "cost_usd": 0.0,
                "api_cost_usd": 0.0,
                "oauth_equivalent_usd": 0.0,
            }
            by_activity[act_key] = act
        act["turns"] += 1
        if is_zero:
            act["zero_token_turns"] += 1
        else:
            act["model_turns"] += 1
        act["tokens_in"] += turn["tokens_in"]
        act["cache_hit_tokens"] += turn["cache_hit_tokens"]
        act["tokens_out"] += turn["tokens_out"]
        act["reasoning_tokens"] += turn["reasoning_tokens"]
        if cost is not None:
            act["cost_usd"] += cost
            if mode == "api":
                act["api_cost_usd"] += cost
            elif mode == "oauth_equivalent":
                act["oauth_equivalent_usd"] += cost

        if not is_zero:
            model_name = est["pricing_model"] or turn["model"] or "Chưa rõ"
            prov_name = turn["provider"] or est["platform"] or "unknown"
            mkey = (prov_name, model_name, mode)
            mrow = by_model.get(mkey)
            if mrow is None:
                card = next((c for c in pricing_catalog.RATE_CARDS if c.canonical == est["pricing_model"]), None)
                mrow = {
                    "provider": prov_name,
                    "model": model_name,
                    "platform_label": est["platform_label"] or prov_name,
                    "billing_mode": mode,
                    "billing_label": est["billing_label"],
                    "rate_in": card.input_per_1m if card else None,
                    "rate_cache": card.cache_hit_per_1m if card else None,
                    "rate_out": card.output_per_1m if card else None,
                    "off_peak_multiplier": card.off_peak_multiplier if card else 1.0,
                    "turns": 0,
                    "tokens_in": 0,
                    "cache_hit_tokens": 0,
                    "tokens_out": 0,
                    "reasoning_tokens": 0,
                    "cost_usd": 0.0,
                }
                by_model[mkey] = mrow
            mrow["turns"] += 1
            mrow["tokens_in"] += turn["tokens_in"]
            mrow["cache_hit_tokens"] += turn["cache_hit_tokens"]
            mrow["tokens_out"] += turn["tokens_out"]
            mrow["reasoning_tokens"] += turn["reasoning_tokens"]
            if cost is not None:
                mrow["cost_usd"] += cost

        if len(recent_turns) < limit:
            recent_turns.append({
                "id": turn["id"],
                "run_id": turn["run_id"],
                "ts": turn["ts"],
                "stage": stage,
                "activity_key": act_key,
                "activity_label": act_label,
                "provider": turn["provider"],
                "model": turn["model"],
                "pricing_model": est["pricing_model"],
                "platform_label": est["platform_label"],
                "model_calls": turn["model_calls"],
                "latency_ms": turn["latency_ms"],
                "final_state": turn["final_state"],
                "decision_rule": turn["decision_rule"],
                "ticket_ref": turn["ticket_ref"],
                "tokens_in": turn["tokens_in"],
                "cache_hit_tokens": turn["cache_hit_tokens"],
                "tokens_out": turn["tokens_out"],
                "reasoning_tokens": turn["reasoning_tokens"],
                "cost_usd": cost,
                "billing_mode": mode,
                "billing_label": est["billing_label"],
                "peak": est["peak"],
            })

    summary["total_cost_usd"] = round(summary["total_cost_usd"], 6)
    summary["api_cost_usd"] = round(summary["api_cost_usd"], 6)
    summary["oauth_equivalent_usd"] = round(summary["oauth_equivalent_usd"], 6)
    summary["cache_hit_rate"] = round(
        (summary["cache_hit_tokens"] / summary["tokens_in"]) * 100.0, 1
    ) if summary["tokens_in"] > 0 else 0.0
    summary["avg_cost_per_model_turn"] = round(
        summary["total_cost_usd"] / summary["model_turns"], 6
    ) if summary["model_turns"] > 0 else 0.0

    activity_rows = []
    for act in by_activity.values():
        act["cost_usd"] = round(act["cost_usd"], 6)
        act["api_cost_usd"] = round(act["api_cost_usd"], 6)
        act["oauth_equivalent_usd"] = round(act["oauth_equivalent_usd"], 6)
        act["avg_cost_usd"] = round(act["cost_usd"] / act["model_turns"], 6) if act["model_turns"] > 0 else 0.0
        activity_rows.append(act)
    activity_rows.sort(key=lambda r: (r["cost_usd"], r["turns"]), reverse=True)

    model_rows = []
    for mrow in by_model.values():
        mrow["cost_usd"] = round(mrow["cost_usd"], 6)
        mrow["cache_hit_rate"] = round(
            (mrow["cache_hit_tokens"] / mrow["tokens_in"]) * 100.0, 1
        ) if mrow["tokens_in"] > 0 else 0.0
        mrow["avg_cost_usd"] = round(mrow["cost_usd"] / mrow["turns"], 6) if mrow["turns"] > 0 else 0.0
        model_rows.append(mrow)
    model_rows.sort(key=lambda r: (r["cost_usd"], r["turns"]), reverse=True)

    stage_rows = []
    for st_row in by_stage.values():
        st_row["cost_usd"] = round(st_row["cost_usd"], 6)
        st_row["api_cost_usd"] = round(st_row["api_cost_usd"], 6)
        st_row["oauth_equivalent_usd"] = round(st_row["oauth_equivalent_usd"], 6)
        st_row["cache_hit_rate"] = round(
            (st_row["cache_hit_tokens"] / st_row["tokens_in"]) * 100.0, 1
        ) if st_row["tokens_in"] > 0 else 0.0
        st_row["avg_cost_usd"] = round(st_row["cost_usd"] / st_row["model_turns"], 6) if st_row["model_turns"] > 0 else 0.0
        stage_rows.append(st_row)

    ticket_rows = []
    for trow in by_ticket.values():
        trow["gd1_cost_usd"] = round(trow["gd1_cost_usd"], 6)
        trow["gd2_cost_usd"] = round(trow["gd2_cost_usd"], 6)
        trow["total_cost_usd"] = round(trow["total_cost_usd"], 6)
        trow["api_cost_usd"] = round(trow["api_cost_usd"], 6)
        trow["oauth_equivalent_usd"] = round(trow["oauth_equivalent_usd"], 6)
        ticket_rows.append(trow)
    ticket_rows.sort(key=lambda r: (r["latest_ts"], r["total_cost_usd"]), reverse=True)
    ticket_totals = {
        "ticket_count": len(ticket_rows),
        "gd1_cost_usd": round(sum(r["gd1_cost_usd"] for r in ticket_rows), 6),
        "gd2_cost_usd": round(sum(r["gd2_cost_usd"] for r in ticket_rows), 6),
        "total_cost_usd": round(sum(r["total_cost_usd"] for r in ticket_rows), 6),
        "avg_cost_per_ticket": round(
            sum(r["total_cost_usd"] for r in ticket_rows) / len(ticket_rows), 6
        ) if ticket_rows else 0.0,
    }

    return {
        "summary": summary,
        "by_stage": stage_rows,
        "by_activity": activity_rows,
        "by_ticket": ticket_rows[:100],
        "ticket_totals": ticket_totals,
        "by_model": model_rows,
        "recent_turns": recent_turns,
        "rate_cards": pricing_catalog.rate_cards_public(),
    }


def _exact_round(db, run_id, now):
    columns = _columns(db, "classification_runs")
    if not columns:
        return None
    row = db.execute("SELECT * FROM classification_runs WHERE run_id=?", (run_id,)).fetchone()
    if row is None:
        return None
    key = _thread_key(columns)
    thread = _thread_root(db, run_id, key)
    round_index = db.execute(
        f"SELECT COUNT(*) FROM classification_runs WHERE {_thread_members(key)} AND run_id<=?",
        (thread, run_id),
    ).fetchone()[0]
    inputs = _indexed_messages(db, row)
    return {**_format_round(_round_detail(db, row, now, messages=inputs or None)), "round_index": round_index}


def _format_round(detail):
    run, messages, proposal, outcomes, step_rows = detail
    run.update(proposal=_parse_json(proposal), outcomes=_parse_json(outcomes))
    if "code_precheck" in run or run["decision_rule"] or any(
        isinstance(group, dict) and group.get("rule")
        for group in (run["outcomes"] if isinstance(run["outcomes"], list) else ())
    ):
        _present_rules(run)
    for message in messages:
        message.pop("chat_username")
        message["received_at"] = _timestamp(message["received_at"])
    return {"run": run, "inputs": messages, "steps": _steps(*step_rows)}


def _rule_label(code, text=None, *, name=None):
    if not isinstance(code, str) or not code:
        return None
    return f"{code} · {name or RULE_NAMES.get(code, 'Quy tắc xử lý')} · {text or 'Không có nguyên văn trong nhật ký'}"


def _present_rules(run):
    trace = run.get("code_precheck")
    trace = trace if isinstance(trace, dict) else {}
    decided = trace.get("decided_rule")
    checks = trace.get("checks")
    checks = [check for check in checks if isinstance(check, dict) and isinstance(check.get("rule"), str)
              ] if isinstance(checks, list) else []
    match = next((check for check in checks if check["rule"] == decided), {})
    name = match.get("name") or (RULE_NAMES.get(decided, "Quy tắc xử lý") if isinstance(decided, str) else None)
    rule_text = trace.get("rule_text")
    reason = trace.get("reason") or "Chưa ghi lý do"
    if trace.get("handled_by_code") is True:
        rule = f"{decided} · {name}" if name else "Chưa ghi luật"
        run["precheck_summary"] = f"Code đã quyết — {rule}: {reason}"
        run["precheck_rule"] = _rule_label(decided, rule_text, name=name)
    elif trace.get("handled_by_code") is False:
        run["precheck_summary"] = f"Code không xử lý được — Lý do: {reason} ⇒ Gửi lên trợ lý"
    run["precheck_checks"] = [
        dict(check, rule_display=_rule_label(check["rule"],
             rule_text if check["rule"] == decided else check.get("rule_text"), name=check.get("name")))
        for check in checks
    ]
    main_rule = run["decision_rule"]
    outcomes = run["outcomes"]
    groups = [group for group in outcomes if isinstance(group, dict)] if isinstance(outcomes, list) else []
    matching = next((group for group in groups if group.get("rule") == main_rule and group.get("rule_text")), {})
    run["rule_display"] = _rule_label(main_rule, matching.get("rule_text") or (rule_text if main_rule == decided else None),
                                      name=name if main_rule == decided else None)
    run["outcome_rule_displays"] = [
        _rule_label(group.get("rule"), group.get("rule_text"),
                    name=name if group.get("rule") == decided else None) for group in groups
    ]


def _format_detail(detail):
    items, offset = detail
    rounds = [_format_round(item) for item in items]
    if offset:
        for index, entry in enumerate(rounds, offset + 1):
            entry["round_index"] = index
    latest = rounds[-1]
    if len(rounds) == 1 and "code_precheck" not in latest["run"]:
        return latest  # Preserve the historical response on a legacy database.
    return {**latest, "rounds": rounds, "truncated": bool(offset)}


def _recent_signatures(db, cursor, now):
    key = _thread_key(_columns(db, "classification_runs"))
    return {
        row["run_id"]: tuple(row[field] for field in (*UPDATE_FIELDS, "thread_id"))
        for row in db.execute(
            f"SELECT run_id, {', '.join(UPDATE_FIELDS)}, {key} AS thread_id FROM classification_runs "
            "WHERE created_at >= ? AND run_id <= ?",
            (now - UPDATE_WINDOW, cursor),
        )
    }


def _static_file(name):
    return resources.files(__package__).joinpath("admin_static", name).read_bytes()


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _secret_status(store, required, session_path, now, codex=None):
    # The admin process cannot read the root-only codex-auth metadata: its row comes from the
    # helper's `codex` block (None keeps the store's own best-effort read).
    rows = store.status(required, metadata_only=True, today=datetime.fromtimestamp(now).date(),
                        codex=codex)
    session_state = "missing"
    if session_path:
        try:
            session_state = "ok" if stat.S_ISREG(Path(session_path).stat().st_mode) else "bad_mode"
        except FileNotFoundError:
            pass
        except OSError:
            session_state = "bad_mode"
    return {
        "secrets": rows,
        "telegram_session": {
            "state": session_state, "status": STATUS_LABELS[session_state],
            "command": "sudo -u tglistener tg-triage login",
        },
    }


def _enum(value, choices):
    if not isinstance(value, str) or value not in choices:
        raise ValueError()
    return value


def _stamp(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError()
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError()
    return stamp.astimezone(timezone.utc).isoformat()


def _ref(value):
    if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32,64}", value)):
        raise ValueError()
    return value


def _pid(value):
    if value is not None and (type(value) is not int or not 0 < value < 2**31):
        raise ValueError()
    return value


def _bool(value):
    if type(value) is not bool:
        raise ValueError()
    return value


def _actor(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]{0,127}", value):
        raise ValueError()
    return value


def _public_job(job, expected_id=None):
    """Project only fields in the browser contract, even for a malformed helper response."""
    job_id = job["id"]
    if not secret_ipc.valid_id(job_id) or (expected_id is not None and job_id != expected_id):
        raise ValueError()
    actor = job["actor"]
    if not isinstance(actor, str) or not re.fullmatch(r"admin-ui\.[0-9a-f]{12}", actor):
        raise ValueError()
    name = _enum(job["name"], secret_ipc.WRITE_NAMES)
    action = _enum(job["action"], secret_ipc.JOB_OPS)
    stored = _bool(job["stored"])
    if action == "check" and (name not in secret_ipc.MODEL_NAMES or stored):
        raise ValueError()
    phase = _enum(job["phase"], secret_ipc.PHASES)
    check = job["check"]
    result = job["result"]
    if (phase == "done") != (result is not None):
        raise ValueError()
    if check is not None:
        check = _enum(check, secret_ipc.CHECKS)
    if result is not None:
        effective = result["effective"]
        outcomes = secret_ipc.MODEL_CHECK_OUTCOMES if action == "check" else secret_ipc.OUTCOMES
        result = {
            "code": _enum(result["code"], outcomes),
            "unit_pid": _pid(result["unit_pid"]),
            "effective": None if effective is None else _enum(effective, ("now", "next_start")),
        }
    public = {
        "id": job_id, "name": name, "action": action, "actor": actor,
        "phase": phase, "stored": stored, "check": check,
        "started_at": _stamp(job["started_at"]), "finished_at": _stamp(job["finished_at"]),
        "result": result,
    }
    failed = job.get("failed_probe")
    if failed is not None and name in workflows.WORKFLOWS and check in workflows.PROBE_FAILURES:
        public["failed_probe"] = {"slot": _enum(failed["slot"], workflows.SLOTS),
                                  "connection": _enum(failed["connection"], workflows.CONNECTIONS)}
    if name == CODEX_MODEL_NAME and job.get("failed_slot") is not None and check in MODEL_CHECK_FAILURES:
        public["failed_slot"] = _enum(job["failed_slot"], workflows.SLOTS)
    return public


def _public_history(entries):
    if type(entries) is not list:
        raise ValueError()
    history = []
    for entry in entries[:10]:
        name = _enum(entry["name"], RESOURCE_LABELS)
        public = {
            "ts": _stamp(entry["ts"]), "action": _enum(entry["action"], ("set", "rollback", "migrate")),
            "name": name, "actor": _actor(entry["actor"]),
            "source": _enum(entry["source"], ("cli", "ui", "migrate")),
            "result": _enum(entry["result"], secret_ipc.OUTCOMES),
        }
        model = entry.get("model")
        if name == CODEX_MODEL_NAME and isinstance(model, str) and MODEL_RE.fullmatch(model):
            public["model"] = model
            if entry.get("effort") in EFFORT_VALUES:
                public["effort"] = entry["effort"]
        history.append(public)
    return history


def _public_codex(value):
    """Project the helper's codex-auth account block; a malformed block is hidden, never forwarded."""
    try:
        if value is None:
            return None
        account, plan, verified = value["account"], value["plan"], value["verified_at"]
        if account is not None and not (isinstance(account, str)
                                        and re.fullmatch(r"[^\s@]\*\*\*@[^\s@]{1,255}", account)):
            raise ValueError()
        if plan is not None and not (isinstance(plan, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,32}", plan)):
            raise ValueError()
        if verified is not None and not (isinstance(verified, str)
                                         and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", verified)):
            raise ValueError()
        return {"configured": _bool(value["configured"]), "account": account, "plan": plan,
                "verified_at": verified, "previous_available": _bool(value["previous_available"])}
    except (KeyError, TypeError, ValueError):
        return None


CODEX_EFFORT_FIELDS = ("default_effort", "efforts", "selected_effort", "effective_effort", "previous_effort")


def _public_codex_effort(value, status):
    efforts = value["efforts"]
    if type(efforts) is not list or len(efforts) > len(EFFORT_VALUES):
        raise ValueError()
    efforts = [_enum(effort, EFFORT_VALUES) for effort in efforts]
    if len(efforts) != len(set(efforts)):
        raise ValueError()
    fields = {"efforts": efforts}
    for name in CODEX_EFFORT_FIELDS:
        if name != "efforts":
            effort = value[name]
            fields[name] = None if effort is None else _enum(effort, EFFORT_VALUES)
    default, selected, effective, previous = (fields[name] for name in (
        "default_effort", "selected_effort", "effective_effort", "previous_effort"))
    active = status["selected_state"] == "ok"
    if (default is not None and default not in efforts
            or (selected is not None and status["selected"] is None)
            or (previous is not None and status["previous"] is None)
            or (active and selected is not None and selected not in efforts)
            or effective != (selected if active and selected is not None else default)):
        raise ValueError()
    return fields


def _public_codex_model(value):
    def model_id(model):
        if not isinstance(model, str) or not MODEL_RE.fullmatch(model):
            raise ValueError()
        return model

    try:
        transport = _enum(value["transport"], ("app_server", "router"))
        allowed = value["allowed"]
        default, effective = value["default"], value["effective"]
        if type(allowed) is not list or len(allowed) > 8:
            raise ValueError()
        if transport == "router" and default == "":
            # The App Server default may be unset when only the router is configured.
            default = None
            effective = None if effective == "" else model_id(effective)
            if allowed == [""]:
                allowed = []
        else:
            default, effective = model_id(default), model_id(effective)
        allowed = [model_id(model) for model in allowed]
        selected, previous = value["selected"], value["previous"]
        custom_supported = _bool(value.get("custom_supported", False))
        selected_custom = custom_supported and _bool(value["selected_custom"])
        if selected_custom and selected is None:
            raise ValueError()
        if effective != default and effective not in allowed and not (
                selected_custom and value["selected_state"] == "ok" and effective == selected):
            raise ValueError()
        has_effort = any(key in value for key in CODEX_EFFORT_FIELDS)
        states = ("none", "ok", "not_allowed", "bad_format", "unreadable")
        if has_effort:
            states += ("effort_not_allowed",)
        status = {
            "transport": transport, "default": default, "allowed": allowed, "effective": effective,
            "selected": None if selected is None else model_id(selected),
            "selected_state": _enum(value["selected_state"], states),
            "updated_at": _stamp(value["updated_at"]),
            "previous": None if previous is None else model_id(previous),
        }
        if has_effort:
            status.update(_public_codex_effort(value, status))
        if custom_supported:
            status.update(custom_supported=True, selected_custom=selected_custom,
                          previous_custom=_bool(value["previous_custom"]))
        if "fallback_model" in value:
            fallback, previous_fallback = (value[key] for key in ("fallback_model", "previous_fallback_model"))
            for candidate, primary in ((fallback, effective), (previous_fallback, previous)):
                if candidate is not None and (model_id(candidate) == primary or primary is None):
                    raise ValueError()
            if fallback is not None and status["selected_state"] != "ok":
                raise ValueError()
            status.update(fallback_model=fallback, previous_fallback_model=previous_fallback)
            for field, candidate in (("fallback_effort", fallback), ("previous_fallback_effort", previous_fallback)):
                effort = value.get(field)
                if effort is not None and (candidate is None or not has_effort):
                    raise ValueError()
                status[field] = None if effort is None else _enum(effort, EFFORT_VALUES)
            if status["fallback_effort"] is not None and status["fallback_effort"] not in status["efforts"]:
                raise ValueError()
        return status
    except (KeyError, OverflowError, TypeError, ValueError):
        return None


def _public_helper_status(data):
    bot = data["bot"]
    model = data["model"]
    active = data["active_job"]
    helper = {"available": True, "write_ready": _bool(data["write_ready"])}
    reason = data.get("write_block_reason")
    if reason is not None:
        helper["write_block_reason"] = _enum(reason, AUDIT_BLOCK_MESSAGES)
        helper["write_ready"] = False
    if model is not None:
        base_url = model["base_url"]
        if not isinstance(base_url, str) or not 1 <= len(base_url) <= 2048:
            raise ValueError()
        url = urlsplit(base_url)
        if url.scheme not in ("http", "https") or not url.hostname or url.username is not None or url.query or url.fragment:
            raise ValueError()
        model = {"provider": _enum(model["provider"], SUPPORTED_PROVIDERS),
                 "base_url": base_url, "ref": _ref(model["ref"])}
    return {
        "bot": {"state": _enum(bot["state"], ("running", "stopped", "transitioning", "unknown")),
                "pid": _pid(bot["pid"]), "instance": _ref(bot["instance"])},
        "model": model,
        "previous": {
            name: {"available": _bool(entry["available"]), "updated_at": _stamp(entry["updated_at"]),
                   "ref": _ref(entry["ref"])}
            for name, entry in data["previous"].items() if name in secret_ipc.WRITE_NAMES
        },
        "helper": helper,
        "codex": _public_codex(data.get("codex")),
        "codex_model": _public_codex_model(data.get("codex_model")),
        "workflow_models": _public_workflow_models(data.get("workflow_models")),
        "active_job": None if active is None else _public_job(active),
    }


def _public_workflow_models(value):
    if type(value) is not dict:
        return {}
    public = {}
    for name in workflows.WORKFLOWS:
        try:
            row = value[name]
            pair = row["pair"]
            connections = {}
            for connection in workflows.CONNECTIONS:
                entry = row["connections"][connection]
                ids, efforts = entry["models"], entry["efforts"]
                if type(ids) is not list or len(ids) > 16 or type(efforts) is not list or len(efforts) > 3:
                    raise ValueError()
                connections[connection] = {
                    "models": [workflows.model_id(connection, model) for model in ids],
                    "efforts": [_enum(effort, EFFORT_VALUES) for effort in efforts],
                }
            ref = _ref(row["ref"])
            if ref is None:
                raise ValueError()
            projected = {"pair": {slot: workflows.selection(pair[slot]) for slot in workflows.SLOTS},
                         "connections": connections, "ref": ref, "staged": _bool(row["staged"])}
            if name == workflows.LIMITS:
                projected["allowed"] = {slot: _bool(row["allowed"][slot]) for slot in workflows.SLOTS}
            if name == workflows.ASSISTANT:
                projected["app_server_live"] = _bool(row.get("app_server_live", False))
                projected["effective_app_server"] = workflows.selection(row.get("effective_app_server"))
            public[name] = projected
        except (KeyError, TypeError, ValueError):
            continue
    return public


class AdminServer(ThreadingHTTPServer):
    def __init__(self, address, db_path, password_hash_file, *, session_hours=12, clock=time.time,
                 secrets_store=None, required_secrets=frozenset(), telegram_session_path="",
                 secret_client=secret_ipc.request):
        host = ipaddress.IPv4Address(address[0])
        if not (host.is_loopback or host in ipaddress.IPv4Network("100.64.0.0/10")):
            raise ConfigError("admin.bind: expected a loopback or Tailscale IPv4 address and port")
        self.db_path = db_path
        self.clock = clock
        self.sessions = _Sessions(_read_password_hash(password_hash_file), session_hours * 3600, clock)
        self.secret_store = secrets_store
        self.required_secrets = required_secrets
        self.telegram_session_path = telegram_session_path
        self.secret_client = secret_client
        self.secret_posts = threading.BoundedSemaphore(2)
        self.streams = threading.BoundedSemaphore(4)
        super().__init__(address, _Handler)
        port = self.server_address[1]
        self.allowed_hosts = {f"{name}:{port}" for name in (str(host), "127.0.0.1", "localhost")}

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(5)
        return connection, address

    def handle_error(self, request, client_address):
        # A handler exception can include private data. Do not emit a traceback.
        pass


class _Handler(BaseHTTPRequestHandler):
    def parse_request(self):
        if not super().parse_request():
            return False
        hosts = self.headers.get_all("Host", [])
        if len(hosts) == 1 and hosts[0].lower() in self.server.allowed_hosts:
            return True
        self.close_connection = True
        self._json(403, {"error": "forbidden"})
        return False

    def log_message(self, format, *args):
        pass

    def end_headers(self):
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        super().end_headers()

    def send_error(self, code, message=None, explain=None):
        if code == 501 and self._path().startswith("/api/") and not self._authorized():
            return
        if code == 501 and (self._path() == "/api/secrets" or self._path().startswith(SECRET_PREFIX)):
            self._json(405, {"error": "bad_method"})
            return
        self._json(code, {"error": "not_found" if code == 404 else "bad_request"})

    def _respond(self, status, body=b"", content_type=None, *, cookie=None, retry_after=None, location=None):
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        if status != 204:
            self.send_header("Content-Length", str(len(body)))
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        if retry_after is not None:
            self.send_header("Retry-After", str(retry_after))
        if location is not None:
            self.send_header("Location", location)
        self.end_headers()
        if self.command != "HEAD" and body:
            self.wfile.write(body)

    def _json(self, status, value, **headers):
        self._respond(status, _json_bytes(value), "application/json; charset=utf-8", **headers)

    def _unavailable(self):
        self._json(503, {"error": "unavailable"}, retry_after=1)

    def _sid(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        return cookies["la_sid"].value if "la_sid" in cookies else None

    def _path(self):
        return self.path.partition("?")[0]

    def _authorized(self):
        if self.server.sessions.valid(self._sid()):
            return True
        self._json(401, {"error": "unauthorized"})
        return False

    def do_POST(self):
        path = self._path()
        if path in ("/api/login", "/api/logout"):
            origin = self.headers.get("Origin")
            if origin is not None and origin != "http://" + self.headers.get("Host", ""):
                self._json(403, {"error": "forbidden"})
                return
            if path == "/api/login":
                self._login()
            else:
                self.server.sessions.logout(self._sid())
                self._respond(204, cookie="la_sid=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/")
        elif path.startswith(SECRET_PREFIX):
            self._secret_post(path)
        elif not path.startswith("/api/") or self._authorized():
            self._json(404, {"error": "not_found"})

    def _login(self):
        password = None
        try:
            size = _bounded_int(self.headers.get("Content-Length", ""), maximum=MAX_LOGIN_BYTES)
            value = json.loads(self.rfile.read(size).decode("utf-8"))
            if isinstance(value, dict) and isinstance(value.get("password"), str):
                password = value["password"].encode("utf-8")
        except (ValueError, RecursionError):
            pass
        sid, retry = self.server.sessions.login(password, self.client_address[0])
        if retry:
            self._json(429, {"error": "locked", "retry_after": retry}, retry_after=retry)
        elif sid is None:
            self._json(401, {"error": "invalid"})
        else:
            self._respond(204, cookie=f"la_sid={sid}; HttpOnly; SameSite=Strict; Path=/")

    def _secret_error(self, code, retry_after=None, status=None):
        if status is None:
            if code not in SECRET_ERRORS:
                code = "helper_incompatible"
            status = SECRET_ERRORS[code]
        payload = {"error": code}
        if type(retry_after) is int and 0 < retry_after <= 3600:
            payload["retry_after"] = retry_after
            self._json(status, payload, retry_after=retry_after)
        else:
            self._json(status, payload)

    def _call_secret_helper(self, op, args=None):
        if self.server.secret_client is None:
            raise secret_ipc.RemoteError("helper_unavailable")
        return self.server.secret_client(op, {} if args is None else args)

    def _secret_summary(self):
        if self.server.secret_store is None:
            self._unavailable()
            return
        try:
            helper = _public_helper_status(self._call_secret_helper("status"))
        except (secret_ipc.RemoteError, AttributeError, KeyError, OverflowError, TypeError, ValueError):
            helper = dict(helper={"available": False, "write_ready": False},
                          bot={"state": "unknown", "pid": None, "instance": None},
                          model=None, previous={}, codex=None, codex_model=None, workflow_models={}, active_job=None)
        data = _secret_status(self.server.secret_store, self.server.required_secrets,
                              self.server.telegram_session_path, self.server.clock(), helper["codex"])
        data.update(helper)
        context = self.server.sessions.context(self._sid())
        if context is None:
            self._secret_error("unauthorized", status=401)
            return
        data["csrf_token"] = context[0]
        self._json(200, data)

    def _secret_get(self, path):
        if "?" in self.path:
            self._secret_error("bad_request")
            return
        try:
            if path == SECRET_PREFIX + "history":
                data = self._call_secret_helper("history")
                self._json(200, {"entries": _public_history(data["entries"])})
            elif path.startswith(SECRET_PREFIX + "jobs/"):
                job_id = path.removeprefix(SECRET_PREFIX + "jobs/")
                if not secret_ipc.valid_id(job_id):
                    self._secret_error("bad_request")
                    return
                data = self._call_secret_helper("job_status", {"id": job_id})
                self._json(200, {"job": _public_job(data["job"], job_id)})
            else:
                name, _, suffix = path.removeprefix(SECRET_PREFIX).partition("/")
                if ((name in secret_ipc.WRITE_NAMES and suffix in ("", "rollback"))
                        or (name == CODEX_MODEL_NAME and suffix == "check")):
                    self._secret_error("bad_method", status=405)
                else:
                    self._secret_error("unknown_secret")
        except secret_ipc.RemoteError as error:
            self._secret_error(error.code, error.retry_after)
        except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
            self._secret_error("helper_incompatible")

    def _secret_post(self, path):
        # Don't reuse the connection with an unread body on any early rejection.
        self.close_connection = True
        sid = self._sid()
        context = self.server.sessions.context(sid)
        if context is None:
            self._secret_error("unauthorized", status=401)
            return
        csrf, actor = context
        origins = self.headers.get_all("Origin", [])
        tokens = self.headers.get_all("X-CSRF-Token", [])
        if (origins != ["http://" + self.headers["Host"].lower()] or len(tokens) != 1
                or not re.fullmatch(r"[0-9a-f]{64}", tokens[0])
                or not hmac.compare_digest(tokens[0], csrf)):
            self._secret_error("csrf", status=403)
            return
        name, _, suffix = path.removeprefix(SECRET_PREFIX).partition("/")
        if "?" in self.path:
            self._secret_error("bad_request")
            return
        if path == SECRET_PREFIX + "history" or path.startswith(SECRET_PREFIX + "jobs/"):
            self._secret_error("bad_method", status=405)
            return
        paths = (SECRET_PREFIX + name, SECRET_PREFIX + name + "/rollback")
        if name in secret_ipc.MODEL_NAMES:
            paths += (SECRET_PREFIX + name + "/check",)
        if name not in secret_ipc.WRITE_NAMES or path not in paths:
            self._secret_error("unknown_secret")
            return
        ids = self.headers.get_all("Idempotency-Key", [])
        if len(ids) != 1 or not secret_ipc.valid_id(ids[0]):
            self._secret_error("bad_request")
            return
        if not self.server.secret_posts.acquire(blocking=False):
            self._secret_error("busy", retry_after=1)
            return
        try:
            self._admit_secret(sid, actor, ids[0], name, suffix or "set")
        finally:
            self.server.secret_posts.release()

    def _read_secret_body(self, limit):
        content = self.headers.get_all("Content-Type", [])
        if (len(content) != 1 or not re.fullmatch(r"application/json(?:;\s*charset=utf-8)?", content[0], re.I)
                or "Transfer-Encoding" in self.headers or "Content-Encoding" in self.headers):
            self._secret_error("unsupported_media_type", status=415)
            return None
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,20}", lengths[0]) or int(lengths[0]) < 1:
            self._secret_error("bad_request")
            return None
        size = int(lengths[0])
        if size > limit:
            self._secret_error("payload_too_large", status=413)
            return None
        received = bytearray()
        deadline = time.monotonic() + SECRET_BODY_SECONDS
        original_timeout = self.connection.gettimeout()
        try:
            while len(received) < size:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError()
                self.connection.settimeout(remaining)
                chunk = self.rfile.read1(size - len(received))
                if not chunk:
                    self._secret_error("bad_request")
                    return None
                received.extend(chunk)
        except TimeoutError:
            self._secret_error("request_timeout", status=408)
            return None
        except OSError:
            self._secret_error("bad_request")
            return None
        finally:
            self.connection.settimeout(original_timeout)
        return secret_ipc.decode_object(received)

    def _admit_secret(self, sid, actor, job_id, name, op):
        custom_choice = False
        changes_backup = False
        model_check = op == "check" and name in secret_ipc.MODEL_NAMES
        try:
            args = self._read_secret_body(
                secret_ipc.value_limit(name) if name == CODEX_AUTH else secret_ipc.MAX_FRAME)
            if args is None:
                return
            if {"actor", "id", "name"} & args.keys():
                self._secret_error("bad_request")
                return
            password = args.pop("confirm_password", None)
            if not model_check:
                if not isinstance(password, str):
                    self._secret_error("bad_request")
                    return
                password = password.encode("utf-8")
                if len(password) > MAX_CONFIRM_BYTES:
                    self._secret_error("bad_request")
                    return
            else:
                password = None  # Older Admin assets may still include this field.
            if name == CODEX_AUTH:
                # An account swap never restarts the bot; the next App Server connection picks it up.
                args.update(restart=False, bot_ref=None)
            if name == CODEX_MODEL_NAME:
                args.update(restart=False, bot_ref=None)
                if op in ("set", "check"):
                    args.update(verify=True, expires_at=None, model_ref=None)
            if name in workflows.WORKFLOWS:
                fields = {"prev_ref"} if op == "rollback" else {"value", "model_ref"}
                if args.keys() != fields:
                    raise secret_ipc.RemoteError("bad_request")
                args.update(restart=False, bot_ref=None)
                if op != "rollback":
                    args.update(verify=True, expires_at=None)
            args.update(id=job_id, name=name, actor=actor)
            secret_ipc.validate_args(op, args)
            if name == CODEX_MODEL_NAME and op in ("set", "check"):
                selection = parse_route(args["value"], allow_clear=True)
                _, _, custom_choice, backup, _ = selection
                clear_backup = args["value"].endswith(CLEAR_BACKUP)
                changes_backup = backup is not None or clear_backup
                args["value"] = format_route(*selection) + (CLEAR_BACKUP if clear_backup else "")
        except secret_ipc.RemoteError as error:
            self._secret_error(error.code, error.retry_after)
            return
        except UnicodeError:
            self._secret_error("bad_request")
            return
        correct, retry = True, None
        if not model_check:
            try:
                correct, retry = self.server.sessions.reauthenticate(password, self.client_address[0])
            finally:
                del password
        if not self.server.sessions.valid(sid):
            self._secret_error("unauthorized", status=401)
        elif retry:
            self._secret_error("locked", retry, status=429)
        elif not correct:
            self._secret_error("reauth_failed", status=401)
        else:
            try:
                if name == CODEX_MODEL_NAME:
                    status = self._call_secret_helper("status")
                    model = _public_codex_model(status.get("codex_model")) if isinstance(status, dict) else None
                    if model is None or "efforts" not in model:
                        raise secret_ipc.RemoteError("helper_incompatible")
                    if model["transport"] != "app_server":
                        raise secret_ipc.RemoteError("model_changed")
                    if ((op == "check" or custom_choice) and not model.get("custom_supported")
                            or changes_backup and "fallback_model" not in model):
                        raise secret_ipc.RemoteError("helper_incompatible")
                data = self._call_secret_helper(op, args)
                job = _public_job(data["job"], job_id)
                if (job["name"], job["action"]) != (name, op):
                    raise ValueError()
            except secret_ipc.RemoteError as error:
                self._secret_error(error.code, error.retry_after)
            except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
                self._secret_error("submission_unknown")
            else:
                if job["phase"] == "done":
                    self._json(200, {"job": job})
                else:
                    self._json(202, {"job": job}, location=SECRET_PREFIX + "jobs/" + job_id)
            finally:
                args.clear()

    def do_GET(self):
        path = self._path()
        if path in STATIC:
            filename, content_type = STATIC[path]
            try:
                body = _static_file(filename)
            except OSError:
                self._json(404, {"error": "not_found"})
            else:
                self._respond(200, body, content_type)
            return
        if path.startswith("/api/") and not self._authorized():
            return
        if path == "/api/me":
            self._json(200, {"ok": True, "server_time": self.server.clock(), "poll_ms": 1000})
            return
        if path == "/api/secrets":
            self._secret_summary()
            return
        if path.startswith(SECRET_PREFIX):
            self._secret_get(path)
            return
        if path == "/api/stream":
            self._stream()
            return
        if path == "/api/costs":
            try:
                with _read_database(self.server.db_path) as db:
                    value = _costs(db, self.path.partition("?")[2], self.server.clock())
            except ValueError:
                self._json(400, {"error": "bad_request"})
            except sqlite3.Error:
                self._unavailable()
            else:
                self._json(200, value)
            return
        if path == "/api/gd2/progress":
            _, items = _gd2_progress_index()
            self._json(200, {"items": items[:50], "server_time": self.server.clock()})
            return
        if path.startswith("/api/gd2/progress/"):
            ident = path.removeprefix("/api/gd2/progress/")
            if not (ident.isascii() and ident.isdecimal()):
                self._json(404, {"error": "not_found"})
                return
            by_issue, _ = _gd2_progress_index()
            item = by_issue.get(int(ident))
            self._json(200, {"progress": item, "server_time": self.server.clock()})
            return
        route, _, identifier = path.removeprefix("/api/").partition("/")
        if not path.startswith("/api/") or route not in ("runs", "batches", "rounds"):
            self._json(404, {"error": "not_found"})
            return
        try:
            with _read_database(self.server.db_path) as db:
                now = self.server.clock()
                if path == "/api/runs":
                    value = _runs(db, self.path.partition("?")[2], now)
                elif path == "/api/batches":
                    value = _batches(db)
                elif route == "batches":
                    value = _batch_detail(db, unquote(identifier))
                elif identifier.isascii() and identifier.isdecimal():
                    run_id = _bounded_int(identifier)
                    if route == "rounds":
                        value = _exact_round(db, run_id, now)
                    else:
                        detail = _detail(db, run_id, now)
                        value = _format_detail(detail) if detail is not None else None
                else:
                    value = None
        except ValueError:
            self._json(400 if path == "/api/runs" else 404,
                       {"error": "bad_request" if path == "/api/runs" else "not_found"})
            return
        except sqlite3.Error:
            self._unavailable()
            return
        if value is None:
            self._json(404, {"error": "not_found"})
        else:
            self._json(200, value)

    def _event(self, name, value, cursor):
        self.wfile.write(f"id: {cursor}\nevent: {name}\ndata: ".encode("ascii") + _json_bytes(value) + b"\n\n")
        self.wfile.flush()

    def _stream(self):
        if not self.server.streams.acquire(blocking=False):
            self._unavailable()
            return
        try:
            with suppress(OSError):
                self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            for name, value in (("TCP_KEEPIDLE", 10), ("TCP_KEEPINTVL", 5), ("TCP_KEEPCNT", 3),
                                ("TCP_USER_TIMEOUT", 30_000)):
                if hasattr(socket, name):
                    with suppress(OSError):
                        self.connection.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
            self._stream_events()
        except OSError:
            pass
        finally:
            self.server.streams.release()

    def _stream_events(self):
        deadline = time.monotonic() + STREAM_SECONDS
        sid = self._sid()
        try:
            resume = _bounded_int(self.headers.get("Last-Event-ID", ""), minimum=0)
        except ValueError:
            resume = None
        now = self.server.clock()
        try:
            with _read_database(self.server.db_path) as db:
                latest = db.execute("SELECT COALESCE(MAX(run_id), 0) FROM classification_runs").fetchone()[0]
                cursor = latest if resume is None else min(resume, latest)
                known = _recent_signatures(db, cursor, now)
        except sqlite3.Error:
            self._unavailable()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self._event("hello", {"server_time": now}, cursor)
        next_ping = time.monotonic() + PING_SECONDS
        while self.server.sessions.valid(sid):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            # This response owns the connection. Readability indicates a close
            # or another request, and either means this stream should end.
            if select.select([self.connection], [], [], min(POLL_SECONDS, remaining))[0]:
                return
            if time.monotonic() >= deadline or not self.server.sessions.valid(sid):
                return
            now = self.server.clock()
            try:
                with _read_database(self.server.db_path) as db:
                    events, next_known = self._poll(db, cursor, known, now)
            except sqlite3.Error:
                # Headers are already sent. Reconnect with Last-Event-ID.
                return
            for event, summary, event_cursor in events:
                if time.monotonic() >= deadline or not self.server.sessions.valid(sid):
                    return
                cursor = event_cursor
                self._event(event, summary, cursor)
            known = next_known
            if time.monotonic() >= next_ping:
                self.wfile.write(b": ping\n\n")
                self.wfile.flush()
                next_ping = time.monotonic() + PING_SECONDS

    def _poll(self, db, cursor, known, now):
        new = db.execute(
            "SELECT * FROM classification_runs WHERE run_id > ? ORDER BY run_id LIMIT ?", (cursor, PAGE_SIZE)
        ).fetchall()
        next_cursor = new[-1]["run_id"] if new else cursor
        signatures = _recent_signatures(db, next_cursor, now)
        key = _thread_key(_columns(db, "classification_runs"))
        events = []
        for row in new:
            summary = _thread_summary(db, row, now, key)
            earlier = db.execute(
                f"SELECT 1 FROM classification_runs WHERE {_thread_members(key)} AND run_id<? LIMIT 1",
                (summary["run_id"], row["run_id"]),
            ).fetchone()
            event = "run.updated" if earlier else "run.created"
            events.append((event, summary, row["run_id"]))
        changed = (run_id for run_id, signature in signatures.items()
                   if run_id <= cursor and run_id in known and signature != known[run_id])
        # Bound the work per poll without losing deferred changes.
        for index, run_id in enumerate(changed):
            if index >= PAGE_SIZE:
                signatures[run_id] = known[run_id]
                continue
            thread_id = signatures[run_id][-1]
            row = db.execute(
                f"SELECT * FROM classification_runs WHERE {_thread_members(key)} ORDER BY run_id DESC LIMIT 1",
                (thread_id,),
            ).fetchone()
            summary = _thread_summary(db, row, now, key)
            if thread_id != known[run_id][-1] and known[run_id][-1] == run_id:
                summary["replaced_thread_id"] = run_id
            events.append(("run.updated", summary, next_cursor))
        return events, signatures


def serve(config, db_path):
    if config is None:
        raise ConfigError(str(SecretError("admin-password", "missing")))
    try:
        secret_ipc.harden_process()
    except OSError:
        raise ConfigError("admin: process hardening unavailable") from None
    with AdminServer(config.address, db_path, config.password_hash_file,
                     session_hours=config.session_hours, secrets_store=SecretsStore(config.secrets),
                     required_secrets=config.required_secrets,
                     telegram_session_path=config.telegram_session_path) as server:
        server.serve_forever()
