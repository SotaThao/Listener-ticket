"""Root-only credential job server. No Telegram client or listener database."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import math
import os
from pathlib import Path
import signal
import socket
import sqlite3
import stat
import sys
import threading
import time
from uuid import uuid4

from .codex_auth import DEFAULT_STATE, CodexAuth, CodexState
from . import codex_accounts, microbig_models
from .codex_app_relay import EFFORT_VALUES
from .codex_model import CLEAR_BACKUP, CODEX_MODEL_NAME, MODEL_CHECK_FAILURES, effective_model, format_route, is_model, is_vendor, parse_route
from .codex_model_smoke import locked_profile_revision, run_child as run_model_child, verify_model
from .config import ConfigError, load_secrets_setup, secret_model_status
from .secret_ipc import (ADMIN_GROUP, DEFAULT_SOCKET, MAX_CODEX_FRAME, Peer, RemoteError, VERSION, WRITE_NAMES,
                         PROFILE_ACTIONS, PROFILE_RESULTS, WRITE_OPS, decode_request, harden_process, read_cgroup, read_frame,
                         send_frame, valid_id, validate_args)
from . import main_project, main_rotation, secret_rotation as rotation
from . import workflow_model_smoke as workflow_smoke
from . import workflow_models as workflows
from .secret_verify import isolated_verify
from .secrets_store import (AuditMigrationError, CODEX_NAME, DEFAULT_ENV_FILE, SecretError, SecretsStore,
                            WriterBusy, model_scope, service_environment, sudo_actor)

STATE = DEFAULT_STATE  # /var/lib/tg-triage-secretd
_NO_PREVIOUS = {"available": False, "updated_at": None, "ref": None}
_NO_CODEX = {"configured": False, "account": None, "plan": None, "verified_at": None,
             "previous_available": False}
_JOB_TTL = 7 * 86400
_QUOTA_WINDOW = 3600
_QUOTA_LIMIT = 10
_CONNECTIONS = 8
# The board of the Codex model knows fewer reasons than the probe of a connected provider.
_VENDOR_CHECKS = {"contract_mismatch": "invalid_reply", "tool_round_failed": "invalid_reply",
                  "connection_unavailable": "network"}
_RECOVERY_CODES = ("rollback_failed", "recovery_required")
LOG = logging.getLogger(__name__)


def _timestamp(value):
    return None if value is None else datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds")


def _check_job_file(info):
    if not stat.S_ISREG(info.st_mode) or (
            sys.platform == "linux" and (info.st_uid != os.geteuid() or info.st_mode & 0o077)):
        raise OSError("invalid credential job database")


class Jobs:
    def __init__(self, directory, *, clock=time.time):
        self.path = directory / "jobs.sqlite3"
        self.clock = clock
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0), 0o600)
        try:
            _check_job_file(os.fstat(fd))
        finally:
            os.close(fd)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL").fetchone()
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL,
                    intent TEXT NOT NULL, started REAL NOT NULL, finished REAL,
                    phase TEXT NOT NULL DEFAULT 'queued', stored INTEGER NOT NULL DEFAULT 0,
                    checked TEXT, may_have_changed INTEGER NOT NULL DEFAULT 0,
                    restored INTEGER NOT NULL DEFAULT 0,
                    result_code TEXT, result_pid INTEGER, recovery INTEGER NOT NULL DEFAULT 0,
                    audit_dev TEXT NOT NULL, audit_inode TEXT NOT NULL, audit_offset INTEGER NOT NULL,
                    model TEXT, effort TEXT
                );
                CREATE INDEX IF NOT EXISTS jobs_admission ON jobs(started);
                CREATE TABLE IF NOT EXISTS price_audit (
                    seq INTEGER PRIMARY KEY, started REAL NOT NULL, event BLOB NOT NULL, revision TEXT NOT NULL
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            columns = {column["name"] for column in db.execute("PRAGMA table_info(jobs)")}
            for field in ("model", "effort"):
                if field not in columns:
                    db.execute(f"ALTER TABLE jobs ADD COLUMN {field} TEXT")
            db.commit()

    def connect(self):
        db = sqlite3.connect(self.path, timeout=0.25, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous=FULL")
            return closing(db)
        except BaseException:
            db.close()
            raise

    def row(self, job_id):
        with self.connect() as db:
            return db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()

    def unfinished(self):
        with self.connect() as db:
            return db.execute("SELECT * FROM jobs WHERE phase != 'done' ORDER BY started LIMIT 1").fetchone()

    def latched(self):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM jobs WHERE recovery=1 LIMIT 1").fetchone() is not None

    @staticmethod
    def recovery_entries(directory):
        path = directory / "jobs.sqlite3"
        try:
            _check_job_file(path.stat(follow_symlinks=False))
        except FileNotFoundError:
            return []
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.25)) as db:
            db.execute("PRAGMA query_only=ON")
            rows = db.execute("""
                SELECT id, finished, name, result_code FROM jobs WHERE recovery=1 ORDER BY started, id
            """).fetchall()
        entries = []
        for job_id, finished, name, code in rows:
            if not valid_id(job_id) or name not in WRITE_NAMES or code not in _RECOVERY_CODES or finished is None:
                raise OSError("invalid recovery job metadata")
            try:
                stamp = _timestamp(finished)
            except (TypeError, ValueError, OverflowError):
                raise OSError("invalid recovery job metadata") from None
            entries.append((job_id, stamp, name, code))
        return entries

    def expired(self, row):
        return row["finished"] is not None and (
            not row["intent"] or self.clock() - row["finished"] >= _JOB_TTL)

    @staticmethod
    def admission_time(db, wall):
        starts = "(SELECT started FROM jobs UNION ALL SELECT started FROM price_audit)"
        newest = db.execute(f"SELECT max(started) FROM {starts}").fetchone()[0]
        now = wall if newest is None else max(wall, newest)
        count, oldest = db.execute(f"SELECT count(*), min(started) FROM {starts} WHERE started>?",
                                  (now - _QUOTA_WINDOW,)).fetchone()
        if count >= _QUOTA_LIMIT:
            raise RemoteError("rate_limited", min(_QUOTA_WINDOW, max(1, math.ceil(oldest + _QUOTA_WINDOW - wall))))
        return now

    def admit(self, job_id, name, action, actor, intent, fd, checked, *, model=None, effort=None):
        if name == CODEX_MODEL_NAME:
            if not is_model(model):
                raise ValueError("invalid public job model")
            if effort is not None and (not isinstance(effort, str) or effort not in EFFORT_VALUES):
                raise ValueError("invalid public job effort")
        else:
            model, effort = None, None
        info = os.fstat(fd)
        wall = self.clock()
        # The store writer serializes admission with CLI and deploy. SQLite
        # commits its receipt before we acknowledge the socket request.
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self.admission_time(db, wall)
            db.execute("""
                UPDATE jobs SET intent='', name='', action='', actor='', checked=NULL, result_pid=NULL,
                                model=NULL, effort=NULL
                WHERE finished<=? AND recovery=0 AND intent!=''
            """, (wall - _JOB_TTL,))
            db.execute("""
                INSERT INTO jobs (id, name, action, actor, intent, started, checked,
                                  audit_dev, audit_inode, audit_offset, model, effort)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (job_id, name, action, actor, intent, now, checked,
                  str(info.st_dev), str(info.st_ino), info.st_size, model, effort))
            db.commit()

    def progress(self, job_id, phase, *, stored=None, check=None, may_have_changed=False, restored=False, result=None):
        with self.connect() as db:
            if result is not None:
                db.execute("UPDATE jobs SET result_code=?,result_pid=?,checked=?,stored=? WHERE id=?",
                           (result.code, result.pid, result.check, int(result.stored), job_id))
                return
            db.execute("""
                UPDATE jobs SET phase=?, stored=coalesce(?,stored), checked=coalesce(?,checked),
                               may_have_changed=CASE WHEN ? THEN 1 ELSE may_have_changed END,
                               restored=CASE WHEN ? THEN 1 ELSE restored END
                WHERE id=?
            """, (phase, stored, check, may_have_changed, restored, job_id))

    def finish(self, job_id, outcome):
        result = outcome
        if outcome.audit_failed:
            result = rotation.Outcome("recovery_required", check=outcome.check)
        with self.connect() as db:
            db.execute("""
                UPDATE jobs SET finished=max(started,?),phase='done',stored=?,checked=?,result_code=?,result_pid=?,recovery=?
                WHERE id=?
            """, (self.clock(), int(result.stored), result.check, result.code, result.pid,
                  int(result.code in _RECOVERY_CODES), job_id))

    def acknowledge(self, job_id):
        with self.connect() as db:
            return db.execute("UPDATE jobs SET recovery=0 WHERE id=? AND recovery=1", (job_id,)).rowcount == 1

    @staticmethod
    def public(row):
        phase = row["phase"]
        result = None
        if phase == "done":
            result = rotation.Outcome(row["result_code"], pid=row["result_pid"]).result()
        check = row["checked"]
        job = {"id": row["id"], "name": row["name"], "action": row["action"], "actor": row["actor"],
               "phase": phase, "stored": bool(row["stored"]), "check": check,
               "started_at": _timestamp(row["started"]), "finished_at": _timestamp(row["finished"]),
               "result": result}
        if row["name"] == CODEX_NAME and row["intent"]:
            operation = json.loads(row["intent"]).get("operation")
            if operation in PROFILE_ACTIONS:
                job["operation"] = operation
        if row["name"] in workflows.WORKFLOWS and check and ":" in check:
            slot, connection, verdict = check.split(":", 2)
            if slot in workflows.SLOTS and connection in workflows.PROVIDERS and verdict in workflows.PROBE_FAILURES:
                job.update(check=verdict, failed_probe={"slot": slot, "connection": connection})
        if row["name"] == CODEX_MODEL_NAME and check and check.startswith("fallback:"):
            verdict = check.removeprefix("fallback:")
            if verdict in MODEL_CHECK_FAILURES:
                job.update(check=verdict, failed_slot="fallback")
        return job


