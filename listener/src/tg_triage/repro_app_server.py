"""Run one Code Repro case over a Codex App Server connection and record each model call."""

import logging
import sqlite3
import time
from contextlib import ExitStack
from dataclasses import replace

from .code_repro_turn import TurnOutcome
from .codex_model import effective_model
from .config import ConfigError, load_repro_app_server_models
from .router_transport import RouterError
from .secrets_store import SecretsStore


LOG = logging.getLogger(__name__)
_PROVIDER = "app_server"
_FORWARDED = frozenset({"max_request_bytes", "measure"})


class _UsageChat:
    """Call the connection's chat and write one `model_usage` row per call.

    `max_request_bytes` and `measure` belong to the transport: `run_turn` reads them with
    `getattr` to size requests. They are forwarded as they are, and stay absent when the
    wrapped chat has none, so `run_turn` then keeps its own defaults."""

    trace_provider = "codex_app_server"

    def __init__(self, chat, store):
        self._chat = chat
        self._store = store

    def __getattr__(self, name):
        if name in _FORWARDED:
            return getattr(self._chat, name)
        raise AttributeError(name)

    def __call__(self, model, messages, **options):
        started = time.monotonic()
        outcome = "error"
        try:
            reply = self._chat(model, messages, **options)
            outcome = "ok"
            return reply
        except RouterError as error:
            outcome = error.kind
            raise
        finally:
            _record(self._store, model, outcome, started)


def _record(store, model, outcome, started):
    elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
    # Same shape as the router's "router role=repro" line; the outcome is a fixed kind, never content.
    LOG.info("app_server role=repro outcome=%s elapsed_ms=%d", outcome, elapsed_ms)
    try:
        store.record_model_usage(store.clock().timestamp(), _PROVIDER, model, "repro", outcome,
                                 latency_ms=elapsed_ms)
    except (sqlite3.Error, OverflowError):
        LOG.warning("Repro App Server usage could not be recorded")


def _count(value):
    return value if type(value) is int and value >= 0 else 0


def bind_app_server_turn(config, store, *, connect=None, run_turn=None):
    """Return a worker-compatible `run_turn` that opens one App Server connection per case."""
    if connect is None:
        from .codex_app_server import connect_app_server_chat as connect
    if run_turn is None:
        from .code_repro_turn import run_turn
    app = config.code_repro.app_server
    model_store = SecretsStore(config.secrets)
    previous_state = "none"
    reload_failed = False

    def turn(case, tools, *, knowledge, models, timeout_s, stall_rounds, cancel):
        # The worker passes the router models; this transport only serves its own model.
        nonlocal previous_state, reload_failed
        current = app
        if config.source_path is not None:
            try:
                default, allowed = load_repro_app_server_models(config.source_path)
            except ConfigError:
                if not reload_failed:
                    LOG.warning("code_repro_app_server_model_config_reload_failed")
                reload_failed = True
            else:
                current = replace(app, model=default, models=allowed)
                reload_failed = False
        choice = effective_model(current, model_store)
        if choice.state != previous_state and choice.state not in ("none", "ok"):
            LOG.warning("code repro app_server model override ignored state=%s", choice.state)
        previous_state = choice.state
        model = choice.model
        started = time.monotonic()
        with ExitStack() as stack:
            try:
                chat = stack.enter_context(connect(
                    app.socket, workspace=app.workspace, model=model, cancel=cancel,
                    case_timeout_s=app.case_timeout_s, max_turns=app.max_turns, max_images=app.max_images))
            except RouterError as error:
                _record(store, model, error.kind, started)
                stopped = error.kind == "cancelled" or cancel.is_set()
                counters = {"model_calls": 0, "tool_calls": _count(getattr(tools, "calls", 0)), "compactions": 0,
                            "files_read": _count(getattr(tools, "files_read", 0)),
                            "lines_read": _count(getattr(tools, "lines_read", 0))}
                return TurnOutcome("cancelled" if stopped else "router_failure", None, None, counters)
            return run_turn(case, tools, knowledge=knowledge, models=(model,), timeout_s=timeout_s,
                            stall_rounds=stall_rounds, cancel=cancel, chat=_UsageChat(chat, store))

    return turn
