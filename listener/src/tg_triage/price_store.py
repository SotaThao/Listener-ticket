"""Synchronous Owner settings inside the existing private secretd database."""
import sqlite3

from . import price_settings as prices, workflow_model_smoke, workflow_models
from .codex_model import effective_model
from .secret_ipc import RemoteError, decode_object
from .secrets_store import AuditMigrationError, SecretError, WriterBusy


def _load(db):
    events = []
    settings = prices.Settings()
    try:
        for seq, started, raw, revision in db.execute(
                "SELECT seq, started, CASE WHEN length(event)<=? THEN event END, revision FROM price_audit ORDER BY seq",
                (16384,)):
            if seq != len(events) + 1 or type(raw) is not bytes:
                raise ValueError()
            event = decode_object(raw)
            settings.apply(event)
            if settings.revision != revision or started != event["at"]:
                raise ValueError()
            events.append(event)
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError, RemoteError):
        raise RemoteError("write_not_ready") from None
    return settings, events


def history(jobs, entries):
    """Merge only the latest metadata into Admin's existing ten-row history."""
    try:
        with jobs.connect() as db:
            _, events = _load(db)
    except (OSError, sqlite3.Error, RemoteError):
        return entries  # Damaged price history is reported on the price table.
    recent = [prices.history_row(event) for event in reversed(events[-10:])]
    return sorted(recent + entries, key=lambda item: item["ts"], reverse=True)[:10]


def _selected(server):
    """Reuse the configured pairs without probing systemd, credentials or account health."""
    config, _ = server._setup()
    choices = []
    for workflow in workflow_models.WORKFLOWS:
        try:
            pair = workflow_model_smoke.status(workflow, config, server.store)["pair"]
            choices.extend(item for item in pair.values() if item)
        except (OSError, SecretError):
            continue
    if config.code_repro.transport == "app_server":
        route = effective_model(config.code_repro.app_server, server.store)
        choices.extend({"model": name} for name in (route.model, route.backup) if name)
    return {"choices": choices}


def handle(server, action, args, peer_check):
    jobs = server.jobs
    if action == "price_models":
        return _selected(server)
    if action == "prices":
        with jobs.connect() as db:
            settings, events = _load(db)
            return {"events": events, "revision": settings.revision}
    if not server.admission.acquire(blocking=False):
        raise RemoteError("busy", 2)
    try:
        # Hold the same audit gate and writer lock as rotations. The event itself is the durable
        # audit, committed atomically with the revision. No secret job, restart or Telegram notice.
        with server.store.writer(blocking=False), jobs.connect() as db:
            if server.stop.is_set() or jobs.latched() or jobs.unfinished():
                raise RemoteError("write_not_ready")
            db.execute("BEGIN IMMEDIATE")
            settings, _ = _load(db)
            if settings.revision != args["revision"]:
                raise RemoteError("settings_changed")
            now = jobs.admission_time(db, jobs.clock())
            event = dict(actor=args["actor"], change=args["change"], at=now)
            try:
                settings.apply(event)
            except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
                raise RemoteError("bad_format") from None
            peer_check()
            db.execute("INSERT INTO price_audit(started,event,revision) VALUES (?,?,?)",
                       (now, prices.encode(event), settings.revision))
            db.commit()
            return {"revision": settings.revision}
    except WriterBusy:
        raise RemoteError("busy", 2) from None
    except AuditMigrationError as error:
        raise RemoteError(error.code) from None
    finally:
        server.admission.release()
