"""Ask a connected vendor for one answer while Codex has no quota left.

systemd starts listener/gd2-native/vendor-chat.mjs for each connection to ``SOCKET``; only the bot and secretd may
open it. ``connect`` takes the place of the App Server connection in ``assistant_app_server.bind_decide_chat``, so
wording, tool steps, limits and parsers of a turn stay the same. A CLI has no enforced output schema: the schema goes
with the question, and the parsers of the host judge the answer as they judge every other provider.
"""

from contextlib import contextmanager
import json
import socket
import time

from .code_repro_turn import _object
from .codex_app_server import _STEP_SCHEMA
from .router_transport import RouterError

SOCKET = "/run/tg-vendor-chat/chat.sock"
CALL_S = 120  # a CLI starts, thinks and opens pictures, which takes longer than one request to an API
LINK_S = 180
_LEAVE_S = 3  # it stops by itself before the host leaves
_REPLY_LIMIT = 1024 * 1024
_ASK = ("\n\nAnswer with exactly one JSON object that matches the JSON Schema below. No other words, no code fence. "
        "Do not use tools of your own, except to open the pictures listed for you.\n")
_USAGE = {"prompt_tokens": "tokens_in", "completion_tokens": "tokens_out", "cached_tokens": "cache_hit_tokens",
          "reasoning_tokens": "reasoning_tokens"}


def _text(value):
    return value if value is None or isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _step(value):
    """A tool step holds JSON inside strings. A model without an enforced schema often leaves the strings out."""
    if not {"calls", "result_json"} & value.keys():
        return {"calls": [], "result_json": _text(value)}
    calls = [{"name": call["name"], "arguments_json": _text(call.get("arguments_json", call.get("arguments", {})))}
             for call in value.get("calls") or []]
    return {"calls": calls, "result_json": _text(value.get("result_json") or None)}


class _Client:
    last_reasoning_text = None

    def __init__(self, path, cancel):
        self._path, self._cancel = path, cancel

    def answer(self, request, schema, *, images=(), model, deadline, effort=None, on_turn_sent=None,
               before_turn_send=None, usage=None, **_app_server_only):
        self.last_reasoning_text = self.auth_kind = None
        ask = {"model": model, "effort": effort, "images": list(images),
               "prompt": request + _ASK + json.dumps(schema, ensure_ascii=False)}
        if not hasattr(socket, "AF_UNIX"):
            raise RouterError("invalid_endpoint")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as endpoint:
            endpoint.settimeout(5)
            try:
                endpoint.connect(self._path)
            except OSError:
                raise RouterError("invalid_endpoint") from None  # not installed here, or not for this service
            if before_turn_send is not None:
                before_turn_send(deadline)
            ask["seconds"] = max(1, round(deadline - time.monotonic() - _LEAVE_S))
            endpoint.settimeout(15)
            endpoint.sendall(json.dumps(ask).encode("ascii") + b"\n")
            if on_turn_sent is not None:
                on_turn_sent()
            reply = _object(self._read(endpoint, deadline), _REPLY_LIMIT)
        if reply.get("auth") in ("key", "login"):
            self.auth_kind = reply["auth"]
        if "error" in reply:
            raise RouterError(reply["error"] if reply["error"] in ("rate_limited", "auth", "unsupported") else "transient")
        if usage is not None and type(reply.get("usage")) is dict:
            usage.update((ours, reply["usage"][theirs]) for ours, theirs in _USAGE.items()
                         if type(reply["usage"].get(theirs)) is int)
        self.last_reasoning_text = _text(reply.get("thinking"))
        text = reply["text"]
        value = _object(text[text.find("{"):text.rfind("}") + 1], _REPLY_LIMIT)
        return _step(value) if schema is _STEP_SCHEMA else value

    def _read(self, endpoint, deadline):
        endpoint.settimeout(0.25)
        body = bytearray()
        while not body.endswith(b"\n"):
            if self._cancel.is_set():
                raise RouterError("cancelled")
            if time.monotonic() >= deadline or len(body) > _REPLY_LIMIT:
                raise RouterError("transient")
            try:
                chunk = endpoint.recv(65536)
            except TimeoutError:
                continue
            if not chunk:
                raise RouterError("transient")
            body += chunk
        return body.decode("utf-8")


@contextmanager
def connect(path, cancel, _budget, *, not_after=None):
    """Every answer opens a connection of its own, because every answer is a new process."""
    yield _Client(path, cancel), not_after