def _no_peer():
    pass


class SecretDaemon:
    def __init__(self, store, jobs, setup, check_config, *, verify=isolated_verify,
                 unit_run=None, restart=rotation.restart_unit, reconcile=None, codex=None,
                 model_runner=run_model_child, accounts=None):
        self.store = store
        self.codex = codex
        self.accounts = accounts
        self.approval = None
        self.model_runner = model_runner
        self.jobs = jobs
        self.setup = setup
        self.check_config = check_config
        self.verify = verify
        self.unit_run = unit_run
        self.restart = restart
        self.reconcile = reconcile
        self.stop = threading.Event()
        self.admission = threading.Lock()
        self.worker = None
        self.audit_warning = None

    def _setup(self):
        config, env = self.setup()
        if config.secrets != self.store.paths:
            raise RemoteError("write_not_ready")
        return config, env

    def _previous_info(self, name):
        if name == CODEX_NAME:
            # The previous account is a file in CODEX_HOME that root cannot see; secretd's own
            # metadata says whether there is one and gives its opaque ref.
            if self.codex is None:
                raise RemoteError("write_not_ready")
            return self.codex.previous_info()
        return self.store.previous_info(name)

    def _previous(self):
        answer = {}
        for name in sorted(WRITE_NAMES):
            try:
                answer[name] = self._previous_info(name)
            except (SecretError, OSError, RemoteError):
                answer[name] = dict(_NO_PREVIOUS)
        return answer

    def _status(self):
        reason = self.store.audit_write_block_reason()
        workflow_models = {}
        try:
            config, _ = self._setup()
            model = secret_model_status(config.model)
            codex_model = self._codex_model_status(config.code_repro)
            for workflow in workflows.WORKFLOWS:
                try:
                    workflow_models[workflow] = workflow_smoke.status(workflow, config, self.store)
                except (SecretError, OSError):
                    workflow_models[workflow] = None
            ready = not self.stop.is_set() and not self.jobs.latched() and reason is None
        except (ConfigError, SecretError, OSError, RemoteError):
            model, codex_model, ready = None, None, False
        active = self.jobs.unfinished()
        previous = self._previous()
        codex = self.codex.status() if self.codex is not None else dict(_NO_CODEX)
        profiles = {}
        if self.accounts:
            try:
                data = self.accounts.list()
                profiles["codex_accounts"] = data
                if data["managed"]:
                    codex = codex_accounts.summary(data)
                    previous[CODEX_NAME] = dict(_NO_PREVIOUS)
            except RemoteError:
                # Don't let an unavailable Codex installation break management of other keys.
                profiles["codex_accounts"] = None
                codex = dict(_NO_CODEX)
                previous[CODEX_NAME] = dict(_NO_PREVIOUS)
        return {"bot": rotation.bot_status(self.unit_run, timeout=rotation.IPC_SHOW_TIMEOUT),
                "model": model, "previous": previous, "codex": codex, **profiles,
                "codex_model": codex_model, "workflow_models": workflow_models,
                "write_ready": ready, "write_block_reason": reason,
                "active_job": None if active is None else self.jobs.public(active)}

    def _codex_model_status(self, repro):
        app = repro.app_server
        current = effective_model(app, self.store)
        try:
            previous, previous_effort, previous_custom, previous_fallback, prev_fallback_effort = self.store.previous_route()
        except SecretError:
            previous, previous_effort, previous_custom = None, None, False
            previous_fallback, prev_fallback_effort = None, None
        return {"transport": repro.transport, "default": app.model,
                "default_effort": app.effort, "efforts": list(app.efforts),
                "allowed": list(app.models), "selected": current.selected, "selected_effort": current.selected_effort,
                "selected_state": current.state, "effective": current.model,
                "effective_effort": current.effort,
                "updated_at": self.store.model_updated_at() if current.state != "none" else None,
                "previous": previous, "previous_effort": previous_effort,
                "custom_supported": True, "selected_custom": current.selected_custom,
                "previous_custom": previous_custom, "fallback_model": current.backup,
                "fallback_effort": current.backup_effort, "previous_fallback_model": previous_fallback,
                "previous_fallback_effort": prev_fallback_effort}

    def _lookup(self, job_id, *, intent=None):
        row = self.jobs.row(job_id)
        if row is None:
            return None
        if self.jobs.expired(row):
            raise RemoteError("job_expired")
        if intent is not None and row["intent"] != intent:
            raise RemoteError("idempotency_conflict")
        return {"job": self.jobs.public(row)}

    def _guard(self, action, args, config, *, choice=None, custom=False, backup=None, backup_effort=None,
               before_restart=False, admission=False):
        name = args["name"]
        if name == CODEX_NAME and self.codex is None:
            raise RemoteError("write_not_ready")
        if name == CODEX_NAME and self.accounts:
            data = self.accounts.list()
            if "operation" in args:
                codex_accounts.guard(data, args["operation"], args["alias"], args["ref"])
            elif data["managed"]:
                raise RemoteError("accounts_changed")
        if not before_restart:
            if action == "set" and name == "model-key.json":
                if args["model_ref"] != secret_model_status(config.model)["ref"]:
                    raise RemoteError("model_changed")
            if name in workflows.WORKFLOWS and action in ("set", "check"):
                if args["model_ref"] != workflow_smoke.status(name, config, self.store)["ref"]:
                    raise RemoteError("model_changed")
            if action == "rollback" and name != main_project.NAME:
                try:
                    previous = self._previous_info(name)
                except (SecretError, OSError):
                    if name == CODEX_MODEL_NAME or name in workflows.WORKFLOWS:
                        raise RemoteError("previous_invalid") from None
                    raise
                if not previous["available"]:
                    raise RemoteError("no_previous")
                if previous["ref"] != args["prev_ref"]:
                    raise RemoteError("previous_changed")
                if name in workflows.WORKFLOWS:
                    try:
                        pair = self.store.workflow_pair(name, previous=True)
                    except SecretError:
                        raise RemoteError("previous_invalid") from None
                    # First save can preserve an empty operational baseline. A previous
                    # configured choice still has to be supported by today's settings.
                    if name != workflows.LIMITS and pair["primary"] is None and pair != workflow_smoke.baseline(name, config, self.store):
                        raise RemoteError("previous_invalid")
                    if any(item and workflow_smoke.unavailable(name, item, config) for item in pair.values()):
                        raise RemoteError("previous_invalid")
            if name == CODEX_MODEL_NAME:
                repro = config.code_repro
                if repro.transport != "app_server":
                    raise RemoteError("model_changed")
                if action == "rollback":
                    try:
                        model, effort, custom, backup, backup_effort = self.store.previous_route()
                        choice = (model, effort)
                    except SecretError:
                        raise RemoteError("previous_invalid") from None
                model, effort = choice
                offered = microbig_models.catalog()[0]
                if (not custom and not is_vendor(model) and model not in repro.app_server.models
                        or any(level not in offered.get(name, ()) if is_vendor(name)
                               else level is not None and level not in repro.app_server.efforts
                               for name, level in ((model, effort), (backup, backup_effort)))):
                    raise RemoteError("previous_invalid" if action == "rollback" else "model_changed")
                return choice
        if args["restart"]:
            budget = rotation.IPC_SHOW_TIMEOUT if admission else rotation.SHOW_TIMEOUT
            current = rotation.bot_status(self.unit_run, timeout=budget)
            if current["state"] != "running" or current["instance"] != args["bot_ref"]:
                raise RemoteError("bot_state_changed")
            return current["instance"]
        return None

    def handle(self, action, args, *, peer_check=_no_peer):
        validate_args(action, args)
        if action == "main_project":
            op = "rollback" if args["kind"] == "rollback" else "set"
            return self._admit(op, dict(args, name=main_project.NAME, verify=True, restart=True), peer_check)
        if action == "password":
            return self._password(args, peer_check)
        if action in ("prices", "price_models", "price_change"):
            from .price_store import handle
            return handle(self, action, args, peer_check)
        if action == "status":
            return self._status()
        if action in ("device", "cancel"):
            approval = self.approval
            if not approval or approval.owner != (args["id"], args["actor"]):
                raise RemoteError("job_not_found")
            if action == "cancel":
                approval.cancel()
            return approval.challenge()
        if action == "profile":
            return self.profile(args, peer_check)
        if action == "history":
            try:
                from .price_store import history
                return {"entries": history(self.jobs, self.store.history())}
            except OSError:
                raise RemoteError("history_unavailable") from None
        if action == "job_status":
            found = self._lookup(args["id"])
            if found is None:
                raise RemoteError("job_not_found")
            return found
        return self._admit(action, args, peer_check)

    def _password(self, args, peer_check):
        """Only self-service rotation, never generic set/rollback. Check the old secret under the writer lock."""
        from .admin import _parse_password_hash, _scrypt
        from .admin_people import OWNER
        from .secrets_store import format_value

        name = "admin-password"
        if self.stop.is_set() or self.jobs.latched():
            raise RemoteError("write_not_ready")
        try:
            self._setup()
            with self.store.writer(blocking=False) as fd:
                current = self.store.read(name)
                salt, n, r, p, digest = _parse_password_hash(current.encode())
                if not hmac.compare_digest(_scrypt(args["old"].encode(), salt, n, r, p), digest):
                    raise RemoteError("previous_changed")
                value = format_value(name, args["new"], None)
                peer_check()
                snapshot = self.store.set(name, value, actor=OWNER, source="ui")
                try:
                    self.store.audit(fd, action="set", name=name, actor=OWNER, source="ui",
                                     restart_result="saved_next_start")
                except (OSError, SecretError):
                    self.store.restore(name, snapshot)
                    raise
        except WriterBusy:
            raise RemoteError("busy") from None
        except (OSError, SecretError, ConfigError):
            raise RemoteError("write_not_ready") from None
        return {"changed": True}

    def profile(self, args, peer_check=_no_peer):
        if not self.accounts:
            raise RemoteError("write_not_ready")
        return self._admit("set", dict(args, restart=False, verify=True), peer_check)

    def _admit(self, action, args, peer_check):
        # Neither key nor actor is part of an idempotency fingerprint. An old ID
        # refers to the original operation and original actor, never to a new key.
        params = {key: val for key, val in args.items() if key not in ("value", "actor", "id")}
        identity = {"action": action, **params}
        name = args["name"]
        pair = None
        if name in workflows.WORKFLOWS and action in ("set", "check"):
            pair = workflows.pair(args["value"], name=name)
            digest = hashlib.sha256(workflows.encode(pair).encode("ascii")).hexdigest()
            identity["pair_digest"] = digest
        elif action == "check":
            value = args["value"]
            suffix = CLEAR_BACKUP if value.endswith(CLEAR_BACKUP) else ""
            identity["value"] = format_route(*parse_route(value, allow_clear=True)) + suffix
        intent = json.dumps(identity, sort_keys=True, separators=(",", ":"))
        key = args["id"]
        found = self._lookup(key, intent=intent)
        if found is not None:
            return found
        if not self.admission.acquire(blocking=False):
            raise RemoteError("busy", 2)
        try:
            with ExitStack() as stack:
                if self.worker is not None and self.worker.is_alive():
                    raise RemoteError("busy", 2)
                # A smoke-only refusal never opens the store writer or spends an admission.
                # codex-auth (set or rollback) also refuses: its child needs the live session gate
                # exclusively, so the common case is answered before any job exists.
                app_smoke = (name == CODEX_MODEL_NAME and action in ("set", "check")
                             or name == workflows.ASSISTANT and action == "rollback"
                             or pair is not None and any(choice and choice["connection"] == "app_server"
                                                         for choice in pair.values()))
                needs_gate = name == CODEX_NAME and params.get("operation") not in ("add", "login")
                if (app_smoke or needs_gate) and rotation.codex_app_smoke_blocked(self.unit_run):
                    raise RemoteError("code_repro_busy")
                try:
                    fd = stack.enter_context(self.store.writer(blocking=False))
                except WriterBusy:
                    raise RemoteError("busy", 2) from None
                except AuditMigrationError as error:
                    raise RemoteError(error.code) from None
                if self.stop.is_set() or self.jobs.latched() or self.jobs.unfinished() is not None:
                    raise RemoteError("write_not_ready")
                found = self._lookup(key, intent=intent)
                if found is not None:
                    return found
                config, env = self._setup()
                value = args.get("value")
                is_model = args["name"] == CODEX_MODEL_NAME
                selection = parse_route(value, allow_clear=True) if is_model and action in ("set", "check") else None
                if selection is not None and selection[3] is None and not value.endswith(CLEAR_BACKUP):
                    # A tab loaded before the picker upgrade never displayed a backup.
                    # It cannot silently remove one saved by another tab.
                    try:
                        active = self.store.read(CODEX_MODEL_NAME, required=False)
                    except SecretError:
                        active = None  # Allow repair of an unreadable or invalid selection.
                    if active is not None and parse_route(active)[3] is not None:
                        raise RemoteError("model_changed")
                guarded = self._guard(action, params, config, choice=selection[:2] if selection else None,
                                      custom=bool(selection and selection[2]),
                                      backup=selection[3] if selection else None,
                                      backup_effort=selection[4] if selection else None, admission=True)
                if name == main_project.NAME:
                    value = main_rotation.take(config, params)
                model, effort = guarded if is_model else (None, None)
                if selection is not None:
                    value = format_route(*selection)
                peer_check()
                if self.stop.is_set():
                    raise RemoteError("write_not_ready")
                # codex-auth is always verified: the child cannot install an unverified account.
                self.jobs.admit(key, args["name"], action, args["actor"], intent, fd,
                                ("pending" if args["verify"] or args["name"] == CODEX_NAME else "skipped")
                                if action in ("set", "check") else None, model=model, effort=effort)
                ack = self._lookup(key)
                if "operation" in params:
                    self.approval = codex_accounts.Approval(key, args["actor"])
                lock = stack.pop_all()
                worker = threading.Thread(target=self._run, name="secretd-writer", args=(
                    lock, fd, key, action, params, args["actor"], value, config, env, model, effort,
                ))
                try:
                    worker.start()
                except BaseException:
                    self.approval = None
                    lock.close()
                    raise
                self.worker = worker
                return ack
        finally:
            self.admission.release()

    def _run(self, lock, fd, key, action, params, actor, value, config, env, model, effort):
        name = params["name"]
        selected_model = name == CODEX_MODEL_NAME and action in ("set", "check")
        _, _, custom, backup, backup_effort = parse_route(value) if selected_model else (None, None, False, None, None)
        inherits_effort = selected_model and effort is None
        smoke_effort = config.code_repro.app_server.effort if inherits_effort else effort
        with lock:
            def progress(phase, **kwargs):
                try:
                    self.jobs.progress(key, phase, **kwargs)
                except sqlite3.Error:
                    if kwargs.get("may_have_changed"):
                        raise OSError("cannot persist the credential write boundary") from None
                    LOG.warning("Secret job progress unavailable")

            def try_model(chosen, level):
                if is_vendor(chosen):
                    found = workflow_smoke.vendor_tool_probe(chosen, level)
                    return _VENDOR_CHECKS.get(found, found)
                return verify_model(chosen, level, self.model_runner)

            def in_use():
                """What Code Repro runs with now, or nothing when that cannot be read."""
                app = config.code_repro.app_server
                try:
                    saved = self.store.read(CODEX_MODEL_NAME, required=False)
                    route = (app.model, None, False, None, None) if saved is None else parse_route(saved)
                except (SecretError, ValueError):
                    return None, None
                return (route[0], route[1] or app.effort, route[2]), route[3:]

            def verify_models():
                chosen, second = (model, smoke_effort, custom), (backup, backup_effort)
                old, old_second = in_use()
                # Only what is new costs a trial. When nothing is, the Owner asks about both.
                everything = (chosen, second) == (old, old_second)
                check = try_model(model, smoke_effort) if everything or chosen != old else None
                if check is None and backup is not None and (everything or second != old_second):
                    check = try_model(backup, backup_effort)
                    if check is not None:
                        return f"fallback:{check}"
                return check

            def candidate(update):
                nonlocal value

                def probe(secret_name, raw):
                    update("verifying")
                    if secret_name == CODEX_MODEL_NAME:
                        check = verify_models()
                        if check is not None:
                            raise rotation.VerifyFailed(check)
                        return "verified"
                    return self.verify(secret_name, raw, config)

                try:
                    return rotation.prepare(name, value, model_scope(config.model),
                                            params["expires_at"], verify=probe if params["verify"] else None)
                finally:
                    value = None

            def guard(**options):
                current = config
                if name == CODEX_MODEL_NAME:
                    # An operator can edit the config during the remote smoke.
                    try:
                        current, _ = self._setup()
                    except (ConfigError, OSError, RemoteError, SecretError):
                        raise RemoteError("model_changed") from None
                    if inherits_effort and current.code_repro.app_server.effort != smoke_effort:
                        raise RemoteError("model_changed")
                return self._guard(action, params, current, choice=(model, effort), custom=custom,
                                   backup=backup, backup_effort=backup_effort, **options)

            try:
                if name == main_project.NAME:
                    result = main_rotation.run(self, fd, key, action, actor, value, config, env, guard, progress)
                elif name in workflows.WORKFLOWS:
                    result = self._run_workflow(fd, key, action, params, actor, value, config, progress)
                elif action == "check":
                    progress("verifying")
                    check = verify_models()
                    if check is None:
                        try:
                            guard()
                        except RemoteError as error:
                            result = rotation.Outcome(error.code)
                        else:
                            result = rotation.Outcome("model_verified", check="verified")
                    else:
                        result = rotation.Outcome("verify_failed", check=check)
                elif name == CODEX_NAME and "operation" in params:
                    try:
                        result = rotation.rotate_codex(
                            self.store, fd, self.codex, action=action, actor=actor, progress=progress,
                            event_id=key, operation=params["operation"],
                            profile=lambda: self.accounts.change(params, self.approval, progress))
                    finally:
                        self.approval = None
                elif name == CODEX_NAME:
                    pasted, value = value, None
                    result = rotation.rotate_codex(self.store, fd, self.codex, action=action, actor=actor,
                                                   value=pasted, progress=progress, event_id=key)
                    del pasted
                else:
                    result = rotation.rotate(
                        self.store, fd, action=action, name=name, actor=actor, source="ui",
                        restart=params["restart"], validate=lambda: self.check_config(env),
                        run_restart=self.restart, check_guard=guard,
                        make_candidate=candidate, progress=progress, event_id=key, model=model, effort=effort,
                    )
                self.jobs.finish(key, result)
            except (Exception, KeyboardInterrupt):
                LOG.warning("Secret job reconciliation needed")
                try:
                    self._recover(fd)
                except (OSError, SecretError, sqlite3.Error):
                    LOG.warning("Secret job still awaiting reconciliation")

    def _untried(self, name, pair, selections, config):
        """Only what is new costs a trial. When nothing is, the Owner asks about all of it."""
        try:
            saved = self.store.workflow_pair(name)
        except SecretError as error:
            if error.kind != "missing":
                return selections
            saved = workflow_smoke.baseline(name, config, self.store)
        if pair == saved:
            return selections
        if name == workflows.ASSISTANT:
            # A primary that was saved before it could be used has never answered.
            saved = dict(saved, primary=self.store.active_assistant_choice())
        return [(slot, choice) for slot, choice in selections if choice != saved[slot]]

    def _run_workflow(self, fd, key, action, params, actor, value, config, progress):
        name = params["name"]
        assistant_write = name in workflows.LIVE and action != "check"
        journal = self.store.assistant_journal(name) if assistant_write else None
        pair = workflows.pair(value, name=name) if action in ("set", "check") else {}
        if name == workflows.LIMITS and action == "rollback":
            pair = self.store.workflow_pair(name, previous=True)
        selections = [(slot, choice) for slot, choice in pair.items() if choice is not None]
        if name == workflows.LIMITS:
            effective = pair
            allowed = workflows.limit_options(config)
            for slot, choice in selections:
                if choice["connection"] not in allowed[slot]:
                    return rotation.Outcome("verify_failed", check=f"{slot}:{choice['connection']}:connection_unavailable")
        elif assistant_write:
            if action == "rollback":
                pair = self.store.workflow_pair(name, previous=True)
                effective = self.store.previous_assistant_choice()
                selections = [("primary", effective)] if effective is not None else []
                if pair["fallback"] and pair["fallback"]["connection"] == workflows.VENDOR:
                    selections.append(("fallback", pair["fallback"]))  # it may have been removed since
            elif pair["primary"]["connection"] in workflows.ANSWERS_CHAT:
                effective = pair["primary"]
            else:
                effective = self.store.active_assistant_choice()
        selections = self._untried(name, pair, selections, config)
        if name == workflows.LIMITS:
            # The same model in both slots is one provider, credential and adapter: one check.
            selections = [row for index, row in enumerate(selections) if row[1] not in [choice for _, choice in selections[:index]]]

        def profiles(settings):
            return [workflow_smoke.profile(name, choice, settings, self.store) for _, choice in selections]

        original_profiles = profiles(config)
        app_revisions = set()
        previous = workflows.encode(workflow_smoke.baseline(name, config, self.store)).encode("ascii") + b"\n"

        def probe():
            progress("verifying")
            for slot, choice in selections:
                if choice["connection"] == workflows.VENDOR and name == workflows.ASSISTANT:
                    # GĐ2 works with tools, so this is what its model has to show. The primary also reads messages.
                    check, revision = workflow_smoke.vendor_tool_probe(choice["model"], choice["effort"]), None
                    if check is None and slot == "primary":
                        check = workflow_smoke.vendor_probe(choice, config, pictures=config.model.cloud_image_consent)
                elif choice["connection"] == workflows.VENDOR:
                    check, revision = workflow_smoke.vendor_probe(choice, config, pictures=pair["fallback"] == choice), None
                else:
                    check, revision = workflow_smoke.probe(name, choice, config, self.store)
                if check is not None:
                    return f"{slot}:{choice['connection']}:{check}"
                if revision is not None:
                    app_revisions.add(revision)
            return None

        def guard():
            try:
                current, _ = self._setup()
                if original_profiles != profiles(current):
                    raise RemoteError("model_changed")
                self._guard(action, params, current)
            except (ConfigError, OSError, SecretError):
                raise RemoteError("model_changed") from None

        activation = ExitStack()

        @contextmanager
        def write_gate():
            if not app_revisions:
                yield
                return
            # Probes take the same gate in the relay. Acquire only after they exit,
            # and keep the lease through both replacements, including their error recovery.
            with ExitStack() as stack:
                gate = activation if name == workflows.ASSISTANT else stack
                revision = gate.enter_context(locked_profile_revision())
                if app_revisions != {revision}:
                    raise RemoteError("model_changed")
                yield

        if action == "check":
            check = probe()
            if check is not None:
                return rotation.Outcome("verify_failed", check=check)
            try:
                with activation, write_gate():
                    guard()
            except RemoteError as error:
                return rotation.Outcome(error.code)
            return rotation.Outcome("model_verified", check="verified")

        def candidate(_update):
            def verify(_name, _raw):
                check = probe()
                if check is not None:
                    raise rotation.VerifyFailed(check)
                return "verified"
            return rotation.prepare(name, value, None, None, verify=verify)

        rollback_failure = probe() if assistant_write and action == "rollback" and selections else None

        def prepare_write():
            if rollback_failure is not None:
                raise rotation.VerifyFailed(rollback_failure)
            guard()
            if assistant_write:
                journal.prepare_assistant_choice(key, pair, effective)

        with activation:
            result = rotation.rotate(self.store, fd, action=action, name=name, actor=actor, source="ui",
                                     check_guard=prepare_write, make_candidate=candidate, progress=progress,
                                     event_id=key, initial_previous=previous, write_gate=write_gate)
            if assistant_write and result.code not in ("recovery_required", "rollback_failed"):
                journal.finish_assistant_choice(key, committed=result.stored)
            return result

    def _recover(self, fd):
        job = self.jobs.unfinished()
        if job is None:
            return
        key = job["id"]
        if job["action"] == "check":
            self.jobs.finish(key, rotation.Outcome("interrupted_no_change"))
            return
        position = int(job["audit_dev"]), int(job["audit_inode"]), job["audit_offset"]
        try:
            entry = self.store.audit_at(key, position)
        except OSError:
            self.jobs.finish(key, rotation.Outcome("recovery_required"))
            return
        if job["name"] == main_project.NAME and not entry:
            main_rotation.recover(self, fd, job)
            return
        if entry:
            os.fsync(fd)
            code = entry["result"]
            if job["name"] == main_project.NAME and code == "ok_restarted":
                main_rotation.activate(self, key)
            if job["name"] in workflows.LIVE and code not in ("recovery_required", "rollback_failed"):
                self.store.assistant_journal(job["name"]).finish_assistant_choice(key, committed=code == "model_staged")
            pid = job["result_pid"] if job["result_code"] == code else None
            self.jobs.finish(key, rotation.Outcome(code, pid=pid, check=job["checked"],
                                                  stored=code in ("saved_next_start", "ok_restarted", "model_staged",
                                                                  *PROFILE_RESULTS.values())))
            return
        code = ("restart_interrupted" if job["restored"]
                else "recovery_required" if job["may_have_changed"] else "interrupted_no_change")
        try:
            self.store.audit(fd, action=job["action"], name=job["name"], actor=job["actor"],
                             source="cli" if job["actor"].startswith("cli.") else "ui",
                             restart_result=code, outcome=code, event_id=key,
                             model=job["model"], effort=job["effort"])
        except (OSError, KeyboardInterrupt):
            code = "recovery_required"
        if job["name"] in workflows.LIVE and code != "recovery_required":
            self.store.assistant_journal(job["name"]).finish_assistant_choice(key, committed=False)
        self.jobs.finish(key, rotation.Outcome(code, check=job["checked"]))

    def maintenance(self, *, notices=True):
        if not self.admission.acquire(blocking=False):
            return
        try:
            self.store.require_audit_write_ready()
            if self.worker is not None and self.worker.is_alive():
                return
            with self.store.writer(blocking=False) as fd:
                self.audit_warning = None
                self._recover(fd)
                if notices and self.reconcile is not None:
                    self.reconcile(self.store.paths.audit_log)
        except WriterBusy:
            pass
        except AuditMigrationError as error:
            if error.code != self.audit_warning:
                LOG.warning("Secret audit writes blocked [%s]: %s", error.code, error)
                self.audit_warning = error.code
        except (OSError, SecretError, sqlite3.Error, ConfigError, ValueError, KeyError):
            LOG.warning("Secret maintenance deferred")
        finally:
            self.admission.release()

    def connection(self, conn, uid, gid, start):
        with conn:
            try:
                with Peer.connect(conn, uid=uid, gid=gid) as peer:
                    deadline = start + 3

                    def recheck():
                        peer.check()
                        if time.monotonic() >= deadline:
                            raise TimeoutError()

                    op = None
                    try:
                        op, args = decode_request(read_frame(conn, start + 1, MAX_CODEX_FRAME))
                        recheck()
                        reply = {"v": VERSION, "ok": True, "data": self.handle(op, args, peer_check=recheck)}
                    except RemoteError as error:
                        reply = {"v": VERSION, "ok": False, "error": {"code": error.code}}
                        if error.retry_after is not None:
                            reply["error"]["retry_after"] = error.retry_after
                    except (OSError, ConfigError, SecretError, sqlite3.Error) as error:
                        if isinstance(error, (PermissionError, TimeoutError)):
                            return
                        reply = {"v": VERSION, "ok": False, "error": {"code": "write_not_ready"}}
                    if op == "prices":
                        send_frame(conn, reply, deadline, MAX_CODEX_FRAME)
                    else:
                        send_frame(conn, reply, deadline)
            except (OSError, RemoteError, ValueError):
                pass


