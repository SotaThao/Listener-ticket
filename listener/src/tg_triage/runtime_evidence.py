"""Host-controlled Webapp evidence. No images, paths or publication in SQLite."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from . import runtime_pos as pos, runtime_scenarios as web
from .code_tools import ALLOWED_REFS
from .gd2_transport import OperationUncertain
from .rules_creation_store import encode_record, require_transaction, utc_timestamp


@dataclass(frozen=True)
class Plan:
    """The original POS rehearsal requires an explicit module. No general default."""
    mode: str
    module_id: str


_POS = "pos-services-catalog"
EvidencePlan = Plan | web.Trial


class Transport(Protocol):
    """Trusted, synchronous supervisor. Authenticate the producer and check its
    pre-capture binding. Never wrap an arbitrary receipt with the caller's IDs.
    Return/raise only after the operation has stopped. TimeoutError and
    ConnectionError mean a lost reply, not permission to repeat capture.
    """

    def __call__(self, operation: str, binding: dict) -> dict: ...


_FILES = ("01-before.png", "02-after.png")
_BOUND = ("runtime_id", "job_id", "run_id", "worker_epoch", "mode",
          "input_sha", "source_sha", "capture_id", "token")
_STEPS = {
    "capturing": ("capture", "staged", "manifest"),
    "staged": ("ingest", "stored", "ingest_id"),
    "stored": ("verify", "verified", "verify_id"),
}
TRIGGERS = {
    "code_repro_runtime_scenario": """CREATE TRIGGER code_repro_runtime_scenario
        BEFORE UPDATE ON code_repro_runtime
        WHEN NEW.scenario IS NOT OLD.scenario
          OR (NEW.web_observation IS NOT OLD.web_observation AND NOT
             (OLD.stage='capturing' AND NEW.stage='staged' AND OLD.web_observation IS NULL
              AND OLD.manifest IS NULL AND NEW.manifest IS NOT NULL))
          OR (NEW.web_result IS NOT OLD.web_result AND NOT
             (OLD.web_result IS NULL AND (NEW.stage IN ('failed','expired') OR
              (OLD.stage='stored' AND NEW.stage='verified' AND NEW.verify_id IS NOT NULL))))
        BEGIN SELECT RAISE(ABORT,'immutable scenario'); END
    """.strip(),
    "code_repro_runtime_pos": """CREATE TRIGGER code_repro_runtime_pos
        BEFORE UPDATE ON code_repro_runtime
        WHEN (NEW.pos_observation IS NOT OLD.pos_observation AND NOT
            (OLD.stage='capturing' AND NEW.stage='staged' AND OLD.pos_observation IS NULL
             AND OLD.manifest IS NULL AND NEW.manifest IS NOT NULL))
          OR (NEW.pos_result IS NOT OLD.pos_result AND NOT
            (OLD.pos_result IS NULL AND (NEW.stage IN ('failed','expired') OR
             (OLD.stage='stored' AND NEW.stage='verified' AND NEW.verify_id IS NOT NULL))))
        BEGIN SELECT RAISE(ABORT,'immutable POS evidence'); END
    """.strip(),
    "code_repro_runtime_binding": """CREATE TRIGGER code_repro_runtime_binding
        BEFORE UPDATE OF runtime_id,job_id,run_id,worker_epoch,mode,input_sha,
                         source_sha,capture_id,token,queued_at ON code_repro_runtime
        BEGIN SELECT RAISE(ABORT,'immutable runtime binding'); END
    """.strip(),
    "code_repro_runtime_attestation": """CREATE TRIGGER code_repro_runtime_attestation
        BEFORE UPDATE ON code_repro_runtime
        WHEN (OLD.manifest IS NOT NULL AND NEW.manifest IS NOT OLD.manifest)
          OR (OLD.ingest_id IS NOT NULL AND NEW.ingest_id IS NOT OLD.ingest_id)
          OR (OLD.verify_id IS NOT NULL AND NEW.verify_id IS NOT OLD.verify_id)
          OR (OLD.started_at IS NOT NULL AND
              (NEW.started_at IS NOT OLD.started_at OR NEW.deadline IS NOT OLD.deadline))
          OR OLD.stage IN ('verified','failed','expired')
        BEGIN SELECT RAISE(ABORT,'immutable runtime attestation'); END
    """.strip(),
}
_WAIT = timedelta(minutes=15)
_RUN = timedelta(minutes=5)
_IO = timedelta(minutes=1)


def _check(condition):
    if not condition:
        raise ValueError("invalid runtime evidence binding or attestation")


def _hex(value, length=32):
    return (type(value) is str and len(value) == length
            and re.fullmatch("[a-f0-9]+", value) is not None)


def _same(actual, expected):
    # Keep booleans distinct from integers in the wire format.
    return json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(
        expected, sort_keys=True, allow_nan=False
    )


def _marker(connection):
    return any(r[1] == "runtime_required"
               for r in connection.execute("PRAGMA table_info(code_repro_jobs)"))


def _table(connection):
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='code_repro_runtime'"
    ).fetchone() is not None


def init_store(connection):
    """Extend legacy databases atomically without committing the caller's writes."""
    _check(_marker(connection) == _table(connection))
    connection.execute("SAVEPOINT evidence_schema")
    try:
        _schema(connection)
    except BaseException:
        connection.execute("ROLLBACK TO evidence_schema")
        raise
    finally:
        connection.execute("RELEASE evidence_schema")


