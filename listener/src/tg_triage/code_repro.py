"""Supervise one read-only repro worker attached to the foreground process."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
from datetime import timedelta
import json
import logging
import re
import threading
import time
from uuid import uuid4

from . import code_repro_store as jobs, evidence_format
from .code_catalog import CatalogError
from .code_repro_retrieval import case_text, run_seed
from . import runtime_scenarios as scenarios
from .code_repro_turn import _reason, _record, flagged, open_trace
from .code_repro_worker_context import CaseInputError, ReproCaseTools, copy_case
from .code_sync_status import SyncStatusError, read_sync_status
from .code_tools import GitReader, ToolError, pin_targets


LOG = logging.getLogger(__name__)
_TECHNICAL = frozenset({
    "catalog_missing", "catalog_mismatch", "catalog_unavailable", "dispatcher_unavailable",
    "disabled", "evidence_too_large", "invalid_contract", "knowledge_unavailable", "knowledge_invalid",
    "router_auth", "router_failure", "router_unavailable", "safety_denied", "sha_missing",
    "source_unavailable", "technical_error", "timeout", "too_large",
})
_SHA256 = re.compile(r"[0-9a-f]{64}")
_GIT_SHA = re.compile(r"[0-9a-f]{40}")
_TURN_COUNTERS = frozenset({"model_calls", "compactions"})
# While classification has priority on the shared quota the worker re-checks this often. The supervisor's
# one-second tick wakes it too; this bound only keeps the loop live when nobody ticks.
DEFER_POLL_S = 1.0


class _Stopped(Exception):
    pass


class _Deferred(Exception):
    """The admission gate said no inside the claim transaction: roll it back, the job stays queued."""


def _check_stop(cancel):
    if cancel.is_set():
        raise _Stopped


class ReproCancellation:
    """A cooperative stop signal with one supervised I/O deadline."""

    def __init__(self):
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._deadline = None
        self._reason = None

    @property
    def stopping(self):
        with self._lock:
            return self._reason == "stop"

    @property
    def timed_out(self):
        with self._lock:
            return self._reason == "timeout"

    def is_set(self):
        return self._event.is_set()

    def wait(self, seconds=None):
        return self._event.wait(seconds)

    def stop(self):
        with self._lock:
            self._reason = "stop"
            self._event.set()

    def reset_job(self):
        with self._lock:
            if self._reason != "stop":
                self._reason = self._deadline = None
                self._event.clear()

    @contextmanager
    def watch(self, label, timeout_s):
        deadline = (time.monotonic() + timeout_s, label)
        with self._lock:
            self._deadline = deadline
        try:
            yield
        finally:
            with self._lock:
                if self._deadline is deadline:
                    self._deadline = None

    def interrupt_overdue(self):
        with self._lock:
            if self._reason is not None or self._deadline is None or self._deadline[0] > time.monotonic():
                return None
            self._reason = "timeout"
            self._event.set()
            return self._deadline[1]


class ReproWorker:
    """Only the supervisor can replace an epoch. A hung thread retains ownership."""

    def __init__(self, config, store, *, run_turn, knowledge_loader, git, git_home, on_terminal,
                 image_loader=None, ticket_loader=None, reader_factory=GitReader,
                 sync_status_reader=read_sync_status, start_gate=None, admit_gate=None,
                 evidence_policy=None):
        self.config = config
        # `start_gate() -> bool` answers whether a new case may start on the shared App Server quota
        # (classification has priority, and a rate-limit cooldown blocks both). It applies to the
        # `app_server` transport only and is asked before a job is claimed.
        self._start_gate = start_gate
        # `admit_gate() -> bool` is asked INSIDE the claim transaction, right after the job row is taken: a pure,
        # lock-free-of-I/O check (``AppServerQuota.admit_repro``). The pre-check above only avoids a useless claim;
        # this one closes the gap between "checked" and "claimed", so a classification claim that landed in
        # between defers the job (rollback) instead of losing the priority. Without it `start_gate` is asked again.
        self._admit_gate = admit_gate
        # Optional, host-owned selection by identifiers. No model-provided
        # plan, credential or path crosses this boundary.
        self._evidence_policy = evidence_policy
        self._deferred = False
        self.store = store
        self._run_turn = run_turn
        self._knowledge_loader = knowledge_loader
        self._git, self._git_home = git, git_home
        self._on_terminal = on_terminal
        self._image_loader, self._ticket_loader = image_loader, ticket_loader
        self._reader_factory, self._read_sync_status = reader_factory, sync_status_reader
        self._mutex = threading.RLock()
        self._wake = threading.Event()
        self._cancel = ReproCancellation()
        self._thread = None
        self._epoch = None
        self._started = False

    def start(self, *, recover_orphans=False):
        """Recover earlier process epochs only with the caller's exclusive ProcessLock."""
        with self._mutex:
            if self._started or self._cancel.stopping:
                return
            if recover_orphans:
                self._recover()
            self._started = True
            self.tick()

    def wake(self):
        """Wake for durable work published by foreground intake."""
        self._wake.set()

    def tick(self):
        """Check for a dead epoch and start one replacement if a job is queued."""
        with self._mutex:
            if not self._started or self._cancel.stopping:
                return
            if self._thread is not None:
                if self._thread.is_alive():
                    if self._cancel.interrupt_overdue() is not None:
                        LOG.error("code repro worker cancelled overdue I/O")
                    self._wake.set()
                    return
                self._recover(self._epoch)
                self._thread = self._epoch = None
            if not self.config.code_repro.enabled or not self._has_work():
                return
            epoch = uuid4().hex
            thread = threading.Thread(target=self._loop, args=(epoch,), daemon=True, name="code-repro")
            self._epoch, self._thread = epoch, thread
            thread.start()

    def request_stop(self):
        self._cancel.stop()
        self._wake.set()

    def close(self, timeout=20):
        self.request_stop()
        with self._mutex:
            thread = self._thread
        if thread is None:
            return True
        thread.join(max(0, timeout))
        if thread.is_alive():
            LOG.error("code repro worker still active at shutdown")
            return False
        return True

    def _has_work(self):
        with self.store._lock:
            return jobs.next_eligible_job(self.store.connection) is not None

    def _recover(self, epoch=None):
        with self.store.transaction() as connection:
            terminal = jobs.recover_orphan_jobs(connection, now=self.store.clock(), worker_epoch=epoch)
        if terminal:
            self._notify()

    def _notify(self):
        try:
            self._on_terminal()
        except Exception:
            LOG.warning("code repro sweep notification unavailable")

    def _loop(self, epoch):
        try:
            while not self._cancel.stopping and self.config.code_repro.enabled:
                self._wake.clear()
                if not self._work_once(epoch):
                    # Deferred work stays queued, so poll for the gate instead of sleeping until a wake.
                    self._wake.wait(DEFER_POLL_S if self._deferred else None)
        except BaseException:
            # The supervisor owns crash recovery; never print tracebacks or source data.
            LOG.error("code repro epoch exited unexpectedly")

    def _claim(self, epoch):
        with self.store.transaction() as connection:
            if self._cancel.is_set():
                return None, None
            job = jobs.claim_next_job(connection, worker_epoch=epoch, now=self.store.clock())
            if job is None:
                return None, None
            if not self._admitted():
                raise _Deferred  # rolls the claim back: queued, no epoch, no attempt, no time budget
            try:
                case = copy_case(connection, self.config, job, allow_images=self._image_loader is not None)
            except CaseInputError:
                case = None
            return job, case

    def _may_start(self):
        """Admission on the shared quota. Asked outside any transaction and before the claim, so a deferred
        job stays queued, is neither claimed nor failed, and none of its time budget starts."""
        gate = self._start_gate
        if gate is None or self.config.code_repro.transport != "app_server":
            return True
        try:
            return bool(gate())
        except Exception:
            LOG.warning("code repro quota gate unavailable")
            return True

    def _admitted(self):
        """The in-transaction admission (see `admit_gate`). A failing gate fails open, like the pre-check."""
        gate = self._admit_gate or self._start_gate
        if gate is None or self.config.code_repro.transport != "app_server":
            return True
        try:
            return bool(gate())
        except Exception:
            LOG.warning("code repro quota gate unavailable")
            return True

    def _work_once(self, epoch):
        self._cancel.reset_job()
        self._deferred = False
        if not self._may_start():
            self._deferred = True
            return False
        try:
            job, case = self._claim(epoch)
        except _Deferred:
            self._deferred = True
            return False
        if job is None:
            return False
        try:
            _check_stop(self._cancel)
            run = self._execute(job, case) if case is not None else self._fallback(job, "source_unavailable")
            _check_stop(self._cancel)
        except _Stopped:
            run = self._fallback(job, "timeout") if self._cancel.timed_out else None
        plan = None
        policy = self._evidence_policy
        if (policy is not None and case is not None and case.kind == "bug"
                and run is not None and run.outcome == "ok" and run.result
                and run.result.get("platform") == "webapp" and not self._cancel.stopping):
            if type(policy) is scenarios.TrialPolicy:
                plan = policy.choose(job["job_id"], epoch, case, run,
                    status_path=self.config.code_repro.sync_status, transport=self.config.code_repro.transport)
            else:
                plan = policy(job["job_id"], run.run_id)
                if plan is not None and any(m.get("target") == "fe_webapp"
                        and m.get("id") != "pos-services-catalog" for m in run.result.get("modules", ())):
                    plan = scenarios.held(job["job_id"], epoch, run, "SCOPE_MISMATCH")
        with self.store.transaction() as connection:
            if self._cancel.stopping or run is None:
                if not jobs.stop_job(connection, job["job_id"], epoch):
                    raise RuntimeError("repro stop lost job ownership")
                return False
            now = self.store.clock()
            if type(plan) is scenarios.Trial:
                try:
                    current = connection.execute(
                        "SELECT * FROM code_repro_jobs WHERE job_id=?", (job["job_id"],)
                    ).fetchone()
                    fresh = copy_case(connection, self.config, current) if current is not None else None
                except CaseInputError:
                    fresh = None
                plan = scenarios.recheck(plan, job["job_id"], epoch, run, fresh)
            if not jobs.finish_job(connection, job["job_id"], epoch, run, now=now, evidence_plan=plan):
                raise RuntimeError("repro finish lost job ownership")
            if job["kind"] == "followup" and run.outcome == "ok" and run.delta is not None and run.evidence:
                from .code_repro_board import enqueue_promote

                enqueue_promote(connection, job=job, run=run, now=now, board=self.config.code_repro.board)
        self._notify()
        return True

    def _reported_pins(self):
        settings = self.config.code_repro
        try:
            status = self._read_sync_status(settings.sync_status)
        except SyncStatusError:
            return {}
        age = self.store.clock() - status.finished_at
        if age < timedelta() or age > timedelta(hours=settings.sync_stale_after_h):
            return {}
        return {target.name: status.repos[target.github].refs[target.ref] for target in settings.repos
                if target.github in status.repos and status.repos[target.github].code == "ok"
                and target.ref in status.repos[target.github].refs}

    def _readers_and_pins(self):
        settings = self.config.code_repro
        readers, pins = {}, {}
        reported = self._reported_pins()
        for target in settings.repos:
            _check_stop(self._cancel)
            try:
                reader = self._reader_factory(target, git=self._git, home=self._git_home,
                                              timeout_s=settings.tool_call_timeout_s, cancel=self._cancel)
                pin = pin_targets({target.name: reader}, reported)[target.name]
            except ToolError as error:
                _check_stop(self._cancel)
                LOG.info("code repro target unavailable target=%s code=%s", target.name, error.code)
                continue
            readers[target.name], pins[target.name] = reader, pin
        return readers, pins

    def _execute(self, job, case):
        """Run one case inside its trace. The trace closes on every way out, a fallback included."""
        trace = open_trace(self.store, job=job, case=case)
        run = None
        try:
            run = self._execute_traced(job, case, trace)
            return run
        finally:
            outcome = run.outcome if run is not None else "cancelled" if self._cancel.is_set() else "technical_error"
            _record(trace.close, outcome, run.result if run is not None else None,
                    dict(run.counters or {}) if run is not None else {},
                    catalog_sha=run.catalog_sha if run is not None else None)

    def _execute_traced(self, job, case, trace):
        run_id = uuid4().hex
        settings = self.config.code_repro
        from .code_repro_knowledge import KnowledgeError

        try:
            bundle = self._knowledge_loader(settings, task_id=f"tg-repro-{job['job_id']}",
                                            repo=job["repo"], cancel=self._cancel.is_set)
        except (KnowledgeError, OSError, TimeoutError, CatalogError) as error:
            _check_stop(self._cancel)
            return self._fallback(job, getattr(error, "code", "knowledge_unavailable"), run_id=run_id)
        _check_stop(self._cancel)
        provenance = _knowledge_proof(bundle)
        if provenance is None:
            return self._fallback(job, "knowledge_invalid", run_id=run_id)
        readers, pins = self._readers_and_pins()
        receipts = {target: asdict(pin) for target, pin in pins.items()}
        receipts["_knowledge"] = provenance
        if not pins:
            return self._fallback(job, "sha_missing", run_id=run_id, pins=receipts,
                                  catalog_sha=_digest(bundle.catalog.sha256))
        tools = ReproCaseTools(case, readers, pins, bundle.catalog, cancel=self._cancel,
                               store=self.store, job=job, image_loader=self._image_loader,
                               ticket_loader=self._ticket_loader, timeout_s=settings.tool_call_timeout_s)
        tools.trace = trace
        text = case_text(case)
        if flagged(case.model_context(), source_text=text):
            return self._fallback(job, "safety_denied", run_id=run_id, pins=receipts,
                                  catalog_sha=_digest(bundle.catalog.sha256))
        # Both transports use the host evidence. Start before the App Server case timer.
        seed_started = self.store.clock().timestamp()
        tools.seed = run_seed(text, tools, cancel=self._cancel)
        _record(trace.seed_step, tools.seed.calls, status=tools.seed.status, started_at=seed_started,
                latency_ms=tools.seed.latency_ms)
        _check_stop(self._cancel)
        outcome = self._run_turn(case, tools, knowledge=bundle, models=settings.models,
                                 timeout_s=settings.model_call_timeout_s, stall_rounds=settings.stall_rounds,
                                 cancel=self._cancel)
        _check_stop(self._cancel)
        counters = {key: value for key, value in (outcome.counters or {}).items()
                    if key in _TURN_COUNTERS and type(value) is int and value >= 0}
        counters.update(tool_calls=tools.calls, files_read=tools.files_read, lines_read=tools.lines_read)
        digests = dict(catalog_sha=_digest(bundle.catalog.sha256), prompt_sha=_digest(outcome.prompt_sha),
                       pins=receipts, counters=counters)
        if outcome.outcome != "ok" or outcome.result is None:
            return self._fallback(job, outcome.outcome, run_id=run_id, **digests)
        try:
            raw = json.loads(json.dumps(asdict(outcome.result), ensure_ascii=False))
            result = evidence_format.validate_result(raw, tools.ledger, pins=pins, kind=case.kind,
                searched_scope=tools.searched_scope, selected_modules=tools.selected_modules)
            if not _platform_is_pinned(result.platform, pins):
                return self._fallback(job, "sha_missing", run_id=run_id, **digests)
            return self._proved_run(job, result, run_id, digests, provenance)
        except evidence_format.EvidenceTooLarge:
            return self._fallback(job, "evidence_too_large", run_id=run_id, **digests)
        except (evidence_format.EvidenceContractError, KeyError, TypeError, ToolError, UnicodeError, ValueError) as error:
            _check_stop(self._cancel)
            LOG.info("code repro validation rejected: %s", _reason(error))
            return self._fallback(job, "invalid_contract", run_id=run_id, **digests)

    def _proved_run(self, job, result, run_id, digests, provenance):
        record = asdict(result)
        delta = None
        baseline_id = None
        if job["kind"] == "create":
            block = evidence_format.render_creation_summary(record, run_id=run_id, knowledge=provenance)
        else:
            baseline_id, baseline = self._baseline(job)
            delta = evidence_format.compute_delta(baseline, result)
            block = (evidence_format.render_update_summary(record, delta, job_id=job["job_id"], knowledge=provenance)
                     if delta is not None else None)
        if block is not None and len(block.encode("utf-8")) > self.config.code_repro.evidence_max_bytes:
            raise evidence_format.EvidenceTooLarge("evidence_too_large")
        return jobs.TerminalRun(run_id, "ok", result=record, evidence=block, baseline_run_id=baseline_id,
                                delta=delta, status_target=evidence_format.status_target(result.conclusion,
                                                                                       result.confidence), **digests)

    def _baseline(self, job):
        from .published_evidence import prove_snapshot

        with self.store._lock:
            connection = self.store.connection
            row = connection.execute("""SELECT r.run_id,r.result,r.pins,j.kind,i.intent_id
                FROM code_repro_runs r
                JOIN code_repro_jobs j ON j.job_id=r.job_id AND j.worker_epoch=r.worker_epoch
                LEFT JOIN rules_creation_intents i ON i.intent_id=j.intent_id AND i.state='done'
                LEFT JOIN code_repro_comment_ops c ON c.job_id=r.job_id AND c.repo=r.repo COLLATE NOCASE
                  AND c.issue_number=r.issue_number
                WHERE r.repo=? COLLATE NOCASE AND r.issue_number=? AND r.published_at IS NOT NULL
                  AND r.outcome='ok' AND r.result IS NOT NULL AND j.status='done'
                  AND ((j.kind='create' AND i.intent_id IS NOT NULL) OR (c.status='done' AND c.comment_id>0))
                ORDER BY r.published_at DESC,r.rowid DESC LIMIT 1""",
                (job["repo"], job["issue_number"])).fetchone()
            if row is None:
                return None, None
            try:
                record = json.loads(row['result'])
                result = evidence_format.ReproResult(**record)
                if row['kind'] == 'create':
                    roots = connection.execute("""SELECT f.* FROM followup_roots f JOIN rules_creation_intents i
                        ON i.source_chat_id=f.chat_id AND i.anchor_message_id=f.source_message_id
                        AND i.case_key=f.case_key AND i.group_key=f.group_key
                        WHERE i.intent_id=? AND f.issue_number=? LIMIT 2""",
                        (row['intent_id'], job['issue_number'])).fetchall()
                    if len(roots) > 1:
                        raise ValueError('ambiguous_baseline')
                    proof = None
                    if roots:
                        snapshot = json.loads(roots[0]['context_state']).get('managed_snapshot', {})
                        proof = prove_snapshot(connection, roots[0], snapshot)
                    if proof is not None and proof.evidence_run_id != row['run_id']:
                        raise ValueError('wrong_baseline')
                    pins = json.loads(row['pins'] or '{}')
                    block = proof.evidence_block if proof is not None else None
                    summary = evidence_format.render_creation_summary(record, run_id=row['run_id'],
                                                                      knowledge=pins.get('_knowledge'))
                    if block != summary:
                        result = evidence_format.published_create_projection(result, pins, block)
                return row['run_id'], result
            except (AttributeError, KeyError, TypeError, ValueError):
                raise evidence_format.EvidenceContractError('invalid_baseline') from None

    def _fallback(self, job, reason, *, run_id=None, **metadata):
        run_id = run_id or uuid4().hex
        outcome = reason if isinstance(reason, str) and reason in _TECHNICAL else "technical_error"
        block = None
        if job["kind"] == "create":
            provenance = metadata.get("pins", {}).get("_knowledge")
            block = evidence_format.render_creation_summary(None, run_id=run_id, knowledge=provenance)
            if len(block.encode("utf-8")) > self.config.code_repro.evidence_max_bytes:
                block = None
        return jobs.TerminalRun(run_id, outcome, evidence=block, status_target="Define", **metadata)


def _digest(value):
    return value if isinstance(value, str) and _SHA256.fullmatch(value) else None


def _knowledge_proof(bundle):
    sha, reference, mode = bundle.sha, bundle.catalog_repo_sha, bundle.mode
    if (not isinstance(sha, str) or not _GIT_SHA.fullmatch(sha) or not isinstance(reference, str)
            or not _GIT_SHA.fullmatch(reference) or mode not in ("mcp", "pack")):
        return None
    return {"sha": sha, "mode": mode, "catalog_repo_sha": reference}


def _platform_is_pinned(platform, pins):
    required = {"be": {"be"}, "app": {"fe_app"}, "webapp": {"fe_webapp"}, "both": {"fe_app", "fe_webapp"}}
    return required[platform] <= pins.keys()