def _trusted_file(path):
    path = Path(path)
    _trusted_parents(path)
    info = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise OSError("unsafe credential service file")


def _trusted_directory(path, *, gid=None, mode=None):
    info = path.stat(follow_symlinks=False)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
            or (gid is not None and info.st_gid != gid) or (mode is not None and stat.S_IMODE(info.st_mode) != mode)):
        raise OSError("unsafe credential service directory")


def _trusted_parents(path):
    if not path.is_absolute() or ".." in path.parts:
        raise OSError("unsafe credential service path")
    for parent in path.parents:
        _trusted_directory(parent)


def _service_setup(config_path, env_file=DEFAULT_ENV_FILE, *, paths_only=False):
    _trusted_file(config_path)
    _trusted_file(env_file)
    env = service_environment(env_file, {})
    config, _ = load_secrets_setup(config_path, environ=env, paths_only=paths_only)
    return config, env


def _notify_ready():
    target = os.environ.get("NOTIFY_SOCKET")
    if target:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as conn:
            conn.sendto(b"READY=1", "\0" + target[1:] if target.startswith("@") else target)


def _require_root():
    if sys.platform != "linux" or os.geteuid() != 0:
        raise ConfigError("secretd: Linux root is required")


def _ack_recovery(store, jobs, job_id):
    with store.writer_lock(blocking=False):
        store.require_audit_write_ready()
        row = jobs.row(job_id)
        if row is None or row["result_code"] not in _RECOVERY_CODES or row["phase"] != "done":
            raise ConfigError("secretd: recovery id not found")
        if not row["recovery"]:
            # Recovery outcomes are latched by finish(). Only ACK clears them.
            print("secretd: already acknowledged")
            return 0
        with store.audit_writer(recovery=True) as fd:
            position = int(row["audit_dev"]), int(row["audit_inode"]), row["audit_offset"]
            try:
                entry = store.audit_at(job_id, position)
            except OSError:
                # The old audit may be gone or outside the bounded scan. A new
                # marker is required in the active audit before clearing the latch.
                entry = None
            if entry is None:
                store.audit(fd, action=row["action"], name=row["name"], actor=row["actor"],
                            source="cli" if row["actor"].startswith("cli.") else "ui",
                            restart_result="recovery_required", event_id=job_id,
                            outcome="recovery_required", model=row["model"], effort=row["effort"])
        if row["name"] in workflows.LIVE:
            store.assistant_journal(row["name"]).reconcile_assistant_choice(job_id)
        jobs.acknowledge(job_id)
    return 0


