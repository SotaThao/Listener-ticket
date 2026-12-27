"""Run one Code Repro case over a Codex App Server connection and record each model call.

Admin chooses a first model and a backup, each a Codex model or one of a connected provider (`vendor:model`). Of two
Codex models the backup is tried only when Codex does not know the first one. Any other backup does not depend on the
same account, so it also takes over when the quota of the first model is used up or its account is refused.
"""

import logging
import sqlite3
import time
from contextlib import ExitStack
from dataclasses import replace

from . import vendor_chat
from .app_server_quota import QUOTA, AppServerQuota
from .code_repro_turn import TurnOutcome
from .codex_app_server import _Chat
from .codex_model import effective_model, is_vendor
from .config import ConfigError, load_repro_app_server_choice_config
from .router_transport import RouterError
from .secrets_store import SecretsStore


LOG = logging.getLogger(__name__)
_PROVIDER = "app_server"
_FORWARDED = frozenset({"max_request_bytes", "measure"})
# The relay refuses a connection while another session holds the token-refresh gate (`gate_busy`).
# Retry only that, at most twice, waiting on the cancel event. Worst case before the case timer
# starts: 3 x (8 s gate wait + 25 s handshake) + 2 x 20 s = about 139 s. The app_server path has no
# case watchdog, so the retries are safe.
_GATE_RETRIES = 2
_GATE_RETRY_WAIT_S = 20
# A provider's CLI starts anew for every answer, so its case gets more time than one on the App Server.
_VENDOR_CASE_S = 300
_TAKES_OVER = ("rate_limited", "auth")
_VENDOR_GONE = (*_TAKES_OVER, "invalid_endpoint", "unsupported")
# While a provider's model cannot answer, new cases go to the other choice or wait.
_VENDOR_QUOTAS = {}


def vendor_quota(model):
    return _VENDOR_QUOTAS.setdefault(model, AppServerQuota())


class _UsageChat:
    """Call the connection's chat and write one `model_usage` row per call.

    `max_request_bytes` and `measure` belong to the transport: `run_turn` reads them with
    `getattr` to size requests. They are forwarded as they are, and stay absent when the
    wrapped chat has none, so `run_turn` then keeps its own defaults."""

    trace_provider = "codex_app_server"
    fallback_on_model_unavailable = True

    def __init__(self, chat, store, effort, quota=QUOTA, clock=time.monotonic, *, backup=None, backup_effort=None):
        """`backup` is None when nothing is left to take over: there is none, or it is the only one asked."""
        self._chat = chat
        self._store = store
        self.trace_effort = effort
        self._backup = backup
        self._backup_effort = backup_effort
        self._quota = quota
        self._clock = clock

    def __getattr__(self, name):
        if name in _FORWARDED:
            return getattr(self._chat, name)
        raise AttributeError(name)

    def effort_for_model(self, model):
        return self._backup_effort if model == self._backup else self.trace_effort

    def provider_for_model(self, model):
        return model.partition(":")[0] if is_vendor(model) else self.trace_provider

    def __call__(self, model, messages, **options):
        started = time.monotonic()
        outcome = "error"
        reply = None
        try:
            reply = self._chat(model, messages, **options)
            outcome = "ok"
            return reply
        except RouterError as error:
            outcome = error.kind
            if is_vendor(model):
                if error.kind in _VENDOR_GONE:
                    vendor_quota(model).note_limited(self._clock())
            elif error.kind == "rate_limited":
                # The server said the shared ChatGPT quota is used up: classification must not start on it either.
                self._quota.note_limited(self._clock())
            if (self._backup is not None and model != self._backup and (is_vendor(model) or is_vendor(self._backup))
                    and error.kind in (_VENDOR_GONE if is_vendor(model) else _TAKES_OVER)):
                error.model_unavailable = True
            raise
        finally:
            _record(self._store, model, outcome, started, reply=reply, effort=self.effort_for_model(model),
                    provider=self.provider_for_model(model) if is_vendor(model) else _PROVIDER)


class _ByModel:
    """The case chat of each choice. One that is not open yet is opened by `open_chat` when it is needed."""

    def __init__(self, chats, open_chat):
        self._chats, self._open = chats, open_chat

    @property
    def max_request_bytes(self):
        return _Chat.max_request_bytes

    def _for(self, model):
        if model not in self._chats:
            self._chats[model] = self._open(model)
        return self._chats[model]

    def measure(self, model, *request):
        return self._for(model).measure(model, *request)

    def __call__(self, model, messages, **options):
        return self._for(model)(model, messages, **options)


def _vendor_chat(app, model, effort, cancel, stack):
    client, _ = stack.enter_context(vendor_chat.connect(vendor_chat.SOCKET, cancel, None))
    return _Chat(client, "/", model, time.monotonic() + max(_VENDOR_CASE_S, app.case_timeout_s),
                 max_turns=app.max_turns, max_images=app.max_images, effort=effort, turn_s=vendor_chat.CALL_S)


