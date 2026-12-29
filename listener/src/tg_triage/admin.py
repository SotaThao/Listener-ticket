"""Admin HTTP service. Only the local helper can write Listener credentials."""

import base64
import getpass
import hashlib
import hmac
import ipaddress
import json
import logging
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
import unicodedata
import warnings
from collections import deque
from contextlib import ExitStack, contextmanager, suppress
from datetime import datetime, timedelta, timezone
from heapq import merge
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import admin_people as people, admin_sources, manual_tickets, microbig_models, project_ipc
from . import classification_log, codex_accounts, codex_quota, pricing_catalog, secret_ipc, vendor_connect, workflow_models as workflows
from . import model_prices, price_admin, price_settings, vendor_quota
from .admin_sources import MAIN, RUN_BASE
from .delivery_flow import file_summary
from .delivery_profiles import MICROBIG, NEXORA, TARGETS, profile
from .projects import ProjectError
from .assistant_contract import PHASE_DECIDE
from .codex_app_relay import EFFORT_VALUES
from .codex_model import CLEAR_BACKUP, CODEX_MODEL_NAME, MODEL_CHECK_FAILURES, format_route, is_model, is_vendor, parse_route
from .code_redact import redact_text
from .code_repro_trace import PHASE_CODE_REPRO, parse_turn_key
from .config import MODEL_RE, ConfigError, SUPPORTED_PROVIDERS, _validate_admin_secret_stat
from .issue_format import ticket_headline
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
    "settings_changed": 409, "accounts_changed": 409, "account_conflict": 409,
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
    def __init__(self, password_hash, lifetime, clock, accounts):
        self.accounts = accounts
        self.password_hash = password_hash
        self.lifetime = lifetime
        self.clock = clock
        self.sessions = {}
        self.failures = {}
        self.recent_failures = deque(maxlen=GLOBAL_FAILURE_LIMIT)
        self.lock = threading.Lock()
        self.login_lock = threading.Lock()

    def login(self, password, source, name=""):
        with self.login_lock:
            actor, epoch, credential = people.OWNER, 0, self.password_hash
            if isinstance(name, str) and name.strip().casefold() == "owner":
                name = ""  # reserved: no person can be invited under this name
            if name != "":
                source = ("personal", source)
                key = name.casefold() if isinstance(name, str) else ""
                row = next((r for r in self.accounts.rows().values() if not r["removed"] and not r["blocked"]
                            and r["password"] and r["name"].casefold() == key), None)
                if row:
                    actor, epoch = people.PREFIX + row["id"], row["epoch"]
                    credential = _parse_password_hash(row["password"].encode())
                else:
                    # Same work as a real personal password, even on a missing or broken store.
                    credential = (bytes(16), 65536, 8, 1, bytes(32))
            correct, retry = self._verify_password(password, source, credential)
            if not correct:
                return None, retry
            if name != "":
                if not row:
                    return None, 0
                try:
                    self.accounts.signed_in(actor, epoch)
                except (people.Unavailable, people.Conflict):
                    return None, 0
            with self.lock:
                now = self.clock()
                self.sessions = {sid: entry for sid, entry in self.sessions.items() if entry[0] > now}
                sid = secrets.token_hex(32)
                self.sessions[sid] = (now + self.lifetime, secrets.token_hex(32), actor, epoch)
            return sid, 0

    def reauthenticate(self, password, source, sid=None):
        with self.login_lock:
            if sid is not None:
                person = self.person(sid)
                if not person:
                    return False, 0
                if person["actor"] != people.OWNER:
                    return self._verify_password(password, ("personal", source),
                                                 _parse_password_hash(person["password"].encode()))
            return self._verify_password(password, source)

    def _verify_password(self, password, source, credential=None):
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
        salt, n, r, p, digest = credential or self.password_hash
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

    def _entry(self, sid):
        with self.lock:
            entry = self.sessions.get(sid)
            if entry is None:
                return None
            expiry, csrf, actor, epoch = entry
            if expiry <= self.clock():
                del self.sessions[sid]
                return None
        person = self.accounts.person(actor, epoch)
        if person is None:
            self.logout(sid)
            return None
        return csrf, person

    def person(self, sid):
        entry = self._entry(sid)
        return entry and entry[1]

    def context(self, sid):
        entry = self._entry(sid)
        return entry and (entry[0], entry[1]["actor"])

    def invalidate(self, actor):
        with self.lock:
            for sid in [k for k, v in self.sessions.items() if v[2] == actor]:
                del self.sessions[sid]

    def valid(self, sid):
        return self.context(sid) is not None

    def price_owner(self, sid):
        """Prices and plans belong to the Owner. Keep this gate common to all price routes."""
        person = self.person(sid)
        return bool(person) and person["actor"] == people.OWNER

    def logout(self, sid):
        with self.lock:
            self.sessions.pop(sid, None)


@contextmanager
def _read_database(path, timeout=0):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=timeout)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        yield db
    finally:
        db.close()


@contextmanager
def _read_databases(found):
    """Return readable databases and unavailable GĐ1 sources."""
    with ExitStack() as stack:
        databases, missing = [], []
        for source in found[1:]:
            try:
                if not source.db_path.exists():
                    continue  # a project that has never run
                db = stack.enter_context(_read_database(source.db_path, 0.2))
                if _columns(db, "classification_runs"):  # this read also takes the lock the page needs
                    databases.append((source, db))
            except (OSError, sqlite3.Error):
                missing.append(dict(source.identity(), stage="gd1"))
        # Last, so that a slow project never makes the Listener wait to write.
        main = found[0]
        try:
            db = stack.enter_context(_read_database(main.db_path))
            _columns(db, "classification_runs")
            databases.insert(0, (main, db))
        except (OSError, sqlite3.Error):
            if not databases:
                raise
            # Runs before handover remain in this database even after their group moves.
            history_for = [source.identity()["project_id"] for source in found[1:] if source.chats]
            missing.append(dict(main.identity(), stage="gd1", history_for=history_for))
        yield databases, missing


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
        if "has_image" in columns:
            fields += ", has_image"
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
        if "has_image" in columns:
            fields += ",m.has_image"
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


def _cost_columns(db):
    auth = "auth_kind" if "auth_kind" in _columns(db, "classification_runs") else "NULL AS auth_kind"
    return f"provider, model, tokens_in, tokens_out, cache_hit_tokens, reasoning_tokens, created_at, {auth}"


