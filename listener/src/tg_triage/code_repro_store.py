"""Durable repro jobs and metadata. No worker or external operations live here."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from .evidence_format import EVIDENCE_MAX_BYTES
from .rules_creation_store import (
    BATCH_PAIR_CHECK, encode_receipt, encode_record, record_check, require_transaction, utc_timestamp,
)


MAX_CRASH_ATTEMPTS = 2
# The documented issue_number is the existing, explicitly nullable exception
# in legacy_preflight. A create job does not have an issue yet.
JOB_KIND_CHECK = """((kind='create' AND typeof(intent_id)='text' AND length(intent_id)>0
    AND issue_number IS NULL AND append_chat_id IS NULL AND append_message_id IS NULL) OR
    (kind='followup' AND intent_id IS NULL AND batch_id IS NULL AND batch_ordinal IS NULL
    AND typeof(issue_number)='integer' AND issue_number>0
    AND typeof(append_chat_id)='integer' AND append_chat_id!=0
    AND typeof(append_message_id)='integer' AND append_message_id>0))"""
JOB_STATE_CHECK = f"""(typeof(crash_attempts)='integer' AND crash_attempts BETWEEN 0 AND {MAX_CRASH_ATTEMPTS}
    AND ((status='queued' AND worker_epoch IS NULL AND started_at IS NULL AND finished_at IS NULL
          AND crash_attempts<{MAX_CRASH_ATTEMPTS})
      OR (status='running' AND typeof(worker_epoch)='text' AND length(worker_epoch)>0
          AND started_at IS NOT NULL AND finished_at IS NULL AND crash_attempts<{MAX_CRASH_ATTEMPTS})
      OR (status='done' AND typeof(worker_epoch)='text' AND length(worker_epoch)>0
          AND started_at IS NOT NULL AND finished_at IS NOT NULL)))"""
RUN_EVIDENCE_CHECK = f"""((evidence IS NULL AND evidence_sha IS NULL) OR
    (typeof(evidence)='text' AND length(CAST(evidence AS BLOB))<={EVIDENCE_MAX_BYTES}
     AND typeof(evidence_sha)='text' AND length(evidence_sha)=64 AND evidence_sha NOT GLOB '*[^0-9a-f]*'))"""


def init_store(connection: sqlite3.Connection) -> None:
    """Add the ledger and indexes without committing the caller's transaction."""
    connection.execute(f"""CREATE TABLE IF NOT EXISTS code_repro_jobs (
        job_id TEXT NOT NULL PRIMARY KEY CHECK(length(job_id)>0),
        kind TEXT NOT NULL CHECK(kind IN ('create','followup')),
        intent_id TEXT REFERENCES rules_creation_intents(intent_id),
        batch_id TEXT, batch_ordinal INTEGER,
        repo TEXT NOT NULL COLLATE NOCASE CHECK(length(repo)>0),
        issue_number INTEGER, append_chat_id INTEGER, append_message_id INTEGER,
        source_refs TEXT NOT NULL {record_check('source_refs')},
        status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','done')),
        worker_epoch TEXT, crash_attempts INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
        CHECK {BATCH_PAIR_CHECK}, CHECK {JOB_KIND_CHECK}, CHECK {JOB_STATE_CHECK},
        FOREIGN KEY(batch_id,batch_ordinal) REFERENCES rules_batch_groups(batch_id,ordinal),
        FOREIGN KEY(append_chat_id,append_message_id) REFERENCES messages(chat_id,message_id))""")
    connection.execute("""CREATE UNIQUE INDEX IF NOT EXISTS code_repro_create_intent_once
        ON code_repro_jobs(intent_id) WHERE kind='create'""")
    connection.execute("""CREATE UNIQUE INDEX IF NOT EXISTS code_repro_create_batch_once
        ON code_repro_jobs(batch_id,batch_ordinal) WHERE kind='create' AND batch_id IS NOT NULL""")
    connection.execute("""CREATE UNIQUE INDEX IF NOT EXISTS code_repro_followup_once
        ON code_repro_jobs(append_chat_id,append_message_id) WHERE kind='followup'""")
    connection.execute("""CREATE INDEX IF NOT EXISTS code_repro_queue_order
        ON code_repro_jobs(status,created_at,job_id)""")
    connection.execute(f"""CREATE TABLE IF NOT EXISTS code_repro_runs (
        run_id TEXT NOT NULL PRIMARY KEY CHECK(length(run_id)>0),
        job_id TEXT NOT NULL UNIQUE REFERENCES code_repro_jobs(job_id),
        worker_epoch TEXT NOT NULL,
        repo TEXT NOT NULL COLLATE NOCASE CHECK(length(repo)>0),
        issue_number INTEGER CHECK(issue_number IS NULL OR (typeof(issue_number)='integer' AND issue_number>0)),
        pins TEXT {record_check('pins')}, catalog_sha TEXT, prompt_sha TEXT,
        result TEXT {record_check('result')}, outcome TEXT NOT NULL CHECK(length(outcome)>0),
        evidence TEXT, evidence_sha TEXT, baseline_run_id TEXT REFERENCES code_repro_runs(run_id),
        delta TEXT {record_check('delta')}, status_target TEXT,
        started_at TEXT NOT NULL, finished_at TEXT NOT NULL, published_at TEXT,
        counters TEXT {record_check('counters')},
        CHECK {RUN_EVIDENCE_CHECK})""")
    connection.execute("""CREATE INDEX IF NOT EXISTS code_repro_published_baseline
        ON code_repro_runs(repo,issue_number,published_at)""")
    connection.execute("""CREATE TABLE IF NOT EXISTS code_repro_tool_calls (
        job_id TEXT NOT NULL REFERENCES code_repro_jobs(job_id), worker_epoch TEXT NOT NULL,
        seq INTEGER NOT NULL CHECK(typeof(seq)='integer' AND seq>=0),
        tool TEXT NOT NULL CHECK(length(tool) BETWEEN 1 AND 64), signature TEXT,
        outcome TEXT NOT NULL CHECK(length(outcome) BETWEEN 1 AND 64),
        elapsed_ms INTEGER NOT NULL CHECK(typeof(elapsed_ms)='integer' AND elapsed_ms>=0),
        created_at TEXT NOT NULL, PRIMARY KEY(job_id,worker_epoch,seq))""")
    connection.execute(f"""CREATE TABLE IF NOT EXISTS code_repro_board_ops (
        job_id TEXT NOT NULL PRIMARY KEY REFERENCES code_repro_jobs(job_id),
        kind TEXT NOT NULL CHECK(kind IN ('initial','promote')),
        repo TEXT NOT NULL COLLATE NOCASE, issue_number INTEGER NOT NULL CHECK(issue_number>0),
        project_id TEXT, field_id TEXT, option_id TEXT, item_id TEXT, content_id TEXT,
        stage TEXT NOT NULL CHECK(stage IN ('locate','add','set')),
        status TEXT NOT NULL CHECK(status IN ('queued','reserved','done','failed','ambiguous','skipped')),
        board_snapshot TEXT NOT NULL {record_check('board_snapshot')},
        read_snapshot TEXT {record_check('read_snapshot')}, receipt TEXT {record_check('receipt')},
        attempts INTEGER NOT NULL DEFAULT 0, next_at TEXT, reason_code TEXT,
        created_at TEXT NOT NULL, reserved_at TEXT, finished_at TEXT)""")
    connection.execute("""CREATE TABLE IF NOT EXISTS code_repro_comment_ops (
        job_id TEXT NOT NULL PRIMARY KEY REFERENCES code_repro_jobs(job_id),
        repo TEXT NOT NULL COLLATE NOCASE, issue_number INTEGER NOT NULL CHECK(issue_number>0),
        author TEXT NOT NULL, marker TEXT NOT NULL, body_sha TEXT NOT NULL,
        comment_id INTEGER CHECK(comment_id IS NULL OR comment_id>0),
        status TEXT NOT NULL CHECK(status IN ('reserved','done','failed','ambiguous')),
        reserved_at TEXT NOT NULL, finished_at TEXT)""")


