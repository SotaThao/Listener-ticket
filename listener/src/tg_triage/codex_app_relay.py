"""Filtering relay between one Code Repro client connection and a ``codex app-server`` child.

systemd starts one instance per accepted connection (``Accept=yes``), so stdin and stdout are the
client's socket. The relay spawns ``codex app-server`` as a child over pipes and forwards lines
both ways, except that every request the client may make is rebuilt here: the relay, not the
client, decides the thread configuration (read-only sandbox, no approvals, every built-in tool
off) and which methods exist at all. A client that can reach the socket therefore cannot switch
the shell tool back on or ask the server for anything but a model answer.

Only the standard library is used, so the process starts from the Listener venv without any
third-party import. Nothing here logs a message body: only method names and refusal reasons.
"""

import argparse
import copy
import json
import logging
import os
from pathlib import PurePosixPath
import re
import subprocess
import sys
import threading
from typing import NamedTuple


LOG = logging.getLogger("tg_triage.codex_app_relay")

# Largest client line: the 384 KiB text frame plus 8 MiB of image data URLs, with margin.
CLIENT_LINE_LIMIT = 10 * 1024 * 1024
# Largest server line: a 2 MiB ordinary reply plus the echo of every image the client sent.
SERVER_LINE_LIMIT = 12 * 1024 * 1024
GRACE_S = 3.0

# Verified on 0.169.1: with this thread-level override the model request carries no tools at all
# (shell, view_image, goals, multi_agent, web search, apps/connectors, request_user_input).
LOCKED_CONFIG = {
    "features": {"shell_tool": False, "view_image": False, "goals": False, "multi_agent": False,
                 "apps": False},
    "web_search": "disabled",
    "tools": {"experimental_request_user_input": {"enabled": False}},
}
_SANDBOX_POLICY = {"type": "readOnly", "networkAccess": False}
_METHODS = frozenset({"initialize", "account/read", "thread/start", "turn/start"})
# The one definition of a valid model id, ^[A-Za-z0-9._:-]{1,128}$, always matched with fullmatch.
# The config parser and the adapter import it from here, so a model the relay would refuse cannot
# pass the config check.
MODEL_PATTERN = r"[A-Za-z0-9._:-]{1,128}"
MODEL_RE = re.compile(MODEL_PATTERN)
_LABEL = re.compile(r"[A-Za-z0-9_./-]{1,64}")
_IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
_MAX_INPUT_ITEMS = 8
_MAX_ID_CHARS = 128
_MAX_MESSAGE_CHARS = 200
_ALLOWED_NOTIFICATION = "initialized"
_CLIENT_NAME = {"name": "listener_code_repro", "version": "1.0.0"}


class Verdict(NamedTuple):
    action: str  # "forward" to the child, "reply" to the client, or "close" the connection
    frame: bytes | None
    reason: str


class _Invalid(Exception):
    pass


def _dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _label(value):
    """A method name that is safe to log; anything else is reported as `invalid`."""
    return value if type(value) is str and _LABEL.fullmatch(value) else "invalid"


def _error(ident, code, message):
    return _dump({"id": ident, "error": {"code": code, "message": message}})


def _reject_constant(_):
    raise ValueError("invalid constant")


def _valid_id(ident):
    return type(ident) is int or (type(ident) is str and 1 <= len(ident) <= _MAX_ID_CHARS)


def _thread_start(params, workspace):
    if type(params) is not dict:
        raise _Invalid()
    model = params.get("model")
    if type(model) is not str or not MODEL_RE.fullmatch(model):
        raise _Invalid()
    return {"model": model, "cwd": workspace, "sandbox": "read-only", "approvalPolicy": "never",
            "ephemeral": True, "config": copy.deepcopy(LOCKED_CONFIG)}


def _input_item(item):
    if type(item) is not dict:
        raise _Invalid()
    kind = item.get("type")
    if kind == "text" and type(item.get("text")) is str:
        return {"type": "text", "text": item["text"]}
    if kind == "image" and type(item.get("url")) is str:
        head, separator, body = item["url"].partition(";base64,")
        if separator and body and head.startswith("data:") and head[5:] in _IMAGE_MIMES:
            return {"type": "image", "url": item["url"]}
    raise _Invalid()


def _turn_start(params):
    if type(params) is not dict:
        raise _Invalid()
    thread, items = params.get("threadId"), params.get("input")
    if (type(thread) is not str or not 1 <= len(thread) <= _MAX_ID_CHARS
            or type(items) is not list or not 1 <= len(items) <= _MAX_INPUT_ITEMS):
        raise _Invalid()
    rebuilt = {"threadId": thread, "input": [_input_item(item) for item in items],
               "approvalPolicy": "never", "sandboxPolicy": dict(_SANDBOX_POLICY)}
    if "outputSchema" in params:
        if type(params["outputSchema"]) is not dict:
            raise _Invalid()
        rebuilt["outputSchema"] = params["outputSchema"]
    return rebuilt


def _request(ident, method, params, workspace):
    if method not in _METHODS:
        LOG.info("relay refused method=%s", _label(method))
        return Verdict("reply", _error(ident, -32601, "Method not available"), "method_refused")
    try:
        if method == "initialize":
            if type(params) is not dict:
                raise _Invalid()
            rebuilt = {"clientInfo": dict(_CLIENT_NAME), "capabilities": {"experimentalApi": True}}
        elif method == "account/read":
            rebuilt = {"refreshToken": False}
        elif method == "thread/start":
            rebuilt = _thread_start(params, workspace)
        else:
            rebuilt = _turn_start(params)
    except _Invalid:
        LOG.info("relay refused params method=%s", method)
        return Verdict("reply", _error(ident, -32602, "Invalid params"), "params_refused")
    return Verdict("forward", _dump({"id": ident, "method": method, "params": rebuilt}), method)


