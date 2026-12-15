"""Internal v2 handoff for the offline host. Never use a preview as write authority."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import hashlib
import json
import sqlite3

from . import runtime_evidence as ev, runtime_pos as pos, runtime_scenarios as web
from .published_evidence import valid_target


@dataclass(frozen=True)
class Key:
    job_id: str
    run_id: str
    runtime_id: str
    worker_epoch: str = field(repr=False)
    repo: str
    intent_id: str | None = None
    issue_number: int | None = None


@dataclass(frozen=True)
class Decision:
    module_id: str | None
    template: str | None
    version: str | None
    actor: str | None
    action: str | None
    verdict: str
    observation: str | None
    reason: str | None
    step: int | None
    environment: str = field(default="fixture", init=False)


@dataclass(frozen=True)
class Image:
    name: str
    sha256: str
    data: bytes = field(repr=False)


@dataclass(frozen=True)
class Preview:
    job_id: str
    v1_run_id: str
    runtime_id: str
    operation: str
    repo: str
    intent_id: str | None
    issue_number: int | None
    source_sha: str
    fe_sha: str
    evidence_sha: str | None
    code_changed: bool
    checkpoint: str
    decision: Decision
    images: tuple[Image, ...]
    schema: str = field(default="code_repro/v2", init=False)
    publication: bool = field(default=False, init=False)


def semantic_changes(previous: Decision, current: Decision) -> tuple[str, ...]:
    """Compare normalized observations only. Neither input proves prior publication."""
    fields = ("module_id", "template", "actor", "environment", "action",
              "verdict", "observation", "reason", "step")
    return tuple(k for k in fields if getattr(previous, k) != getattr(current, k))


def _require(ok):
    if not ok:
        raise ValueError("unavailable rehearsal proof")


def _check_key(key):
    _require(type(key) is Key and all(type(v) is str and v for v in
             (key.job_id, key.run_id, key.runtime_id, key.worker_epoch, key.repo)))
    if key.intent_id is not None:
        _require(type(key.intent_id) is str and key.intent_id and key.issue_number is None)
    else:
        _require(valid_target(key.repo, key.issue_number))


def _decision(row):
    if ev._web(row):
        spec = web.decode(row["scenario"])
        result = json.loads(row["web_result"])
        scope = tuple(spec.get(k) for k in ("module_id", "key", "version", "actor", "action"))
    else:
        # Never reconstruct a missing legacy observation or infer a role from a ticket.
        _require(row["scenario"] == "pos-services-catalog" and row["pos_result"])
        result = json.loads(row["pos_result"])
        scope = (row["scenario"], row["scenario"], pos.TEMPLATE, "owner", "filter")
    return Decision(*scope, result["verdict"], result["observation"], result.get("reason"), result.get("step"))


def _checkpoint(store, key):
    with store.read_snapshot() as db:
        # Validate at this boundary too. A read-only Store does not run migrations.
        _require(ev._marker(db) and ev._table(db))
        installed = dict(db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'"))
        _require(all(installed.get(k) == sql for k, sql in ev.TRIGGERS.items()))
        row = ev._row(db, key.job_id)
        _require(row and row["mode"] == "rehearse" and not row["busy"])
        _require((row["run_id"], row["runtime_id"], row["worker_epoch"]) ==
                 (key.run_id, key.runtime_id, key.worker_epoch))
        _require(row["stage"] in ("verified", "failed", "expired") and ev._intact(db, row))
        r, = ev._rows(db.execute("""
            SELECT j.kind,j.repo,j.intent_id,j.issue_number,r.evidence,r.evidence_sha,r.delta
              FROM code_repro_jobs j JOIN code_repro_runs r
                ON r.job_id=j.job_id AND r.worker_epoch=j.worker_epoch
             WHERE j.job_id=? AND r.run_id=? AND j.worker_epoch=?
               AND ((j.kind='followup' AND j.intent_id IS NULL) OR
                    (j.kind='create' AND EXISTS (
                        SELECT 1 FROM rules_creation_intents i WHERE i.intent_id=j.intent_id
                          AND i.repo=j.repo AND i.batch_id IS j.batch_id AND i.batch_ordinal IS j.batch_ordinal
                          AND i.state='parked' AND i.issue_receipt IS NULL)))
        """, (key.job_id, key.run_id, key.worker_epoch)))
        _require((r["repo"], r["intent_id"], r["issue_number"]) ==
                 (key.repo, key.intent_id, key.issue_number))
        append = r["kind"] == "followup"
        if r["evidence"] is None:
            # A follow-up can have the same code verdict but a different runtime observation.
            _require(append and r["delta"] is None and r["evidence_sha"] is None)
        else:
            _require(type(r["evidence"]) is str and r["evidence"])
            _require(hashlib.sha256(r["evidence"].encode()).hexdigest() == r["evidence_sha"])
        decision = _decision(row)
        _require(decision.verdict == "BLOCKED" or row["stage"] == "verified")
        return Preview(key.job_id, key.run_id, key.runtime_id, "APPEND" if append else "CREATE",
                       key.repo, key.intent_id, key.issue_number, row["source_sha"], row["input_sha"],
                       r["evidence_sha"], r["delta"] is not None, web.digest(row), decision, ())


def preview(store, key: Key, *, read) -> Preview | None:
    """Resolve one host-selected trial with no sends, retention changes or SQL writes.

    A withheld preview has no fallback to the v1 write path. No DB lock is held while
    the trusted storage actor checks masked pixels and reads either image. Compare the
    same immutable checkpoint in a fresh snapshot after both reads, even on restart.
    """
    try:
        _check_key(key)
        draft = _checkpoint(store, key)
        if draft.decision.verdict == "BLOCKED":
            return draft
        images = []
        for name in ev._FILES:
            data = ev.get_screenshot(store, job_id=key.job_id, runtime_id=key.runtime_id, name=name, read=read)
            images.append(Image(name, hashlib.sha256(data).hexdigest(), data))
        _require(_checkpoint(store, key) == draft)
        return replace(draft, images=tuple(images))
    except (ValueError, TypeError, OSError, KeyError, AttributeError, IndexError,
            RecursionError, OverflowError, sqlite3.Error, ev.OperationUncertain):
        return None
