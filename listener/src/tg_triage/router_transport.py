"""Bounded function-calling transport for 9router and the hosted DeepSeek fallback.

Connections bypass proxies and redirects. Each transport owns its socket
through completion; a deadline watchdog
interrupts stalled headers and trickling bodies without leaving HTTP workers.
"""
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import http.client
import json
import math
import re
import socket
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request


_ENDPOINT = re.compile(r"http://(127\.0\.0\.1|localhost):([0-9]{1,5})/v1", re.ASCII)
_RESPONSE_LIMIT = 4 * 1024 * 1024
CAPTURE_TEXT_BYTES = 65536
CAPTURE_TRUNCATION = '…[truncated]'
_TRUNCATED = CAPTURE_TRUNCATION.encode('utf-8')
_KINDS = frozenset({"transient", "auth", "schema", "truncated", "too_large",
                    "invalid_endpoint", "rate_limited", "cancelled", "unsupported"})


class RouterError(Exception):
    """Fixed error codes only. host_deadline marks local budget failure before transport I/O."""

    def __init__(self, kind: str, *, retry_after=None, host_deadline=False):
        self.kind = kind if kind in _KINDS else "schema"
        self.retry_after = retry_after
        self.host_deadline = host_deadline
        super().__init__(self.kind)


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class RouterReply:
    content: str | None
    tool_calls: tuple[ToolCall, ...]
    finish_reason: str | None
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int | None
    cached_tokens: int
    model: str | None
    latency_ms: int
    reasoning_text: str | None = field(default=None, repr=False)
    auth_kind: str | None = field(default=None, repr=False)


def bounded_text(value: str | None, limit: int = CAPTURE_TEXT_BYTES) -> str | None:
    if value is None:
        return None
    encoded = value[:limit].encode('utf-8', errors='replace')
    if len(value) > limit or len(encoded) > limit:
        return encoded[:limit - len(_TRUNCATED)].decode('utf-8', errors='ignore') + CAPTURE_TRUNCATION
    return encoded.decode('utf-8')


def _parse(raw: bytes, latency_ms: int, *, decide=False, hosted=False) -> RouterReply:
    try:
        envelope = json.loads(raw)
        choice = envelope["choices"][0]
        finish = choice.get("finish_reason")
        if finish == "length" and not decide:
            raise RouterError("truncated")
        message = choice["message"]
        content = message.get("content")
        if content is not None and not isinstance(content, str):
            raise ValueError
        calls = []
        for call in message.get("tool_calls") or ():
            if call.get("type") != "function":
                raise ValueError
            function = call["function"]
            values = (call["id"], function["name"], function["arguments"])
            if any(not isinstance(value, str) for value in values):
                raise ValueError
            calls.append(ToolCall(*values))
        if content is None and not calls and finish != "length":
            raise ValueError
        model = envelope.get("model")
        if ((finish is not None and not isinstance(finish, str))
                or (model is not None and not isinstance(model, str))):
            raise ValueError
        usage = envelope.get("usage") or {}
        prompt = usage.get("prompt_tokens", 0)
        completion = usage.get("completion_tokens", 0)
        reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
        if hosted:
            cached = usage.get("prompt_cache_hit_tokens", cached)
        if any(type(value) is not int or value < 0 for value in (prompt, completion, cached)):
            raise ValueError
        if reasoning is not None and (type(reasoning) is not int or reasoning < 0):
            raise ValueError
        reasoning_text = message.get('reasoning_content')
        return RouterReply(content, tuple(calls), finish, prompt, completion,
                           reasoning, cached, model, latency_ms,
                           bounded_text(reasoning_text) if isinstance(reasoning_text, str) else None,
                           auth_kind="key")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        raise RouterError("schema") from None


