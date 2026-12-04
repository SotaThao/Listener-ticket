"""Arbitrate individual router calls between Telegram intake and code repro."""

from contextlib import contextmanager
import logging
import math
import sqlite3
import threading
import time

from . import router_transport
from .assistant_loop import CircuitBreaker


LOG = logging.getLogger(__name__)


class ReproRpcArbiter:
    def __init__(self, *, clock=time.monotonic):
        self._clock = clock
        self._changed = threading.Condition()
        self._pending = False
        self._foreground_calls = 0
        self._waiting_since = None
        self._yielded = 0
        self._repro_active = False
        self._retry_at = 0.0

    def foreground_pending(self, pending):
        with self._changed:
            if pending != self._pending:
                self._pending = pending
                self._changed.notify_all()

    def _aged(self, now):
        return (self._waiting_since is not None and now >= self._retry_at
                and (self._yielded >= 3 or now - max(self._waiting_since, self._retry_at) >= 30))

    def _observe(self, error):
        if error.kind != "rate_limited":
            return
        delay = error.retry_after
        if type(delay) not in (int, float) or not math.isfinite(delay) or delay < 0:
            delay = 1.0
        with self._changed:
            self._retry_at = max(self._retry_at, self._clock() + delay)
            self._changed.notify_all()

    @contextmanager
    def foreground(self, *, shared_router=True):
        with self._changed:
            # An aged waiter can claim the next boundary. It releases this
            # condition before I/O, so foreground never waits for a repro RPC.
            self._changed.wait_for(lambda: self._foreground_calls or not self._aged(self._clock()))
            self._foreground_calls += 1
            if self._waiting_since is not None and self._clock() >= self._retry_at:
                self._yielded += 1
        try:
            yield
        except router_transport.RouterError as error:
            if shared_router:
                self._observe(error)
            raise
        finally:
            with self._changed:
                self._foreground_calls -= 1
                self._changed.notify_all()

    @contextmanager
    def repro(self, cancel):
        with self._changed:
            if self._waiting_since is not None or self._repro_active:
                raise RuntimeError("only one repro RPC may be scheduled")
            self._waiting_since = self._clock()
            self._yielded = 0
            self._changed.notify_all()
            try:
                while True:
                    if cancel.is_set():
                        raise router_transport.RouterError("cancelled")
                    now = self._clock()
                    if (now >= self._retry_at and not self._foreground_calls
                            and (not self._pending or self._aged(now))):
                        elapsed = max(0, int((now - self._waiting_since) * 1000))
                        yielded = self._yielded
                        self._repro_active = True
                        break
                    self._changed.wait(0.1)
            finally:
                self._waiting_since = None
                self._changed.notify_all()
        started = self._clock()
        outcome = "ok"
        try:
            yield
        except router_transport.RouterError as error:
            outcome = error.kind
            self._observe(error)
            raise
        finally:
            with self._changed:
                self._repro_active = False
                self._changed.notify_all()
            LOG.info("router role=repro outcome=%s wait_ms=%d elapsed_ms=%d foreground_yields=%d",
                     outcome, elapsed, max(0, int((self._clock() - started) * 1000)), yielded)


def bind_repro_chat(config, arbiter, store):
    """Use the listener's router endpoint with independent repro link state."""
    settings = config.assistant
    breakers = {model: CircuitBreaker(model, clock=time.monotonic) for model in config.code_repro.models}

    def chat(model, messages, *, timeout, cancel, **options):
        if not settings.router_key:
            raise router_transport.RouterError("auth")
        breaker = breakers[model]
        if not breaker.allow():
            raise router_transport.RouterError("unsupported")
        started, reply = None, None
        outcome = "ok"
        try:
            with arbiter.repro(cancel), cancel.watch("router", timeout + 1):
                started = time.monotonic()
                reply = router_transport.chat(settings.router_base_url, settings.router_key, model, messages,
                                              timeout=timeout, cancel=cancel, **options)
        except router_transport.RouterError as error:
            outcome = error.kind
            if error.kind in ("auth", "unsupported", "invalid_endpoint"):
                breaker.record_failure("auth")
            elif error.kind == "transient":
                breaker.record_failure(error.kind)
            else:
                breaker.cancel_probe()
            raise
        finally:
            if started is not None:
                try:
                    store.record_model_usage(
                        store.clock().timestamp(), "router", model, "repro", outcome,
                        prompt_tokens=0 if reply is None else reply.prompt_tokens,
                        completion_tokens=0 if reply is None else reply.completion_tokens,
                        cache_hit_tokens=0 if reply is None else reply.cached_tokens,
                        latency_ms=max(0, int((time.monotonic() - started) * 1000)))
                except (sqlite3.Error, OverflowError):
                    LOG.warning("Repro router usage could not be recorded")
        breaker.record_success()
        return reply

    return chat