def _codex_cli(server, operation, alias):
    data = server.accounts.list()
    if operation in ("list", "status"):
        print("active:", data["active"] or "-")
        for row in data["accounts"]:
            if operation == "list" or row["alias"] == data["active"]:
                print("*" if row["alias"] == data["active"] else " ", row["alias"],
                      row["account"] or "-", row["plan"] or "-", row["check"] or "unchecked",
                      row["verified_at"] or "-")
        return 0
    if operation == "check" and alias is None:
        alias = data["active"]
        if not alias:
            print("No active account. Run 'tg-triage codex list' and 'tg-triage codex use NAME'.", file=sys.stderr)
            return 1
    codex_accounts.guard(data, operation, alias, data["ref"])
    actor = "cli." + hashlib.sha256(sudo_actor(os.environ).encode()).hexdigest()[:12]
    key = str(uuid4())
    server.profile(dict(name=CODEX_NAME, id=key, actor=actor, operation=operation, alias=alias, ref=data["ref"]))
    displayed = False
    try:
        while server.worker.is_alive():
            approval = server.approval
            code = approval.challenge()["code"] if approval else None
            if code and not displayed:
                print("Open", codex_accounts.DEVICE_URL, "and enter", code, "(Ctrl+C to cancel)", flush=True)
                displayed = True
            time.sleep(0.15)
    except (KeyboardInterrupt, BrokenPipeError):
        approval = server.approval
        if approval:
            try:
                approval.cancel()
            except RemoteError:
                pass  # The write has already started. Report its actual outcome.
        server.worker.join()
    job = server.jobs.public(server.jobs.row(key))
    result = (job["result"] or {}).get("code", "recovery_required")
    if result != PROFILE_RESULTS[operation]:
        print("codex:", result, job["check"] or "-", "job", key, file=sys.stderr)
        return 130 if job["check"] == "cancelled" else 1
    print(result, alias)
    return _codex_cli(server, "status" if operation == "use" else "list", None)