def _source_refs(keys: Sequence[tuple[int, int]]) -> str:
    if not keys or any(type(chat) is not int or chat == 0 or type(mid) is not int or mid <= 0 for chat, mid in keys):
        raise ValueError('invalid repro source references')
    return encode_record(list(keys))


def enqueue_create(connection: sqlite3.Connection, *, job_id: str, intent_id: str,
                   source_refs: Sequence[tuple[int, int]], now: datetime) -> None:
    require_transaction(connection)
    inserted = connection.execute("""INSERT INTO code_repro_jobs
        (job_id,kind,intent_id,batch_id,batch_ordinal,repo,source_refs,created_at)
        SELECT ?,'create',intent_id,batch_id,batch_ordinal,repo,?,? FROM rules_creation_intents
        WHERE intent_id=? AND state='parked'""", (job_id, _source_refs(source_refs), utc_timestamp(now), intent_id))
    if inserted.rowcount != 1:
        raise ValueError('create job requires a parked intent')


def enqueue_followup(connection: sqlite3.Connection, *, job_id: str, repo: str, issue_number: int,
                     append_chat_id: int, append_message_id: int,
                     source_refs: Sequence[tuple[int, int]], now: datetime) -> None:
    require_transaction(connection)
    connection.execute("""INSERT INTO code_repro_jobs
        (job_id,kind,repo,issue_number,append_chat_id,append_message_id,source_refs,created_at)
        VALUES(?,'followup',?,?,?,?,?,?)""",
        (job_id, repo.lower(), issue_number, append_chat_id, append_message_id, _source_refs(source_refs), utc_timestamp(now)))


