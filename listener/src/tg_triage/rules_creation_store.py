"""Creation-intent storage. Mutators take the caller's locked SQLite transaction."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone


PENDING_STATES = ('parked', 'posting', 'issue_proven')
TERMINAL_STATES = ('done', 'escalated')
ACTIVE_STATES_SQL = "('parked','posting','issue_proven','ambiguous')"
DEFERRED_BINDINGS = ('source_reply', 'ops_question', 'sf1', 'upcoming')
TRANSITIONS = frozenset({
    ('parked', 'posting'), ('posting', 'issue_proven'), ('posting', 'escalated'),
    ('posting', 'ambiguous'), ('issue_proven', 'done'), ('issue_proven', 'ambiguous'),
})
MAX_RECORD_BYTES = 256 * 1024
BATCH_PAIR_CHECK = """((batch_id IS NULL AND batch_ordinal IS NULL) OR
    (typeof(batch_id)='text' AND length(batch_id)>0
     AND typeof(batch_ordinal)='integer' AND batch_ordinal>=0))"""
WRITE_KIND_CHECK = """((state='parked' AND write_kind IS NULL) OR
    (state IN ('posting','ambiguous') AND (write_kind IS 'create' OR write_kind IS 'escalation')) OR
    (state IN ('issue_proven','done') AND write_kind IS 'create') OR
    (state='escalated' AND write_kind IS 'escalation'))"""

_RAW_FIELDS = frozenset({
    'raw_code', 'raw_log', 'raw_logs', 'code_log', 'code_logs', 'stdout', 'stderr', 'tool_output',
    'untrusted_data', 'temp_path', 'tmp_path', 'temp_file', 'temp_dir', 'download_path',
})
_TEMP_PATH = re.compile(r'^(?:/(?:tmp|var/tmp)/|[A-Za-z]:[/\\].*?[/\\](?:temp|tmp)[/\\]|[A-Za-z]:[/\\](?:temp|tmp)[/\\])', re.I)


def record_check(column: str) -> str:
    """Size/type CHECK for constant, internally defined column names."""
    return f"CHECK({column} IS NULL OR (typeof({column})='text' AND length(CAST({column} AS BLOB))<={MAX_RECORD_BYTES}))"


def validate_metadata(value: object) -> None:
    """Keep checkpoint/receipt payloads bounded and free of raw tool data."""
    if not isinstance(value, (dict, list, tuple)):
        raise ValueError('expected structured metadata')
    stack = [(value, 0)]
    nodes = 0
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if depth > 32 or nodes > 10000:
            raise ValueError('metadata structure limit')
        if isinstance(item, dict):
            if any(not isinstance(key, str) or key.casefold().replace('-', '_') in _RAW_FIELDS for key in item):
                raise ValueError('invalid metadata field')
            stack.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, (list, tuple)):
            stack.extend((child, depth + 1) for child in item)
        elif isinstance(item, str) and _TEMP_PATH.search(item):
            raise ValueError('temporary path in metadata')
        elif type(item) is float and not math.isfinite(item):
            raise ValueError('invalid metadata number')


def encode_record(value: object) -> str:
    validate_metadata(value)
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    if len(raw.encode('utf8')) > MAX_RECORD_BYTES:
        raise ValueError('metadata byte limit')
    return raw


def encode_receipt(value: Mapping[str, object] | None) -> str | None:
    return None if value is None else encode_record(dict(value))


def utc_timestamp(value: datetime) -> str:
    if value.utcoffset() is None:
        raise ValueError('timestamp must be timezone-aware')
    return value.astimezone(timezone.utc).isoformat(timespec='microseconds')


def require_transaction(connection: sqlite3.Connection) -> None:
    if not connection.in_transaction:
        raise RuntimeError('creation/repro write requires a caller transaction')


def table_exists(connection: sqlite3.Connection, table: str = 'rules_creation_intents') -> bool:
    return connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def init_store(connection: sqlite3.Connection) -> None:
    """Additive DDL, run under Store's lock. No executescript/implicit commit."""
    connection.execute(f"""CREATE TABLE IF NOT EXISTS rules_creation_intents (
        intent_id TEXT NOT NULL PRIMARY KEY CHECK(length(intent_id)>0),
        topic_id TEXT NOT NULL REFERENCES rules_topics(topic_id) CHECK(length(topic_id)>0),
        caller TEXT NOT NULL CHECK(length(caller)>0),
        batch_id TEXT, batch_ordinal INTEGER,
        source_chat_id INTEGER NOT NULL CHECK(typeof(source_chat_id)='integer' AND source_chat_id!=0),
        anchor_message_id INTEGER NOT NULL CHECK(typeof(anchor_message_id)='integer' AND anchor_message_id>0),
        repo TEXT NOT NULL COLLATE NOCASE CHECK(length(repo)>0),
        plan TEXT NOT NULL {record_check('plan')}, plan_sha TEXT NOT NULL,
        fingerprint TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN {('parked','posting','issue_proven','done','escalated','ambiguous')}),
        write_kind TEXT,
        created_at TEXT NOT NULL, next_at TEXT, eligible_since TEXT, finished_at TEXT,
        case_key TEXT, group_key TEXT,
        issue_receipt TEXT {record_check('issue_receipt')},
        body_receipt TEXT {record_check('body_receipt')},
        notice_receipt TEXT {record_check('notice_receipt')},
        CHECK {BATCH_PAIR_CHECK}, CHECK {WRITE_KIND_CHECK},
        FOREIGN KEY (batch_id,batch_ordinal) REFERENCES rules_batch_groups(batch_id,ordinal))""")
    connection.execute("""CREATE UNIQUE INDEX IF NOT EXISTS rules_creation_batch_once
        ON rules_creation_intents(batch_id,batch_ordinal) WHERE batch_id IS NOT NULL""")
    connection.execute(f"""CREATE UNIQUE INDEX IF NOT EXISTS rules_creation_active_topic
        ON rules_creation_intents(topic_id) WHERE state IN {ACTIVE_STATES_SQL}""")
    connection.execute("""CREATE TABLE IF NOT EXISTS rules_creation_sources (
        intent_id TEXT NOT NULL REFERENCES rules_creation_intents(intent_id),
        chat_id INTEGER NOT NULL CHECK(typeof(chat_id)='integer' AND chat_id!=0),
        message_id INTEGER NOT NULL CHECK(typeof(message_id)='integer' AND message_id>0),
        ref INTEGER NOT NULL CHECK(typeof(ref)='integer' AND ref>0),
        role TEXT NOT NULL CHECK(role IN ('current','context','pulled','ops')),
        digest TEXT NOT NULL, owned INTEGER NOT NULL CHECK(owned IN (0,1)),
        CHECK(role!='context' OR owned=0),
        PRIMARY KEY(intent_id,chat_id,message_id),
        FOREIGN KEY(chat_id,message_id) REFERENCES messages(chat_id,message_id))""")
    connection.execute("""CREATE UNIQUE INDEX IF NOT EXISTS rules_creation_owned_source
        ON rules_creation_sources(chat_id,message_id) WHERE owned=1""")
    connection.execute(f"""CREATE TABLE IF NOT EXISTS rules_creation_deferred (
        chat_id INTEGER NOT NULL CHECK(typeof(chat_id)='integer' AND chat_id!=0),
        message_id INTEGER NOT NULL CHECK(typeof(message_id)='integer' AND message_id>0),
        intent_id TEXT NOT NULL REFERENCES rules_creation_intents(intent_id),
        received_at TEXT NOT NULL, binding TEXT NOT NULL {record_check('binding')},
        proof TEXT {record_check('proof')}, bundle_key TEXT, replay_key TEXT, disposition TEXT,
        state TEXT NOT NULL CHECK(state IN ('waiting','released','done')),
        PRIMARY KEY(chat_id,message_id),
        FOREIGN KEY(chat_id,message_id) REFERENCES messages(chat_id,message_id))""")
    connection.execute("""CREATE INDEX IF NOT EXISTS rules_creation_deferred_intent
        ON rules_creation_deferred(intent_id,state,received_at,chat_id,message_id)""")