def codex_command(config_path, operation, alias):
    """Use the same writer, receipts, recovery latch and audit as Admin without granting socket access."""
    _require_root()
    harden_process()
    try:
        _trusted_parents(STATE)
        _trusted_directory(STATE, mode=0o700)
        state = CodexState(STATE)
        config, _ = _service_setup(config_path)
        for path in (config.secrets.dir, config.secrets.audit_log.parent):
            _trusted_parents(path)
            _trusted_directory(path)
        server = SecretDaemon(SecretsStore(config.secrets), Jobs(STATE), lambda: _service_setup(config_path),
                              None, codex=CodexAuth(state), accounts=codex_accounts.Accounts(state))
        return _codex_cli(server, operation, alias)
    except RemoteError as error:
        hint = {
            "code_repro_busy": "Wait for the current Codex session to finish.",
            "accounts_changed": "Refresh with 'tg-triage codex list' and retry.",
            "account_conflict": "Check the alias with 'tg-triage codex list'. Use 'login' to reauthenticate.",
            "busy": "Another change is running. Retry later.",
            "rate_limited": f"Retry in {error.retry_after} seconds.",
        }.get(error.code, "")
        print("codex:", error.code, hint, file=sys.stderr)
        return 1
    except (OSError, KeyError, SecretError, sqlite3.Error):
        raise ConfigError("codex: unavailable or unsafe service configuration") from None