def claim_next_job(connection: sqlite3.Connection, *, worker_epoch: str, now: datetime) -> sqlite3.Row | None:
    """Claim one eligible row. The supervisor supplies a fresh epoch per worker."""
    require_transaction(connection)
    if not isinstance(worker_epoch, str) or not worker_epoch:
        raise ValueError('invalid worker epoch')
    row = connection.execute("""SELECT j.job_id FROM code_repro_jobs j
        WHERE j.status='queued'
          AND NOT EXISTS (SELECT 1 FROM code_repro_jobs WHERE status='running')
          AND (j.kind='followup' OR EXISTS (SELECT 1 FROM rules_creation_intents i
            WHERE i.intent_id=j.intent_id AND i.state='parked'))
        ORDER BY j.created_at,j.job_id LIMIT 1""").fetchone()
    if row is None:
        return None
    changed = connection.execute("""UPDATE code_repro_jobs SET status='running',worker_epoch=?,started_at=?
        WHERE job_id=? AND status='queued'""", (worker_epoch, utc_timestamp(now), row[0]))
    if changed.rowcount != 1:
        return None
    cursor = connection.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute('SELECT * FROM code_repro_jobs WHERE job_id=?', (row[0],)).fetchone()


@dataclass(frozen=True)
class TerminalRun:
    run_id: str
    outcome: str
    pins: Mapping[str, object] | None = None
    catalog_sha: str | None = None
    prompt_sha: str | None = None
    result: Mapping[str, object] | None = None
    evidence: str | None = None  # Already validated and redacted by the Evidence renderer.
    baseline_run_id: str | None = None
    delta: Mapping[str, object] | None = None
    status_target: str | None = None
    counters: Mapping[str, int] | None = None


_CODE = re.compile(r'[a-z][a-z0-9_]{0,63}')
_SHA256 = re.compile(r'[0-9a-f]{64}')