def _status_error(status: int, raw: bytes, *, retry_after=None) -> None:
    if status == 200:
        return
    if status in (401, 403):
        kind = "auth"
    elif status == 429:
        kind = "rate_limited"
    elif status == 413:
        kind = "too_large"
    elif status == 408 or 500 <= status <= 599:
        kind = "transient"
    else:
        # Inspect only the bounded error body; never include it in an exception.
        lower = raw.lower()
        kind = "too_large" if any(marker in lower for marker in (
            b"context_length_exceeded", b"context window", b"maximum context length",
            b"context length", b"context_length", b"request_too_large")) else "schema"
    raise RouterError(kind, retry_after=retry_after)


def _retry_after(response):
    headers = getattr(response, "headers", None)
    value = headers.get("Retry-After") if headers is not None else None
    if not isinstance(value, str) or not value.isascii() or len(value) > 128:
        return None
    try:
        value = value.strip()
        if value.isdecimal():
            return float(int(value))
        date = parsedate_to_datetime(value)
        if date.tzinfo is not None:
            return max(0.0, (date - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, OverflowError):
        pass
    return None


def _request_bytes(model, messages, tools, tool_choice, *, hosted=False, max_output=None):
    # 9router streams SSE for some providers unless told not to.
    body = {"model": model, "messages": messages, "stream": False}
    if tools:
        body.update(tools=list(tools), tool_choice=tool_choice or "auto")
    if hosted:
        body.update(thinking={"type": "disabled"}, temperature=0, max_tokens=max_output,
                    response_format={"type": "json_object"})
    return json.dumps(body).encode("utf-8")


def request_size(model, messages, tools, tool_choice):
    """Size of the exact loopback router request before transmission."""
    return len(_request_bytes(model, messages, tools, tool_choice))


def validate_base_url(base_url):
    """Validate configuration with exactly the wire transport's endpoint rules."""
    match = _ENDPOINT.fullmatch(base_url) if isinstance(base_url, str) else None
    if not match or not 1 <= int(match[2]) <= 65535:
        raise RouterError("invalid_endpoint")
    return base_url


def chat(base_url: str, key: str, model: str, messages: list[dict], *,
         tools: Sequence[dict] = (), tool_choice: str | None = None, timeout: float, opener=None,
         clock=time.monotonic, cancel=None) -> RouterReply:
    """POST one request. Injected openers follow urllib's (request, timeout=) API.

    An opener can be a callable or an object with ``open``. It must honour the
    supplied timeout; production uses a pinned socket and a total-deadline timer.
    """
    validate_base_url(base_url)
    match = _ENDPOINT.fullmatch(base_url)
    return _chat(base_url, key, model, messages, tools=tools, tool_choice=tool_choice,
                 timeout=timeout, opener=opener, clock=clock, port=int(match[2]), cancel=cancel)


def deepseek_chat(base_url, key, model, messages, *, tools, tool_choice, timeout, max_output,
                  on_request_sent=None):
    from agentfleet_common.ai_transport import ENDPOINTS

    if base_url.rstrip('/') != ENDPOINTS['deepseek']:
        raise RouterError("invalid_endpoint")
    if not key or any(ord(char) < 32 for char in key):
        raise RouterError("auth")
    return _chat(base_url.rstrip('/'), key, model, messages, tools=tools,
                 tool_choice=tool_choice, timeout=timeout, opener=None, clock=time.monotonic,
                 max_output=max_output, on_request_sent=on_request_sent)


def _chat(base_url, key, model, messages, *, tools, tool_choice, timeout, opener, clock,
          port=None, max_output=None, cancel=None, on_request_sent=None):
    started = clock()
    if not math.isfinite(timeout) or timeout <= 0:
        raise RouterError("transient", host_deadline=True)
    deadline = started + timeout

    def remaining(*, local=False):
        if cancel is not None and cancel.is_set():
            raise RouterError("cancelled")
        seconds = deadline - clock()
        if seconds <= 0:
            raise RouterError("transient", host_deadline=local)
        return seconds

    connection = response = watchdog = monitor = None
    writing = False
    expired = threading.Event()
    finished = threading.Event() if cancel is not None else None
    try:
        request = Request(base_url + "/chat/completions",
                          data=_request_bytes(model, messages, tools, tool_choice,
                                              hosted=port is None, max_output=max_output), method="POST",
                          headers={"Content-Type": "application/json",
                                   "Authorization": "Bearer " + key})
        remaining(local=True)  # local preparation before any network operation
        if opener is not None:
            try:
                response = getattr(opener, "open", opener)(request, timeout=remaining())
            except HTTPError as error:
                response = error
        else:
            # Pin localhost to IPv4 loopback: no DNS, proxies, or redirects.
            path = "/v1/chat/completions"
            if port is not None:
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=remaining())
            else:
                from agentfleet_common.ai_transport import ProviderError
                from .thinking_transport import DeadlineHTTPS, _addresses

                host = "api.deepseek.com"
                try:
                    address = _addresses(host, deadline)[0]
                    connection = DeadlineHTTPS(host, address, deadline)
                except ProviderError as error:
                    raise RouterError("invalid_endpoint" if error.code == "invalid_endpoint"
                                      else "transient") from None
                path = "/chat/completions"
            if cancel is None:
                connection.connect()
                sock = connection.sock
            else:
                # The repro caller uses loopback only. Own the socket before connecting so
                # cancellation can interrupt writes, stalled headers, and response reads.
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                connection.sock = sock

            def expire():
                expired.set()
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            if cancel is None:
                watchdog = threading.Timer(remaining(), expire)
                watchdog.daemon = True
                watchdog.start()
            else:
                def watch():
                    while not finished.is_set():
                        left = deadline - clock()
                        if cancel.is_set() or left <= 0:
                            expire()
                            with suppress(OSError):
                                sock.close()
                            return
                        finished.wait(min(left, 0.05))

                monitor = threading.Thread(target=watch, daemon=True)
                monitor.start()
                sock.settimeout(remaining())
                sock.connect(("127.0.0.1", port))
            sock.settimeout(remaining())
            writing = True
            connection.request("POST", path, request.data,
                               dict(request.header_items()))
            writing = False
            if on_request_sent is not None:
                on_request_sent()
            response = connection.getresponse()
        status = getattr(response, "status", None)
        if status is None:
            status = response.getcode()
        if status == 404:
            # Whatever the caller: a missing route or provider is not a schema problem.
            raise RouterError("unsupported")
        # Classify these without waiting for a possibly stalled error body.
        if status in (401, 403, 408, 413, 429) or 500 <= status <= 599:
            _status_error(status, b"", retry_after=_retry_after(response) if status == 429 else None)
        chunks = []
        size = 0
        read = getattr(response, "read1", response.read)
        while True:
            remaining()
            chunk = read(min(65536, _RESPONSE_LIMIT + 1 - size))
            remaining()
            if expired.is_set():
                raise RouterError("transient")
            if not chunk:
                break
            size += len(chunk)
            if size > _RESPONSE_LIMIT:
                raise RouterError("too_large")
            chunks.append(chunk)
        raw = b"".join(chunks)
        _status_error(status, raw)
        result = _parse(raw, max(0, int((clock() - started) * 1000)),
                        decide=tool_choice is not None, hosted=port is None)
        return result
    except RouterError:
        raise
    except (OSError, URLError, http.client.HTTPException):
        if cancel is not None and cancel.is_set():
            raise RouterError("cancelled") from None
        failure = RouterError("transient")
        if writing:
            failure.send_status = "unknown"  # a partial write is not proof of a complete request
        raise failure from None
    except Exception:
        raise RouterError("schema") from None
    finally:
        if monitor is not None:
            finished.set()
            monitor.join()
        if watchdog is not None:
            watchdog.cancel()
        if response is not None:
            with suppress(Exception):
                response.close()
        if connection is not None:
            with suppress(Exception):
                connection.close()