def _schema(connection):
    if not _marker(connection):
        connection.execute(
            "ALTER TABLE code_repro_jobs ADD COLUMN runtime_required INTEGER "
            "NOT NULL DEFAULT 0 CHECK(runtime_required IN (0,1))"
        )
    connection.execute("""
        CREATE TABLE IF NOT EXISTS code_repro_runtime (
            runtime_id TEXT PRIMARY KEY NOT NULL,
            job_id TEXT NOT NULL UNIQUE REFERENCES code_repro_jobs(job_id),
            run_id TEXT NOT NULL UNIQUE REFERENCES code_repro_runs(run_id),
            worker_epoch TEXT NOT NULL,
            mode TEXT NOT NULL CHECK(mode IN ('rehearse','live')),
            input_sha TEXT NOT NULL, source_sha TEXT NOT NULL,
            capture_id TEXT NOT NULL UNIQUE, token TEXT NOT NULL UNIQUE,
            stage TEXT NOT NULL CHECK(stage IN
                ('queued','capturing','staged','stored','verified','failed','expired')),
            tries INTEGER NOT NULL DEFAULT 0 CHECK(tries BETWEEN 0 AND 3),
            busy INTEGER NOT NULL DEFAULT 0 CHECK(busy IN (0,1)),
            queued_at TEXT NOT NULL, started_at TEXT, last_at TEXT NOT NULL,
            deadline TEXT NOT NULL, lease_until TEXT,
            manifest TEXT, ingest_id TEXT UNIQUE, verify_id TEXT UNIQUE,
            hold TEXT NOT NULL DEFAULT 'UNKNOWN' CHECK(hold='UNKNOWN'),
            CHECK(ingest_id <> capture_id AND verify_id <> capture_id AND verify_id <> ingest_id),
            CHECK((busy=1) = (lease_until IS NOT NULL)),
            CHECK(busy=0 OR stage IN ('capturing','staged','stored')),
            CHECK(stage <> 'capturing' OR busy=1),
            CHECK(stage NOT IN ('staged','stored','verified') OR manifest IS NOT NULL),
            CHECK(stage NOT IN ('stored','verified') OR ingest_id IS NOT NULL),
            CHECK((stage='verified') = (verify_id IS NOT NULL))
        )
    """)
    connection.execute("""CREATE UNIQUE INDEX IF NOT EXISTS code_repro_runtime_slot
        ON code_repro_runtime(busy) WHERE busy=1""")
    connection.execute("""CREATE INDEX IF NOT EXISTS code_repro_runtime_order
        ON code_repro_runtime(stage,queued_at,runtime_id)""")
    columns = {r[1] for r in connection.execute("PRAGMA table_info(code_repro_runtime)")}
    for name in ("pos_observation", "pos_result", "scenario", "web_observation", "web_result"):
        if name not in columns:
            connection.execute(f"ALTER TABLE code_repro_runtime ADD COLUMN {name} TEXT")
    for name, sql in TRIGGERS.items():
        installed = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (name,)
        ).fetchone()
        if installed is None:
            connection.execute(sql)
        else:
            _check(installed[0] == sql)