def run_service(config_path, checked_config, *, acknowledge=None, list_recovery=False):
    _require_root()

    from .secret_notices import OUTBOX, reconcile

    def setup():
        return _service_setup(config_path)

    try:
        harden_process()
        if acknowledge is not None and not valid_id(acknowledge):
            raise ConfigError("secretd: invalid recovery id")
        _trusted_parents(STATE)
        try:
            _trusted_directory(STATE, mode=0o700)
        except FileNotFoundError:
            if list_recovery:
                print("secretd: no recovery jobs")
                return 0
            if acknowledge is not None:
                raise ConfigError("secretd: recovery id not found") from None
            raise
        if list_recovery:
            entries = Jobs.recovery_entries(STATE)
            if not entries:
                print("secretd: no recovery jobs")
            for entry in entries:
                print(" ".join(entry))
            return 0
        try:
            config, _ = setup()
        except ConfigError as error:
            if not str(error).startswith(main_project.NAME + ": "):
                raise
            # Give maintenance access to the crash journal. All requests still use setup().
            config, _ = _service_setup(config_path, paths_only=True)
        _trusted_parents(config.secrets.dir)
        _trusted_directory(config.secrets.dir)
        store = SecretsStore(config.secrets)
        if acknowledge is not None:
            store.require_audit_write_ready()
        _trusted_parents(config.secrets.audit_log)
        _trusted_directory(config.secrets.audit_log.parent)
        jobs = Jobs(STATE)
        if acknowledge is not None:
            return _ack_recovery(store, jobs, acknowledge)
        import grp
        import pwd

        for path in (OUTBOX, DEFAULT_SOCKET):
            _trusted_parents(path)
        uid = pwd.getpwnam("tglistener").pw_uid
        gid = grp.getgrnam(ADMIN_GROUP).gr_gid
        if uid == 0 or gid == 0:
            raise OSError("invalid credential service identity")
        _trusted_directory(OUTBOX)
        _trusted_directory(DEFAULT_SOCKET.parent, gid=gid, mode=0o750)
        # Confirm the running kernel provides the socket-specific pidfd, including
        # on a Python build with no named option. Never enter a weaker auth mode.
        first, second = socket.socketpair()
        with first as probe, second:
            identity = read_cgroup(os.getpid()).removesuffix(b"\n")
            with Peer.connect(probe, uid=0, gid=os.getegid(), cgroup=identity):
                pass
        server = SecretDaemon(store, jobs, setup, lambda env: checked_config(config_path, environ=env),
                              reconcile=lambda audit: reconcile(audit, STATE / "notice-cursor.json"),
                              codex=CodexAuth(CodexState(STATE)), accounts=codex_accounts.Accounts(CodexState(STATE)))
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: server.stop.set())
        _serve(server, uid, gid)
        return 0
    except AuditMigrationError as error:
        raise ConfigError(str(error)) from None
    except (OSError, KeyError, SecretError, sqlite3.Error):
        raise ConfigError("secretd: unavailable or unsafe service configuration") from None