class RouteReader:
    """The choice of Admin as the next case would use it, with the allowlist of the configuration file of now."""

    def __init__(self, config):
        self._app, self._path, self._store = config.code_repro.app_server, config.source_path, SecretsStore(config.secrets)
        self._previous_state, self._reload_failed = "none", False
        self.taker = "codex"  # what `next_taker` found last, for a caller that may not read files

    def read(self):
        current = self._app
        if self._path is not None:
            try:
                default, allowed, default_effort, allowed_efforts = load_repro_app_server_choice_config(self._path)
            except ConfigError:
                if not self._reload_failed:
                    LOG.warning("code_repro_app_server_model_config_reload_failed")
                self._reload_failed = True
            else:
                current = replace(self._app, model=default, models=allowed, effort=default_effort, efforts=allowed_efforts)
                self._reload_failed = False
        choice = effective_model(current, self._store)
        if choice.state != self._previous_state and choice.state not in ("none", "ok"):
            LOG.warning("code repro app_server model override ignored state=%s", choice.state)
        self._previous_state = choice.state
        return choice

    def next_taker(self, now, codex_blocked):
        """Who would answer a case that starts now: "codex", "vendor", "backup" (a provider while Codex has no quota)
        or None when nobody can."""
        choice = self.read()
        self.taker = None
        for model in (choice.model, choice.backup):
            if is_vendor(model):
                if not vendor_quota(model).blocked(now):
                    self.taker = "backup" if model == choice.backup and not is_vendor(choice.model) else "vendor"
                    break
            elif model is not None and (not codex_blocked or model == choice.model and not is_vendor(choice.backup)):
                self.taker = "codex"
                break
        return self.taker


def _record(store, model, outcome, started, *, effort, provider=_PROVIDER, reply=None):
    elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
    LOG.info("%s role=repro outcome=%s elapsed_ms=%d effort=%s", provider, outcome, elapsed_ms, effort or "default")
    try:
        store.record_model_usage(store.clock().timestamp(), provider, model, "repro", outcome,
                                 prompt_tokens=_count(getattr(reply, "prompt_tokens", None)),
                                 completion_tokens=_count(getattr(reply, "completion_tokens", None)),
                                 cache_hit_tokens=_count(getattr(reply, "cached_tokens", None)),
                                 latency_ms=elapsed_ms, effort=effort)
    except (sqlite3.Error, OverflowError):
        LOG.warning("Repro App Server usage could not be recorded")


def _count(value):
    return value if type(value) is int and value >= 0 else 0


def bind_app_server_turn(config, store, *, connect=None, run_turn=None, quota=QUOTA, clock=time.monotonic):
    """Return a worker-compatible `run_turn` that opens one App Server connection per case.

    A `rate_limited` answer from the server (a call, or the handshake) is recorded in `quota`, the
    process-wide state shared with classification. Admission (`ReproWorker`) reads the same object."""
    if connect is None:
        from .codex_app_server import connect_app_server_chat as connect
    if run_turn is None:
        from .code_repro_turn import run_turn
    app = config.code_repro.app_server
    routes_now = RouteReader(config)

    def turn(case, tools, *, knowledge, models, timeout_s, stall_rounds, cancel):
        # The worker passes the router models; this transport only serves its own model.
        choice = routes_now.read()
        effort = choice.effort
        efforts = {choice.model: effort} if choice.backup is None else {choice.model: effort, choice.backup: choice.backup_effort}
        routes, mixed = tuple(efforts), any(map(is_vendor, efforts))
        backup_options = {} if choice.backup is None else {"backup": choice.backup, "backup_effort": choice.backup_effort}
        if mixed:
            # Without quota there is nothing to ask: the case was only let in for the other choice.
            now = clock()
            routes = tuple(model for model in routes
                           if not (vendor_quota(model) if is_vendor(model) else quota).blocked(now)) or routes[-1:]

        with ExitStack() as stack:
            def open_codex(model, failed=lambda error, started: None):
                retries = 0
                while True:
                    started = time.monotonic()
                    try:
                        return stack.enter_context(connect(
                            app.socket, workspace=app.workspace, model=model, cancel=cancel,
                            case_timeout_s=app.case_timeout_s, max_turns=app.max_turns, max_images=app.max_images,
                            effort=efforts[model], **({} if mixed else backup_options)))
                    except RouterError as error:
                        failed(error, started)
                        if not getattr(error, "gate_busy", False) or retries >= _GATE_RETRIES or cancel.is_set():
                            raise
                        retries += 1
                        if cancel.wait(_GATE_RETRY_WAIT_S):
                            raise

            def open_chat(model):
                return _vendor_chat(app, model, efforts[model], cancel, stack) if is_vendor(model) else open_codex(model)

            def failed(error, started):
                _record(store, routes[0], error.kind, started, effort=efforts[routes[0]])
                if error.kind == "rate_limited":
                    quota.note_limited(clock())

            chats = {}
            if not is_vendor(routes[0]):
                try:
                    chats[routes[0]] = open_codex(routes[0], failed)
                except RouterError as error:
                    if mixed and len(routes) > 1 and error.kind in _TAKES_OVER and not cancel.is_set():
                        routes = routes[1:]
                    else:
                        stopped = error.kind == "cancelled" or cancel.is_set()
                        counters = {"model_calls": 0, "tool_calls": _count(getattr(tools, "calls", 0)),
                                    "compactions": 0, "files_read": _count(getattr(tools, "files_read", 0)),
                                    "lines_read": _count(getattr(tools, "lines_read", 0))}
                        return TurnOutcome("cancelled" if stopped else "router_failure", None, None, counters)
            return run_turn(case, tools, knowledge=knowledge, models=routes, timeout_s=timeout_s,
                            stall_rounds=stall_rounds, cancel=cancel,
                            chat=_UsageChat(_ByModel(chats, open_chat) if mixed else chats[routes[0]], store, effort,
                                            quota, clock, **backup_options))

    return turn