def _finish(connection: sqlite3.Connection, job_id: str, worker_epoch: str, run: TerminalRun,
            now: datetime, *, crash_limit: bool = False) -> bool:
    require_transaction(connection)
    owner = connection.execute("""SELECT repo,issue_number,started_at,crash_attempts FROM code_repro_jobs
        WHERE job_id=? AND worker_epoch=? AND status='running'""", (job_id, worker_epoch)).fetchone()
    if owner is None:
        return False
    if _CODE.fullmatch(run.outcome) is None or (run.outcome == 'worker_crash') != crash_limit:
        raise ValueError('invalid terminal run outcome')
    evidence = run.evidence.encode('utf8') if run.evidence is not None else None
    if evidence is not None and len(evidence) > EVIDENCE_MAX_BYTES:
        raise ValueError('Evidence byte limit')
    if run.counters is not None and any(type(n) is not int or n < 0 for n in run.counters.values()):
        raise ValueError('invalid run counter')
    repo, issue_number, started, crashes = owner
    finished = utc_timestamp(now)
    if crash_limit and crashes != MAX_CRASH_ATTEMPTS - 1:
        return False
    # Savepoint keeps the two writes atomic even if the caller catches a failed
    # run insert and goes on to commit other work in its outer transaction.
    connection.execute('SAVEPOINT code_repro_finish')
    try:
        changed = connection.execute("""UPDATE code_repro_jobs SET status='done',finished_at=?,crash_attempts=?
            WHERE job_id=? AND status='running' AND worker_epoch=? AND crash_attempts=?""",
            (finished, MAX_CRASH_ATTEMPTS if crash_limit else crashes, job_id, worker_epoch, crashes))
        if changed.rowcount != 1:
            return False
        connection.execute("""INSERT INTO code_repro_runs
            (run_id,job_id,worker_epoch,repo,issue_number,pins,catalog_sha,prompt_sha,result,outcome,
             evidence,evidence_sha,baseline_run_id,delta,status_target,started_at,finished_at,counters)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (run.run_id, job_id, worker_epoch, repo, issue_number, encode_receipt(run.pins), run.catalog_sha,
             run.prompt_sha, encode_receipt(run.result), run.outcome, run.evidence,
             hashlib.sha256(evidence).hexdigest() if evidence is not None else None,
             run.baseline_run_id, encode_receipt(run.delta), run.status_target, started, finished,
             encode_receipt(run.counters)))
    except BaseException:
        connection.execute('ROLLBACK TO code_repro_finish')
        raise
    finally:
        connection.execute('RELEASE code_repro_finish')
    return True


def finish_job(connection: sqlite3.Connection, job_id: str, worker_epoch: str,
               run: TerminalRun, *, now: datetime) -> bool:
    return _finish(connection, job_id, worker_epoch, run, now)


def stop_job(connection: sqlite3.Connection, job_id: str, worker_epoch: str) -> bool:
    require_transaction(connection)
    changed = connection.execute("""UPDATE code_repro_jobs
        SET status='queued',worker_epoch=NULL,started_at=NULL
        WHERE job_id=? AND status='running' AND worker_epoch=?""", (job_id, worker_epoch))
    return changed.rowcount == 1


def recover_orphan(connection: sqlite3.Connection, job_id: str, worker_epoch: str, *,
                   now: datetime) -> Literal['requeued','done'] | None:
    """Only for an epoch proven dead by the supervisor or process lock owner."""
    require_transaction(connection)
    changed = connection.execute("""UPDATE code_repro_jobs
        SET status='queued',worker_epoch=NULL,started_at=NULL,crash_attempts=crash_attempts+1
        WHERE job_id=? AND status='running' AND worker_epoch=? AND crash_attempts<?""",
        (job_id, worker_epoch, MAX_CRASH_ATTEMPTS - 1))
    if changed.rowcount == 1:
        return 'requeued'
    run = TerminalRun(run_id=f'worker-crash:{job_id}', outcome='worker_crash')
    return 'done' if _finish(connection, job_id, worker_epoch, run, now, crash_limit=True) else None


def recover_orphan_jobs(connection: sqlite3.Connection, *, now: datetime, worker_epoch=None) -> bool:
    """Recover a dead epoch, or all prior epochs under the exclusive process lock."""
    require_transaction(connection)
    rows = connection.execute("""SELECT job_id, worker_epoch FROM code_repro_jobs
        WHERE status='running' AND (? IS NULL OR worker_epoch=?)""", (worker_epoch, worker_epoch)).fetchall()
    terminal = False
    for job_id, owner in rows:
        terminal |= recover_orphan(connection, job_id, owner, now=now) == 'done'
    return terminal


def record_tool_call(connection: sqlite3.Connection, job_id: str, worker_epoch: str, *,
                     seq: int, tool: str, outcome: str, elapsed_ms: int, now: datetime,
                     signature: str | None = None) -> bool:
    require_transaction(connection)
    if (_CODE.fullmatch(tool) is None or _CODE.fullmatch(outcome) is None
            or (signature is not None and _SHA256.fullmatch(signature) is None)):
        raise ValueError('invalid tool metadata')
    inserted = connection.execute("""INSERT INTO code_repro_tool_calls
        (job_id,worker_epoch,seq,tool,signature,outcome,elapsed_ms,created_at)
        SELECT job_id,worker_epoch,?,?,?,?,?,? FROM code_repro_jobs
        WHERE job_id=? AND status='running' AND worker_epoch=?""",
        (seq, tool, signature, outcome, elapsed_ms, utc_timestamp(now), job_id, worker_epoch))
    return inserted.rowcount == 1