def insert_intent(connection: sqlite3.Connection, *, intent_id: str, topic_id: str, caller: str,
                  source_chat_id: int, anchor_message_id: int, repo: str,
                  plan: Mapping[str, object], fingerprint: str, now: datetime,
                  batch_id: str | None = None, batch_ordinal: int | None = None) -> None:
    require_transaction(connection)
    raw = encode_record(dict(plan))
    connection.execute("""INSERT INTO rules_creation_intents
        (intent_id,topic_id,caller,batch_id,batch_ordinal,source_chat_id,anchor_message_id,
         repo,plan,plan_sha,fingerprint,state,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,'parked',?)""",
        (intent_id, topic_id, caller, batch_id, batch_ordinal, source_chat_id, anchor_message_id,
         repo.lower(), raw, hashlib.sha256(raw.encode('utf8')).hexdigest(), fingerprint, utc_timestamp(now)))


def insert_source(connection: sqlite3.Connection, *, intent_id: str, chat_id: int, message_id: int,
                  ref: int, role: str, digest: str, owned: bool) -> None:
    require_transaction(connection)
    connection.execute("""INSERT INTO rules_creation_sources(intent_id,chat_id,message_id,ref,role,digest,owned)
        VALUES(?,?,?,?,?,?,?)""", (intent_id, chat_id, message_id, ref, role, digest, owned))