def _run_cost(row):
    return pricing_catalog.estimate_cost(
        _row_get(row, "provider"),
        _row_get(row, "model"),
        _row_get(row, "tokens_in") or 0,
        _row_get(row, "tokens_out") or 0,
        cache_hit=_row_get(row, "cache_hit_tokens") or 0,
        reasoning_tokens=_row_get(row, "reasoning_tokens") or 0,
        ts=_row_get(row, "created_at"), auth=_row_get(row, "auth_kind"),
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
        has_error=run["error_class"] is not None or run["error"] is not None,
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
            f"SELECT {_cost_columns(db)} FROM classification_runs WHERE {members}", (thread_id,)
        ).fetchall()
        estimates = [_run_cost(r) for r in round_rows]
        known = [e["cost_usd"] for e in estimates if e["cost_usd"] is not None and e["billing_mode"] != "zero"]
        unknown = sum(e["cost_usd"] is None for e in estimates)
        modes = {e["billing_mode"] for e in estimates if e["billing_mode"] != "zero"}
        result["cost_estimate"] = {
            **result["cost_estimate"],
            "cost_usd": round(sum(known), 8) if known or not unknown else None,
            "unknown_model_turns": unknown,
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


_UNRESOLVED = (None, "Chưa xác định ticket", None)


def _project_ticket(project, ref, url=None, *, transferred=False):
    """A transferred group's bare number could refer to either repository."""
    key, label, link = pricing_catalog.normalize_ticket_ref(ref)
    if url and not link:
        url_key, url_label, url_link = pricing_catalog.normalize_ticket_ref(url)
        if url_link and (not label or label == url_label):
            key, label, link = url_key, url_label, url_link
    repo = project.repo
    if link and repo and project.ledger and key == project.ledger.lower() + label:
        return repo.lower() + label, label, f"https://github.com/{repo}/issues/{label[1:]}"
    if link and repo and key != repo.lower() + label:
        return _UNRESOLVED
    if transferred and (not repo or not link):
        return _UNRESOLVED
    if repo and key and re.fullmatch(r"#[1-9]\d*", key):
        return repo.lower() + key, label, f"https://github.com/{repo}/issues/{key[1:]}"
    return key, label, link


def _in_project(run, source, found):
    """Public numbers and the project of a run. The runs of the main Listener stay as they are."""
    for key in ("run_id", "latest_run_id", "replaced_thread_id"):
        if key in run:
            run[key] = source.public(run[key])
    project = admin_sources.owner(found, source, run["chat_id"])
    run.update(project.identity())
    if project is not source:
        run["source_project_id"] = source.identity()["project_id"]
    if project.project is not None:
        run["project"] = project.project
    if "ticket_ref" in run:
        ticket = _project_ticket(project, run["ticket_ref"], run["ticket_url"], transferred=project is not source)
        if ticket == _UNRESOLVED:
            run.update(ticket_unresolved=True, ticket_url=None)
        elif ticket[2]:
            run["ticket_url"] = ticket[2]
    return run


def _project_filter(params, found):
    """The chosen project: None is all of them, MAIN the main Listener."""
    wanted = params.get("project", [""])[0]
    if not wanted:
        return None
    if wanted == "legacy":
        return found[0]
    number = _bounded_int(wanted)
    chosen = next((source for source in found if source.project == number), None)
    if chosen is None:
        raise ValueError()
    return chosen


_MESSAGE_RESULTS = {"issue", "followup", "reply", "skip", "processing", "error", "look", "ticket",
                    "READY", "NEED_INFO", "hold-errors"}


def _message_result(status, decisions, state, failed, sent, running):
    """Execution receipts outrank proposals. READY alone does not prove that a ticket exists."""
    kinds = set(decisions.split(",")) if decisions else set()
    if status in ("collecting", "queued", "processing") or running:
        return "processing"
    if status == "interrupted" or "error" in kinds:
        return "error"
    if kinds & {"issue", "created"}:
        return "issue"
    if "followup" in kinds:
        return "followup"
    if sent:
        return "reply"
    if failed:
        return "error"
    if kinds & {"pending_review", "needs_human"}:
        return "needs_human" if "needs_human" in kinds else "pending_review"
    if (kinds and kinds <= {"noise", "chat", "duplicate"}) or (not kinds and state == "CHAT"):
        return "skip"
    if kinds & {"classifying", "queued", "in_case"}:
        return "processing"
    return next(iter(kinds)) if len(kinds) == 1 else state or status or ""


def _fold_message(value):
    return "".join(c for c in unicodedata.normalize("NFD", value.casefold().replace("đ", "d"))
                   if not unicodedata.combining(c))


def _message_cursor(token):
    if not token:
        return None
    if len(token) > 1024 or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        raise ValueError()
    data = _parse_json(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    if not (isinstance(data, list) and len(data) == 3 and type(data[0]) in (int, float)
            and abs(data[0]) < 10**12 and type(data[1]) is int and 0 <= data[1] <= MAX_SQLITE_ID
            and isinstance(data[2], str) and len(data[2]) <= 129):
        raise ValueError()
    return data


def _receipt_sql(db):
    """Only a confirmed send counts. A saved draft or a reservation is not a reply."""
    choices = []
    if _columns(db, "group_notices"):
        choices.append("""(SELECT notice_message_id FROM group_notices n
            WHERE n.chat_id=m.chat_id AND n.message_id=m.message_id AND n.status='sent' AND notice_message_id>0)""")
    if _columns(db, "rules_notices") and _columns(db, "rules_sources"):
        choices.append("""(SELECT n.notice_id FROM rules_sources s JOIN rules_notices n ON n.topic_id=s.topic_id
            WHERE s.chat_id=m.chat_id AND s.message_id=m.message_id AND s.ref=1
              AND n.status='sent' AND n.notice_id>0 ORDER BY n.sequence DESC LIMIT 1)""")
    return "COALESCE(" + ",".join(choices + ["NULL"]) + ")" if choices else "NULL"


def _sent_body(db, chat, message):
    """Show saved analysis/status text only for an unambiguous, confirmed receipt."""
    if not message.get("reply_id") or not _columns(db, "rules_readonly_notices"):
        return
    if not _columns(db, "rules_sources") or not _columns(db, "rules_notices"):
        return
    rows = db.execute("""SELECT p.body,p.body_hash,n.status,n.notice_id
        FROM rules_readonly_notices p JOIN rules_sources s USING(chat_id,message_id)
        JOIN rules_notices n ON n.topic_id=s.topic_id
        WHERE p.chat_id=? AND p.message_id=? AND s.ref=1 LIMIT 2""", (chat, message["message_id"])).fetchall()
    if len(rows) != 1:
        return
    body, digest, status, receipt = rows[0]
    if (status == "sent" and receipt == message["reply_id"] and isinstance(body, str)
            and hashlib.sha256(body.encode()).hexdigest() == digest):
        message["reply_text"] = _bounded(body, 4096)


def _message_candidates(db, source, found, project, filters, before, limit, now, groups):
    """Select keys in SQLite. In the ordinary live poll only the page needs message text or receipts."""
    columns = _columns(db, "classification_runs")
    batches = bool(_columns(db, "collection_batches"))
    indexed = bool(_columns(db, "classification_run_sources"))
    if not columns and not batches:
        return []
    where, args = [], {"slot": source.slot, "cap": limit + 1, "now": now}
    if project is not None:
        if source.slot and project.slot != source.slot:
            return []
        if not source.slot:
            chats = project.chats if project.slot else {chat for item in found for chat in item.chats}
            if project.slot and not chats:
                return []
            if chats:
                args.update({f"c{i}": chat for i, chat in enumerate(sorted(chats))})
                marks = ",".join(f":c{i}" for i in range(len(chats)))
                where.append(f"chat_id {'IN' if project.slot else 'NOT IN'} ({marks})")
    if filters.get("groups") == "1":
        # The selector must include groups that are not represented on the first page.
        tables = []
        if batches:
            tables.append("SELECT chat_id,chat_label,started_at FROM collection_batches")
        if columns:
            tables.append("SELECT chat_id,NULL AS chat_label,created_at AS started_at FROM classification_runs")
        for chat, name in db.execute(f"""SELECT chat_id,MAX(chat_label) FROM ({" UNION ALL ".join(tables)})
                WHERE {" AND ".join(where) or "1"} GROUP BY chat_id ORDER BY MAX(started_at) DESC LIMIT 200""", args):
            if chat not in groups or name:
                groups[chat] = name
    if before:
        args.update(ts=before[0], db=before[1], key=before[2])
        where.append("(started_at,:slot,uid)<(:ts,:db,:key)")
    if "chat" in filters:
        args["chat"] = _bounded_int(filters["chat"], minimum=-(2**63))
        where.append("chat_id=:chat")
    if "days" in filters:
        args["since"] = now - 86400 * _bounded_int(filters["days"], maximum=3650)
        where.append("started_at>=:since")
    if "model" in filters:
        args["model"] = filters["model"]
        where.append("instr(lower(model),lower(:model))>0")
    if "state" in filters:
        args["state"] = filters["state"]
        where.append("(final_state='HOLD' OR failed)" if args["state"] == "hold-errors" else "final_state=:state")
    if filters.get("errors") == "1":
        where.append("failed")
    # Only indexed (chat, message) pairs bind a round to a collection window. In particular,
    # a topic reference with the same number as a Telegram message is not evidence of membership.
    linked = """SELECT bm.batch_id,s.run_id FROM collection_batches b
        CROSS JOIN collection_batch_messages bm ON bm.batch_id=b.batch_id
        CROSS JOIN classification_run_sources s ON s.chat_id=b.chat_id AND s.message_id=bm.message_id""" \
        if batches and indexed else "SELECT NULL AS batch_id,NULL AS run_id WHERE 0"
    key = _thread_key(columns)
    terms = _fold_message(filters.get("q", "")).split()
    entries, members = [], []
    threads = f"SELECT run_id,{key} AS root FROM classification_runs" if columns else "SELECT NULL run_id,NULL root WHERE 0"
    if batches:
        entries.append("""SELECT 'b'||b.batch_id AS uid,b.started_at,b.chat_id,b.chat_label,b.status,
            l.latest,b.batch_id FROM collection_batches b
            LEFT JOIN (SELECT batch_id,MAX(run_id) AS latest FROM linked GROUP BY batch_id) l
            ON l.batch_id=b.batch_id""")
        members.append("""SELECT p.uid,p.chat_id,bm.message_id FROM page p
            JOIN collection_batch_messages bm ON bm.batch_id=p.batch_id""")
    if columns:
        entries.append("""SELECT 'r'||printf('%020d',r.run_id),r.created_at,r.chat_id,NULL,NULL,r.run_id,NULL
            FROM classification_runs r WHERE r.run_id IN (SELECT MAX(run_id) FROM threads GROUP BY root)
            AND r.run_id NOT IN (SELECT run_id FROM linked)""")
        # In a search, older rounds of the same standalone thread can contain the matching text.
        # CROSS JOIN fixes the order: from the page to its rounds, never through every round for every row.
        history = "CROSS JOIN threads t ON t.run_id=p.latest CROSS JOIN threads h ON h.root=t.root" if terms else ""
        member_id = "h.run_id" if terms else "p.latest"
        if indexed:
            members.append(f"""SELECT p.uid,s.chat_id,s.message_id FROM page p {history}
                CROSS JOIN classification_run_sources s ON s.run_id={member_id} WHERE p.batch_id IS NULL""")
        fallback = "AND NOT EXISTS (SELECT 1 FROM classification_run_sources s WHERE s.run_id=r.run_id)" if indexed else ""
        members.append(f"""SELECT p.uid,r.chat_id,j.value FROM page p {history}
            CROSS JOIN classification_runs r ON r.run_id={member_id}
            JOIN json_each(CASE WHEN json_valid(r.message_ids) THEN r.message_ids ELSE '[]' END) j
            WHERE p.batch_id IS NULL AND r.id_space='message' AND j.type='integer' {fallback}""")
    result = filters.get("result")
    if result and result not in _MESSAGE_RESULTS:
        raise ValueError()

    def matches(chat, label, batch, ref, sender, body, url, username):
        owner = admin_sources.owner(found, source, chat)
        parts = (label, batch, sender, body, username)
        text = _fold_message(" ".join([owner.name, *(str(part) for part in parts if part is not None)]))
        tickets = {_project_ticket(owner, value, transferred=source is not owner)[1] for value in (ref, url) if value}
        for term in terms:
            if term in text or term in tickets or "#" + term in tickets:
                continue
            if not (batch and term.startswith("#") and term[1:] and batch.casefold().startswith(term[1:])):
                return False
        return True

    db.create_function("message_matches", -1, matches)
    db.create_function("message_result", 6, _message_result)
    condition = " AND ".join(where) or "1"
    order = "ORDER BY started_at DESC,uid DESC LIMIT :cap"
    window = "" if terms or result else order
    search = ""
    if terms:
        search = """HAVING MAX(message_matches(p.chat_id,p.chat_label,p.batch_id,p.ticket_ref,
            m.sender_name,m.text,m.issue_url,m.chat_username))"""
    select_result = ""
    if result:
        args["result"] = result
        select_result = "WHERE " + {
            "look": "outcome IN ('error','needs_human','pending_review','HOLD','NEED_INFO','ESCALATED')",
            "ticket": "has_ticket",
            "hold-errors": "(final_state='HOLD' OR failed OR outcome='error')",
            "READY": "final_state='READY'", "NEED_INFO": "final_state='NEED_INFO'",
        }.get(result, "outcome=:result")
    run_info = """SELECT e.*,r.model,r.ticket_ref,r.final_state,
        (r.error_class IS NOT NULL OR r.error IS NOT NULL) AS failed,
        (r.phase LIKE 'assistant_%' AND r.provider IS NULL AND r.model_calls=0 AND r.error_class='infra'
        AND r.created_at BETWEEN :now-600 AND :now) AS running
        FROM entries e LEFT JOIN classification_runs r ON r.run_id=e.latest""" if columns else """
        SELECT e.*,NULL AS model,NULL AS ticket_ref,NULL AS final_state,0 AS failed,0 AS running FROM entries e"""
    message_columns = _columns(db, "messages")
    messages = "messages" if message_columns else "(SELECT NULL chat_id,NULL message_id,NULL decision,NULL issue_url,NULL text,NULL sender_name)"
    if "chat_username" not in message_columns:
        search = search.replace("m.chat_username", "NULL")
    return db.execute(f"""WITH linked AS ({linked}), threads AS MATERIALIZED ({threads}),
        entries(uid,started_at,chat_id,chat_label,status,latest,batch_id) AS ({" UNION ALL ".join(entries)}),
        info AS ({run_info}), page AS (SELECT * FROM info WHERE {condition} {window}),
        members(uid,chat_id,message_id) AS ({" UNION ALL ".join(members)}),
        results AS (
            SELECT p.*,message_result(p.status,group_concat(DISTINCT m.decision),p.final_state,p.failed,
                max({_receipt_sql(db)}),p.running) AS outcome,
                max(m.issue_url IS NOT NULL OR p.ticket_ref IS NOT NULL) AS has_ticket
            FROM page p LEFT JOIN members s ON s.uid=p.uid
            LEFT JOIN {messages} m ON m.chat_id=s.chat_id AND m.message_id=s.message_id
            GROUP BY p.uid {search})
        SELECT * FROM results {select_result} {order}""", args).fetchall()


def _message_page(found, databases, query, now):
    params = parse_qs(query, keep_blank_values=True, max_num_fields=12)
    if (set(params) - {"project", "q", "chat", "days", "result", "state", "model", "errors", "before", "limit", "groups"}
            or any(len(v) != 1 or len(v[0]) > (1024 if k == "before" else 128) for k, v in params.items())):
        raise ValueError()
    project = _project_filter(params, found)
    filters = {k: v[0] for k, v in params.items() if v[0]}
    limit = min(PAGE_SIZE, _bounded_int(filters.get("limit", str(PAGE_SIZE))))
    before = _message_cursor(filters.get("before"))
    lists, groups = [], {}
    for source, db in databases:
        rows = _message_candidates(db, source, found, project, filters, before, limit, now, groups)
        lists.append([((r["started_at"], source.slot, r["uid"]), source, db, r) for r in rows])
    rows = list(merge(*lists, key=lambda item: item[0], reverse=True))
    items, grouped = [], {}
    for (_, slot, _), source, db, row in rows[:limit]:
        if row["batch_id"] is not None:
            item = dict(db.execute(_BATCH_SUMMARY + " WHERE b.batch_id=?", (row["batch_id"],)).fetchone())
            grouped.setdefault((source, db), []).append(item)
        else:
            latest = db.execute("SELECT * FROM classification_runs WHERE run_id=?", (row["latest"],)).fetchone()
            key = _thread_key(_columns(db, "classification_runs"))
            item = _thread_summary(db, latest, now, key)
            inputs = _messages(db, latest, _list_json(latest["message_ids"]), include_text=True)
            first = next((m for m in inputs if m["text"]), inputs[0] if inputs else {})
            item.update(started_at=row["started_at"], sender=first.get("sender_name"),
                        preview=(first.get("text") or "")[:200])
        item.update(source_slot=slot, outcome=row["outcome"])
        items.append(_in_project(item, source, found))
    for (source, db), page in grouped.items():
        _batch_results(db, page, source, found)
    cursor = None
    if len(rows) > limit:
        cursor = base64.urlsafe_b64encode(json.dumps(rows[limit - 1][0]).encode()).decode().rstrip("=")
    page = {"items": items, "next_before": cursor}
    if filters.get("groups") == "1":
        page["groups"] = [dict(chat_id=chat, chat_label=label) for chat, label in list(groups.items())[:200]]
    return page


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
            ts=row["started_at"], auth=_row_get(row, "auth_kind"),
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
        # Completion clears the failure in the runner. A previous revision can still be in done.
        if isinstance(fail_info, dict):
            status, stage = "failed", "failed"
            latest_mtime = max(latest_mtime, int(_timestamp(fail_info.get("failedAt")) or 0))
            last_action, last_detail = "error", str(fail_info.get("lastError") or "Lỗi GĐ2")
        elif key in done_map:
            status, stage = "done", "done"
            last_action, last_detail = "done", "Đã xong phiên phân tích. Chưa có thông tin đăng kết quả."
        elif logs_dir.exists() and (flash_log.exists() or codex_log.exists() or evidence_count > 0):
            status, stage = "running", "agent"
            last_action, last_detail = "running", f"Đang kiểm chứng ({evidence_count} ảnh minh chứng)"
        else:
            status, stage = "unknown", "unknown"
            last_action, last_detail = "unknown", "Chưa xác minh"
        turns = 0
        provider = None
        model = None
        fallback_usage = {}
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
        record["evidence_count"] = max(_count(record.get("evidence_count")), evidence_count)
    return _gd2_enrich_record(record, key)


def _gd2_enrich_record(record, key=""):
    """Old files can contain private job fields. Return only the same bounded data as a live session."""
    record = dict(record, **{key: int(record[key]) for key in ("started_at", "updated_at", "finished_at")
                             if type(record.get(key)) is float and math.isfinite(record[key])})
    view = _progress_fields(record)
    ref = _bounded(record.get("ticket_ref"), 300)
    canonical, label, url = pricing_catalog.normalize_ticket_ref(ref)
    if not url:
        canonical, _, url = pricing_catalog.normalize_ticket_ref(_bounded(record.get("ticket_url"), 300))
    number = _count(record.get("issue_number"))
    if not number and label and re.fullmatch(r"#[1-9][0-9]{0,9}", label):
        number = int(label[1:])
    if url and not url.endswith(f"/{number}"):
        url = None
    view.update(issue_number=number or None, ticket_label=f"#{number}" if number else "", ticket_url=url,
                ticket_ref=canonical if url else f"#{number}" if number else "", revision=_count(record.get("revision")))
    trace = record.get("trace_steps")
    recent = record.get("recent_steps")
    view["trace_steps"] = [_progress_step(s) for s in trace[-150:] if isinstance(s, dict)] if isinstance(trace, list) else []
    view["recent_steps"] = [dict(ts=_count(s.get("ts")), turn=_count(s.get("turn")), action=_bounded(s.get("action"), 100),
                                 detail=_bounded(s.get("detail"), 200))
                            for s in recent[-25:] if isinstance(s, dict)] if isinstance(recent, list) else []
    publish = record.get("publish")
    view["publish"] = None
    if isinstance(publish, dict) and (publish.get("skipped") is True or publish.get("published") is True
                                      or _count(publish.get("commentId")) or view["status"] == "published"):
        view["publish"] = dict(skipped=publish.get("skipped") is True,
                               **{k: _count(publish[k]) for k in ("commentId", "uploadedImages") if k in publish})
    usage = record.get("usage")
    view["usage"] = {k: _count(usage[k]) for k in (*_TOKENS, "model_calls")
                     if isinstance(usage, dict) and type(usage.get(k)) is int and usage[k] >= 0}
    view["cost_estimate"] = _progress_cost(view, record.get("auth"))
    return view


def _agent_progress_index(source):
    """What GĐ2 did, by ticket number. The numbers mean nothing outside the repository of the source."""
    return _project_progress(source)[0]


def _project_progress(source, missing=None):
    if source.project is None:
        return _gd2_progress_index(usage_path=GD2_USAGE_PATH, source=source, missing=missing)
    if source.agents is None:
        return {}, []
    return _gd2_progress_index(None, None, source.agents / "progress" / "gd2",
                               source.agents / "gd2-usage.jsonl", source=source, missing=missing)


def _progress_matches(data, repo, number, *, ledger=""):
    # Check both original references before normalization can reduce a conflicting URL to a bare number.
    for ref in (data.get("ticket_ref"), data.get("ticket_url")):
        if not isinstance(ref, str) or not ref:
            continue
        key, label, url = pricing_catalog.normalize_ticket_ref(ref)
        if url and (repo and key not in {repo.lower() + label, ledger.lower() + label}
                    or number and label != f"#{number}"):
            return False
    return True


def _gd2_progress_index(root=GD2_TICKETS_ROOT, state_path=GD2_STATE_PATH, progress_dir=GD2_PROGRESS_DIR,
                        usage_path=GD2_USAGE_PATH, *, source=MAIN, missing=None):
    by_issue = {}
    items = []

    def remember(record):
        number = record.get("issue_number")
        ticket = _project_ticket(source, record.get("ticket_ref"), record.get("ticket_url"))
        if ticket == _UNRESOLVED:
            return
        if source.ledger and source.ledger != source.repo and ticket[2]:
            record["ticket_ref"], record["ticket_url"] = ticket[0], ticket[2]
        if number is None:
            items.append(record)
        elif type(number) is int and number > 0:
            previous = by_issue.get(number)
            if previous is None or (record.get("updated_at") or 0) > (previous.get("updated_at") or 0):
                by_issue[number] = record

    # 1. Primary source: /var/lib/tg-gd2/progress/*.json (accessible inside Admin's systemd sandbox)
    if progress_dir:
        try:
            files = sorted(path for path in progress_dir.iterdir() if path.suffix == ".json")
        except FileNotFoundError:
            files = []  # No sessions yet.
        except OSError:
            files = []
            if missing is not None:
                missing.append(dict(source.identity(), stage="gd2"))
        for pfile in files:
            try:
                loaded = json.loads(pfile.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError()
                if not _progress_matches(loaded, source.repo, loaded.get("issue_number"), ledger=source.ledger):
                    continue
                record = _gd2_enrich_record(loaded, pfile.stem)
                if missing is not None and (not record["issue_number"] or not record["status"]):
                    raise ValueError()
                remember(record)
            except (OSError, ValueError, RecursionError):
                if missing is not None:
                    missing.append(dict(source.identity(), stage="gd2"))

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
                remember(_gd2_ticket_progress(tdir, f"{kind}/{tdir.name}", done_map, failed_map))

    # A retry supersedes the previous attempt. On equal timestamps the last line wins.
    usage_rows = _load_usage(usage_path, None, project=source, missing=missing, optional=True)
    for rec in reversed(usage_rows):
        _, label, _ = _project_ticket(source, rec.get("ticket_ref"))
        if not label or not label.startswith("#") or not label[1:].isdigit():
            continue
        issue_num = int(label[1:])
        known = by_issue.get(issue_num)
        if known and not known.get("updated_at"):
            known["updated_at"] = rec["ts"]  # an old file without a time still holds the steps of the session
        if known and known["updated_at"] >= rec["ts"]:
            continue
        state = rec["final_state"].lower()
        detail = {
            "published": "Đã đăng kết quả lên GitHub", "done": "Đã hoàn tất",
            "failed": "Thất bại", "queued": "Trong hàng đợi", "running": "Đang chạy",
        }
        if state not in detail:
            state = "unknown"
        synth = _gd2_enrich_record({
            "ticket_key": rec.get("ticket_ref") or label,
            "ticket_ref": rec.get("ticket_ref"),
            "issue_number": issue_num,
            "intent": rec.get("decision_rule"),
            "status": state,
            "stage": "done" if state == "published" else state,
            "provider": rec.get("provider"),
            "auth": rec.get("auth"),
            "model": rec.get("model"),
            "started_at": int(rec["ts"] - (rec.get("latency_ms") or 0) / 1000.0) if rec.get("ts") else None,
            "updated_at": int(rec["ts"]),
            "finished_at": int(rec["ts"]) if state in ("published", "done", "failed") else None,
            "turn": rec.get("model_calls") or 0,
            "last_action": state,
            "last_detail": detail.get(state, "Chưa xác minh"),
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
        synth["updated_at"] = rec["ts"]  # the exact time decides between two sessions of one second
        remember(synth)

    for record in by_issue.values():
        if isinstance(record.get("updated_at"), float):
            record["updated_at"] = int(record["updated_at"])
    items.extend(by_issue.values())
    items.sort(key=lambda r: (r.get("status") not in ("running", "publishing", "queued"), -(r.get("updated_at") or 0)))
    return by_issue, items


def _ticket_project(source):
    return source.identity() if source.project is None else dict(source.identity(), project=source.project)


def _ticket_titles(source, numbers):
    """A group may have changed hands. Only the GitHub issue in this repository proves the title."""
    titles = {}
    if numbers and source.db_path and source.repo:
        with suppress(sqlite3.Error, OSError), _read_database(source.db_path) as db:
            slots = ",".join("?" for _ in numbers)
            for row in db.execute(f"SELECT issue_number, issue_url, title FROM messages WHERE issue_number IN ({slots}) "
                                  "AND title IS NOT NULL ORDER BY processed_at DESC", numbers):
                number = row["issue_number"]
                urls = {f"https://github.com/{r}/issues/{number}".casefold() for r in (source.repo, source.ledger) if r}
                if (row["issue_url"] or "").casefold() in urls and row["title"]:
                    titles.setdefault(number, _bounded(row["title"], 180))
            if (len(titles) < len(set(numbers)) and source.project == _REPORT_REPO_ID
                    and source.repo == _REPORT_REPO):
                wanted = set(numbers)
                for row in manual_tickets.rows(db, confirmed_only=False):
                    if row["number"] in wanted and row["generation"] == _REPORT_GENERATION:
                        titles.setdefault(row["number"], _bounded(row["title"], 180))
    return titles


def _source_images(db, source, row, number):
    images = []
    # Older databases may predate managed attachments. Never fetch URLs or expose the surrounding context.
    with suppress(sqlite3.Error, ValueError, TypeError, AttributeError, RecursionError):
        root = db.execute("""SELECT context_state FROM followup_roots
            WHERE chat_id=? AND source_message_id=? AND issue_number=? AND length(context_state)<=1048576""",
                          (row["chat_id"], row["message_id"], number)).fetchone()
        if root:
            snapshot = json.loads(root["context_state"]).get("managed_snapshot", {})
            if (snapshot.get("issue_number") == number and snapshot.get("repo", "").casefold() == source.repo.casefold()
                    and row["message_id"] in snapshot.get("source_ids", [])):
                for pair in snapshot.get("images", [])[:32]:
                    if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[1], str):
                        continue
                    label, link = pair
                    if re.fullmatch(r"https://github\.com/user-attachments/assets/[a-fA-F0-9-]{36}", link) or re.fullmatch(
                            rf"https://github\.com/{re.escape(source.repo)}/releases/download/[\w-][\w.-]*/[\w.-]+\.(png|jpg|jpeg|webp)", link, re.I):
                        images.append(dict(label=_bounded(label, 100), url=link))
    return images


def _ticket_request(source, number):
    """Only the original message of this repository and the image links recorded for that same issue."""
    if not source or not source.db_path or not source.repo:
        return None
    url = f"https://github.com/{source.repo}/issues/{number}"
    with suppress(sqlite3.Error, OSError), _read_database(source.db_path) as db:
        row = db.execute("""SELECT chat_id,message_id,text,has_image,received_at FROM messages
            WHERE decision='issue' AND issue_number=? AND issue_url=? COLLATE NOCASE
            ORDER BY received_at,message_id LIMIT 1""", (number, url)).fetchone()
        if not row:
            if source.project == _REPORT_REPO_ID and source.repo == _REPORT_REPO:
                found = manual_tickets.rows(db, confirmed_only=False, number=number)
                if len(found) == 1 and found[0]["generation"] == _REPORT_GENERATION:
                    item = found[0]
                    return dict(kind="admin", text=_bounded(item["details"], 4096),
                                received_at=item["created_at"], has_image=False, images=[])
            return None
        request = dict(chat_id=row["chat_id"], message_id=row["message_id"], text=_bounded(row["text"], 4096),
                       has_image=bool(row["has_image"]), images=[])
        if row["received_at"]:
            request["received_at"] = row["received_at"]
        request["images"] = _source_images(db, source, row, number)
        return request
    return None


def _add_headline(view):
    # The original issue title is still needed to check what an Owner is confirming.
    title = view.get("title")
    if title and (headline := ticket_headline(title)) and headline != title:
        view["headline"] = headline


def _repro_files(db_path, rows):
    """Use only the verified change points of each ticket's latest published Nexora run."""
    wanted = {row["number"]: row for row in rows if not row.get("files")
              and row.get("state") not in ("invalid", "closed", "rejected", "cancelling", "cancelled")
              and row.get("status") not in ("published", "done")}
    if not wanted:
        return
    from .code_tools import GITHUB_REPOS
    from .evidence_format import CONTRACT, MAX_FLOW
    nx = profile(NEXORA)
    repos = {target: r.key for target, name in GITHUB_REPOS.items() for r in nx.repositories if r.name == name}
    # One indexed lookup per number in a single read-only statement. Missing or damaged evidence is optional.
    slots = ",".join("(?)" for _ in wanted)
    with suppress(sqlite3.Error, OSError), _read_database(db_path) as db:
        for number, raw in db.execute(f"""WITH tickets(number) AS (VALUES {slots})
            SELECT number, (SELECT CASE WHEN length(CAST(r.result AS BLOB)) <= 65536 THEN CAST(r.result AS BLOB) END
                FROM code_repro_runs r JOIN code_repro_jobs j
                  ON j.job_id=r.job_id AND j.worker_epoch=r.worker_epoch AND j.repo=r.repo
                WHERE r.repo=? AND r.issue_number=tickets.number AND j.status='done' AND r.outcome='ok'
                  AND (j.kind='create' OR (j.kind='followup' AND j.issue_number=r.issue_number))
                  AND datetime(r.published_at) IS NOT NULL
                ORDER BY r.published_at DESC, r.run_id DESC LIMIT 1)
            FROM tickets""", (*wanted, nx.repository("be").name)):
            if not raw:
                continue
            try:
                record = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            if (not isinstance(record, dict) or record.get("contract") != CONTRACT
                    or record.get("conclusion") not in ("matched", "located")):
                continue
            points = record.get("change_points")
            if not isinstance(points, list) or len(points) > MAX_FLOW:
                continue
            paths = ((repos[p["target"]], p.get("path")) for p in points
                     if isinstance(p, dict) and isinstance(p.get("target"), str) and p["target"] in repos
                     and type(p.get("line")) is int and p["line"] > 0)
            if summary := file_summary("repro", paths):
                wanted[number]["files"] = summary


def _distinct_progress(items):
    unique = {}
    for item in items:
        number = item.get("issue_number")
        if type(number) is int and 0 < number <= 9999999999:
            unique.setdefault(number, item)
    return unique


def _board_progress(sources, items):
    """Read-only ticket summaries. Count distinct tickets before limiting the visible rows."""
    main = _ticket_project(sources[0])
    projects = [_ticket_project(s) for s in sources if s.project is not None]
    unique = _distinct_progress(items)
    numbers = list(unique)[:50]
    titles = _ticket_titles(sources[0], numbers)
    rows = []
    for number in numbers:
        item = unique[number]
        rows.append(dict(main, number=number, status=item.get("status"), title=titles.get(number, f"Ticket #{number}"),
                         last_action=_bounded(item.get("last_action"), 100), last_detail=_bounded(item.get("last_detail"), 180),
                         stage=_bounded(item.get("stage"), 24), updated_at=_count(item.get("updated_at"))))
        _add_headline(rows[-1])
    if (sources[0].ledger or sources[0].repo).casefold() == profile(NEXORA).repository("be").name:
        _repro_files(sources[0].db_path, rows)
    return dict(projects=projects, main=main["project_name"], report_project=_REPORT_REPO_ID, items=rows, total=len(unique))


def _gd2_progress_for_ref(ref, source, progress):
    if not ref:
        return None
    _, label, _ = _project_ticket(source, ref)
    if not label or not label.startswith("#") or not label[1:].isdigit():
        return None
    issue_num = int(label[1:])
    if source not in progress:
        progress[source] = _agent_progress_index(source)
    item = progress[source].get(issue_num)
    return dict(item, **source.identity()) if item else None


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
    if messages:
        receipt = _receipt_sql(db)
        if receipt != "NULL":
            for message in messages:
                message["reply_id"] = db.execute(f"SELECT {receipt} FROM messages m WHERE chat_id=? AND message_id=?",
                                                  (message["chat_id"], message["message_id"])).fetchone()[0]
                _sent_body(db, message["chat_id"], message)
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


def _batch_results(db, batches, source, projects):
    """What the list says about each batch: its first text, and what became of its messages."""
    found = {}
    for batch in batches:
        found[batch["batch_id"]] = batch
        batch.update(sender=None, preview="", results={}, tickets=[])
    if not found or not _columns(db, "messages"):
        return
    # Driven from the members of these batches: every message is one lookup by its key.
    for row in db.execute(f"""SELECT b.batch_id,m.sender_name,SUBSTR(m.text,1,200) AS text,m.decision,m.issue_url
            FROM collection_batches b
            CROSS JOIN collection_batch_messages bm ON bm.batch_id=b.batch_id
            CROSS JOIN messages m ON m.chat_id=b.chat_id AND m.message_id=bm.message_id
            WHERE b.batch_id IN ({",".join("?" * len(found))}) ORDER BY b.batch_id,bm.ordinal""", tuple(found)):
        batch, text = found[row["batch_id"]], " ".join((row["text"] or "").split())
        if not batch["preview"] and (text or not batch["sender"]):
            batch.update(sender=row["sender_name"], preview=text)
        if row["decision"]:
            batch["results"][row["decision"]] = batch["results"].get(row["decision"], 0) + 1
        project = admin_sources.owner(projects, source, batch["chat_id"])
        _, _, link = _project_ticket(project, row["issue_url"], transferred=project is not source)
        ticket = re.search(r"/issues/([1-9][0-9]{0,9})$", link or "")
        if ticket and int(ticket[1]) not in batch["tickets"]:
            batch["tickets"].append(int(ticket[1]))


def _batch_detail(db, batch_id, source=MAIN, found=()):
    if not batch_id or len(batch_id) > 128 or not _columns(db, "collection_batches"):
        return None
    batch = db.execute(_BATCH_SUMMARY + " WHERE b.batch_id=?", (batch_id,)).fetchone()
    if batch is None:
        return None
    chat_id = batch["chat_id"]
    project = admin_sources.owner(found, source, chat_id)
    image = "m.has_image" if "has_image" in _columns(db, "messages") else "NULL"
    rows = db.execute(f"""SELECT bm.message_id,m.received_at,m.sender_name,m.text,m.decision,m.issue_url,{image} AS has_image,
        {_receipt_sql(db)} AS reply_id
        FROM collection_batch_messages bm
        LEFT JOIN messages m ON m.chat_id=? AND m.message_id=bm.message_id
        WHERE bm.batch_id=? ORDER BY bm.ordinal""", (chat_id, batch_id))
    messages = {}
    batch_ticket_refs = []
    for row in rows:
        message = dict(row, run_ids=[])
        _sent_body(db, chat_id, message)
        ticket = _project_ticket(project, message.pop("issue_url"), transferred=project is not source)
        if ticket[2]:
            message["issue_url"] = ticket[2]
            batch_ticket_refs.append(ticket[2])
            if message.get("has_image") and project.repo:
                message["images"] = _source_images(db, project, dict(message, chat_id=chat_id), int(ticket[1][1:]))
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
    # The batch owns its GĐ1 runs. Agent retries belong to their tickets, often shared by several batches.
    batch_cost = _tally()
    modes = set()
    if batch_run_ids:
        placeholders = ",".join("?" for _ in batch_run_ids)
        for row in db.execute(
            f"SELECT {_cost_columns(db)}, ticket_ref FROM classification_runs WHERE run_id IN ({placeholders})",
            tuple(batch_run_ids),
        ):
            ticket = _project_ticket(project, row["ticket_ref"], transferred=project is not source)
            if ticket[0]:
                batch_ticket_refs.append(ticket[0])
            est = _run_cost(row)
            _count_turn(batch_cost, {name: int(row[name] or 0) for name in _TOKENS}, est)
            if est["billing_mode"] != "zero":
                modes.add(est["billing_mode"])
    _close_tally(batch_cost)
    mode = next(iter(modes)) if len(modes) == 1 else ("mixed" if modes else "zero")
    cost_summary = dict(batch_cost, runs_count=batch_cost["turns"], gd1_runs=batch_cost["model_turns"],
                        billing_mode=mode, billing_label=pricing_catalog.BILLING_LABELS.get(mode, "Nhiều nền tảng"))
    for name in ("cost_usd", "unknown_model_turns", *_TOKENS):
        cost_summary["gd1_" + name] = cost_summary["total_" + name] = batch_cost[name]

    keys = {_project_ticket(project, ref)[0] for ref in batch_ticket_refs}
    keys.discard(None)
    logs = dict(_agent_logs(project))
    cost_summary["missing_sources"] = []
    for stage in ("gd2", "gd3"):
        agent_cost = _tally()
        labels = []
        if keys and stage in logs:
            for turn in _load_usage(logs[stage], None, stage, project, cost_summary["missing_sources"]):
                key, label, _ = _project_ticket(project, turn["ticket_ref"])
                if key not in keys:
                    continue
                if label not in labels:
                    labels.append(label)
                _count_turn(agent_cost, turn, _turn_cost(turn))
        agent_cost["partial"] = stage not in logs or any(item["stage"] == stage for item in cost_summary["missing_sources"])
        _close_tally(agent_cost)
        cost_summary[stage + "_tickets"] = labels
        for name in ("cost_usd", "turns", "unknown_model_turns", *_TOKENS):
            cost_summary[f"{stage}_{name}"] = agent_cost[name]
    return {"batch": dict(batch), "messages": list(messages.values()), "cost_summary": cost_summary}


def _agent_logs(source):
    if source.project is None:
        yield "gd2", GD2_USAGE_PATH
        if source.agents:
            yield "gd3", source.agents / "gd3-usage.jsonl"
    elif source.agents:
        for stage in ("gd2", "gd3"):
            yield stage, source.agents / f"{stage}-usage.jsonl"


def _load_usage(path, cutoff, stage="gd2", project=None, missing=None, *, optional=False, previous=None):
    """Keep readable sessions, signalling an incomplete log once per project and stage."""
    records = []
    incomplete = False
    if not path:
        return records
    try:
        with path.open("rb") as stream:
            for line in stream:
                if not line.strip():
                    continue
                before = False
                try:
                    entry = json.loads(line)
                    if not isinstance(entry, dict):
                        raise ValueError()
                    ts = _timestamp(entry.get("ts"))
                    if ts is None or not math.isfinite(ts):
                        raise ValueError()
                    before = cutoff is not None and ts < cutoff
                    if before:
                        if previous is None:
                            continue
                        previous["covered"] |= ts <= previous["start"]
                        if ts < previous["start"]:
                            continue
                    if any(entry.get(key) is not None and not isinstance(entry[key], str)
                           for key in ("provider", "model", "ticket_ref", "ticket_key", "phase")):
                        raise ValueError()
                    counts = {key: int(entry.get(key) or 0) for key in ("model_calls", *_TOKENS)}
                    if before:
                        _add_period(previous, pricing_catalog.estimate_cost(
                            entry.get("provider"), entry.get("model"), counts["tokens_in"], counts["tokens_out"],
                            cache_hit=counts["cache_hit_tokens"], reasoning_tokens=counts["reasoning_tokens"],
                            ts=ts, auth=entry.get("auth")))
                        continue
                    latency = entry.get("latency_ms")
                    if latency is not None:
                        latency = int(latency)
                except (ValueError, TypeError, OverflowError, RecursionError):
                    if before:
                        previous["damaged"] = True  # the period on the page is still complete
                    else:
                        incomplete = True
                    continue
                state = str(entry.get("state") or "").upper()
                if state != "FAILED" and entry.get("published") is True:
                    state = "PUBLISHED"
                elif not state and entry.get("published") is False:
                    state = "DONE"  # The GĐ2 runner writes this after completing without publishing.
                records.append({
                    "id": f"{stage}:{entry.get('ticket_key') or entry.get('ticket_ref') or int(ts)}:{int(ts)}",
                    "run_id": None,
                    "ts": ts,
                    "stage": stage,
                    "phase": entry.get("phase") or ("gd2_qa" if stage == "gd2" else "gd3_fix"),
                    "provider": entry.get("provider"),
                    "auth": entry.get("auth") if entry.get("auth") in ("key", "login") else None,
                    "model": entry.get("model"),
                    **counts,
                    "latency_ms": latency,
                    "final_state": state or "UNKNOWN",
                    "decision_rule": entry.get("intent"),
                    "ticket_ref": entry.get("ticket_ref") or entry.get("ticket_key"),
                })
    except OSError as error:
        incomplete = not (optional and isinstance(error, FileNotFoundError))
    if incomplete and missing is not None:
        missing.append(dict(project.identity(), stage=stage))
    return records


def _turn_cost(turn):
    return price_settings.estimate(turn, pricing_catalog.current())


_COSTS = ("cost_usd", "api_cost_usd", "oauth_equivalent_usd")
_TOKENS = ("tokens_in", "cache_hit_tokens", "tokens_out", "reasoning_tokens")


def _tally(**names):
    return dict(names, turns=0, model_turns=0, unknown_model_turns=0, zero_token_turns=0, **dict.fromkeys(_TOKENS, 0),
                **dict.fromkeys(_COSTS, 0.0))


def _count_turn(row, turn, est):
    row["turns"] += 1
    row["zero_token_turns" if est["billing_mode"] == "zero" else "model_turns"] += 1
    for name in _TOKENS:
        row[name] += turn[name]
    if est["cost_usd"] is None:
        row["unknown_model_turns"] += 1
    else:
        row["cost_usd"] += est["cost_usd"]
        kind = {"api": "api_cost_usd", "oauth_equivalent": "oauth_equivalent_usd"}.get(est["billing_mode"])
        if kind:
            row[kind] += est["cost_usd"]


def _close_tally(row, *, precision=6):
    for name in _COSTS:
        row[name] = round(row[name], precision)
    row["cache_hit_rate"] = round(row["cache_hit_tokens"] / row["tokens_in"] * 100.0, 1) if row["tokens_in"] else 0.0
    priced = row["model_turns"] - row["unknown_model_turns"]
    row["avg_cost_usd"] = round(row["cost_usd"] / priced, 6) if priced else None
    if (row["unknown_model_turns"] and not priced) or (row.get("partial") and not row["turns"]):
        row.update(dict.fromkeys(_COSTS))
    return row


def _count_stage(row, stage, est):
    for field, delta in (("cost_usd", est["cost_usd"] or 0),
                         ("unknown_model_turns", est["cost_usd"] is None),
                         ("model_turns", est["billing_mode"] != "zero")):
        name = f"{stage}_{field}"
        row[name] = row.get(name, 0) + delta


def _close_stages(row, stages, supported, *, precision=6):
    for stage in stages:
        unknown = row.setdefault(stage + "_unknown_model_turns", 0)
        priced = row.setdefault(stage + "_model_turns", 0) - unknown
        name = stage + "_cost_usd"
        if ((stage != "total" and stage not in supported) or (unknown and not priced)
                or (stage in row.get("missing_stages", ()) and name not in row)):
            row[name] = None
        else:
            row[name] = round(row.get(name, 0.0), precision)


def _known_sum(rows, field):
    known = [row[field] for row in rows if row[field] is not None]
    return round(sum(known), 6) if known or not rows else None


def _source_turns(source, db, found, cutoff, stages):
    """The GĐ1 sessions in this database, including those of a transferred group."""
    turns = []
    if "gd1" in stages and (columns := _columns(db, "classification_runs")):
        auth = "auth_kind" if "auth_kind" in columns else "NULL"
        where = " WHERE created_at >= ?" if cutoff is not None else ""
        for row in db.execute(
            f"SELECT {auth} AS auth_kind, run_id, created_at, phase, mode, provider, model, model_calls, latency_ms, chat_id, "
            "id_space, message_ids, "
            "final_state, decision_rule, ticket_ref, tokens_in, cache_hit_tokens, tokens_out, reasoning_tokens "
            f"FROM classification_runs{where}", (cutoff,) if cutoff is not None else ()):
            run_id = source.public(row["run_id"])
            project = admin_sources.owner(found, source, row["chat_id"])
            url = None
            if project is not source and not pricing_catalog.normalize_ticket_ref(row["ticket_ref"])[2]:
                messages = _messages(db, row, _list_json(row["message_ids"]))
                url = next((m["issue_url"] for m in messages if _https_url(m["issue_url"])), None)
            turns.append({
                "id": f"gd1:{run_id}",
                "auth": row["auth_kind"],
                "run_id": run_id,
                "ts": float(row["created_at"]) if row["created_at"] is not None else 0.0,
                "stage": "gd1",
                **{name: row[name] for name in ("phase", "provider", "model", "latency_ms", "final_state",
                                                "decision_rule", "ticket_ref")},
                **{name: int(row[name] or 0) for name in ("model_calls", *_TOKENS)},
                "project": project.project,
                "ticket": _project_ticket(project, row["ticket_ref"], url, transferred=project is not source),
            })
    return turns


def _missing_data(sources):
    return {"missing": list(dict.fromkeys(item["project_name"] for item in sources)), "missing_sources": sources}


def _add_period(period, estimate):
    period["turns"] += 1
    if estimate["cost_usd"] is None:
        period["unknown"] += 1
    else:
        period["total"] += estimate["cost_usd"]


def _comparison(total, unknown, previous, covered, missing=False):
    if missing:
        return {"reason": "missing_source"}
    if unknown or previous["unknown"]:
        return {"reason": "unpriced"}
    if not covered:
        return {"reason": "short_history"}
    before = round(previous["total"], 8)
    if not before:
        return {"reason": "zero_previous"}
    delta = round(total - before, 8)
    return dict(previous=before, delta=delta, percent=round(100 * delta / before, 1))


def _previous_runs(source, db, found, project, cutoff, previous):
    """Only pricing inputs, never message lookups, ticket resolution or lists of past turns."""
    if not _columns(db, "classification_runs") or (project and source.project is not None and source != project):
        return

    def visible(chat):
        return not project or admin_sources.owner(found, source, chat) == project

    if not previous["covered"]:
        history = db.execute("SELECT DISTINCT chat_id FROM classification_runs WHERE created_at <= ?", (previous["start"],))
        previous["covered"] = any(visible(row[0]) for row in history)
    for provider, model, tin, tout, cache, reasoning, ts, auth, chat in db.execute(
            f"SELECT {_cost_columns(db)}, chat_id FROM classification_runs WHERE created_at >= ? AND created_at < ?",
            (previous["start"], cutoff)):
        if visible(chat):
            _add_period(previous, pricing_catalog.estimate_cost(
                provider, model, tin, tout, cache_hit=cache, reasoning_tokens=reasoning, ts=ts, auth=auth))


def _cost_bars(days, start, now):
    """Calendar boundaries in Vietnam, clipped to the rolling window at both ends."""
    unit = "hour" if days == 1 else "month" if not days and now - start >= 45 * 86400 else "day"
    edge = datetime.fromtimestamp(start, price_settings.VN).replace(minute=0, second=0, microsecond=0)
    if unit != "hour":
        edge = edge.replace(hour=0)
    if unit == "month":
        edge = edge.replace(day=1)
    bars = []
    while edge.timestamp() <= now:
        if unit == "month":
            following = (edge + timedelta(days=32)).replace(day=1)
        else:
            following = edge + timedelta(hours=1 if unit == "hour" else 24)
        bars.append(dict(start=max(start, edge.timestamp()), end=min(now, following.timestamp()),
                         partial_start=start > edge.timestamp(), partial_end=now < following.timestamp(),
                         turns=0, tickets={}))
        edge = following
    return dict(unit=unit, bars=bars)


def _close_bars(bars, stages, unavailable, by_ticket):
    gaps = {item.get("stage") for item in unavailable}
    for bar in bars:
        tickets = bar.pop("tickets")
        bar["top_ticket"] = None
        if tickets:
            key = max(tickets, key=tickets.get)
            ticket = by_ticket[key]
            bar["top_ticket"] = dict(project_id=ticket["project_id"], project_name=ticket["project_name"],
                                     ticket_label=ticket["ticket_label"], cost_usd=round(tickets[key], 8))
        # Keep the estimate's precision. Rounding every bar to six places loses small turns.
        _close_stages(bar, (*stages, "total"), stages, precision=8)
        for stage in stages:
            if (stage in gaps or None in gaps) and not bar[stage + "_model_turns"]:
                bar[stage + "_cost_usd"] = None
        if unavailable and not bar["turns"]:
            bar["total_cost_usd"] = None


def _costs(found, databases, query, now, missing=()):
    params = parse_qs(query, keep_blank_values=True, max_num_fields=16)
    days = _bounded_int(params.get("days", ["7"])[0], minimum=0, maximum=3650)
    stage_filter = params.get("stage", ["all"])[0].strip().lower()
    order = params.get("sort", ["cost"])[0]
    if stage_filter not in ("all", *pricing_catalog.STAGE_LABELS) or order not in ("cost", "latest"):
        raise ValueError()
    stages = tuple(pricing_catalog.STAGE_LABELS) if stage_filter == "all" else (stage_filter,)
    limit = _bounded_int(params.get("limit", [str(COST_RECENT_LIMIT)])[0], minimum=1, maximum=COST_RECENT_MAX)
    cutoff = None if days == 0 else now - days * 86400
    project = _project_filter(params, found)
    projects = {source.project: source for source in found}
    selected = [project] if project else found
    stages = tuple(stage for stage in stages if any(stage in s.stages for s in selected))

    def affects(item, owner):
        key = owner.identity()["project_id"]
        return item.get("project_id") == key or key in item.get("history_for", ())

    unavailable = [item for item in missing if not item.get("stage") or
                   (item["stage"] in stages and (not project or affects(item, project)))]

    previous = None
    if days:
        previous = dict(start=now - 2 * days * 86400, covered=False, damaged=False, total=0., turns=0, unknown=0)
        if "gd1" in stages:
            for source, db in databases:
                _previous_runs(source, db, found, project, cutoff, previous)
    turns = [turn for source, db in databases for turn in _source_turns(source, db, found, cutoff, stages)
             if turn["ts"] <= now and (project is None or turn["project"] == project.project)]
    # Agent journals can still be read when the project's GĐ1 database is busy.
    for source in selected:
        for stage, path in _agent_logs(source):
            if stage in stages:
                turns += [dict(turn, project=source.project, ticket=_project_ticket(source, turn["ticket_ref"]))
                          for turn in _load_usage(path, cutoff, stage, source, unavailable, previous=previous)
                          if turn["ts"] <= now]
    turns.sort(key=lambda turn: (turn["ts"], turn["run_id"] or 0), reverse=True)
    start = cutoff if days else turns[-1]["ts"] if turns else now
    trend = _cost_bars(days, start, now)
    bars = reversed(trend["bars"])
    bar = next(bars)

    total = _tally()
    by_stage = {stage: _tally(stage=stage, stage_label=pricing_catalog.STAGE_LABELS[stage]) for stage in stages}
    by_project, by_activity, by_model, by_ticket = {}, {}, {}, {}
    recent_turns = []
    missing_prices = {}
    catalog = pricing_catalog.current()
    for turn in turns:
        stage, act_key, act_label = pricing_catalog.activity_info(turn["phase"], turn["stage"])
        est = _turn_cost(turn)
        cost, mode = est["cost_usd"], est["billing_mode"]
        if mode == "unclassified":
            total["unclassified_turns"] = total.get("unclassified_turns", 0) + 1
        t_key, t_label, t_url = turn["ticket"]
        place = dict(projects[turn["project"]].identity(), project=turn["project"])

        while turn["ts"] < bar["start"]:
            bar = next(bars)
        bar["turns"] += 1
        _count_stage(bar, stage, est)
        _count_stage(bar, "total", est)
        if turn["project"] not in by_project:
            by_project[turn["project"]] = _tally(**place, repo=projects[turn["project"]].repo)
        prow = by_project[turn["project"]]
        _count_stage(prow, stage, est)
        if act_key not in by_activity:
            by_activity[act_key] = _tally(activity_key=act_key, activity_label=act_label, stage=stage)
        act = by_activity[act_key]
        for row in (total, by_stage[stage], prow, act):
            _count_turn(row, turn, est)

        if t_label:
            ticket_id = (turn["project"], t_key)
            if t_key and cost is not None and re.fullmatch(r"#[1-9]\d*", t_label):
                tickets = bar["tickets"]
                tickets[ticket_id] = tickets.get(ticket_id, 0.) + cost
            trow = by_ticket.get(ticket_id)
            if trow is None:
                trow = by_ticket[ticket_id] = {
                    "ticket_key": t_key, "ticket_label": t_label, "ticket_url": t_url, **place,
                    "latest_ts": turn["ts"], "latest_run_id": None,
                    **{f"{name}_{field}": 0 for name in pricing_catalog.STAGE_LABELS
                       for field in ("turns", "cost_usd", "tokens_in", "tokens_out")},
                    "total_turns": 0, "total_tokens_in": 0, "total_cache_hit_tokens": 0, "total_tokens_out": 0,
                    "total_cost_usd": 0.0, "api_cost_usd": 0.0, "oauth_equivalent_usd": 0.0,
                }
            if t_url and not trow["ticket_url"]:
                trow["ticket_url"] = t_url
            if turn["run_id"] is not None and trow["latest_run_id"] is None:  # the turns come newest first
                trow["latest_run_id"] = turn["run_id"]
            for prefix in (stage, "total"):
                trow[prefix + "_turns"] += 1
                trow[prefix + "_tokens_in"] += turn["tokens_in"]
                trow[prefix + "_tokens_out"] += turn["tokens_out"]
                _count_stage(trow, prefix, est)
            trow["total_cache_hit_tokens"] += turn["cache_hit_tokens"]
            if mode in ("api", "oauth_equivalent"):
                trow["api_cost_usd" if mode == "api" else "oauth_equivalent_usd"] += cost or 0

        if mode != "zero":
            model_name = est["pricing_model"] or pricing_catalog.normalize_model(turn["model"], turn["provider"]) or "Chưa rõ"
            if cost is None:
                missing_prices[model_name] = missing_prices.get(model_name, 0) + 1
            prov_name = turn["provider"] or est["platform"] or "unknown"
            mkey = (prov_name, model_name, mode)
            mrow = by_model.get(mkey)
            if mrow is None:
                card = catalog.at(est["pricing_model"], turn["ts"])
                mrow = by_model[mkey] = _tally(
                    provider=prov_name, model=model_name, platform_label=est["platform_label"] or prov_name,
                    billing_mode=mode, billing_label=est["billing_label"],
                    rate_in=card.input_per_1m if card else None,
                    rate_cache=card.cache_hit_per_1m if card else None,
                    rate_out=card.output_per_1m if card else None,
                    off_peak_multiplier=card.off_peak_multiplier if card else 1.0)
            elif model_name in catalog.timeline and not mrow.get("multiple_rates"):
                rates = price_settings.card_prices(catalog.at(model_name, turn["ts"]))
                if (rates or [None, None, None]) != [mrow["rate_in"], mrow["rate_cache"], mrow["rate_out"]]:
                    mrow.update(multiple_rates=True, rate_in=None, rate_cache=None, rate_out=None)
            _count_turn(mrow, turn, est)

        if len(recent_turns) < limit:
            recent_turns.append({
                **{name: turn[name] for name in ("id", "run_id", "ts", "provider", "model", "model_calls", "latency_ms",
                                                 "final_state", "decision_rule", "ticket_ref", *_TOKENS)},
                **place,
                "stage": stage,
                "ticket_label": t_label, "ticket_url": t_url,
                "activity_key": act_key,
                "activity_label": act_label,
                "pricing_model": est["pricing_model"],
                "platform_label": est["platform_label"],
                "cost_usd": cost,
                "billing_mode": mode,
                "billing_label": est["billing_label"],
                "peak": est["peak"],
            })

    def by_cost(rows):
        return sorted(map(_close_tally, rows.values()), key=lambda row: (row["cost_usd"] or 0, row["turns"]), reverse=True)

    total["partial"] = bool(unavailable)
    _close_tally(total, precision=8)
    for row in by_stage.values():
        row["partial"] = any(item.get("stage") == row["stage"] for item in unavailable)
    for source in selected:
        gaps = list(dict.fromkeys(item["stage"] for item in unavailable if affects(item, source)))
        if gaps:
            row = by_project.setdefault(source.project, _tally(**source.identity(), project=source.project, repo=source.repo))
            row.update(missing_stages=gaps, partial=True)
    for row in by_project.values():
        _close_stages(row, pricing_catalog.STAGE_LABELS, projects[row["project"]].stages)
    _close_bars(trend["bars"], stages, unavailable, by_ticket)
    ticket_rows = list(by_ticket.values())
    for row in ticket_rows:
        _close_stages(row, (*pricing_catalog.STAGE_LABELS, "total"), projects[row["project"]].stages, precision=8)
        row["unknown_model_turns"] = row["total_unknown_model_turns"]
        for field in ("api_cost_usd", "oauth_equivalent_usd"):
            row[field] = round(row[field], 6) if row["total_cost_usd"] is not None else None
    if order == "latest":
        ticket_rows.sort(key=lambda row: row["latest_ts"], reverse=True)
    else:
        ticket_rows.sort(key=lambda row: (row["total_cost_usd"] is not None, row["total_cost_usd"], row["latest_ts"]),
                         reverse=True)
    linked = [row for row in ticket_rows if row["ticket_key"] is not None]
    ticket_cost = _known_sum(linked, "total_cost_usd")
    return {
        **_missing_data(unavailable),
        "trend": trend,
        "comparison": _comparison(total["cost_usd"], total["unknown_model_turns"], previous,
                                  previous["covered"], unavailable or previous["damaged"]) if days else None,
        "summary": {
            "days": days, "stage": stage_filter, "partial": total["partial"],
            "unclassified_turns": total.get("unclassified_turns", 0),
            "total_cost_usd": total["cost_usd"], "total_turns": total["turns"],
            "unknown_model_turns": total["unknown_model_turns"], "avg_cost_per_model_turn": total["avg_cost_usd"],
            **{name: total[name] for name in ("api_cost_usd", "oauth_equivalent_usd", "model_turns", "zero_token_turns",
                                              "cache_hit_rate", *_TOKENS)},
        },
        "by_stage": [_close_tally(row) for row in by_stage.values()],
        "by_project": by_cost(by_project),
        "by_activity": by_cost(by_activity),
        "by_ticket": ticket_rows[:100],
        "ticket_totals": {
            "ticket_count": len(linked),
            "unknown_model_turns": sum(row["unknown_model_turns"] for row in linked),
            **{name + "_cost_usd": _known_sum(linked, name + "_cost_usd") for name in pricing_catalog.STAGE_LABELS},
            "total_cost_usd": ticket_cost,
            "avg_cost_per_ticket": round(ticket_cost / len(linked), 6)
            if linked and not unavailable and not any(row["unknown_model_turns"] for row in linked) else None,
        },
        "by_model": by_cost(by_model),
        "recent_turns": recent_turns,
        "rate_cards": pricing_catalog.rate_cards_public(now),
        "price_note": catalog.note, "missing_prices": missing_prices,
    }


def _overview_usage(found, selected, now, settings):
    """Two disjoint seven-day windows. Avoid building the Costs page's ticket, message and run details."""
    week = 7 * 86400
    cutoff = now - 2 * week
    catalog = settings.catalog()
    periods = [dict(total=0., unknown=0, turns=0) for _ in range(2)]
    covered = False
    used, unpriced = set(), {}

    def remember(name, ts, missing_rate):
        if name not in used:
            if not model_prices.valid_model(name):
                return
            used.add(name)
            if catalog.at(name, now) is None:
                unpriced[name] = ts
        if missing_rate:
            unpriced[name] = min(ts, unpriced.get(name, ts))

    def count(turn):
        nonlocal covered
        ts = turn["ts"]
        if ts > now:
            return
        covered |= ts <= cutoff
        estimate = price_settings.estimate(turn, catalog)
        if estimate["billing_mode"] != "zero" or turn["model_calls"]:
            name = estimate["pricing_model"] or pricing_catalog.normalize_model(turn["model"], turn["provider"])
            remember(name, ts, estimate["cost_usd"] is None)
        if ts < cutoff:
            return
        _add_period(periods[int(ts < now - week)], estimate)

    # Groups transferred to a project keep their original history in the main database.
    sources = [found[0], *(s for s in selected if s.project is not None)]
    with _read_databases(sources) as (databases, missing):
        if missing:
            raise ValueError()
        for source, db in databases:
            if not _columns(db, "classification_runs"):
                continue

            def visible(chat):
                return source.project is not None or len(found) == len(selected) or admin_sources.owner(found, source, chat) in selected

            if not covered:
                history = db.execute("SELECT DISTINCT chat_id FROM classification_runs WHERE created_at < ?", (cutoff,))
                covered = any(visible(row[0]) for row in history)

            # Old runs matter for missing rates, but only one timestamp per model and chat is needed.
            old = """SELECT chat_id, provider, model, MIN(created_at),
                            MIN(CASE WHEN tokens_in > 0 OR tokens_out > 0 OR reasoning_tokens > 0 THEN created_at END)
                     FROM classification_runs WHERE created_at < ?
                       AND (model_calls > 0 OR tokens_in > 0 OR tokens_out > 0 OR reasoning_tokens > 0)
                     GROUP BY chat_id, provider, model"""
            for chat, provider, model, first, billed in db.execute(old, (cutoff,)):
                if visible(chat):
                    name = pricing_catalog.normalize_model(model, provider)
                    remember(name, first, billed is not None and catalog.at(name, billed) is None)
            for row in db.execute(f"SELECT {_cost_columns(db)}, model_calls, chat_id FROM classification_runs "
                                  "WHERE created_at >= ?", (cutoff,)):
                if visible(row["chat_id"]):
                    count(dict(row, ts=row["created_at"], auth=row["auth_kind"]))
    for source in selected:
        for stage, path in _agent_logs(source):
            for turn in _load_usage(path, None, stage, source, missing):
                count(turn)
    if missing:
        raise ValueError()
    for period in periods:
        period["total"] = None if period["unknown"] else round(period["total"], 8)
    comparison = _comparison(periods[0]["total"], periods[0]["unknown"], periods[1], covered)
    return dict(current=periods[0], previous=periods[1], comparison=comparison), used, unpriced


def _overview_last_message(found, selected):
    latest = []
    with _read_databases([found[0], *(s for s in selected if s.project is not None)]) as (databases, missing):
        if missing:
            raise ValueError()
        for source, db in databases:
            if _columns(db, "messages"):
                for chat, stamp in db.execute("SELECT chat_id, MAX(received_at) FROM messages GROUP BY chat_id"):
                    if admin_sources.owner(found, source, chat) in selected:
                        latest.append(_timestamp(stamp))
    return max(latest, default=None)


def _overview_quota(helper):
    choices, failed, quotas = [], [], []
    if "codex_accounts" in helper:
        accounts = codex_quota.attach(codex_accounts.public_accounts(helper["codex_accounts"]))
        quotas.extend((row["alias"], "codex", row.get("quota") or {}, row.get("check")) for row in accounts["accounts"])
    quotas.extend((name, "vendor", quota, None) for name, quota in vendor_quota.view().items())
    for name, kind, quota, check in quotas:
        if quota.get("state") == "login" or check in ("auth", "identity"):
            failed.append(dict(name=name, kind=kind))
        if quota.get("state") == "ok":
            for window in quota["windows"]:
                used = window.get("used")
                if type(used) in (int, float) and 0 <= used <= 100:
                    choices.append(dict(name=name, kind=kind, left=100 - used, resets=window.get("resets")))
    return dict(lowest=min(choices, key=lambda row: row["left"], default=None), failed=failed)


def _overview_keys(server, now):
    today = datetime.fromtimestamp(now).date()
    rows = server.secret_store.status(server.required_secrets, metadata_only=True, today=today)
    keys = []
    for row in rows:
        if row["state"] != "missing" and row.get("expires_at"):
            expires = datetime.fromisoformat(row["expires_at"]).date()
            days = (expires - today).days
            if days <= 14:
                keys.append(dict(name=row["name"], label=row["description"], days=days, expires=expires.isoformat()))
    return keys


def _overview_stopped(db_path, selected):
    """The Listener's local list operation reports worker state without scanning Telegram."""
    from . import project_ipc
    ids = {s.project for s in selected if s.project is not None}
    if not ids or not project_ipc.socket_path(db_path).is_socket():
        return []
    rows = project_ipc.request(db_path, "list", {})["projects"]
    return [str(row["id"]) for row in rows if row["id"] in ids and row["mode"] != "paused" and row["running"] is False]


def _overview_progress(source):
    for _ in range(2):
        missing = []
        _, items = _project_progress(source, missing)
        if not missing:
            return [dict(number=n, status=r.get("status"), updated_at=_count(r.get("updated_at")))
                    for n, r in list(_distinct_progress(items).items())[:50]]
    raise ValueError()


def _overview_fields(row, *fields):
    return {k: row[k] for k in fields if k in row}


def _overview_reports(source, *, db_path=None):
    nx = profile(NEXORA) if source.project is None else None
    source_db = None
    if (not nx and source.project == _REPORT_REPO_ID and source.repo == _REPORT_REPO and db_path
            and Path(source.db_path) == Path(db_path).parent / "projects" / _REPORT_GENERATION / "triage.sqlite3"):
        source_db = source.db_path
    reports = _agent_reports(source.agents, "/api/agent-reports", nx=nx, source_db=source_db, owner=False)
    rows = []
    for item in reports["items"]:
        row = _overview_fields(item, "number", "state", "headline", "title", "updated_at", "actions",
                               "answerable", "gd2_state", "idle", "native", "closure",
                               "manual_source", "manual_status")
        if item.get("approved_revision"):
            row["approved_revision"] = True
        if item.get("line"):
            row["line"] = _overview_fields(item["line"], "stage", "running")
        rows.append(row)
    return rows


def _overview_pull(pull):
    # Only what the board needs to decide if this person can review the release.
    row = _overview_fields(pull, "repo", "target", "pr", "url", "carried", "state", "actions", "can_merge",
                           "head_sha", "base_sha", "tree_sha", "merge_sha", "run_id", "attempt")
    proof = pull.get("proofs")
    if proof:
        row["proofs"] = {key: _overview_fields(proof[key], "id", "attempt")
                         for key in ("run", "build_job", "deploy_job") if proof.get(key)}
        row["proofs"]["served"] = proof.get("served")
    return row


def _overview_delivery(server, source):
    reader = server.nexora if source.project is None else server.delivery
    if not reader:
        return {"configured": False}
    data = reader.board() if source.project is None else reader.overview()
    view = data["overview"]
    if not view:
        raise ValueError()
    gates = ("github_write", "merge_staging", "merge_master", "telegram_send")
    tickets = []
    for ticket in view["tickets"]:
        row = _overview_fields(ticket, "number", "title", "state", "updated_at", "actions", "reason", "paused")
        if ticket.get("prs"):
            row["prs"] = [_overview_pull(pull) for pull in ticket["prs"]]
        if ticket.get("gates"):
            row["gates"] = _overview_fields(ticket["gates"], *gates)
        if ticket.get("live"):
            row["live"] = {k: _overview_fields(v, "verdict", "release_id")
                           for k, v in ticket["live"].items() if k in TARGETS and v}
        _add_headline(row)
        tickets.append(row)
    alerts = [_overview_fields(a, "ticket", "kind") for a in view.get("alerts") or ()
              if a.get("kind") in ("no_run", "slow_run")]
    return dict(configured=True, stale=data["stale"], overview=dict(
        tickets=tickets, policy=_overview_fields(view["policy"], "enabled", "stopped"),
        gates=_overview_fields(view.get("gates") or {}, *gates), heartbeat_at=view.get("heartbeat_at"), alerts=alerts))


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
        row["run_id"]: tuple(row[field] for field in (*UPDATE_FIELDS, "has_error", "thread_id"))
        for row in db.execute(
            f"SELECT run_id, {', '.join(UPDATE_FIELDS)}, error IS NOT NULL AS has_error, {key} AS thread_id "
            "FROM classification_runs "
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
    if not isinstance(actor, str) or not re.fullmatch(r"(admin-ui|cli)\.[0-9a-f]{12}", actor):
        raise ValueError()
    name = _enum(job["name"], secret_ipc.WRITE_NAMES | {"main-project.json"})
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
    if name == CODEX_AUTH and "operation" in job:
        public["operation"] = _enum(job["operation"], secret_ipc.PROFILE_ACTIONS)
    failed = job.get("failed_probe")
    if failed is not None and name in workflows.WORKFLOWS and check in workflows.PROBE_FAILURES:
        public["failed_probe"] = {"slot": _enum(failed["slot"], workflows.SLOTS),
                                  "connection": _enum(failed["connection"], workflows.PROVIDERS)}
    if name == CODEX_MODEL_NAME and job.get("failed_slot") is not None and check in MODEL_CHECK_FAILURES:
        public["failed_slot"] = _enum(job["failed_slot"], workflows.SLOTS)
    return public


def _public_history(entries):
    if type(entries) is not list:
        raise ValueError()
    history = []
    for entry in entries[:10]:
        if entry["name"] == "model-prices":
            action = _enum(entry["action"], price_settings.ACTIONS)
            history.append({"name": "model-prices", "ts": _stamp(entry["ts"]), "actor": _actor(entry["actor"]),
                            "action": action, "action_label": price_settings.ACTIONS[action],
                            "source": _enum(entry["source"], ("ui",)), "result": _enum(entry["result"], ("saved",))})
            continue
        name = _enum(entry["name"], RESOURCE_LABELS)
        public = {
            "ts": _stamp(entry["ts"]), "action": _enum(entry["action"], ("set", "rollback", "migrate")),
            "name": name, "actor": _actor(entry["actor"]),
            "source": _enum(entry["source"], ("cli", "ui", "migrate")),
            "result": _enum(entry["result"], secret_ipc.OUTCOMES),
        }
        model = entry.get("model")
        if name == CODEX_MODEL_NAME and is_model(model):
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
            or (active and selected is not None and selected not in efforts and not is_vendor(status["selected"]))
            or effective != (selected if active and selected is not None else default)):
        raise ValueError()
    return fields


def _public_codex_model(value):
    def model_id(model):
        if not isinstance(model, str) or not MODEL_RE.fullmatch(model):
            raise ValueError()
        return model

    def chosen(model):
        if not is_model(model):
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
            effective = None if effective == "" else chosen(effective)
            if allowed == [""]:
                allowed = []
        else:
            default, effective = model_id(default), chosen(effective)
        allowed = [model_id(model) for model in allowed]
        selected, previous = value["selected"], value["previous"]
        custom_supported = _bool(value.get("custom_supported", False))
        selected_custom = custom_supported and _bool(value["selected_custom"])
        if selected_custom and selected is None:
            raise ValueError()
        if effective != default and effective not in allowed and not (
                (selected_custom or is_vendor(selected)) and value["selected_state"] == "ok" and effective == selected):
            raise ValueError()
        has_effort = any(key in value for key in CODEX_EFFORT_FIELDS)
        states = ("none", "ok", "not_allowed", "bad_format", "unreadable")
        if has_effort:
            states += ("effort_not_allowed",)
        status = {
            "transport": transport, "default": default, "allowed": allowed, "effective": effective,
            "selected": None if selected is None else chosen(selected),
            "selected_state": _enum(value["selected_state"], states),
            "updated_at": _stamp(value["updated_at"]),
            "previous": None if previous is None else chosen(previous),
        }
        if has_effort:
            status.update(_public_codex_effort(value, status))
        if custom_supported:
            status.update(custom_supported=True, selected_custom=selected_custom,
                          previous_custom=_bool(value["previous_custom"]))
        if "fallback_model" in value:
            fallback, previous_fallback = (value[key] for key in ("fallback_model", "previous_fallback_model"))
            for candidate, primary in ((fallback, effective), (previous_fallback, previous)):
                if candidate is not None and (chosen(candidate) == primary or primary is None):
                    raise ValueError()
            if fallback is not None and status["selected_state"] != "ok":
                raise ValueError()
            status.update(fallback_model=fallback, previous_fallback_model=previous_fallback)
            for field, candidate in (("fallback_effort", fallback), ("previous_fallback_effort", previous_fallback)):
                effort = value.get(field)
                if effort is not None and (candidate is None or not has_effort):
                    raise ValueError()
                status[field] = None if effort is None else _enum(effort, EFFORT_VALUES)
            if (status["fallback_effort"] is not None and not is_vendor(fallback)
                    and status["fallback_effort"] not in status["efforts"]):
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
    accounts = {}
    if "codex_accounts" in data:
        try:
            accounts["codex_accounts"] = codex_quota.attach(codex_accounts.public_accounts(data["codex_accounts"]))
        except (TypeError, KeyError, ValueError):
            accounts["codex_accounts"] = None
    providers = vendor_quota.view()
    if providers:
        accounts["vendor_quota"] = providers
    read = vendor_quota.reading()
    if read:
        accounts["quota_read"] = read
    return {
        **accounts,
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
                projected["allowed"] = {slot: [_enum(item, workflows.PROVIDERS) for item in row["allowed"][slot]]
                                        for slot in workflows.SLOTS}
            if name == workflows.ASSISTANT:
                projected["app_server_live"] = _bool(row.get("app_server_live", False))
                projected["effective_app_server"] = workflows.selection(row.get("effective_app_server"))
            public[name] = projected
        except (KeyError, TypeError, ValueError):
            continue
    return public


# A cancel follows the ticket. Every other Owner decision follows one exact report revision.
LOG = logging.getLogger(__name__)
_REPORTS = profile(MICROBIG).reports
_REPORT_REPO = manual_tickets.REPO
_REPORT_REPO_ID = int(MICROBIG)
DECISIONS = ("approve", "reject", "refresh", "answer", "cancel")
MODEL_ACTIONS = ("check", "save", "restore")
_REPORT_STATES = frozenset(("waiting-model", "model-blocked", "waiting-gd2", "gd2-unclear", "running", "awaiting-approval", "retry", "held", "closed", "needs-human",
                            "new", "executing", "rejected", "stale", "execution-failed", "review-ready",
                            "cancelling", "cancelled"))


_REPORT_GENERATION = manual_tickets.GEN
_REPORT_ID = re.compile(r"[a-f0-9]{64}")
_PATCH_LIMIT = 65536
_PROGRESS_LIMIT = 4 << 20
_JOB = re.compile(r"[1-9][0-9]{0,9}-(?:fix|repair|live)-[0-9a-f]{16}")
_JOB_IMAGES = ("before", "after", "live")
_CLOSURE_REASONS = frozenset(("completed", "not_planned", "duplicate"))


def _report_closure(data, repo):
    raw = data.get("closure")
    if not isinstance(raw, dict):
        return None
    at = raw.get("at")
    at = at if type(at) is int and 0 < at <= 9999999999 else 0
    reason = raw.get("reason")
    reason = reason if type(reason) is str and reason in _CLOSURE_REASONS else ""
    prs = []
    seen = set()
    raw_prs = raw.get("prs")
    if isinstance(raw_prs, list):
        for pr in raw_prs[:5]:
            if not isinstance(pr, dict):
                continue
            num = pr.get("number")
            merged_at = pr.get("merged_at")
            if type(num) is not int or num <= 0 or num in seen:
                continue
            if type(merged_at) is not int or not 0 < merged_at <= 9999999999:
                continue
            seen.add(num)
            prs.append(dict(number=num, title=_bounded(pr.get("title"), 240), merged_at=merged_at,
                            url=f"https://github.com/{repo}/pull/{num}"))
    if not at and not reason and not prs:
        return None
    return dict(at=at, reason=reason, prs=prs)


def _review_start(directory, nx):
    start = json.loads(_report_file(directory, "start.json", 4096))
    if type(start["floor"]) is not int or start["floor"] < 0:
        raise ValueError("invalid floor")
    if nx:
        groups = start["groups"]
        if (start["project_id"] != nx.project or start["repo"] != nx.repository("be").id
                or not re.fullmatch("[a-f0-9]{32}", start["generation"])
                or type(start["enabled_at"]) is not int or start["enabled_at"] <= 0
                or type(groups) is not list or not groups or any(type(g) is not int or g >= 0 for g in groups)
                or len(set(groups)) != len(groups)):
            raise ValueError("wrong source")
    elif (start["repo"], start["group"]) != (_REPORT_REPO_ID, -1005964032909):
        raise ValueError("wrong project")
    return start


def _decision_enabled(directory, start, nx=None):
    folder = directory / "decisions"
    if (not nx and (start.get("generation") != _REPORT_GENERATION or start["floor"] < 33) or
            folder.is_symlink() or not folder.is_dir()):
        return False
    meta = folder.stat()
    return os.name != "posix" or (meta.st_uid == os.geteuid() and not meta.st_mode & 0o077)


def _models_enabled(directory):
    try:
        start = json.loads(_report_file(directory, "start.json", 4096))
    except FileNotFoundError:
        return False
    return (start.get("repo") == 1498903305 and start.get("group") == -1005964032909
            and type(start.get("floor")) is int and _decision_enabled(directory, start))


def _proposal_ready(data, nx):
    plan = data["plan"]
    findings = plan.get("findings")
    bases = data.get("bases")
    if (plan.get("status") != "ready" or plan.get("questions") != [] or not plan.get("summary")
            or not plan.get("proposed") or not plan.get("checks") or not findings or len(findings) > 6
            or not isinstance(bases, dict) or not bases or not set(bases) <= {r.key for r in nx.repositories}
            or any(not re.fullmatch("[a-f0-9]{40}", sha) for sha in bases.values())
            or any(not _REPORT_ID.fullmatch(data.get(key) or "") for key in ("plan_meta_sha", "rev_sha"))):
        return False
    return all(isinstance(f, dict) and f.get("repo") in bases and f.get("path") and f.get("observation")
               for f in findings)


def _decision_actions(directory, data, nx=None):
    if nx and data["state"] == "gd2-unclear":
        return ["refresh"]
    if data["state"] in ("stale", "execution-failed", "model-blocked"):
        return ["refresh"]
    if data["state"] != "awaiting-approval":
        return []
    if nx and not _proposal_ready(data, nx):
        return ["refresh", "reject"]
    if not _REPORT_ID.fullmatch(data.get("ticket_digest") or ""):
        return ["refresh", "reject"]
    if data["plan"].get("ui"):
        try:
            _report_preview(directory, data["number"], data.get("preview_sha", ""))
        except (OSError, ValueError):
            return ["refresh", "reject"]
    try:
        if nx:
            microbig_models.validate(data.get("models"))
        else:
            microbig_models.pinned(data)
    except ValueError:
        return ["refresh", "reject"]
    return ["approve", "reject"]


def _report_preview(directory, number, expected):
    png = _report_file(directory, f"issue-{number}.png", 2 * 1024 * 1024)
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or (
            expected is not None and hashlib.sha256(png).hexdigest() != expected):
        raise ValueError("invalid preview")
    return png


def _answerable(data):
    """GĐ2 or GĐ3 has stopped, or its proposal waits: the Owner may tell GĐ2 what to do next."""
    return (data["state"] in ("gd2-unclear", "awaiting-approval", "execution-failed")
            or data["state"] == "waiting-gd2" and data.get("gd2_state") == "failed")


class CancelRefused(Exception):
    pass


def _save_decision(directory, number, revision, action, actor, now, note=None, delivery=None, nx=None):
    # Only the worker owns reports. A replacement report cannot invalidate a ticket-wide stop.
    cancel = action == "cancel"
    item = _agent_reports(directory, f"/api/agent-reports/{number}", summary=cancel, nx=nx)
    folder = directory / "decisions"
    record = dict(number=number, action=action, actor=actor, at=int(now))
    if cancel:
        if not item or not item.get("can_cancel"):
            raise CancelRefused("cancel_not_allowed")
        if delivery is not None:
            problem = delivery.stop_for_cancel(number, actor)
            if problem:
                raise CancelRefused(problem)
        destination = folder / f"{number}.cancel.json"
    else:
        offered = item and (item.get("answerable") if action == "answer" else action in item.get("actions", ()))
        if not offered or item.get("revision") != revision:
            raise FileExistsError("expired decision")
        record["revision"] = revision
        if note is not None:
            record["note"] = note
        destination = folder / f"{number}-{revision}.json"
    tmp = folder / (".pending-" + secrets.token_hex(16))
    with tmp.open("xb") as stream:
        try:
            if os.name == "posix":
                os.fchmod(stream.fileno(), 0o600)
            stream.write(_json_bytes(record))
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        # Atomic publish without replacing a simultaneous decision from another session.
        os.link(tmp, destination)
    finally:
        tmp.unlink(missing_ok=True)
    if os.name == "posix":
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _report_file(directory, name, limit):
    path = directory / name
    if directory.is_symlink() or path.is_symlink():
        raise ValueError("invalid report path")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        meta = os.fstat(stream.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > limit:
            raise ValueError("invalid report")
        if os.name == "posix" and (meta.st_uid != os.geteuid() or meta.st_mode & 0o077):
            raise ValueError("invalid report permissions")
        return stream.read(limit)


_ORDER_LOCK = threading.Lock()  # The sole writer is this server.


def _queue_order(directory):
    """The tickets the Owner moved up, first one first. Whoever is not named comes after them, oldest first."""
    try:
        order = json.loads(_report_file(directory / "decisions", "queue-order.json", 4096))["order"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return []
    return order if type(order) is list and all(type(number) is int for number in order) else []


def _stages_off(directory, nx=None):
    """The stages that start nothing new for this project. The Agents take a file they cannot read for off as well."""
    try:
        state = microbig_models.switches(_REPORTS, directory)[nx.project] if nx else microbig_models.switches(directory)[MICROBIG]
        return [stage for stage, on in state.items() if not on]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return ["gd2", "gd3"]


def _save_queue_order(directory, order, seen, actor, now, nx=None):
    """Only which ticket the Agent takes first. It allows nothing: every step still waits for its own approval."""
    start = _review_start(directory, nx)
    if not _decision_enabled(directory, start, nx):
        raise FileExistsError("reports are read-only")
    if any(number <= start["floor"] or not (directory / f"issue-{number}.json").is_file() for number in order):
        raise ValueError("unknown ticket")
    if nx:
        for number in order:
            _report(directory, number, False, nx=nx, groups=start["groups"])
    with _ORDER_LOCK:
        if _queue_order(directory) != seen:
            raise FileExistsError("another page changed the order")
        microbig_models._publish(directory / "decisions" / "queue-order.json", dict(order=order, actor=actor, at=int(now)))


def _progress_path(directory, number, stage, nx):
    folder = GD2_PROGRESS_DIR if nx and stage == "gd2" else directory / "progress" / stage
    return folder / f"ticket-{number}.json"


def _progress_record(directory, number, stage, nx):
    path = _progress_path(directory, number, stage, nx)
    if nx:
        # Both native trackers publish 0640 snapshots. Only the issue repository owns ticket numbers.
        from .delivery_files import read_bytes
        data = json.loads(read_bytes(path, _PROGRESS_LIMIT))
        if data["issue_number"] != number or data["ticket_ref"].casefold() != f"{nx.repository('be').name}#{number}":
            raise ValueError("wrong progress source")
        return data
    data = json.loads(_report_file(path.parent, path.name, _PROGRESS_LIMIT))
    if not _progress_matches(data, _REPORT_REPO, number):
        raise ValueError("wrong progress source")
    return data


def _agent_line(directory, number, data, state, nx=None):
    """Which Agent this ticket waits for and whether its turn has come, or None when no Agent has work on it."""
    if state in ("new", "refreshing") or state == "waiting-gd2" and data.get("gd2_state") != "failed":
        status, finished = "", 0
        with suppress(OSError, ValueError, KeyError, TypeError, RecursionError):
            progress = _progress_record(directory, number, "gd2", nx)
            status, finished = progress["status"], _count(progress.get("finished_at"))
        if state != "refreshing" and status in ("published", "done") and finished >= _count(data.get("seen")):
            return None  # done, and shown to the Owner within a minute
        return dict(stage="gd2", running=status in ("running", "publishing"))
    if state in ("queued", "executing"):
        job = data.get("job") if state == "executing" else None
        started = type(job) is str and _JOB.fullmatch(job) and (directory / "jobs" / (job + ".started")).exists()
        return dict(stage="gd3", running=bool(started))
    return None


def _report_files(data, nx):
    """Use only metadata already in this report, never a patch or a ticket detail."""
    repos = tuple(r.key for r in nx.repositories) if nx else ("",)
    patches = data.get("patches") if nx else {"": data}
    if isinstance(patches, dict):
        paths = []
        for repo in repos:
            part = patches.get(repo)
            if isinstance(part, dict) and isinstance(part.get("changed"), list):
                paths.extend((repo, path) for path in part["changed"][:12])
        if summary := file_summary("patch", paths):
            return summary
    plan = data.get("plan")
    if isinstance(plan, dict) and isinstance(plan.get("findings"), list):
        findings = (f for f in plan["findings"][:12] if isinstance(f, dict) and (not nx or f.get("repo") in repos))
        return file_summary("plan", ((f["repo"] if nx else "", f.get("path")) for f in findings))


def _decision_history(folder, number):
    """Decisions survive later report revisions. Only display the author, action and time."""
    events = []
    try:
        if folder.is_symlink():
            return []
        names = [path.name for path in folder.glob(f"{number}-*.json")]
    except OSError:
        return []
    for name in [*names, f"{number}.cancel.json"]:
        match = re.fullmatch(rf"{number}(?:-([a-f0-9]{{64}})(\.rework)?|\.cancel)\.json", name)
        if not match:
            continue
        try:
            data = json.loads(_report_file(folder, name, 16384))
            action = "rework" if match[2] else data["action"]
            if (data["number"] != number or data.get("revision") != match[1]
                    or (action == "cancel") != (match[1] is None)
                    or not match[2] and action not in DECISIONS
                    or not re.fullmatch(r"admin-ui\.[a-f0-9]{12}", data["actor"])
                    or type(data["at"]) is not int or not 0 < data["at"] <= 9999999999):
                continue
            events.append(dict(actor=data["actor"], at=data["at"], action=action))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
    return sorted(events, key=lambda e: e["at"], reverse=True)[:100]


def _report(directory, number, full, enabled=False, nx=None, groups=()):
    raw = _report_file(directory, f"issue-{number}.json", 131072)
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("number") != number or data.get("state") not in _REPORT_STATES:
        raise ValueError("invalid report")
    if nx and (data.get("project_id") != nx.project or data.get("chat_id") not in groups
               or type(data.get("message")) is not int or data["message"] < 1
               or type(data.get("issue_id")) is not int or data["issue_id"] < 1):
        raise ValueError("wrong ticket source")
    if not nx and data.get("project_id", MICROBIG) != MICROBIG:
        raise ValueError("wrong project")
    def text(value, limit=1200):
        return value[:limit] if type(value) is str else ""
    def texts(values):
        return [text(v) for v in values[:12]] if type(values) is list else []
    def sha(value):
        return value if isinstance(value, str) and re.fullmatch("[0-9a-f]{40}", value) else ""
    def integer(value):
        return value if type(value) is int and 0 <= value <= 9999999999 else 0
    view = dict(number=number, state=data["state"], title=text(data.get("title"), 240),
                seen=integer(data.get("seen")), started=integer(data.get("started")),
                completed=integer(data.get("completed")), gd2_state=text(data.get("gd2_state"), 20))
    view["updated_at"] = max(view["seen"], view["started"], view["completed"], integer(data.get("updated_at")))
    if data["state"] == "gd2-unclear" and data["plan"].get("idle") is True:
        view["idle"] = True
    folder = directory / "decisions"
    if data["state"] != "cancelled" and (folder / f"{number}.cancel.json").exists():
        view["state"] = "cancelling"
    if enabled and view["state"] not in ("closed", "rejected", "cancelling", "cancelled"):
        view["can_cancel"] = True
    if enabled and view["state"] == data["state"] and (_answerable(data) or data["state"] in ("stale", "model-blocked")):
        revision = hashlib.sha256(raw).hexdigest()
        try:
            decision = json.loads(_report_file(folder, f"{number}-{revision}.json", 16384))
        except FileNotFoundError:
            if full:
                view["revision"] = revision
            view["actions"] = _decision_actions(directory, data, nx)
            if _answerable(data):
                view["answerable"] = True
        else:
            if decision["number"] != number or decision["revision"] != revision:
                raise ValueError("invalid decision")
            view["state"] = {"approve": "queued", "reject": "rejected", "refresh": "refreshing",
                             "answer": "refreshing"}[decision["action"]]
            if nx and decision["action"] == "approve" and "approve" in _decision_actions(directory, data, nx):
                view["approved_revision"] = revision
            view["decided_at"] = integer(decision["at"])
            view.update(decision_actor=decision.get("actor"), decision_action=decision["action"])
            view["updated_at"] = max(view["updated_at"], view["decided_at"])
    elif nx and enabled and view["state"] in ("executing", "review-ready"):
        # A stopped ticket is handed over again under the approval this work was done with.
        approved = data.get("decision") or {}
        if approved.get("action") == "approve" and re.fullmatch("[0-9a-f]{64}", str(approved.get("revision"))):
            view["approved_revision"] = approved["revision"]
    if isinstance(data.get("decision"), dict) and "decision_actor" not in view:
        previous = data["decision"]
        view.update(decision_actor=previous.get("actor"), decision_action=previous.get("action"),
                    decided_at=integer(previous.get("at")))
    repo = nx.repository("be").name if nx else _REPORT_REPO
    if data["state"] == "closed":
        closure = _report_closure(data, repo)
        if closure:
            view["closure"] = closure
            view["updated_at"] = max(view["updated_at"], closure["at"])
    stages = [stage for stage in ("gd2", "gd3") if _progress_path(directory, number, stage, nx).is_file()]
    if stages:
        view.update(progress=stages, native=True)
    _add_headline(view)
    if not full:
        if view["state"] not in ("closed", "rejected", "cancelling", "cancelled"):
            if summary := _report_files(data, nx):
                view["files"] = summary
        line = _agent_line(directory, number, data, view["state"], nx)
        return dict(view, line=line) if line else view
    if history := _decision_history(folder, number):
        latest = history[0]
        view.update(decision_history=history, decision_actor=latest["actor"],
                    decision_action=latest["action"], decided_at=latest["at"])
    view.update(main=sha(data.get("main")), gd2_sha=sha(data.get("gd2_sha")),
                model=text(data.get("model"), 100), effort=text(data.get("effort"), 12),
                issue_url=f"https://github.com/{repo}/issues/{number}", tools=[],
                attempts=integer(data.get("attempts")), next=integer(data.get("next")))
    if nx:
        view.update(chat_id=data["chat_id"], bases={r.key: sha(data["bases"][r.key]) for r in nx.repositories
                                                  if r.key in (data.get("bases") or {})})
        with suppress(ValueError):
            view["models"] = microbig_models.validate(data.get("models"))
            view.update(view["models"]["analysis"])
    elif data.get("model"):
        try:
            view["models"] = microbig_models.pinned(data)
            view["execution_verified"] = data.get("execution_verified") is True or data["state"] == "review-ready"
        except ValueError:
            pass
    view["reason"] = text(data.get("reason"), 40)
    view["analysis_calls"] = len(data.get("tools", [])[:12])
    for event in data.get("tools", [])[:12] + data.get("execution_tools", [])[:17]:
        if isinstance(event, dict) and event.get("tool") in ("read_ticket", "find_modules", "search_code",
                "code_repro", "playwright", "finish", "list_guidance", "read_guidance", "codegraph",
                "apply_patch", "git_apply_check", "verify_result"):
            view["tools"].append(dict(tool=event["tool"], status=text(event.get("status"), 16),
                                      path=text(event.get("path"), 250), ms=integer(event.get("ms")),
                                      start=integer(event.get("start")), end=integer(event.get("end"))))
    view.update(_agent_work(directory, number, data, nx))
    if (data["state"] in ("awaiting-approval", "executing", "stale", "execution-failed", "review-ready", "rejected", "gd2-unclear")
            or data["state"] in ("cancelling", "cancelled", "closed") and isinstance(data.get("plan"), dict)):
        plan = data["plan"]
        findings = [dict(path=text(f.get("path"), 250), observation=text(f.get("observation")),
                         **({"repo": text(f.get("repo"), 2)} if nx else {}))
                    for f in plan["findings"][:10] if isinstance(f, dict)]
        view["plan"] = dict(summary=text(plan["summary"]), findings=findings, ui=plan.get("ui") is True,
                            proposed=texts(plan["proposed"]), checks=texts(plan["checks"]),
                            questions=texts(plan["questions"]), screen=text(plan.get("screen"), 120),
                            options=[v for v in texts(plan.get("options"))[:4] if v])
        if plan.get("ui"):
            view["preview_sha"] = data.get("preview_sha")
        if nx and data["state"] == "review-ready":
            view["patches"] = {}
            for r in nx.repositories:
                part = data["patches"].get(r.key)
                if not part:
                    continue
                patch = _report_file(directory, f"issue-{number}-{r.key}.patch", _PATCH_LIMIT)
                if (not patch or hashlib.sha256(patch).hexdigest() != part["patch_sha"]
                        or part["base_sha"] != view["bases"].get(r.key)):
                    raise ValueError("invalid patch")
                view["patches"][r.key] = dict(patch=patch.decode(), patch_sha=part["patch_sha"],
                                              changed=texts(part["changed"]), checks=_checks(part["checks"]))
        elif data["state"] == "review-ready":
            patch = _report_file(directory, f"issue-{number}.patch", _PATCH_LIMIT)
            if not patch or hashlib.sha256(patch).hexdigest() != data["patch_sha"]:
                raise ValueError("invalid patch")
            view.update(patch=patch.decode("utf-8"), patch_sha=data["patch_sha"],
                        changed=texts(data["changed"]))
    return view


def _bounded(value, limit):
    """Agent text for the page: capped first, so one huge tool result costs nothing to redact."""
    return redact_text(value[:limit]) if type(value) is str else ""


def _count(value):
    return value if type(value) is int and 0 <= value <= 9999999999 else 0


def _progress_step(step):
    args = step.get("args")
    if args is not None and type(args) is not str:
        args = json.dumps(args, ensure_ascii=False)
    view = {key: _bounded(step.get(key), limit) for key, limit in
            (("kind", 16), ("subtype", 24), ("tool", 100), ("status", 16), ("summary", 200), ("text", 6000),
             ("result", 2000), ("error", 300))}
    view.update(args="" if args == "{}" else _bounded(args, 1500), exit_code=step.get("exit_code")
                if type(step.get("exit_code")) is int else None,
                **{key: _count(step.get(key)) for key in ("seq", "round", "duration_ms", "ts")})
    return view


def _progress_fields(data):
    view = {key: _bounded(data.get(key), limit) for key, limit in
            (("status", 16), ("stage", 24), ("intent", 16), ("provider", 24), ("model", 100), ("last_action", 100),
             ("last_detail", 200), ("verdict", 200), ("result_summary", 2000), ("error", 600))}
    view.update({key: _count(data.get(key)) for key in
                 ("started_at", "updated_at", "finished_at", "turn", "tool_calls_count", "thinking_count", "evidence_count")
                 if data.get(key) is not None})
    return view


def _progress_cost(view, auth=None):
    usage = view["usage"]
    if not all(key in usage for key in ("tokens_in", "tokens_out")):
        return None
    return pricing_catalog.estimate_cost(view["provider"], view["model"], usage["tokens_in"], usage["tokens_out"],
                                         cache_hit=usage.get("cache_hit_tokens", 0),
                                         reasoning_tokens=usage.get("reasoning_tokens", 0),
                                         ts=view.get("updated_at") or view.get("started_at"), auth=auth)


def _agent_progress(directory, number, stage, nx=None):
    """What the Agent of one stage is doing, in the shape GĐ2 already writes. None when there is nothing to show."""
    try:
        data = _progress_record(directory, number, stage, nx)
        if data["issue_number"] != number or data["status"] not in ("running", "publishing", "published", "done", "failed", "queued"):
            return None
        usage = data["usage"]
        view = _progress_fields(data)
        view.update(usage={key: _count(usage.get(key)) for key in _TOKENS if type(usage.get(key)) is int},
                    trace_steps=[_progress_step(step) for step in data["trace_steps"][-150:]])
        view["cost_estimate"] = _progress_cost(view, data.get("auth"))
        view["usage"] = {key: value for key, value in view["usage"].items() if key in ("tokens_in", "tokens_out")}
        job = data["ticket_key"]
        if stage == "gd3" and view["status"] == "running" and _JOB.fullmatch(job):
            # The runner writes its last progress before the answer: "running" next to an answer means it died.
            for suffix, reason in ((".cancel", "cancelled"), (".result", "interrupted")):
                if (directory / "jobs" / (job + suffix)).exists():
                    view.update(status="failed", error=reason)
                    break
        return view
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None


def _job_image(directory, number, name, env=None, nx=None):
    source = f"live-{number}.json" if name == "live" else f"issue-{number}.json"
    data = json.loads(_report_file(directory, source, 131072))
    if env and (data.get("env") != env or data.get("number") != number):
        return None
    source = data if name == "live" else data.get("agent") or {}
    evidence = source.get("evidence") or {} if nx else None
    job = source.get("job")
    if nx:
        job = (evidence.get("job") if name == "live" else job) or data.get("job")
    if nx and (not isinstance(evidence, dict) or not evidence.get(name+".png")
               or not isinstance(job, str) or job.split("-")[1:2] != ["live" if name == "live" else "fix"]):
        return None
    if type(job) is not str or not _JOB.fullmatch(job) or job.split("-")[0] != str(number):
        return None
    png = _report_file(directory / "jobs", f"{job}-{name}.png", 8 << 20)
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or nx and hashlib.sha256(png).hexdigest() != evidence[name+".png"]:
        raise ValueError("invalid image")
    return png


def _checks(items):
    return [dict(name=_bounded(c["name"], 40), ok=c["ok"] is True, seconds=_count(c["seconds"]),
                 **({"known": _count(c["known"])} if "known" in c else {}))
            for c in items[:8]]


def _agent_work(directory, number, data, nx=None):
    """The Agent's own account of a fix, and what it saw on the real page. Empty for reports of the old loop."""
    view = {"native": True} if data["state"] == "waiting-gd2" and (directory / "jobs").is_dir() else {}
    if type(data.get("note")) is str and data["note"]:
        view["note"] = _bounded(data["note"], 600)
    agent = data.get("agent")
    if data["state"] == "review-ready" and type(agent) is dict:
        view["native"] = True
        job = agent.get("job") or nx and data.get("job")
        job = job if type(job) is str else ""
        view["agent"] = dict(
            {key: _bounded(agent.get(key), 1200) for key in ("cause", "change", "page")},
            steps=[_bounded(step, 400) for step in agent["steps"][:12]],
            checks=_checks(agent.get("checks", [])),
            images=[name for name in ("before", "after") if _JOB.fullmatch(job) and job.startswith(f"{number}-")
                    and (directory / "jobs" / f"{job}-{name}.png").is_file()])
        if nx:
            view["agent"]["reproduced"] = agent.get("reproduced") is not False
            view["agent"]["reason"] = _bounded(agent.get("reason"), 400)
        with suppress(OSError, ValueError, TypeError, AttributeError):
            live = json.loads(_report_file(directory, f"live-{number}.json", 16384))
            if nx:
                evidence = live.get("evidence") or {}
                job = evidence.get("job") or ""
                if (live.get("number") == number and live.get("env") in TARGETS and _JOB.fullmatch(job)
                        and job.startswith(f"{number}-live-") and evidence.get("live.png")):
                    view["live_image"] = live["env"]
                return view
            view["live"] = dict({key: _bounded(live.get(key), 400) for key in ("state", "verdict", "code", "note")},
                                image=(directory / "jobs" / f"{live.get('job')}-live.png").is_file())
    return view


def _manual_rows(source_db, floor):
    if not source_db or not Path(source_db).is_file():
        return {}
    with suppress(sqlite3.Error, OSError), _read_database(source_db) as db:
        return {row["number"]: row for row in manual_tickets.rows(db, confirmed_only=False)
                if row["number"] > floor and row["generation"] == _REPORT_GENERATION
                and row["project_id"] == MICROBIG}
    return {}


def _gd2_progress_info(directory, number):
    with suppress(OSError, ValueError, KeyError, TypeError, RecursionError):
        data = _progress_record(directory, number, "gd2", None)
        status = data.get("status")
        return (status if isinstance(status, str) else None), _count(data.get("updated_at"))
    return None, 0


def _manual_waiting_gd2(directory, number, item=None):
    prog, _ = _gd2_progress_info(directory, number)
    if prog in ("running", "publishing", "published", "done", "failed"):
        return False
    if item is not None:
        if (item.get("state") != "waiting-gd2"
                or item.get("gd2_state") in ("running", "publishing", "failed")
                or (item.get("line") or {}).get("running")):
            return False
    return True


def _manual_item(directory, row, full, owner=False):
    seen = int(_timestamp(row["created_at"]) or 0)
    title = _bounded(row["title"], 240)
    if row["status"] == "mine":
        view = dict(number=row["number"], state="manual-pending", title=title, seen=seen,
                    started=0, completed=0, updated_at=seen, gd2_state="",
                    manual_source=True, manual_status="mine")
        if owner:
            view["revision"] = row["revision"]
    else:
        prog, prog_at = _gd2_progress_info(directory, row["number"])
        if prog in ("running", "publishing", "published", "done", "failed"):
            view = dict(number=row["number"], state="waiting-gd2", title=title, seen=seen,
                        started=0, completed=0, updated_at=max(seen, prog_at), gd2_state=prog,
                        manual_source=True, progress=["gd2"], native=True)
            if not full and prog in ("running", "publishing"):
                view["line"] = dict(stage="gd2", running=True)
        else:
            view = dict(number=row["number"], state="waiting-gd2", title=title, seen=seen,
                        started=0, completed=0, updated_at=seen, gd2_state="pending",
                        manual_source=True, manual_status="confirm")
            if owner:
                view["revision"] = row["revision"]
    _add_headline(view)
    if full:
        view.update(issue_url=row["url"], manual_details=_bounded(row["details"], 4096), tools=[],
                    attempts=0, next=0, main="", gd2_sha="", model="", effort="",
                    reason="", analysis_calls=0)
    return view


def _decorate_manual(directory, item, row, full, owner=False):
    item["manual_source"] = True
    if full:
        item["manual_details"] = _bounded(row["details"], 4096)
    if row["status"] == "confirm" and item["state"] == "waiting-gd2":
        if _manual_waiting_gd2(directory, row["number"], item):
            item["manual_status"] = "confirm"
            if owner:
                item["revision"] = row["revision"]
        else:
            prog, prog_at = _gd2_progress_info(directory, row["number"])
            if (prog in ("running", "publishing", "failed")
                    and item.get("gd2_state") not in ("running", "publishing", "failed")):
                item["gd2_state"] = prog
            if not full and prog in ("running", "publishing"):
                item["line"] = dict(stage="gd2", running=True)
            item["updated_at"] = max(item.get("updated_at", 0), prog_at)
    return item


def _agent_reports(directory, path, *, summary=False, nx=None, repo=None, env=None, source_db=None, owner=False):
    match = re.fullmatch(r"/api/agent-reports(?:/([1-9][0-9]{0,9})(/preview\.png|/changes\.patch|/progress|/(?:before|after|live)\.png)?)?", path)
    if not match:
        return None
    if directory is None or not (directory / "start.json").exists():
        return {"configured": False, "items": []} if not match[1] else None
    start = _review_start(directory, nx)
    enabled = _decision_enabled(directory, start, nx)
    groups = start.get("groups", ())
    manual_rows = {} if nx else _manual_rows(source_db, start["floor"])
    if not match[1]:
        file_numbers = {int(m[1]) for p in directory.glob("issue-*.json")
                        if (m := re.fullmatch(r"issue-([1-9][0-9]{0,9})\.json", p.name))
                        and int(m[1]) > start["floor"]}
        numbers = sorted(file_numbers | set(manual_rows), reverse=True)
        items = []
        # Keep the recent history bounded without hiding older Admin requests that
        # still need confirmation or are waiting for GĐ2. A closure supersedes the
        # source row even when the issue is outside the recent history.
        for index, number in enumerate(numbers):
            older = index >= 100
            if older and number not in manual_rows:
                continue
            if number in file_numbers:
                try:
                    item = _report(directory, number, False, enabled, nx, groups)
                except (OSError, ValueError, KeyError, TypeError, RecursionError):
                    item = dict(number=number, state="invalid", title="")
                else:
                    if number in manual_rows:
                        _decorate_manual(directory, item, manual_rows[number], False, owner)
            else:
                item = _manual_item(directory, manual_rows[number], False, owner)
            if not older or item.get("manual_status"):
                items.append(item)
        return {"configured": True, **({} if nx else {"chat_id": start["group"]}), "items": items, "total": len(numbers),
                **({"order": _queue_order(directory)} if enabled else {}),
                **({"off": off} if enabled and (off := _stages_off(directory, nx)) else {})}
    number = int(match[1])
    if number <= start["floor"]:
        return None
    report_path = directory / f"issue-{number}.json"
    if report_path.exists() or report_path.is_symlink() or number not in manual_rows:
        item = _report(directory, number, not summary, enabled, nx, groups)
        if number in manual_rows:
            _decorate_manual(directory, item, manual_rows[number], not summary, owner)
    elif match[2] is None:
        return _manual_item(directory, manual_rows[number], not summary, owner)
    elif match[2] == "/progress":
        item = _manual_item(directory, manual_rows[number], False, owner)
        return dict(number=number, state=item["state"],
                    **{stage: _agent_progress(directory, number, stage, nx) for stage in ("gd2", "gd3")})
    else:
        return None
    if not match[2]:
        return item
    if match[2] == "/progress":
        return dict(number=number, state=item["state"],
                    **{stage: _agent_progress(directory, number, stage, nx) for stage in ("gd2", "gd3")})
    if match[2][1:-4] in _JOB_IMAGES:
        return _job_image(directory, number, match[2][1:-4], env, nx)
    if match[2] == "/changes.patch":
        if nx:
            item = item.get("patches", {}).get(repo, {})
        return item["patch"].encode() if item.get("patch") else None
    if item.get("plan", {}).get("ui") is not True:
        return None
    return _report_preview(directory, number, item.get("preview_sha"))


class AdminServer(ThreadingHTTPServer):
    def __init__(self, address, db_path, password_hash_file, *, session_hours=12, clock=time.time,
                 secrets_store=None, required_secrets=frozenset(), telegram_session_path="",
                 secret_client=secret_ipc.request, vendor_client=vendor_connect.request, delivery=None, nexora=None,
                 people_dir=None):
        host = ipaddress.IPv4Address(address[0])
        if not (host.is_loopback or host in ipaddress.IPv4Network("100.64.0.0/10")):
            raise ConfigError("admin.bind: expected a loopback or Tailscale IPv4 address and port")
        self.db_path = db_path
        self.clock = clock
        self.accounts = people.Accounts(people_dir or Path(password_hash_file).parent / "people", clock,
                                        _parse_password_hash)
        self.password_file = password_hash_file
        self.sessions = _Sessions(_read_password_hash(password_hash_file), session_hours * 3600, clock, self.accounts)
        self.secret_store = secrets_store
        self.required_secrets = required_secrets
        self.telegram_session_path = telegram_session_path
        self.secret_client = secret_client
        self.vendor_client = vendor_client
        self.secret_posts = threading.BoundedSemaphore(2)
        self.project_posts = threading.BoundedSemaphore(2)
        self.delivery = delivery
        self.nexora = nexora
        self.delivery_posts = threading.BoundedSemaphore(2)
        self.streams = threading.BoundedSemaphore(4)
        super().__init__(address, _Handler)
        port = self.server_address[1]
        self.allowed_hosts = {f"{name}:{port}" for name in (str(host), "127.0.0.1", "localhost")}

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(5)
        return connection, address

    def close_request(self, request):
        # TCPServer has already sent FIN. Winsock may reset the response when a
        # rejected request still has unread bytes. Drain at most one bounded chunk.
        if os.name == "nt":
            with suppress(OSError):
                request.settimeout(0.05)
                request.recv(8192)
        super().close_request(request)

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
        if (status == 200 and self.command == "GET" and getattr(self, "person", None)
                and people.route("GET", self._path()) == "read"):
            people.present(value, self.person, self.server.accounts.names())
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
        self.person = self.server.sessions.person(self._sid())
        if not self.person:
            self._json(401, {"error": "unauthorized"})
            return False
        if not people.allowed(self.person, people.route(self.command, self._path())):
            self._json(403, {"error": "forbidden"})
            return False
        return True

    def _ticket_right(self, project, action, target=None):
        # Resolve live grants before reading project files and again after receiving a command body.
        person = self.server.sessions.person(self._sid())
        if person is None:
            self._json(401, {"error": "unauthorized"})
        elif person["actor"] != people.OWNER and (project is None or not people.allowed(person, "read", project)):
            self._json(404, {"error": "not_found"})
        elif person["actor"] != people.OWNER and not (self.command == "GET" and action == "read") and (
                not isinstance(action, str) or action not in people.ACTIONS["review"] | people.ACTIONS["merge"]
                or not people.allowed(person, action, project, target)):
            self._json(403, {"error": "forbidden"})
        else:
            self.person = person
            return True
        return False

    def do_POST(self):
        path = self._path()
        if path in ("/api/login", "/api/logout", "/api/invitation"):
            origin = self.headers.get("Origin")
            if origin is not None and origin != "http://" + self.headers.get("Host", ""):
                self._json(403, {"error": "forbidden"})
                return
            if path == "/api/login":
                self._login()
            elif path == "/api/invitation":
                self._personal_post(path)
            else:
                self.server.sessions.logout(self._sid())
                self._respond(204, cookie="la_sid=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/")
        elif not self._authorized():
            self.close_connection = True
        elif self.path in ("/api/people", "/api/password"):
            self._personal_post(path)
        elif match := re.fullmatch(r"/api/agent-reports/([1-9][0-9]{0,9})/decision", self.path):
            self._agent_decision(int(match[1]))
        elif self.path == "/api/agent-reports/create":
            self._manual_ticket(None)
        elif match := re.fullmatch(r"/api/agent-reports/([1-9][0-9]{0,9})/confirm-analysis", self.path):
            self._manual_ticket(int(match[1]))
        elif self.path == "/api/agent-reports/order":
            self._agent_order()
        elif self.path == "/api/agent-reports/models":
            self._agent_decision(None)
        elif self.path == "/api/agent-reports/stages":
            self._stage_switch()
        elif self.path == "/api/agent-reports/vendors":
            self._vendor_change()
        elif self.path in ("/api/prices", "/api/prices/preview", "/api/prices/check", "/api/prices/sync-check"):
            price_admin.post(self)
        elif self.path == "/api/prices/agent":
            price_admin.post_agent(self)
        elif self.path == "/api/quota":
            self._read_quota()
        elif self.path == "/api/delivery/commands":
            self._delivery_command()
        elif path.startswith(SECRET_PREFIX):
            self._secret_post(path)
        elif not path.startswith("/api/") or self._authorized():
            self._json(404, {"error": "not_found"})

    def _change_allowed(self):
        """The session and actor of a change sent by this page itself. Answers alone when it is not."""
        sid = self._sid()
        context = self.server.sessions.context(sid)
        if context is None:
            self._json(401, {"error": "unauthorized"})
            return None, None
        csrf, actor = context
        tokens = self.headers.get_all("X-CSRF-Token", [])
        if (self.headers.get_all("Origin", []) != ["http://" + self.headers["Host"].lower()]
                or len(tokens) != 1 or not _REPORT_ID.fullmatch(tokens[0])
                or not hmac.compare_digest(tokens[0], csrf)):
            self._json(403, {"error": "csrf"})
            return None, None
        return sid, actor

    def _scope(self, project):
        selected = profile(project)
        if not selected.repositories:
            return None, _REPORTS, self.server.delivery
        main = self._sources()[0][0]
        return selected, main.agents, self.server.nexora if main.agents else None

    def _read_scope(self, path):
        query = parse_qs(self.path.partition("?")[2], keep_blank_values=True, max_num_fields=3)
        if any(len(values) != 1 for values in query.values()):
            raise ValueError()
        scope = self._scope(query.pop("project", [MICROBIG])[0])
        nx = scope[0]
        if nx and path.endswith("/changes.patch"):
            if query.get("repo", [""])[0] not in {r.key for r in nx.repositories}:
                raise ValueError()
        elif nx and path.endswith("/live.png"):
            if query.get("env", [""])[0] not in TARGETS:
                raise ValueError()
        elif query:
            raise ValueError()
        if len(query) > 1:
            raise ValueError()
        return *scope, {key: v[0] for key, v in query.items()}

    def _agent_decision(self, number):
        self.close_connection = True
        sid, actor = self._change_allowed()
        if sid is None:
            return
        if not self.server.project_posts.acquire(blocking=False):
            self._json(429, {"error": "busy"}, retry_after=1)
            return
        try:
            try:
                args = self._read_secret_body(16384)
                if args is None:
                    return
                fields = {"revision", "action"}
                if number is not None:
                    project = args.pop("project", MICROBIG)
                    if not self._ticket_right(project, args.get("action")):
                        return
                    nx, directory, delivery = self._scope(project)
                    if directory is None:
                        self._json(409, {"error": "disabled"})
                        return
                if number is None:
                    fields.update(("selected", "catalog"))
                    if "only" in args:  # the slots a trial is about; checked with the selection
                        fields.add("only")
                if number is not None and args.get("action") == "cancel":
                    if "note" in args or "delivery" in args:
                        raise ValueError()
                    if "revision" not in args:
                        fields.remove("revision")
                # The project decides automatic sending. Merge authority is bound to this approval.
                deliver = number is not None and args.pop("delivery", False)
                note = args.pop("note", None) if number is not None else None
                if (note is not None) != (args.get("action") == "answer") or note is not None and (
                        not isinstance(note, str) or not 0 < len(note.strip()) <= 2000):
                    raise ValueError()
                password = args.pop("confirm_password", None)
                if args.keys() != fields or type(deliver) is not bool or deliver and args["action"] != "approve":
                    raise ValueError()
                action, revision = args["action"], args.get("revision")
                actions = MODEL_ACTIONS if number is None else DECISIONS
                if action not in actions or "revision" in fields and (
                        not isinstance(revision, str) or not _REPORT_ID.fullmatch(revision)):
                    raise ValueError()
                # Ignore old clients' password field on ticket decisions. Never pass it to the worker.
                correct, retry = self._reauthenticate(sid, password) if number is None else (True, 0)
                del password
            except (secret_ipc.RemoteError, ValueError, TypeError):
                self._json(400, {"error": "bad_request"})
                return
            if not self.server.sessions.valid(sid):
                self._json(401, {"error": "unauthorized"})
            elif retry:
                self._json(429, {"error": "locked", "retry_after": retry}, retry_after=retry)
            elif not correct:
                self._json(401, {"error": "reauth_failed"})
            elif number is None:
                try:
                    if not _models_enabled(_REPORTS):
                        raise microbig_models.Conflict()
                    microbig_models.change(_REPORTS, args, actor)
                except microbig_models.CheckCooldown as exc:
                    self._json(429, {"error": "check_cooldown", "retry_after": exc.retry_after},
                               retry_after=exc.retry_after)
                except microbig_models.CheckRunning:
                    self._json(409, {"error": "check_running"})
                except microbig_models.Conflict:
                    self._json(409, {"error": "settings_changed"})
                except ValueError:
                    self._json(400, {"error": "invalid_selection"})
                except (OSError, KeyError, TypeError, AttributeError, RecursionError):
                    self._unavailable()
                else:
                    self._json(202 if action == "check" else 200, {"accepted": True})
            else:
                try:
                    if not self._ticket_right(project, action):
                        return
                    _save_decision(directory, number, revision, action, actor, self.server.clock(), note, delivery, nx)
                except CancelRefused as error:
                    self._json(409, {"error": str(error)})
                except (FileNotFoundError, FileExistsError):
                    self._json(409, {"error": "report_changed"})
                except (OSError, KeyError, TypeError, ValueError, RecursionError):
                    self._unavailable()
                else:
                    result = {"accepted": True}
                    if deliver:
                        # The decision stands even when GĐ3 could not record the permission.
                        result["delivery"] = delivery is not None and delivery.permit(number, revision, actor)
                    self._json(202, result)
        finally:
            self.server.project_posts.release()

    def _reauthenticate(self, sid, password):
        if not isinstance(password, str) or not 0 < len(password.encode()) <= MAX_CONFIRM_BYTES:
            raise ValueError()
        return self.server.sessions.reauthenticate(password.encode(), self.client_address[0], sid=sid)

    def _manual_db(self):
        expected = Path(self.server.db_path).parent / "projects" / _REPORT_GENERATION / "triage.sqlite3"
        found, _ = self._sources()
        source = next((s for s in found if s.project == _REPORT_REPO_ID and s.repo == _REPORT_REPO
                       and Path(s.db_path) == expected), None)
        return source.db_path if source else None

    def _manual_capability(self):
        if not project_ipc.socket_path(self.server.db_path).is_socket():
            return None
        try:
            reply = project_ipc.request(self.server.db_path, "manual-capability", {})
        except (OSError, ValueError, TypeError, secret_ipc.RemoteError):
            return None
        if isinstance(reply, dict) and reply.get("generation") == _REPORT_GENERATION and "error" not in reply:
            return {"generation": _REPORT_GENERATION}
        return None

    def _manual_ticket(self, number):
        self.close_connection = True
        sid, actor = self._change_allowed()
        if sid is None:
            return
        if actor != people.OWNER:
            self._json(403, {"error": "forbidden"})
            return
        if not self.server.project_posts.acquire(blocking=False):
            self._json(429, {"error": "busy"}, retry_after=1)
            return
        try:
            try:
                args = self._read_secret_body(project_ipc.REQUEST_LIMIT - 128)
                if args is None:
                    return
                confirm = number is not None
                clean = manual_tickets.validate(args, confirm=confirm)
            except (ProjectError, secret_ipc.RemoteError, ValueError, TypeError):
                self._json(400, {"error": "invalid"})
                return
            if not self.server.sessions.valid(sid):
                self._json(401, {"error": "unauthorized"})
                return
            try:
                ready = _models_enabled(_REPORTS) and "gd2" not in _stages_off(_REPORTS)
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                ready = False
            if not ready:
                self._json(409, {"error": "unavailable"})
                return
            if not project_ipc.socket_path(self.server.db_path).is_socket():
                self._json(503, {"error": "unavailable"})
                return
            op = "confirm-analysis" if confirm else "create-ticket"
            payload = dict(clean, number=number) if confirm else clean
            try:
                reply = project_ipc.request(self.server.db_path, op, payload)
            except (FileNotFoundError, ConnectionRefusedError):
                self._json(503, {"error": "unavailable"})
                return
            except (OSError, ValueError, TypeError, secret_ipc.RemoteError):
                self._json(503, {"error": "ambiguous"})
                return
            if not isinstance(reply, dict):
                self._json(502, {"error": "ambiguous"})
                return
            if "error" in reply:
                code = reply["error"]
                status_map = {"invalid": 400, "bad_request": 400, "forbidden": 403,
                              "conflict": 409, "unavailable": 409, "busy": 429,
                              "github": 502, "ambiguous": 502}
                if code in status_map:
                    if code == "busy":
                        self._json(429, {"error": "busy"}, retry_after=1)
                    else:
                        self._json(status_map[code], {"error": code})
                else:
                    self._json(502, {"error": "ambiguous"})
                return
            expected_status = "confirm" if confirm else clean["status"]
            reply_num = reply.get("number")
            if (reply.get("project_id") != MICROBIG or type(reply_num) is not int
                    or not 0 < reply_num < 10**10 or (confirm and reply_num != number)
                    or reply.get("status") != expected_status):
                self._json(502, {"error": "ambiguous"})
                return
            self._json(200, {"project_id": MICROBIG, "number": reply_num, "status": reply["status"]})
        finally:
            self.server.project_posts.release()

    def _agent_order(self):
        """Moving a waiting ticket up or down starts, approves and sends nothing, and can be undone: the session is enough."""
        self.close_connection = True
        sid, actor = self._change_allowed()
        if sid is None:
            return
        try:
            args = self._read_secret_body(4096)
            if args is None:
                return
            project = args.pop("project", MICROBIG)
            if not self._ticket_right(project, "order"):
                return
            nx, directory, _ = self._scope(project)
            if directory is None:
                raise FileExistsError()
            if args.keys() != {"order", "seen"} or not all(
                    type(value) is list and len(value) <= 100 and len(set(value)) == len(value)
                    and all(type(number) is int and 0 < number <= 9999999999 for number in value) for value in args.values()):
                raise ValueError()
            _save_queue_order(directory, args["order"], args["seen"], actor, self.server.clock(), nx)
        except (FileNotFoundError, FileExistsError):
            self._json(409, {"error": "order_changed"})
        except (secret_ipc.RemoteError, ValueError, TypeError):
            self._json(400, {"error": "bad_request"})
        except (OSError, KeyError, RecursionError):
            self._unavailable()
        else:
            self._json(200, {"order": args["order"]})

    def _stage_roots(self):
        common = _REPORTS if _models_enabled(_REPORTS) else None
        main = self._sources()[0][0].agents if self.server.nexora else None
        if main:
            nx = profile(NEXORA)
            try:
                if not _decision_enabled(main, _review_start(main, nx), nx):
                    main = None
            except (OSError, ValueError, TypeError, KeyError, RecursionError):
                main = None
        return common, main

    def _stage_switch(self):
        """Whether a stage starts new work for a project. It concerns every ticket, so it always asks for the password."""
        self.close_connection = True
        sid, actor = self._change_allowed()
        if sid is None:
            return
        if not self.server.project_posts.acquire(blocking=False):
            self._json(429, {"error": "busy"}, retry_after=1)
            return
        try:
            args = self._read_secret_body(4096)
            if args is None:
                return
            password = args.pop("confirm_password", None)
            if args.keys() != {"project", "stage", "on"}:
                raise ValueError()
            correct, retry = self._reauthenticate(sid, password)
            del password
            if not self.server.sessions.valid(sid):
                self._json(401, {"error": "unauthorized"})
            elif retry:
                self._json(429, {"error": "locked", "retry_after": retry}, retry_after=retry)
            elif not correct:
                self._json(401, {"error": "reauth_failed"})
            else:
                common, main = self._stage_roots()
                if not common and not main:
                    self._json(409, {"error": "settings_changed"})
                    return
                self._json(200, {"projects": microbig_models.switch(common, args["project"], args["stage"], args["on"], actor, main)})
        except (secret_ipc.RemoteError, ValueError, TypeError):
            self._json(400, {"error": "bad_request"})
        except (OSError, KeyError, AttributeError, RecursionError):
            self._unavailable()
        finally:
            self.server.project_posts.release()

    def _vendor_change(self):
        """Connecting and removing a vendor need the password again. Answers to its sign-in belong to that one run."""
        self.close_connection = True
        sid, actor = self._change_allowed()
        if sid is None:
            return
        if not self.server.project_posts.acquire(blocking=False):
            self._json(429, {"error": "busy"}, retry_after=1)
            return
        try:
            args = self._read_secret_body(16384)
            if args is None:
                return
            action = args.pop("action", None)
            if action in ("connect", "remove"):
                password = args.pop("confirm_password", None)
                if not isinstance(password, str) or not 0 < len(password.encode()) <= MAX_CONFIRM_BYTES:
                    raise ValueError()
                correct, retry = self.server.sessions.reauthenticate(password.encode(), self.client_address[0], sid=sid)
                del password
                if not self.server.sessions.valid(sid):
                    self._json(401, {"error": "unauthorized"})
                    return
                if retry:
                    self._json(429, {"error": "locked", "retry_after": retry}, retry_after=retry)
                    return
                if not correct:
                    self._json(401, {"error": "reauth_failed"})
                    return
                args["actor"] = actor
            elif action not in ("answer", "cancel"):
                raise ValueError()
            self._json(202, self.server.vendor_client(action, args))
        except (secret_ipc.RemoteError, ValueError, TypeError) as error:
            code = getattr(error, "code", "bad_request")
            self._json({"bad_request": 400, "bad_format": 400, "helper_unavailable": 503, "helper_incompatible": 503}
                       .get(code, 409), {"error": code})
        finally:
            self.server.project_posts.release()

    def _read_quota(self):
        """Only reads numbers again, so the session is enough."""
        self.close_connection = True
        if self._change_allowed()[0] is None:
            return
        try:
            asked = vendor_quota.read_again()
        except OSError:
            self._unavailable()
        else:
            self._json(202, {"asked": asked})

    def _delivery_command(self):
        """Same order of checks as an Agent decision; the body never carries the authority."""
        self.close_connection = True
        sid, actor = self._change_allowed()
        if sid is None:
            return
        if not self.server.delivery_posts.acquire(blocking=False):
            self._json(429, {"error": "busy"}, retry_after=1)
            return
        try:
            try:
                args = self._read_secret_body(8192)
                if args is None:
                    return
                password = args.pop("confirm_password", None)
                project = args.pop("project", MICROBIG)
                payload = args.get("payload")
                target = payload.get("target") if isinstance(payload, dict) else None
                if not self._ticket_right(project, args.get("action"), target):
                    return
                nx, _, delivery = self._scope(project)
                if args.keys() != {"action", "ticket", "revision", "payload"}:
                    raise ValueError()
                if self.person["actor"] != people.OWNER and type(args["ticket"]) is not int:
                    raise ValueError()
                # Switches and resuming reach every ticket, so they always ask. Stopping only takes rights away.
                project_wide = args["action"] in ("set_policy", "resume") or (
                    args["ticket"] is None and args["action"] != "emergency_stop")
                if nx and delivery and args["action"] in ("merge", "approve_external"):
                    target = delivery.merge_target(args["ticket"], args["payload"])
                    if not target:
                        self._json(409, {"error": "revision_changed"})
                        return
                correct, retry = self._reauthenticate(sid, password) if project_wide else (True, 0)
                del password
            except (secret_ipc.RemoteError, ValueError, TypeError):
                self._json(400, {"error": "bad_request"})
                return
            if not self.server.sessions.valid(sid):
                self._json(401, {"error": "unauthorized"})
            elif retry:
                self._json(429, {"error": "locked", "retry_after": retry}, retry_after=retry)
            elif not correct:
                self._json(401, {"error": "reauth_failed"})
            elif delivery is None:
                self._json(409, {"error": "disabled"})
            else:
                if self._ticket_right(project, args["action"], target):
                    self._json(*delivery.command(args, actor))
        finally:
            self.server.delivery_posts.release()

    def _report_project(self, nx=None):
        found, _ = self._sources()
        if nx:
            return _ticket_project(found[0])
        source = next((s for s in found if s.project == _REPORT_REPO_ID), None)
        return _ticket_project(source) if source else dict(project=_REPORT_REPO_ID, project_id=str(_REPORT_REPO_ID),
                                                           project_name=_REPORT_REPO.rsplit("/", 1)[-1])

    def _attach_original(self, result):
        """Resolve the source only for a detail view, never for board rows or unrelated tickets."""
        found, _ = self._sources()
        source = next((s for s in found if s.identity()["project_id"] == result["project_id"]), None)
        if (source and people.allowed(self.person, "read", source.identity()["project_id"])
                and result["issue_url"].casefold() == f"https://github.com/{source.repo}/issues/{result['number']}".casefold()):
            original = _ticket_request(source, result["number"])
            if original:
                result["original"] = original

    def _delivery_get(self, path):
        context = self.server.sessions.context(self._sid())
        if context is None:
            self._json(401, {"error": "unauthorized"})
            return
        try:
            nx, _, delivery, _ = self._read_scope(path)
        except ValueError:
            self._json(400, {"error": "bad_request"})
            return
        if path == "/api/delivery":
            if delivery is None:
                # Flag off: nothing of GĐ3 is read from disk.
                self._json(200, {"configured": False})
            else:
                result = delivery.board() if nx else delivery.overview()
                project = self._report_project(nx)
                for ticket in (result.get("overview") or {}).get("tickets", []):
                    ticket.update(project)
                    _add_headline(ticket)
                self._json(200, dict(result, **project, csrf_token=context[0]))
            return
        result = None
        if delivery is not None:
            if path == "/api/delivery/history":
                result = delivery.history()
            elif match := re.fullmatch(r"/api/delivery/tickets/([1-9][0-9]{0,9})", path):
                result = delivery.ticket(int(match[1]))
                if result is not None:
                    if nx:
                        result["history"] = [row for row in delivery.history()["rows"] if row.get("ticket") == int(match[1])]
                    repo = nx.repository("be").name if nx else _REPORT_REPO
                    result = dict(result, **self._report_project(nx), issue_url=f"https://github.com/{repo}/issues/{match[1]}")
                    self._attach_original(result)
                    _add_headline(result)
        if result is None:
            self._json(404, {"error": "not_found"})
        else:
            self._json(200, result)

    def _personal_post(self, path):
        self.close_connection = True
        accounts, sessions = self.server.accounts, self.server.sessions
        invite = path == "/api/invitation"
        if invite:
            if self.headers.get_all("Origin", []) != ["http://" + self.headers["Host"].lower()]:
                self._json(403, {"error": "forbidden"})
                return
        else:
            sid, actor = self._change_allowed()
            if not sid:
                return
        try:
            args = self._read_secret_body(MAX_LOGIN_BYTES)
            if args is None:
                return
            if not invite:
                old = args.pop("confirm_password", None)
                if not isinstance(old, str) or not 0 < len(old.encode()) <= MAX_CONFIRM_BYTES:
                    raise ValueError()
                valid, retry = sessions.reauthenticate(old.encode(), self.client_address[0], sid=sid)
                if retry:
                    self._json(429, {"error": "locked", "retry_after": retry}, retry_after=retry)
                    return
                if not valid or not sessions.valid(sid):
                    self._json(401, {"error": "reauth_failed"})
                    return
            if path == "/api/people":
                action = args.pop("action")
                projects = {s.identity()["project_id"] for s in self._sources()[0]}
                result = accounts.change(action, args, projects)
                if action in ("block", "remove", "reset", "revoke"):
                    sessions.invalidate(people.PREFIX + result["person"]["id"])
                self._json(200, result)
                return
            password = args.pop("password")
            if not isinstance(password, str) or len(password) < 12 or len(password.encode()) > MAX_CONFIRM_BYTES:
                raise ValueError()
            if invite:
                if args.keys() != {"token"} or not people.TOKEN.fullmatch(args["token"]):
                    raise ValueError()
                # Check the high entropy token before spending a scrypt on an anonymous request.
                if not accounts.invited(args["token"]):
                    raise people.Conflict()
                with sessions.login_lock:
                    name = accounts.consume(args["token"], _encode_password_hash(password).decode())
                self._json(200, {"name": name})
                return
            if args:
                raise ValueError()
            with sessions.login_lock:
                if not sessions.valid(sid):
                    raise people.Conflict()
                if actor == people.OWNER:
                    try:
                        self._call_secret_helper("password", {"old": old, "new": password})
                    finally:
                        # Also handle a lost IPC acknowledgement after the atomic replacement.
                        current = _read_password_hash(self.server.password_file)
                        if current != sessions.password_hash:
                            sessions.password_hash = current
                            sessions.invalidate(actor)
                    if sessions.valid(sid):
                        raise people.Unavailable()
                else:
                    accounts.signed_in(actor, self.person["epoch"], _encode_password_hash(password).decode())
                    sessions.invalidate(actor)
            self._respond(204, cookie="la_sid=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/")
        except people.Conflict:
            self._json(409, {"error": "changed"})
        except secret_ipc.RemoteError as error:
            self._secret_error(error.code)
        except (people.Unavailable, OSError, ConfigError):
            self._unavailable()
        except (ValueError, KeyError, TypeError):
            self._json(400, {"error": "bad_request"})

    def _login(self):
        password, name = None, ""
        try:
            size = _bounded_int(self.headers.get("Content-Length", ""), maximum=MAX_LOGIN_BYTES)
            value = json.loads(self.rfile.read(size).decode("utf-8"))
            if isinstance(value, dict) and isinstance(value.get("password"), str):
                password = value["password"].encode("utf-8")
                name = value.get("name", "")
        except (ValueError, RecursionError):
            pass
        sid, retry = self.server.sessions.login(password, self.client_address[0], name)
        if retry:
            self._json(429, {"error": "locked", "retry_after": retry}, retry_after=retry)
        elif sid is None:
            self._json(401, {"error": "invalid"})
        else:
            self.server.sessions.logout(self._sid())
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
                entries = _public_history(data["entries"])
                if not self.server.sessions.price_owner(self._sid()):
                    entries = [row for row in entries if row["name"] != "model-prices"]
                self._json(200, {"entries": entries})
            elif path.startswith(SECRET_PREFIX + "codex-auth/device/"):
                job_id = path.removeprefix(SECRET_PREFIX + "codex-auth/device/")
                context = self.server.sessions.context(self._sid())
                if context is None or not secret_ipc.valid_id(job_id):
                    self._secret_error("bad_request")
                    return
                data = self._call_secret_helper("device", {"name": CODEX_AUTH, "id": job_id, "actor": context[1]})
                code, seconds = data["code"], data["seconds"]
                if type(seconds) is not int or not 0 <= seconds <= codex_accounts.DEVICE_TIMEOUT:
                    raise ValueError()
                self._json(200, {"code": None if code is None else codex_accounts.device_code(code),
                                 "url": codex_accounts.DEVICE_URL, "seconds": seconds})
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
        if name == "projects":
            self._project_post(sid, suffix)
            return
        if path == SECRET_PREFIX + "history" or path.startswith(SECRET_PREFIX + "jobs/"):
            self._secret_error("bad_method", status=405)
            return
        paths = (SECRET_PREFIX + name, SECRET_PREFIX + name + "/rollback")
        if name == CODEX_AUTH:
            paths += (SECRET_PREFIX + "codex-auth/profile", SECRET_PREFIX + "codex-auth/cancel")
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

    def _project_post(self, sid, op):
        from . import project_ipc

        if op != "main-save" and op not in project_ipc.OPERATIONS:
            self._secret_error("bad_request")
            return
        if not self.server.project_posts.acquire(blocking=False):
            self._secret_error("busy", retry_after=1)
            return
        try:
            args = self._read_secret_body(project_ipc.REQUEST_LIMIT - 128)
            if args is None:
                return
            if op in ("save", "freeze", "main-save"):
                password = args.pop("confirm_password", None)
                if not isinstance(password, str) or len(password.encode()) > MAX_CONFIRM_BYTES:
                    self._secret_error("bad_request")
                    return
                correct, retry = self.server.sessions.reauthenticate(password.encode(), self.client_address[0], sid=sid)
                del password
                if retry:
                    self._secret_error("locked", retry, status=429)
                    return
                if not correct:
                    self._secret_error("reauth_failed", status=401)
                    return
            if not self.server.sessions.valid(sid):
                self._secret_error("unauthorized", status=401)
                return
            if op == "main-save":
                context = self.server.sessions.context(sid)
                if not context or context[1] != people.OWNER:
                    self._secret_error("unauthorized", status=403)
                    return
                try:
                    args["actor"] = context[1]
                    secret_ipc.validate_args("main_project", args)
                    ack = self._call_secret_helper("main_project", args)
                    self._json(202, {"job": _public_job(ack["job"], args["id"])})
                except secret_ipc.RemoteError as error:
                    self._secret_error(error.code, error.retry_after)
                except (ValueError, KeyError, TypeError):
                    self._secret_error("submission_unknown")
                return
            store = self.server.secret_store
            if store and op == "list":
                from .main_project import load
                try:
                    state = load(store.paths.dir)
                except ConfigError as error:
                    self._json(409, {"error": "main_" + str(error).split(": ")[-1]})
                    return
                if state and state["ledger"] != os.environ.get("GH_REPO", "").strip():
                    self._json(409, {"error": "main_mismatch"})
                    return
                if state and state["pending"]:
                    self._json(409, {"error": "main_pending"})
                    return
            payload = project_ipc.request(self.server.db_path, op, args)
            if store and op == "list" and "error" not in payload:
                if (payload.get("main") or {}).get("revision") != (state and state["revision"]):
                    self._json(409, {"error": "main_mismatch"})
                    return
            self._json(409 if "error" in payload else 200, payload)
        except (UnicodeError, secret_ipc.RemoteError):
            self._secret_error("bad_request")
        except OSError:
            self._json(503, {"error": "unavailable"})
        finally:
            self.server.project_posts.release()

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
        cancel = op == "cancel" and name == CODEX_AUTH
        try:
            args = self._read_secret_body(
                secret_ipc.value_limit(name) if name == CODEX_AUTH else secret_ipc.MAX_FRAME)
            if args is None:
                return
            if {"actor", "id", "name"} & args.keys():
                self._secret_error("bad_request")
                return
            password = args.pop("confirm_password", None)
            if not model_check and not cancel:
                if not isinstance(password, str):
                    self._secret_error("bad_request")
                    return
                password = password.encode("utf-8")
                if len(password) > MAX_CONFIRM_BYTES:
                    self._secret_error("bad_request")
                    return
            else:
                password = None  # Older Admin assets may still include this field.
            if name == CODEX_AUTH and op not in ("profile", "cancel"):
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
        if not model_check and not cancel:
            try:
                correct, retry = self.server.sessions.reauthenticate(password, self.client_address[0], sid=sid)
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
                if cancel:
                    self._json(200, {"cancelled": True})
                    return
                job = _public_job(data["job"], job_id)
                if (job["name"], job["action"]) != (name, "set" if op == "profile" else op):
                    raise ValueError()
                if op == "profile" and job.get("operation") != args["operation"]:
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
        def load_catalog():
            settings, self._prices_available = price_admin.available(self)
            return settings.catalog()

        with pricing_catalog.request_catalog(load_catalog):
            self._get_page()

    def _get_page(self):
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
        if path == "/api/people":
            try:
                self._json(200, {"people": self.server.accounts.listing()})
            except (people.Unavailable, OSError):
                self._unavailable()
            return
        if (path == "/api/delivery" or path.startswith("/api/delivery/")
                or path == "/api/agent-reports" or path.startswith("/api/agent-reports/")):
            try:
                params = parse_qs(self.path.partition("?")[2], keep_blank_values=True, max_num_fields=3)
                project = params.get("project", [MICROBIG])[0]
                if not self._ticket_right(project, "read"):
                    return
                if len(params.get("project", [])) > 1:
                    raise ValueError()
                profile(project)
            except ValueError:
                if self.person["actor"] == people.OWNER:
                    self._json(400, {"error": "bad_request"})
                else:
                    self._json(404, {"error": "not_found"})
                return
        if path == "/api/delivery" or path.startswith("/api/delivery/"):
            self._delivery_get(path)
            return
        if self.path == "/api/agent-reports/models":
            context = self.server.sessions.context(self._sid())
            if context is None:
                self._json(401, {"error": "unauthorized"})
                return
            try:
                if not _models_enabled(_REPORTS):
                    self._json(200, {"configured": False})
                    return
                result = microbig_models.view(_REPORTS)
            except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError):
                self._unavailable()
            else:
                self._json(200, dict(result, configured=True, csrf_token=context[0]))
            return
        if self.path == "/api/agent-reports/stages":
            context = self.server.sessions.context(self._sid())
            if context is None:
                self._json(401, {"error": "unauthorized"})
                return
            try:
                state = microbig_models.switches(*self._stage_roots())
                result = {"projects": state} if state else {}
            except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError):
                self._unavailable()
            else:
                self._json(200, dict(result, configured=bool(result), csrf_token=context[0]))
            return
        if self.path == "/api/agent-reports/vendors":
            context = self.server.sessions.context(self._sid())
            if context is None:
                self._json(401, {"error": "unauthorized"})
            elif not _models_enabled(_REPORTS) or not vendor_connect.SOCKET.exists():
                self._json(200, {"configured": False})
            else:
                try:
                    result = self.server.vendor_client("status", {})
                except secret_ipc.RemoteError:
                    self._unavailable()
                else:
                    self._json(200, dict(result, configured=True, csrf_token=context[0]))
            return
        if path == "/api/agent-reports" or path.startswith("/api/agent-reports/"):
            try:
                nx, directory, _, filters = self._read_scope(path)
            except ValueError:
                self._json(400, {"error": "bad_request"})
                return
            try:
                result = _agent_reports(directory, path, nx=nx,
                                        source_db=None if nx else self._manual_db(),
                                        owner=self.person["actor"] == people.OWNER, **filters)
            except FileNotFoundError:
                result = None
            except (OSError, ValueError, TypeError, KeyError, RecursionError):
                self._unavailable()
                return
            if result is None:
                self._json(404, {"error": "not_found"})
            elif isinstance(result, bytes):
                if path.endswith("/changes.patch"):
                    number = path.split("/")[3]
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    prefix = f"nexora-{filters['repo']}" if nx else "microbig"
                    self.send_header("Content-Disposition", f'attachment; filename="{prefix}-{number}.patch"')
                    self.send_header("Content-Length", str(len(result)))
                    self.end_headers()
                    self.wfile.write(result)
                else:
                    self._respond(200, result, "image/png")
            else:
                project = self._report_project(nx)
                result.update(project)
                if nx and result.get("items"):
                    _repro_files(self.server.db_path, result["items"])
                if result.get("issue_url"):
                    self._attach_original(result)
                for item in result.get("items", []):
                    item.update(project)
                if result.get("actions") or result.get("answerable") or result.get("can_cancel") or "order" in result:
                    context = self.server.sessions.context(self._sid())
                    if context is None:
                        self._json(401, {"error": "unauthorized"})
                        return
                    result["csrf_token"] = context[0]
                if (path == "/api/agent-reports" and not nx and result.get("configured")
                        and self.person["actor"] == people.OWNER and "order" in result
                        and "gd2" not in result.get("off", ())):
                    if cap := self._manual_capability():
                        result["manual_create"] = cap
                self._json(200, result)
            return
        if path == "/api/me":
            entry = self.server.sessions.context(self._sid())
            if not entry:
                self._json(401, {"error": "unauthorized"})
                return
            p = self.person
            self._json(200, dict(ok=True, server_time=self.server.clock(), poll_ms=1000, csrf_token=entry[0],
                                 name=p["name"], role=p["role"], projects=p.get("projects"), merge=list(p.get("merge", {}))))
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
        if path == "/api/overview":
            self._overview()
            return
        if path == "/api/projects":
            found, complete = self._sources()
            if self.person["actor"] != people.OWNER:
                found = [s for s in found if people.allowed(self.person, "read", s.identity()["project_id"])]
                complete = True
            self._json(200, {"projects": [source.catalogue_entry() for source in found], "complete": complete})
            return
        if path == "/api/prices":
            price_admin.get(self)
            return
        if path == "/api/prices/agent":
            price_admin.get_agent(self)
            return
        if path == "/api/costs":
            try:
                with self._databases() as (found, databases, missing):
                    value = _costs(found, databases, self.path.partition("?")[2], self.server.clock(), missing)
                if value["comparison"] and not self._prices_available:
                    value["comparison"] = {"reason": "missing_source"}
                value["can_manage_prices"] = self.server.sessions.price_owner(self._sid())
                for name in price_admin.selected_models(self) if value["can_manage_prices"] else ():
                    if not pricing_catalog.current().at(name, self.server.clock()):
                        value["missing_prices"].setdefault(name, 0)
            except ValueError:
                self._json(400, {"error": "bad_request"})
            except sqlite3.Error:
                self._unavailable()
            else:
                self._json(200, value)
            return
        if path == "/api/gd2/progress":
            found, complete = self._sources()
            if self.person["actor"] != people.OWNER:
                self._personal_progress(found)
                return
            if self.path == "/api/gd2/progress?board=1":
                # A writer may still be finishing a record. Confirm the failure before warning the Owner.
                for _ in range(2):
                    missing = []
                    _, items = _gd2_progress_index(usage_path=GD2_USAGE_PATH, source=found[0], missing=missing)
                    if not missing:
                        break
                self._json(200, dict(_board_progress(found, items), complete=complete, records_incomplete=bool(missing)))
                return
            _, items = _gd2_progress_index(usage_path=GD2_USAGE_PATH, source=found[0])
            project = _ticket_project(found[0])
            self._json(200, {"items": [dict(item, **project) for item in items[:50]], "total": len(items),
                             "server_time": self.server.clock()})
            return
        if path.startswith("/api/gd2/progress/"):
            ident = path.removeprefix("/api/gd2/progress/")
            if not re.fullmatch(r"[1-9][0-9]{0,9}", ident):
                self._json(404, {"error": "not_found"})
                return
            try:
                found, _ = self._sources()
                query = parse_qs(self.path.partition("?")[2], keep_blank_values=True, max_num_fields=1)
                if query and (set(query) != {"project"} or query["project"][0] in ("", "all")):
                    raise ValueError()
                source = _project_filter(query, found) or found[0]
                if not self._ticket_right(source.identity()["project_id"], "read"):
                    return
            except ValueError:
                self._json(404, {"error": "not_found"})
                return
            if source.project is None:
                source = found[0]
            item = _agent_progress_index(source).get(int(ident))
            if item is None and self.person["actor"] != people.OWNER:
                self._json(404, {"error": "not_found"})
                return
            project = _ticket_project(source)
            title = _ticket_titles(source, [int(ident)]).get(int(ident)) if item else None
            view = dict(project, title=title, progress=dict(item, **project) if item else None,
                        original=_ticket_request(source, int(ident)) if item else None, server_time=self.server.clock())
            if item and source.repo:
                view["issue_url"] = f"https://github.com/{source.repo}/issues/{ident}"
            _add_headline(view)
            self._json(200, view)
            return
        route, _, identifier = path.removeprefix("/api/").partition("/")
        if not path.startswith("/api/") or route not in ("runs", "batches", "rounds", "messages"):
            self._json(404, {"error": "not_found"})
            return
        try:
            now = self.server.clock()
            if path == "/api/messages":
                with self._databases() as (found, databases, missing):
                    value = _message_page(found, databases, self.path.partition("?")[2], now)
                    if missing:
                        value.update(_missing_data(missing))
            else:
                params = parse_qs(self.path.partition("?")[2], keep_blank_values=True, max_num_fields=2)
                if any(len(v) != 1 for v in params.values()) or set(params) - {"slot", "project"}:
                    raise ValueError()
                project = params.get("project", [None])[0]
                if route == "batches":
                    slot = _bounded_int(params["slot"][0], minimum=0) if "slot" in params else None
                    value = self._batch(unquote(identifier), slot, project)
                elif route in ("runs", "rounds") and identifier.isascii() and identifier.isdecimal():
                    value = self._run(_bounded_int(identifier), now, route == "rounds", project)
                else:
                    value = None
        except ValueError:
            self._json(400 if path == "/api/messages" else 404,
                       {"error": "bad_request" if path == "/api/messages" else "not_found"})
            return
        except sqlite3.Error:
            self._unavailable()
            return
        if value is None:
            self._json(404, {"error": "not_found"})
        else:
            self._json(200, value)

    def _overview(self):
        """Only local projections. Scope before opening project files or reporting a missing source."""
        try:
            params = parse_qs(self.path.partition("?")[2], keep_blank_values=True, max_num_fields=1)
            project, = params.pop("project", ["all"])
            if params or project != "all" and not people.allowed(self.person, "read", project):
                raise ValueError()
        except ValueError:
            self._json(404, {"error": "not_found"})
            return
        now = self.server.clock()
        owner = self.person["actor"] == people.OWNER
        missing = []
        result = dict(server_time=now, missing=missing)

        def read(name, reader):
            try:
                return reader()
            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError, OverflowError,
                    RecursionError, SecretError, secret_ipc.RemoteError, vendor_connect.RemoteError):
                missing.append(name)
                return None

        catalogue = read("projects", self._sources)
        found, complete = catalogue or ([], False)
        selected = [s for s in found if people.allowed(self.person, "read", s.identity()["project_id"])
                    and project in ("all", s.identity()["project_id"])]
        if project != "all" and not selected and complete:
            self._json(404, {"error": "not_found"})
            return
        # A damaged routing file can leave the main project readable. Keep its independent ticket feeds.
        if catalogue and not complete:
            if not selected:
                missing.append("projects")
            elif project == "all" and (owner or set(self.person["projects"]) - {s.identity()["project_id"] for s in selected}):
                result["catalogue"] = None
                missing.append("catalogue")
        projects = []
        for source in selected:
            row = source.catalogue_entry()
            key = row["project_id"]
            row["progress"] = read("progress:" + key, lambda: _overview_progress(source))
            if source.agents:
                row["reports"] = read("reports:" + key, lambda: _overview_reports(source, db_path=self.server.db_path))
                row["delivery"] = read("delivery:" + key, lambda: _overview_delivery(self.server, source))
            people.present(row, self.person, {})
            projects.append(row)
        result["projects"] = projects if "projects" not in missing else None
        if owner:
            result["stages"] = read("stages", lambda: {
                key: flags for key, flags in microbig_models.switches(*self._stage_roots()).items()
                if any(row["project_id"] == key for row in projects)})
            helper = read("bot", lambda: self._call_secret_helper("status"))
            states = ("running", "stopped", "transitioning", "unknown")
            result["bot"] = read("bot", lambda: _enum(helper["bot"]["state"], states)) if helper is not None else None
            result["quota"] = read("quota", lambda: _overview_quota(helper))
            result["stopped"] = read("stopped", lambda: _overview_stopped(self.server.db_path, selected))
            result["keys"] = read("keys", lambda: _overview_keys(self.server, now))
            result["last_message"] = read("last_message", lambda: _overview_last_message(found, selected)) if complete else None

            def checks():
                check = microbig_models.view(_REPORTS).get("check") if _models_enabled(_REPORTS) else None
                return [dict(name=check.get("model"), at=check["at"])] if check and check["state"] == "failed" else []

            def vendors():
                if not _models_enabled(_REPORTS) or not vendor_connect.SOCKET.exists():
                    return []
                job = self.server.vendor_client("status", {}).get("job")
                return [job["vendor"]] if job and job["phase"] == "failed" else []

            result["checks"] = read("checks", checks)
            result["vendors"] = read("vendors", vendors)
            settings, available = price_admin.available(self)
            usage = read("costs", lambda: _overview_usage(found, selected, now, settings)) if complete and available else None
            result["costs"] = result["prices"] = None
            if usage:
                costs, used, unpriced = usage
                result["costs"] = costs

                def prices():
                    feed = model_prices.read()
                    catalog = settings.catalog()
                    names = used | price_admin.selected_models(self)
                    proposals = [name for name in sorted(names)
                                 if price_settings.proposal(settings, catalog, name, feed, now)]
                    return dict(unpriced=unpriced, proposals=proposals, checked=feed["checked"])

                result["prices"] = read("prices", prices)
            for key in ("last_message", "costs", "prices"):
                if key not in missing and (not complete or key != "last_message" and result[key] is None):
                    missing.append(key)
        # An account can lose access while a slow reader is open.
        if self.person != self.server.sessions.person(self._sid()):
            self._json(401, {"error": "unauthorized"})
            return
        self._json(200, result)

    def _personal_progress(self, found):
        """Scope before opening any files, counting or capping results. Numbers are local to one project."""
        try:
            params = parse_qs(self.path.partition("?")[2], keep_blank_values=True, max_num_fields=2)
            board = params.pop("board", [])
            project, = params.pop("project", ["all"])
            visible = [s for s in found if people.allowed(self.person, "read", s.identity()["project_id"])
                       and project in ("all", s.identity()["project_id"])]
            if params or board not in ([], ["1"]) or (project != "all" and not visible):
                raise ValueError()
        except ValueError:
            self._json(404, {"error": "not_found"})
            return
        rows, total, incomplete = [], 0, False
        for source in visible:
            for _ in range(2):
                missing = []
                _, items = _project_progress(source, missing)
                if not missing:
                    break
            incomplete |= bool(missing)
            if board:
                result = _board_progress([source], items)
                rows.extend(result["items"])
                total += result["total"]
            else:
                rows.extend(dict(item, **_ticket_project(source)) for item in items)
                total += len(items)
        rows.sort(key=lambda row: row.get("updated_at") or 0, reverse=True)
        if board:
            self._json(200, dict(projects=[_ticket_project(s) for s in visible if s.project is not None],
                                 main=found[0].name if found[0] in visible else "",
                                 report_project=next((s.identity()["project_id"] for s in visible if s.agents), ""),
                                 items=rows, total=total, complete=True, records_incomplete=incomplete))
        else:
            self._json(200, dict(items=rows[:50], total=total, server_time=self.server.clock()))

    def _sources(self):
        agents = {_REPORT_GENERATION: _REPORTS}
        if self.server.nexora:
            agents[NEXORA] = profile(NEXORA).reports
        store = self.server.secret_store
        return admin_sources.sources(self.server.db_path, agents, store.paths.dir if store else None)

    @contextmanager
    def _databases(self):
        found, complete = self._sources()
        pricing_catalog.current()  # The helper can be slow. Ask it before the read lock, which makes the Listener wait.
        with _read_databases(found) as (databases, missing):
            yield found, databases, missing + ([] if complete else [{"project_name": "các dự án khác"}])

    def _run(self, public_id, now, exact, project_id=None):
        """One run with all its rounds, or only the round of that number."""
        slot, run_id = divmod(public_id, RUN_BASE)
        found, _ = self._sources()
        source = next((item for item in found if item.slot == slot), None)
        if source is None or source.slot and not source.db_path.exists():
            return None
        pricing_catalog.current()  # before the read lock, as in _databases
        with _read_database(source.db_path) as db:
            if project_id is not None:
                row = db.execute("SELECT chat_id FROM classification_runs WHERE run_id=?", (run_id,)).fetchone()
                if not row or admin_sources.owner(found, source, row[0]).identity()["project_id"] != project_id:
                    return None
            if exact:
                value = _exact_round(db, run_id, now)
            else:
                detail = _detail(db, run_id, now)
                value = _format_detail(detail) if detail is not None else None
            for entry in value.get("rounds", [value]) if value else ():
                for message in entry["inputs"]:
                    project = admin_sources.owner(found, source, message["chat_id"])
                    ticket = _project_ticket(project, message.get("issue_url"), transferred=project is not source)
                    if message.get("issue_url"):
                        message["issue_url"] = ticket[2]
                    if message.get("has_image") and ticket[2] and project.repo:
                        message["images"] = _source_images(db, project, message, int(ticket[1][1:]))
            if value and not exact and _columns(db, "collection_batches") and _columns(db, "classification_run_sources"):
                match = db.execute("""SELECT b.batch_id FROM classification_run_sources s
                    JOIN collection_batches b ON b.chat_id=s.chat_id
                    JOIN collection_batch_messages bm ON bm.batch_id=b.batch_id AND bm.message_id=s.message_id
                    WHERE s.run_id=? ORDER BY b.started_at DESC,b.batch_id DESC LIMIT 1""", (run_id,)).fetchone()
                if match:
                    value.update(batch_id=match[0], source_slot=slot)
        progress = {}  # One reading per project for every round in the response.
        for entry in value.get("rounds", [value]) if value else ():
            run = _in_project(entry["run"], source, found)
            ref = run.get("ticket_url") or run.get("ticket_ref")
            if ref and not run.get("ticket_unresolved"):
                project = admin_sources.owner(found, source, run["chat_id"])
                run["gd2_progress"] = _gd2_progress_for_ref(ref, project, progress)
        return value

    def _batch(self, batch_id, slot=None, project_id=None):
        found, _ = self._sources()
        pricing_catalog.current()  # before the read lock, as in _databases
        unreadable = None
        for source in found:
            if slot is not None and slot != source.slot:
                continue
            if source.slot and not source.db_path.exists():
                continue
            try:
                with _read_database(source.db_path) as db:
                    if project_id is not None:
                        if not _columns(db, "collection_batches"):
                            continue
                        row = db.execute("SELECT chat_id FROM collection_batches WHERE batch_id=?", (batch_id,)).fetchone()
                        if not row or admin_sources.owner(found, source, row[0]).identity()["project_id"] != project_id:
                            continue
                    value = _batch_detail(db, batch_id, source, found)
            except sqlite3.Error as exc:
                unreadable = exc
                continue
            if value is not None:
                value["batch"]["source_slot"] = source.slot
                _in_project(value["batch"], source, found)
                for message in value["messages"]:
                    message["run_ids"] = [source.public(run_id) for run_id in message["run_ids"]]
                return value
        if unreadable:
            raise unreadable  # the batch may be in that source
        return None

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
            resume = admin_sources.cursor_places(self.headers.get("Last-Event-ID", ""))
        except ValueError:
            resume = {}
        now = self.server.clock()
        cursors, known = {}, {}

        def follow(databases):
            for source, db in databases:
                if source.slot not in cursors:
                    latest = db.execute("SELECT COALESCE(MAX(run_id), 0) FROM classification_runs").fetchone()[0]
                    cursors[source.slot] = min(resume.get(source.slot, latest), latest)
                    known[source.slot] = _recent_signatures(db, cursors[source.slot], now)

        try:
            with self._databases() as (_, databases, missing):
                follow(databases)
        except sqlite3.Error:
            self._unavailable()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self._event("hello", {"server_time": now, **(_missing_data(missing) if missing else {})},
                    admin_sources.cursor_text(cursors))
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
            polled = []
            try:
                with self._databases() as (found, databases, unavailable):
                    follow(databases)  # a project that was connected or came back while this page was open
                    for source, db in databases:
                        events, signatures = self._poll(db, cursors[source.slot], known[source.slot], now)
                        polled.append((source, events, signatures))
            except sqlite3.Error:
                # Headers are already sent. Reconnect with Last-Event-ID.
                return
            if unavailable != missing:
                missing = unavailable
                self._event("sources", _missing_data(missing), admin_sources.cursor_text(cursors))
            for source, events, signatures in polled:
                for event, summary, event_cursor in events:
                    if time.monotonic() >= deadline or not self.server.sessions.valid(sid):
                        return
                    cursors[source.slot] = event_cursor
                    self._event(event, _in_project(summary, source, found), admin_sources.cursor_text(cursors))
                known[source.slot] = signatures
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
    delivery = _delivery(config)
    nexora = _delivery(config, profile(NEXORA))
    with AdminServer(config.address, db_path, config.password_hash_file,
                     session_hours=config.session_hours, secrets_store=SecretsStore(config.secrets),
                     required_secrets=config.required_secrets,
                     telegram_session_path=config.telegram_session_path, delivery=delivery, nexora=nexora,
                     people_dir=people.ROOT) as server:
        try:
            from . import delivery_people
            with ExitStack() as stack:
                for target, project in ((delivery, MICROBIG), (nexora, NEXORA)):
                    if target:
                        target.accounts = server.accounts
                        try:
                            stack.enter_context(delivery_people.serve(server.accounts, target.paths, project))
                        except (OSError, AttributeError):
                            logging.getLogger(__name__).warning("Personal merges unavailable project=%s", project)
                server.serve_forever()
        finally:
            if delivery is not None:
                delivery.close()
            if nexora is not None:
                nexora.close()


def _delivery(config, nx=None):
    """GĐ3 Admin, or None when the flag is off or it cannot start; Admin runs either way."""
    if nx:
        if (getattr(config, "delivery_nexora_enabled", False) is not True
                or os.environ.get("GH_REPO", "").strip().casefold() != nx.repository("be").name):
            return None
    elif not config.delivery_enabled:
        return None
    try:
        from . import delivery_admin, delivery_files

        if nx:
            delivery = delivery_admin.DeliveryAdmin(delivery_files.Paths(nx.delivery), decisions=nx.reports / "decisions",
                                                    telegram_send=config.delivery_nexora_telegram_send, profile=nx)
        else:
            delivery = delivery_admin.DeliveryAdmin(delivery_files.Paths(), decisions=_REPORTS / "decisions",
                                                    telegram_send=config.delivery_telegram_send)
        delivery.start()
        return delivery
    except Exception as error:
        LOG.warning("Delivery admin not started exception=%s", type(error).__name__)
        return None