def _snapshot(connection, job_id, run_id, epoch, mode, scenario):
    # Hash the actual pinned input, target, v1 result and references, not just
    # the Telegram message identifiers. Do not copy their content into the ledger.
    row = connection.execute("""
        SELECT j.runtime_required,r.pins,r.result,j.source_refs,j.kind,j.repo,j.issue_number,
               j.intent_id,j.append_chat_id,j.append_message_id,r.catalog_sha,r.prompt_sha,
               r.evidence_sha,r.baseline_run_id,r.delta,r.status_target
        FROM code_repro_jobs j JOIN code_repro_runs r ON r.job_id=j.job_id
        WHERE j.job_id=? AND r.run_id=? AND j.worker_epoch=? AND r.worker_epoch=j.worker_epoch
          AND j.repo=r.repo AND j.status='done' AND r.outcome='ok'
          AND j.issue_number IS r.issue_number AND r.published_at IS NULL
    """, (job_id, run_id, epoch)).fetchone()
    _check(row and row[0] == 1)
    pin = json.loads(row[1])["fe_webapp"]
    _check(json.loads(row[2])["platform"] == "webapp")
    _check(pin["target"] == "fe_webapp" and _hex(pin["sha40"], 40))
    _check(pin["ref"] == ALLOWED_REFS["fe_webapp"] and type(pin["stale"]) is bool)
    _check(mode == "rehearse" or (mode == "live" and not pin["stale"]))
    parts = list(row)
    if scenario is not None:
        parts.extend([job_id, run_id, epoch, mode, scenario])
        if scenario != _POS and "hold" not in web.decode(scenario):
            # Detect post-commit edits to an original or a follow-up before capture,
            # every transition and readback. Never persist a copy of message text.
            for chat, mid in json.loads(row[3]):
                message = connection.execute("""
                    SELECT chat_id,message_id,received_at,sender_id,reply_to_id,text,
                           is_forward,has_image,image_size,image_mime,has_document,
                           document_size,document_mime,document_name,mentions_listener
                    FROM messages WHERE chat_id=? AND message_id=?""", (chat, mid)).fetchone()
                _check(message is not None)
                parts.append(web.digest(list(message)))
    return pin["sha40"], hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def enqueue(connection, job_id, worker_epoch, run, plan, *, now):
    """Only inside the v1 completion savepoint, after the terminal run insert."""
    require_transaction(connection)
    hold = None
    if type(plan) is web.Trial:
        _check(plan.proof == web.run_digest(job_id, worker_epoch, run, plan.record))
        scenario = plan.record
        hold = web.decode(scenario).get("hold")
    else:
        _check(type(plan) is Plan and type(plan.mode) is str and plan.mode in ("rehearse", "live"))
        _check(type(plan.module_id) is str and plan.module_id == _POS)
        # Do not route an explicit off-POS match through a legacy POS-only policy.
        _check(all(m.get("id") == _POS for m in run.result.get("modules", ())
                   if m.get("target") == "fe_webapp"))
        scenario = plan.module_id
    changed = connection.execute("""
        UPDATE code_repro_jobs SET runtime_required=1
        WHERE job_id=? AND worker_epoch=? AND runtime_required=0 AND status='done'
    """, (job_id, worker_epoch))
    _check(changed.rowcount == 1)
    sha, source = _snapshot(connection, job_id, run.run_id, worker_epoch, plan.mode, scenario)
    runtime_id = secrets.token_hex(16)
    connection.execute("""
        INSERT INTO code_repro_runtime
          (runtime_id,job_id,run_id,worker_epoch,mode,input_sha,source_sha,capture_id,token,
           stage,queued_at,last_at,deadline,scenario,web_result)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (runtime_id, job_id, run.run_id, worker_epoch, plan.mode, sha, source,
          secrets.token_hex(16), secrets.token_hex(16), "failed" if hold else "queued", utc_timestamp(now),
          utc_timestamp(now), utc_timestamp(now + _WAIT), scenario, web.stopped(hold) if hold else None))
    return runtime_id


def _web(row):
    return row.get("scenario") not in (None, _POS)


def _binding(row):
    common = {key: row[key] for key in _BOUND} | {"attempt": 1}
    if _web(row):
        scenario = web.decode(row["scenario"])
        return common | {"stage": scenario["module_id"], "scenario": scenario}
    # Only old, already terminal evidence can be read without a scenario.
    _check(row.get("scenario") == _POS or row["stage"] == "verified")
    return common | {"stage": _POS}


def _manifest(files):
    _check(type(files) is dict and set(files) == set(_FILES))
    selected = {}
    for name in _FILES:
        info = files[name]
        size, clip, mask, masks = info["size"], info["clip"], info["mask"], info["masks"]
        _check(type(size) is int and 0 < size < 240000 and _hex(info["sha256"], 64))
        _check(type(clip) is dict and set(clip) == {"x", "y", "width", "height"})
        _check(all(type(n) is int and 0 <= n <= 4096 for n in clip.values()))
        w, h = clip["width"], clip["height"]
        _check(320 <= w <= 550 and 220 < h <= 2304 and clip["x"] + w <= 1440)
        minimum = 3 if name == _FILES[0] else 2
        _check(type(masks) is list and minimum <= len(masks) <= 220)
        _check(type(mask) is list and len(mask) == 4 and all(type(n) is int for n in mask))
        _check(mask in masks and mask[2] - mask[0] >= 80 and mask[3] - mask[1] >= 10)
        for rect in masks:
            _check(type(rect) is list and len(rect) == 4 and all(type(n) is int for n in rect))
            x, y, u, v = rect
            _check(0 <= x < u <= w and 0 <= y < v <= h)
        _check(len({tuple(rect) for rect in masks}) == len(masks))
        selected[name] = {k: info[k] for k in ("size", "sha256", "clip", "mask", "masks")}
    _check(selected[_FILES[0]]["sha256"] != selected[_FILES[1]]["sha256"])
    return selected


def _attest(row, reply, *, rehearsal=False):
    op = _STEPS[row["stage"]][0]
    _check(type(reply) is dict and set(reply) == {"binding", "capture", "receipt"})
    _check(_same(reply["binding"], _binding(row)))
    capturing = op == "capture"
    _check(reply["receipt" if capturing else "capture"] is None)
    report = reply["capture" if capturing else "receipt"]
    _check(type(report) is dict and report["host"] == "gw-01")
    _check(type(report["uid"]) is int and report["uid"] == (966 if capturing else 967))
    _check(report["run"] == row["capture_id"] and report["mode"] == row["mode"])
    _check(report["publication"] is False)
    if _web(row):
        _check(rehearsal is True and row["mode"] == "rehearse")
        _check(report["binding_sha"] == web.digest(_binding(row)))
        common = {"host", "uid", "run", "mode", "publication", "binding_sha"}
        if capturing:
            _check(set(report) == common | {"result", "stage", "child_exit", "flowVerified", "paired",
                                             "trace", "persistent_profile", "captures", "observation"})
            _check(report["result"] == "STAGED" and report["stage"] == "finish")
            _check(type(report["child_exit"]) is int and report["child_exit"] == 0)
            _check(report["flowVerified"] is True and report["paired"] is True)
            _check(report["trace"] is False and report["persistent_profile"] is False)
            files = _manifest(report["captures"])
            return encode_record(files), web.observation(report["observation"], files, _binding(row))
        _check(set(report) == common | {"action", "hold", "invocation", "status", "files"})
    if capturing:
        if "pos" in report or report["result"] == "BLOCKED":
            _check(rehearsal is True and row["mode"] == "rehearse" and "producer" not in report)
            if report["result"] == "BLOCKED":
                pos.fixture_stop(report)
        _check(report["result"] == "STAGED" and report["stage"] == "finish")
        _check(report["reason"] is None and type(report["child_exit"]) is int
               and report["child_exit"] == 0)
        _check(all(report[k] is True for k in ("flowVerified", "matched_shop", "paired")))
        _check(report["trace"] is False and report["persistent_profile"] is False)
        _check(report["case"] in (("ten",) if row["mode"] == "live" else ("two", "ten")))
        files = _manifest(report["captures"])
        return encode_record(files), pos.observation(report, files)
    _check(report["action"] == op and report["hold"] == "UNKNOWN")
    invocation = report["invocation"]
    _check(_hex(invocation) and invocation not in (row["capture_id"], row["ingest_id"]))
    valid = ("VERIFIED",) if op == "verify" else ("STORED", "RECOVERED", "REPLAY")
    _check(report["status"] in valid)
    manifest = json.loads(row["manifest"])
    expected = {n: {k: manifest[n][k] for k in ("size", "sha256")} for n in _FILES}
    _check(_same(report["files"], expected))
    return invocation


def _rows(cursor):
    names = tuple(field[0] for field in cursor.description)
    return (dict(zip(names, row)) for row in cursor)


def _row(connection, job_id):
    return next(_rows(connection.execute(
        "SELECT * FROM code_repro_runtime WHERE job_id=?", (job_id,)
    )), None)


def _check_result(row):
    if not _web(row):
        _check(row.get("web_observation") is None and row.get("web_result") is None)
        _check(row.get("scenario") == _POS or row["stage"] in ("verified", "failed", "expired"))
        pos.check_row(row)
        return
    _check(row["mode"] == "rehearse" and row["pos_result"] is None and row["pos_observation"] is None)
    data = web.decode(row["scenario"])
    stage, result = row["stage"], row["web_result"]
    if "hold" in data:
        _check(stage == "failed" and row["started_at"] is None and row["manifest"] is None)
        _check(row["web_observation"] is None and result == web.stopped(data["hold"]))
        return
    _check((row["web_observation"] is None) == (row["manifest"] is None))
    expected = web.verified(row, _binding(row)) if row["manifest"] is not None else None
    if stage == "verified":
        _check(result == expected and expected is not None)
    elif stage == "expired":
        _check(result == web.stopped("QUEUE_TIMEOUT" if row["started_at"] is None else "RUN_TIMEOUT"))
    elif stage == "failed":
        _check(result in (web.stopped(k) for k in (
            "BINDING_INVALID", "CLOCK_ROLLBACK", "CAPTURE_FAILED", "STORAGE_UNVERIFIED")))
    else:
        _check(result is None)


def _intact(connection, row):
    try:
        snapshot = _snapshot(connection, row["job_id"], row["run_id"], row["worker_epoch"], row["mode"],
                             row.get("scenario"))
        _check(snapshot == (row["input_sha"], row["source_sha"]))
        _check(row["hold"] == "UNKNOWN" and row["mode"] in ("rehearse", "live"))
        _check(all(_hex(row[k]) for k in ("runtime_id", "capture_id", "token")))
        ids = [row[k] for k in ("capture_id", "ingest_id", "verify_id") if row[k] is not None]
        _check(all(_hex(i) for i in ids) and len(ids) == len(set(ids)))
        for identifier in ids:
            _check(not connection.execute("""
                SELECT 1 FROM code_repro_runtime WHERE job_id!=? AND
                    (capture_id=? OR ingest_id=? OR verify_id=?) LIMIT 1
            """, (row["job_id"], identifier, identifier, identifier)).fetchone())
        queued = datetime.fromisoformat(row["queued_at"])
        last = datetime.fromisoformat(row["last_at"])
        _check(utc_timestamp(last) == row["last_at"] and queued <= last)
        start = datetime.fromisoformat(row["started_at"]) if row["started_at"] else None
        _check(start is None or queued <= start <= last and start < queued + _WAIT)
        if row["stage"] not in ("failed", "expired"):
            _check(row["last_at"] < row["deadline"])
        _check(row["deadline"] == utc_timestamp(start + _RUN if start else queued + _WAIT))
        _check((start is None and row["tries"] == 0) or (start and 1 <= row["tries"] <= 3))
        _check(bool(row["busy"]) == (row["lease_until"] is not None))
        if row["busy"]:
            _check(start and row["last_at"] < row["lease_until"] <= row["deadline"])
        if row["manifest"] is not None:
            parsed = json.loads(row["manifest"])
            _check(_same(parsed, _manifest(parsed)))
        stage = row["stage"]
        _check_result(row)
        if stage in ("failed", "expired"):
            return not row["busy"] and row["verify_id"] is None
        _check(stage in ("queued", "capturing", "staged", "stored", "verified"))
        _check((stage == "queued") == (start is None))
        _check((stage in ("queued", "capturing")) == (row["manifest"] is None))
        _check((stage in ("stored", "verified")) == (row["ingest_id"] is not None))
        _check((stage == "verified") == (row["verify_id"] is not None))
        _check(stage != "capturing" or row["busy"])
        _check(stage != "verified" or not row["busy"])
        return True
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OverflowError):
        return False


def blockers(connection, limit=None):
    """Read-only integrity check, including old schemas and FK-off connections."""
    marker, table = _marker(connection), _table(connection)
    if not table and not marker:
        return []
    if not table or not marker:
        return ["RUNTIME_SCHEMA_INCOMPLETE"]
    missing = connection.execute("""
        SELECT 1 FROM code_repro_jobs j LEFT JOIN code_repro_runtime t ON t.job_id=j.job_id
        WHERE j.runtime_required=1 AND t.job_id IS NULL LIMIT 1
    """).fetchone()
    bad = ["MISSING_RUNTIME"] if missing else []
    rows = _rows(connection.execute("SELECT * FROM code_repro_runtime LIMIT ?",
                                   (-1 if limit is None else limit + 1,)))
    for index, row in enumerate(rows):
        if limit is not None and index >= limit:
            bad.append("RUNTIME_VALIDATION_TRUNCATED")
            break
        if not _intact(connection, row):
            bad.append("INVALID_RUNTIME_BINDING")
            break
    return bad


def is_verified(connection, job_id):
    if not _marker(connection) or not _table(connection):
        return False
    row = _row(connection, job_id)
    return bool(row and row["stage"] == "verified" and _intact(connection, row))


def pos_result(store, *, job_id, runtime_id):
    return _result(store, job_id, runtime_id, trial=False)


def trial_result(store, *, job_id, runtime_id):
    return _result(store, job_id, runtime_id, trial=True)


def _result(store, job_id, runtime_id, *, trial):
    """Return only an intact, terminal internal result for this exact job/run."""
    with store._lock:
        db = store.connection
        db.execute("SAVEPOINT read_pos")
        try:
            if not _table(db) or not _marker(db):
                return None
            row = _row(db, job_id)
            column = "web_result" if trial else "pos_result"
            if (not row or row["runtime_id"] != runtime_id or _web(row) != trial or not row.get(column)
                    or row["stage"] not in ("verified", "failed", "expired") or not _intact(db, row)):
                return None
            extra = {"scenario": web.decode(row["scenario"])} if trial else {}
            return dict(json.loads(row[column]), **extra, job_id=job_id, runtime_id=runtime_id,
                        run_id=row["run_id"], mode=row["mode"], publication=False)
        finally:
            db.execute("RELEASE read_pos")


def _lease(now, deadline):
    return min(deadline, utc_timestamp(now + _IO))


@dataclass(frozen=True)
class _Reservation:
    """One in-memory continuation. SQLite alone never grants a restart."""
    pid: int
    thread: threading.Thread
    owner: object
    row: dict


def _claim(store, *, transport=None):
    with store.transaction() as db:
        now = store.clock()
        stamp = utc_timestamp(now)
        grant = store._runtime_reservation
        if grant is not None:
            if (transport is None or grant.pid != os.getpid()
                    or grant.thread is not threading.current_thread()
                    or (grant.owner is not None and grant.owner is not transport)):
                return None
            # Consume before I/O. A stale, expired or lost continuation leaves
            # the durable slot held for explicit reconciliation.
            store._runtime_reservation = None
            row = grant.row
            if (_row(db, row["job_id"]) != row or not _intact(db, row)
                    or not row["last_at"] <= stamp < row["lease_until"]):
                return None
            return row
        for column, predicate, blocked in (
                ("pos_result", "scenario=?", pos.blocked),
                ("web_result", "scenario<>?", web.stopped)):
            db.execute(f"""UPDATE code_repro_runtime SET stage='expired',last_at=?,
                {column}=CASE WHEN started_at IS NULL THEN ? ELSE ? END
                WHERE busy=0 AND stage IN ('queued','staged','stored') AND deadline<=? AND {predicate}""",
                       (stamp, blocked("QUEUE_TIMEOUT"), blocked("RUN_TIMEOUT"), stamp, _POS))
        # A deadline alone is never proof that the previous process stopped.
        if db.execute("SELECT 1 FROM code_repro_runtime WHERE busy=1").fetchone():
            return None
        row = next(_rows(db.execute("""
            SELECT * FROM code_repro_runtime
            WHERE stage IN ('queued','staged','stored') AND tries<3 AND last_at<=? AND deadline>?
            ORDER BY started_at IS NULL,queued_at,runtime_id LIMIT 1
        """, (stamp, stamp))), None)
        if row is None:
            return None
        if row["scenario"] is None:
            return None  # An interrupted legacy capture needs reconciliation, never automatic POS.
        if not _intact(db, row) or (row["started_at"] and row["started_at"] > stamp):
            column, blocked = ("web_result", web.stopped) if _web(row) else ("pos_result", pos.blocked)
            db.execute(f"UPDATE code_repro_runtime SET stage='failed',{column}=? WHERE job_id=?",
                       (blocked("BINDING_INVALID"), row["job_id"]))
            return {}
        first = row["stage"] == "queued"
        deadline = utc_timestamp(now + _RUN) if first else row["deadline"]
        changed = db.execute("""
            UPDATE code_repro_runtime SET stage=?,busy=1,tries=tries+1,
              started_at=COALESCE(started_at,?),last_at=?,deadline=?,lease_until=?
            WHERE job_id=? AND busy=0 AND stage=? AND deadline>?
        """, ("capturing" if first else row["stage"], stamp, stamp, deadline,
              deadline if first else _lease(now, deadline), row["job_id"], row["stage"], stamp))
        _check(changed.rowcount == 1)
        return _row(db, row["job_id"])


def _advance(store, claimed, value, *, retry=False, reserve=False, stop=None):
    with store.transaction() as db:
        job_id, stage = claimed["job_id"], claimed["stage"]
        # Includes epoch, token, tries, lease and the exact producer manifest.
        if not claimed["busy"] or _row(db, job_id) != claimed:
            return False, None
        trial = _web(claimed)
        blocked = web.stopped if trial else pos.blocked
        outcome = "web_result" if trial else "pos_result"
        sample = "web_observation" if trial else "pos_observation"
        intact = _intact(db, claimed)
        if value is not None and stage != "capturing" and db.execute("""
            SELECT 1 FROM code_repro_runtime WHERE ? IN (capture_id,ingest_id,verify_id)
        """, (value,)).fetchone():
            value = None
        now = store.clock()
        stamp = utc_timestamp(now)
        late = stamp >= claimed["lease_until"]
        backwards = stamp < claimed["last_at"]
        if not intact or value is None or backwards or late:
            # Drop late proof. A stopped, idempotent store call can be reconciled
            # with the original binding until the absolute deadline.
            next_stage = "failed"
            if stamp >= claimed["deadline"]:
                next_stage = "expired"
            elif (intact and not backwards and (retry or (late and value is not None))
                  and stage != "capturing" and claimed["tries"] < 3):
                if reserve:
                    # Transfer directly to the successor, with no committed
                    # busy=0 gap, no second capture and no I/O in this transaction.
                    changed = db.execute("""
                        UPDATE code_repro_runtime SET tries=tries+1,last_at=?,lease_until=?
                        WHERE job_id=? AND busy=1 AND token=? AND tries=? AND stage=?
                    """, (stamp, _lease(now, claimed["deadline"]), job_id,
                          claimed["token"], claimed["tries"], stage))
                    _check(changed.rowcount == 1)
                    return True, _row(db, job_id)
                next_stage = stage
            result = None
            if next_stage == "expired":
                result = blocked("RUN_TIMEOUT")
            elif next_stage == "failed":
                if not intact:
                    stop = "BINDING_INVALID"
                elif backwards:
                    stop = "CLOCK_ROLLBACK"
                elif stage != "capturing":
                    stop = "STORAGE_UNVERIFIED"
                result = blocked(stop or "CAPTURE_FAILED")
            changed = db.execute(f"""
                UPDATE code_repro_runtime SET stage=?,busy=0,lease_until=NULL,
                    last_at=max(last_at,?),{outcome}=?
                WHERE job_id=? AND busy=1 AND token=? AND tries=? AND stage=?
            """, (next_stage, stamp, result, job_id, claimed["token"], claimed["tries"], stage))
            return changed.rowcount == 1, None
        _, next_stage, column = _STEPS[stage]  # Static column allowlist only.
        done = next_stage == "verified"
        observation = claimed[sample]
        if stage == "capturing":
            value, observation = value
        result = None
        if done:
            result = web.verified(claimed, _binding(claimed)) if trial else pos.verified(observation, claimed["mode"])
        changed = db.execute(f"""
            UPDATE code_repro_runtime SET stage=?,{column}=?,busy=?,lease_until=?,last_at=?,
                {sample}=?,{outcome}=?
            WHERE job_id=? AND busy=1 AND stage=? AND lease_until>?
        """, (next_stage, value, int(not done),
              None if done else _lease(now, claimed["deadline"]), stamp,
              observation, result, job_id, stage, stamp))
        _check(changed.rowcount == 1)
        return True, None if done else _row(db, job_id)


def recover_interrupted(store, *, stopped):
    """Exclusive supervisor only. Require positive, out-of-transaction proof of
    termination. Resume with step on the same Store and worker thread.
    """
    with store._lock:
        if store._runtime_reservation is not None:
            return False
        claimed = next(_rows(store.connection.execute(
            "SELECT * FROM code_repro_runtime WHERE busy=1"
        )), None)
    if claimed is None or claimed.get("scenario") is None:
        return False
    with store._lock:
        if not _intact(store.connection, claimed):
            return False
    op = _STEPS[claimed["stage"]][0]
    if stopped(op, _binding(claimed), claimed["tries"]) is not True:
        return False
    with store._lock:
        if store._runtime_reservation is not None:
            return False
        changed, row = _advance(store, claimed, None, retry=True, reserve=True)
        if row is not None:
            store._runtime_reservation = _Reservation(
                os.getpid(), threading.current_thread(), getattr(stopped, "__self__", None), row
            )
        return changed


def step(store, transport: Transport, *, rehearsal=False) -> bool:
    """Process at most one runtime. True denotes a claim, never proof of success."""
    row = _claim(store, transport=transport)
    if row is None:
        return False
    while row:
        operation = _STEPS[row["stage"]][0]
        retry, stop = False, None
        try:
            _check(not _web(row) or rehearsal is True)
            reply = transport(operation, _binding(row))
            try:
                value = _attest(row, reply, rehearsal=rehearsal)
            except pos.InvalidObservation as exc:
                value, stop = None, exc.reason
        except OperationUncertain:
            # A broken socket does not prove that the remote operation stopped.
            # Only exclusive recovery can release this slot.
            raise
        except (TimeoutError, ConnectionError):
            value, retry = None, True
        except Exception:
            # Do not store raw transport errors, diagnostics or image bytes.
            value = None
        _, row = _advance(store, row, value, retry=retry, stop=stop)
    return True


def get_screenshot(store, *, job_id, runtime_id, name, read):
    """Internal masked preview only. The trusted reader enforces access and
    retention, validates D2 pixels, and returns the producer binding and bytes.
    """
    _check(name in _FILES)
    with store._lock:
        row = _row(store.connection, job_id)
        _check(row and row["runtime_id"] == runtime_id and is_verified(store.connection, job_id))
    proof, data = read(_binding(row), name)
    _check(_same(proof, _binding(row)))
    expected = json.loads(row["manifest"])[name]
    _check(type(data) is bytes and len(data) == expected["size"])
    _check(hashlib.sha256(data).hexdigest() == expected["sha256"])
    with store._lock:
        _check(_row(store.connection, job_id) == row and is_verified(store.connection, job_id))
    return data