def _serve(server, uid, gid):
    socket_created = False
    slots = threading.BoundedSemaphore(_CONNECTIONS)

    def connected(conn, start):
        try:
            server.connection(conn, uid, gid, start)
        except Exception:
            LOG.warning("Secret request failed")
        finally:
            slots.release()

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener, ThreadPoolExecutor(_CONNECTIONS) as pool:
            listener.bind(os.fspath(DEFAULT_SOCKET))
            socket_created = True
            os.chown(DEFAULT_SOCKET, 0, gid)
            os.chmod(DEFAULT_SOCKET, 0o660)
            listener.listen(_CONNECTIONS)
            listener.settimeout(0.5)
            server.maintenance(notices=False)
            _notify_ready()
            last_maintenance = time.monotonic() - 5
            while not server.stop.is_set():
                if time.monotonic() - last_maintenance >= 5:
                    if slots.acquire(blocking=False):
                        def maintain():
                            try:
                                server.maintenance()
                            finally:
                                slots.release()

                        pool.submit(maintain)
                    last_maintenance = time.monotonic()
                try:
                    conn, _ = listener.accept()
                except TimeoutError:
                    continue
                if slots.acquire(blocking=False):
                    pool.submit(connected, conn, time.monotonic())
                else:
                    conn.close()
    finally:
        server.stop.set()
        approval = server.approval
        if approval:
            try:
                approval.cancel()
            except RemoteError:
                pass
        if server.worker is not None:
            server.worker.join()
        if socket_created:
            DEFAULT_SOCKET.unlink(missing_ok=True)