@dataclass(frozen=True)
class ParkedBinding:
    """Host proof of one active creation target, before a message is deferred."""

    intent_id: str
    topic_id: str
    kind: str
    proof: Mapping[str, object]


@dataclass(frozen=True)
class DeferredReceipt:
    chat_id: int
    message_id: int
    received_at: datetime
    binding: Mapping[str, object]
    proof: Mapping[str, object] | None = None
    bundle_key: str | None = None
    replay_key: str | None = None


def insert_deferred(connection: sqlite3.Connection, intent_id: str, receipt: DeferredReceipt) -> None:
    require_transaction(connection)
    if receipt.binding.get('kind') not in DEFERRED_BINDINGS:
        raise ValueError('invalid deferred binding kind')
    connection.execute("""INSERT INTO rules_creation_deferred
        (chat_id,message_id,intent_id,received_at,binding,proof,bundle_key,replay_key,state)
        VALUES(?,?,?,?,?,?,?,?,'waiting')""",
        (receipt.chat_id, receipt.message_id, intent_id, utc_timestamp(receipt.received_at),
         encode_record(dict(receipt.binding)), encode_receipt(receipt.proof), receipt.bundle_key, receipt.replay_key))


_DEFERRED_QUERY = """SELECT d.*,i.topic_id,i.repo,i.state AS intent_state,i.source_chat_id,
    i.issue_receipt,i.notice_receipt
    FROM rules_creation_deferred d JOIN rules_creation_intents i ON i.intent_id=d.intent_id"""


def deferred_message(connection: sqlite3.Connection, chat_id: int, message_id: int) -> sqlite3.Row | None:
    """Read one original message's durable receipt, including its creation outcome."""
    return _row(connection, _DEFERRED_QUERY + ' WHERE d.chat_id=? AND d.message_id=?',
                (chat_id, message_id))