def _response(message):
    """Only a refusal of a server request may travel back: an `error` and no `result`."""
    error = message.get("error")
    if "result" in message or type(error) is not dict:
        return Verdict("close", None, "response_refused")
    code, text = error.get("code"), error.get("message")
    if type(code) is not int or type(text) is not str:
        return Verdict("close", None, "response_refused")
    return Verdict("forward", _error(message["id"], code, text[:_MAX_MESSAGE_CHARS]), "response")


def filter_client_line(line, workspace):
    """Decide what to do with one client line (without its newline). Pure: no I/O, no logging of bodies."""
    try:
        message = json.loads(line, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return Verdict("close", None, "invalid_json")
    if type(message) is not dict:
        return Verdict("close", None, "not_an_object")
    has_id, method = "id" in message, message.get("method")
    if "method" in message:
        if type(method) is not str:
            return Verdict("close", None, "invalid_method")
        if not has_id:
            if method == _ALLOWED_NOTIFICATION:
                return Verdict("forward", _dump({"method": method}), method)
            LOG.info("relay refused notification=%s", _label(method))
            return Verdict("close", None, "notification_refused")
        if not _valid_id(message["id"]):
            return Verdict("close", None, "invalid_id")
        return _request(message["id"], method, message.get("params"), workspace)
    if has_id and _valid_id(message["id"]):
        return _response(message)
    return Verdict("close", None, "invalid_message")


class _TooLong(Exception):
    pass


def _read_line(stream, limit):
    """One line without its newline; None at end of stream (a partial last line is dropped)."""
    line = stream.readline(limit + 1)
    if line.endswith(b"\n"):
        return line[:-1]
    if len(line) > limit:
        raise _TooLong()
    return None


class _Sink:
    """A stream that two threads may write to; every frame is written whole and flushed."""

    def __init__(self, stream):
        self._stream = stream
        self._lock = threading.Lock()

    def send(self, frame):
        with self._lock:
            self._stream.write(frame + b"\n")
            self._stream.flush()


class Relay:
    def __init__(self, client_in, client_out, child, workspace):
        self._client_in = client_in
        self._client = _Sink(client_out)
        self._child = child
        self._server = _Sink(child.stdin)
        self._workspace = workspace
        self._done = threading.Event()
        self._lock = threading.Lock()
        self.reason = None

    def _finish(self, reason):
        with self._lock:
            if self.reason is None:
                self.reason = reason
        self._done.set()

    def _from_client(self):
        try:
            while True:
                line = _read_line(self._client_in, CLIENT_LINE_LIMIT)
                if line is None:
                    return self._finish("client_closed")
                verdict = filter_client_line(line, self._workspace)
                if verdict.action == "forward":
                    self._server.send(verdict.frame)
                elif verdict.action == "reply":
                    self._client.send(verdict.frame)
                else:
                    return self._finish(verdict.reason)
        except _TooLong:
            self._finish("client_line_too_long")
        except (OSError, ValueError):
            self._finish("client_io")

    def _from_server(self):
        try:
            while True:
                line = _read_line(self._child.stdout, SERVER_LINE_LIMIT)
                if line is None:
                    return self._finish("server_closed")
                self._client.send(line)
        except _TooLong:
            self._finish("server_line_too_long")
        except (OSError, ValueError):
            self._finish("server_io")

    def _stop_child(self, graceful):
        if graceful:
            try:
                self._child.stdin.close()
                self._child.wait(timeout=GRACE_S)
                return
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        try:
            self._child.kill()
            self._child.wait(timeout=GRACE_S)
        except (OSError, subprocess.SubprocessError):
            pass

    def _guarded(self, pump):
        try:
            pump()
        finally:
            # A pump that ended without a reason must not leave the relay waiting for ever.
            self._finish("internal_error")

    def run(self):
        for pump in (self._from_client, self._from_server):
            threading.Thread(target=self._guarded, args=(pump,), daemon=True).start()
        self._done.wait()
        # A client that hangs up cleanly gets a short grace period; every other end is a kill.
        self._stop_child(graceful=self.reason == "client_closed")
        if self.reason != "client_closed":
            LOG.warning("relay closed reason=%s", self.reason)
            return 1
        return 0


def _command(codex):
    return [codex, "app-server"]


def _spawn(codex, workspace):
    return subprocess.Popen(_command(codex), stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=workspace)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--codex", required=True, help="absolute path of the pinned codex launcher")
    parser.add_argument("--workspace", required=True, help="absolute path of the empty read-only workspace")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(levelname)s %(name)s %(message)s")
    if not PurePosixPath(args.codex).is_absolute() or not PurePosixPath(args.workspace).is_absolute():
        parser.error("--codex and --workspace must be absolute POSIX paths")
    try:
        child = _spawn(args.codex, args.workspace)
    except OSError:
        LOG.error("relay could not start the App Server")
        return 1
    return Relay(sys.stdin.buffer, sys.stdout.buffer, child, args.workspace).run()


if __name__ == "__main__":
    status = main()
    logging.shutdown()
    # A pump thread may still be blocked reading a pipe; a normal interpreter exit would then wait for
    # the buffer lock it holds. Every frame is already flushed and the child is already stopped.
    os._exit(status)