def released_deferred(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    """Return outstanding replay receipts in original Telegram receipt order."""
    cursor = connection.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(_DEFERRED_QUERY + """ WHERE d.state='released'
        AND i.state IN ('done','escalated') ORDER BY d.received_at,d.chat_id,d.message_id""").fetchall()


def release_deferred(connection: sqlite3.Connection, intent_id: str, disposition: str) -> int:
    """Release the original messages along with the caller's terminal intent commit."""
    require_transaction(connection)
    expected = {'issue': ('done', 'CLOSED'), 'no_ticket': ('escalated', 'ESCALATED'),
                'preview': ('done', 'CLOSED')}.get(disposition)
    target = connection.execute("""SELECT i.state,t.status,t.phase FROM rules_creation_intents i
        JOIN rules_topics t ON t.topic_id=i.topic_id WHERE i.intent_id=?""", (intent_id,)).fetchone()
    if expected is None or target is None or tuple(target) != (*expected, 'WAITING'):
        raise ValueError('creation must be terminal to release deferred sources')
    waiting = connection.execute("""SELECT chat_id,message_id,replay_key FROM rules_creation_deferred
        WHERE intent_id=? AND state='waiting' ORDER BY received_at,chat_id,message_id""", (intent_id,)).fetchall()
    connection.execute('SAVEPOINT release_creation_sources')
    try:
        for chat_id, message_id, replay_key in waiting:
            updated = connection.execute("""UPDATE messages SET decision='queued'
                WHERE chat_id=? AND message_id=? AND decision='pending_review'
                  AND case_key IS NULL AND group_key IS NULL AND github_called_at IS NULL
                  AND issue_number IS NULL AND issue_url IS NULL
                  AND NOT EXISTS (SELECT 1 FROM rules_creation_sources s
                      WHERE s.chat_id=messages.chat_id AND s.message_id=messages.message_id AND s.owned=1)""",
                (chat_id, message_id)).rowcount
            if updated != 1:
                raise ValueError('deferred creation source changed')
            key = replay_key or f'batch:{chat_id}:{message_id}:replay:{intent_id}'
            changed = connection.execute("""UPDATE rules_creation_deferred
                SET state='released',replay_key=?,disposition=?
                WHERE chat_id=? AND message_id=? AND intent_id=? AND state='waiting'""",
                (key, disposition, chat_id, message_id, intent_id)).rowcount
            if changed != 1:
                raise ValueError('deferred creation receipt changed')
    except BaseException:
        connection.execute('ROLLBACK TO release_creation_sources')
        raise
    finally:
        connection.execute('RELEASE release_creation_sources')
    return len(waiting)


def consume_deferred(connection: sqlite3.Connection, chat_id: int, message_id: int, replay_key: str, *,
                     disposition: str) -> bool:
    """Acknowledge a replay only inside the transaction establishing its new owner."""
    require_transaction(connection)
    if not isinstance(replay_key, str) or not replay_key or not isinstance(disposition, str) or not disposition:
        raise ValueError('invalid replay acknowledgement')
    return connection.execute("""UPDATE rules_creation_deferred SET state='done',disposition=?
        WHERE chat_id=? AND message_id=? AND replay_key=? AND state='released'""",
        (disposition, chat_id, message_id, replay_key)).rowcount == 1


def validate_intent_transition(old: str, new: str) -> None:
    if (old, new) not in TRANSITIONS:
        raise ValueError('invalid creation intent transition')


def transition_intent(connection: sqlite3.Connection, intent_id: str, old: str, new: str, *,
                      now: datetime, write_kind: str | None = None, case_key: str | None = None,
                      group_key: str | None = None, issue_receipt: Mapping[str, object] | None = None,
                      body_receipt: Mapping[str, object] | None = None,
                      notice_receipt: Mapping[str, object] | None = None) -> bool:
    """State CAS only. The caller owns proof, assignments and source release."""
    validate_intent_transition(old, new)
    require_transaction(connection)
    if (old == 'parked') != (write_kind in ('create', 'escalation')) or (old != 'parked' and write_kind is not None):
        raise ValueError('write_kind must be supplied only when starting a write')
    changed = connection.execute("""UPDATE rules_creation_intents SET state=?,
        write_kind=COALESCE(?,write_kind), case_key=COALESCE(?,case_key), group_key=COALESCE(?,group_key),
        issue_receipt=COALESCE(?,issue_receipt), body_receipt=COALESCE(?,body_receipt),
        notice_receipt=COALESCE(?,notice_receipt), finished_at=COALESCE(?,finished_at)
        WHERE intent_id=? AND state=?""",
        (new, write_kind, case_key, group_key, encode_receipt(issue_receipt), encode_receipt(body_receipt),
         encode_receipt(notice_receipt), utc_timestamp(now) if new in TERMINAL_STATES else None, intent_id, old))
    return changed.rowcount == 1


# Ledger proof that an issue may already exist: the intent holds an issue receipt, or its case/group/
# current source carries a REST reservation (`Store.reserve_github_call` stamps `github_called_at`
# on group, case and message) or an issue number/url. Column names resolve to rules_creation_intents.
_ISSUE_RESERVED_SQL = """(issue_receipt IS NOT NULL
    OR EXISTS (SELECT 1 FROM groups g WHERE g.group_key=rules_creation_intents.group_key
               AND (g.github_called_at IS NOT NULL OR g.issue_number IS NOT NULL OR g.issue_url IS NOT NULL))
    OR EXISTS (SELECT 1 FROM cases c WHERE c.case_key=rules_creation_intents.case_key
               AND (c.github_called_at IS NOT NULL OR c.issue_number IS NOT NULL OR c.issue_url IS NOT NULL))
    OR EXISTS (SELECT 1 FROM messages m
               WHERE (m.case_key=rules_creation_intents.case_key OR m.group_key=rules_creation_intents.group_key
                      OR EXISTS (SELECT 1 FROM rules_creation_sources s
                                 WHERE s.intent_id=rules_creation_intents.intent_id AND s.role='current'
                                   AND s.chat_id=m.chat_id AND s.message_id=m.message_id))
                 AND (m.github_called_at IS NOT NULL OR m.issue_number IS NOT NULL OR m.issue_url IS NOT NULL)))"""
# Match recovery's status whitelist and its proof check for uploaded case assets.
_UPLOAD_AMBIGUOUS_SQL = """EXISTS (
    SELECT 1 FROM attachments a
    WHERE (a.status NOT IN ('uploaded','prewrite_error') OR a.status IS NULL
        OR (a.status='uploaded' AND a.case_key=rules_creation_intents.case_key AND (
            length(a.asset_name)=0 OR NOT EXISTS (
                SELECT 1 FROM rules_creation_sources s
                WHERE s.intent_id=rules_creation_intents.intent_id AND s.role IN ('current','pulled','ops')
                  AND s.message_id=a.message_id AND (s.chat_id=a.chat_id OR a.chat_id IS NULL)
            )
        )))
      AND (a.case_key IN (rules_creation_intents.case_key,rules_creation_intents.group_key)
        OR EXISTS (
            SELECT 1 FROM rules_creation_sources s
            WHERE s.intent_id=rules_creation_intents.intent_id AND s.role IN ('current','pulled','ops')
              AND s.message_id=a.message_id AND (s.chat_id=a.chat_id
                  OR (a.chat_id IS NULL AND a.case_key=rules_creation_intents.topic_id))
        ))
)"""


class EscalationRefused(ValueError):
    """The ledger does not prove a posting intent can safely escalate."""


def switch_posting_to_escalation(connection: sqlite3.Connection, intent_id: str) -> bool:
    """CAS posting(create) -> posting(escalation) for the ops-only no-ticket path (Eng Doc 4.6.2 E).

    Returns False when the intent is missing or no longer exactly `posting`/`create` (stale CAS).
    Raises EscalationRefused without changing the intent if either assignment key is missing,
    an issue may already be reserved, or a related upload is unproven. The caller keeps the gate
    on refusal. On success only the write kind changes. The caller owns the notice reservation,
    group move, later `posting` -> `escalated` transition and transaction commit.
    """
    require_transaction(connection)
    changed = connection.execute(f"""UPDATE rules_creation_intents SET write_kind='escalation'
        WHERE intent_id=? AND state='posting' AND write_kind IS 'create'
          AND case_key IS NOT NULL AND group_key IS NOT NULL
          AND NOT {_ISSUE_RESERVED_SQL} AND NOT {_UPLOAD_AMBIGUOUS_SQL}""", (intent_id,))
    if changed.rowcount == 1:
        return True
    row = connection.execute(f"""SELECT case_key,group_key,{_ISSUE_RESERVED_SQL}
        FROM rules_creation_intents WHERE intent_id=? AND state='posting' AND write_kind IS 'create'""",
        (intent_id,)).fetchone()
    if row is None:
        return False
    case_key, group_key, issue_reserved = row
    if case_key is None or group_key is None:
        raise EscalationRefused('escalation refused: missing case_key or group_key')
    if issue_reserved:
        raise EscalationRefused('escalation refused: issue may already be reserved')
    raise EscalationRefused('escalation refused: upload outcome is unproven')


def count_active_intents(connection: sqlite3.Connection) -> int:
    if not table_exists(connection):
        return 0
    return connection.execute(f'SELECT count(*) FROM rules_creation_intents WHERE state IN {ACTIVE_STATES_SQL}').fetchone()[0]


def _row(connection: sqlite3.Connection, sql: str, args: tuple) -> sqlite3.Row | None:
    cursor = connection.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(sql, args).fetchone()


def intent_for_batch(connection: sqlite3.Connection, batch_id: str, batch_ordinal: int) -> sqlite3.Row | None:
    return _row(connection,'SELECT * FROM rules_creation_intents WHERE batch_id=? AND batch_ordinal=?',
                (batch_id, batch_ordinal))


def active_intent_for_topic(connection: sqlite3.Connection, topic_id: str) -> sqlite3.Row | None:
    return _row(connection,f'SELECT * FROM rules_creation_intents WHERE topic_id=? AND state IN {ACTIVE_STATES_SQL}',
                (topic_id,))


def owned_source(connection: sqlite3.Connection, chat_id: int, message_id: int) -> sqlite3.Row | None:
    return _row(connection,f"""SELECT i.* FROM rules_creation_sources s
        JOIN rules_creation_intents i ON i.intent_id=s.intent_id
        WHERE s.chat_id=? AND s.message_id=? AND s.owned=1 AND i.state IN {ACTIVE_STATES_SQL}""",
        (chat_id, message_id))


def recovery_message_owner_sql(alias: str) -> str:
    """Do not let generic queue/recovery take a durable intent or replay claim."""
    return f"""(EXISTS (SELECT 1 FROM rules_creation_sources s
        JOIN rules_creation_intents i ON i.intent_id=s.intent_id
        WHERE s.chat_id={alias}.chat_id AND s.message_id={alias}.message_id AND s.owned=1
          AND i.state IN {ACTIVE_STATES_SQL}) OR EXISTS (
        SELECT 1 FROM rules_creation_deferred d WHERE d.chat_id={alias}.chat_id
          AND d.message_id={alias}.message_id AND d.state IN ('waiting','released')))"""
