"""Build a bounded repro input and expose only its proven source references."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import logging
from time import monotonic
from typing import Mapping

from agentfleet_common.ai_transport import redact as redact_provider

from . import code_repro_store
from .assistant_errors import ToolDenied, ToolUnavailable
from .assistant_local import MAX_IMAGE_BYTES
from .code_repro_trace import NULL_TRACE
from .code_tools import CaseTools, ToolError, error_envelope
from .issue_format import redact_public_ticket_text
from .models import IncomingMessage
from .provider import _image_mime
from .store import _to_message


LOG = logging.getLogger(__name__)
_MAX_SOURCES_BYTES = 1024 * 1024
_MAX_SOURCE_COUNT = 256
_MAX_TEXT_TOOL_BYTES = 64 * 1024
_INPUT_TOOL_NAMES = frozenset({"get_messages", "get_image", "get_ticket"})
_CODE_TOOL_NAMES = frozenset({"find_modules", "get_module", "search_code", "read_file", "list_dir", "file_history"})
_TOOL_OUTCOMES = frozenset({
    "bad_args", "denied", "out_of_scope", "not_found", "not_text", "too_large", "timeout", "truncated",
    "cancelled", "git_failed", "sha_missing", "redact_failed", "unavailable",
})
_SCHEMAS = (
    {"type": "function", "function": {"name": "get_messages",
      "description": "Read case messages by the exact source refs shown in the case packet.",
      "parameters": {"type": "object", "properties": {"ids": {
          "type": "array", "items": {"type": "integer", "minimum": 1}, "minItems": 1, "maxItems": 20}},
          "required": ["ids"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "get_image",
      "description": "Read the image for an exact case source ref with has_image=true.",
      "parameters": {"type": "object", "properties": {"image_id": {"type": "string"}},
                     "required": ["image_id"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "get_ticket",
      "description": "Read only this followup case's already proven ticket.",
      "parameters": {"type": "object", "properties": {"number": {"type": "integer", "minimum": 1}},
                     "required": ["number"], "additionalProperties": False}}},
)


class CaseInputError(ValueError):
    """The durable source receipt cannot establish safe input to the worker."""


def _clean(text):
    return redact_public_ticket_text(redact_provider(text))


@dataclass(frozen=True)
class ReproCase:
    job_id: str
    kind: str
    repo: str
    issue_number: int | None
    facts: Mapping[str, str]
    sources: tuple[tuple[int, IncomingMessage], ...]
    images_available: bool

    def source_map(self):
        return dict(self.sources)

    def _message(self, ref, message, refs):
        return dict(ref=ref, received_at=message.received_at.isoformat(),
                    reply_to_ref=refs.get((message.chat_id, message.reply_to_id)),
                    has_image=bool(self.images_available and message.has_image), text=_clean(message.text))

    def messages(self, ids):
        by_ref = self.source_map()
        if (type(ids) is not list or not 1 <= len(ids) <= 20
                or any(type(ref) is not int or ref not in by_ref for ref in ids)):
            raise ToolError("denied")
        refs = {(item.chat_id, item.message_id): ref for ref, item in self.sources}
        return [self._message(ref, by_ref[ref], refs) for ref in dict.fromkeys(ids)]

    def model_context(self):
        refs = {(item.chat_id, item.message_id): ref for ref, item in self.sources}
        sources = []
        for ref, message in self.sources:
            row = self._message(ref, message, refs)
            text = row.pop("text")
            row.update(excerpt=text[:300], excerpt_truncated=len(text) > 300)
            sources.append(row)
        result = {"intent": self.kind, "source_refs": sources, "facts": dict(self.facts)}
        if self.issue_number is not None:
            result["ticket_number"] = self.issue_number
        return result


def _source_keys(value):
    if (type(value) is not list or not 1 <= len(value) <= _MAX_SOURCE_COUNT
            or any(type(key) is not list or len(key) != 2
                   or type(key[0]) is not int or key[0] == 0 or type(key[1]) is not int or key[1] <= 0
                   for key in value)):
        raise CaseInputError("source_unavailable")
    keys = [tuple(key) for key in value]
    if len(set(keys)) != len(keys):
        raise CaseInputError("source_unavailable")
    return keys


def _check_create(connection, job, keys, config):
    intent = connection.execute("SELECT * FROM rules_creation_intents WHERE intent_id=?",
                                (job["intent_id"],)).fetchone()
    if (intent is None or intent["state"] != "parked" or intent["write_kind"] is not None
            or intent["repo"].casefold() != job["repo"].casefold()
            or (intent["batch_id"], intent["batch_ordinal"]) != (job["batch_id"], job["batch_ordinal"])
            or hashlib.sha256(intent["plan"].encode()).hexdigest() != intent["plan_sha"]):
        raise CaseInputError("source_unavailable")
    plan = json.loads(intent["plan"])
    if (plan.get("preview") != (config.mode == "dry-run") or plan["intent"] not in ("bug", "task")
            or keys != _source_keys(plan["originals"])
            or keys[0] != (intent["source_chat_id"], intent["anchor_message_id"])):
        raise CaseInputError("source_unavailable")
    topic = connection.execute("SELECT source_chat_id,status,phase FROM rules_topics WHERE topic_id=?",
                                (intent["topic_id"],)).fetchone()
    if topic is None or tuple(topic) != (intent["source_chat_id"], "OPEN", "CREATE_CLAIMED"):
        raise CaseInputError("source_unavailable")
    if intent["batch_id"] is not None:
        group = connection.execute("SELECT status FROM rules_batch_groups WHERE batch_id=? AND ordinal=?",
                                   (intent["batch_id"], intent["batch_ordinal"])).fetchone()
        if group is None or group[0] != "REPRO":
            raise CaseInputError("source_unavailable")
    links = connection.execute("""SELECT ref,chat_id,message_id,role,digest FROM rules_creation_sources
        WHERE intent_id=? AND owned=1 ORDER BY ref""", (intent["intent_id"],)).fetchall()
    registered = connection.execute("""SELECT ref,chat_id,message_id FROM rules_sources
        WHERE topic_id=? ORDER BY ref""", (intent["topic_id"],)).fetchall()
    by_key = {tuple(row[1:3]): (row[0], row[4]) for row in links}
    if (set(keys) != by_key.keys()
            or [tuple(row[:3]) for row in links] != [tuple(row) for row in registered]
            or [list(row) for row in registered] != plan["snapshot"]["sources"]
            or any(row[1] != (plan["ops_chat_id"] if row[3] == "ops" else intent["source_chat_id"])
                   for row in links)):
        raise CaseInputError("source_unavailable")
    facts = {key: field["value"] for key, field in plan["present"].items()}
    refs = [by_key[key] for key in keys]
    return plan["intent"], facts, refs, intent["source_chat_id"]


def _check_followup(connection, job, keys):
    chat = job["append_chat_id"]
    number = job["issue_number"]
    authority = (chat, job["append_message_id"])
    wanted = f"https://github.com/{job['repo']}/issues/{number}"
    proof = connection.execute("""SELECT a.topic_id FROM rules_append_completions a
        JOIN rules_comments c ON c.chat_id=a.chat_id AND c.message_id=a.message_id
        JOIN messages m ON m.chat_id=a.chat_id AND m.message_id=a.message_id
        WHERE a.chat_id=? AND a.message_id=? AND a.status='done' AND c.status='done'
          AND c.repo=? COLLATE NOCASE AND c.issue_number=? AND c.result>0
          AND m.issue_number=c.issue_number AND m.issue_url=? COLLATE NOCASE AND m.decision='followup'""",
        (*authority, job["repo"], number, wanted)).fetchone()
    root = connection.execute("""SELECT type,summary FROM messages WHERE chat_id=? AND issue_number=?
        AND issue_url=? COLLATE NOCASE AND github_called_at IS NOT NULL AND decision='issue'
        AND type IN ('bug','task') ORDER BY message_id LIMIT 1""", (chat, number, wanted)).fetchone()
    if proof is None or root is None or authority not in keys:
        raise CaseInputError("source_unavailable")
    related = {tuple(row) for row in connection.execute("""SELECT chat_id,message_id FROM rules_sources
        WHERE topic_id=?""", (proof[0],))}
    if not set(keys) <= related | {authority}:
        raise CaseInputError("source_unavailable")
    return root[0], {"summary": root[1] or ""}, [(index, None) for index in range(1, len(keys) + 1)], chat


def copy_case(connection, config, job, *, allow_images=False):
    """Copy one claim's actual source messages while its SQLite transaction is held."""
    from .rules_evaluation import _source_evidence_id

    try:
        keys = _source_keys(json.loads(job["source_refs"]))
        if job["repo"].casefold() != config.gh_repo.casefold():
            raise CaseInputError("source_unavailable")
        if job["kind"] == "create":
            kind, facts, refs, chat = _check_create(connection, job, keys, config)
        else:
            kind, facts, refs, chat = _check_followup(connection, job, keys)
        telegram = config.telegram
        if (chat == telegram.ops_chat_id or not (telegram.listen_all_groups or chat in telegram.chat_ids)
                or any(key[0] not in (chat, telegram.ops_chat_id) for key in keys)):
            raise CaseInputError("source_unavailable")
        messages, total_bytes = [], 0
        for (ref, digest), key in zip(refs, keys):
            row = connection.execute("""SELECT *,length(CAST(text AS BLOB)) AS source_bytes FROM messages
                WHERE chat_id=? AND message_id=? AND length(CAST(text AS BLOB))<=?""",
                (*key, _MAX_SOURCES_BYTES - total_bytes)).fetchone()
            if row is None:
                raise CaseInputError("source_unavailable")
            total_bytes += row["source_bytes"]
            message = _to_message(row)
            if digest is not None and _source_evidence_id(message) != digest:
                raise CaseInputError("source_unavailable")
            messages.append((ref, message))
        if any(not isinstance(key, str) or not isinstance(value, str) for key, value in facts.items()):
            raise CaseInputError("source_unavailable")
    except (KeyError, TypeError, ValueError, IndexError):
        raise CaseInputError("source_unavailable") from None
    return ReproCase(job["job_id"], kind, job["repo"], job["issue_number"],
                     {key: _clean(value) for key, value in facts.items()}, tuple(messages), allow_images)


class ReproCaseTools:
    def __init__(self, case, readers, pins, catalog, *, cancel, store, job, image_loader, ticket_loader, timeout_s):
        self.case, self.pins, self.catalog = case, pins, catalog
        self._cancel, self._store = cancel, store
        self._job, self._epoch = job["job_id"], job["worker_epoch"]
        self._image_loader, self._ticket_loader = image_loader, ticket_loader
        self._timeout_s = timeout_s
        self._refs = case.source_map()
        self._code = CaseTools(readers, pins, catalog, cancel=cancel)
        self.calls = 0
        # Step 1's result, read by run_turn; None when step 1 did not run.
        self.seed = None
        # "seed" while step 1 runs its commands, "model" for the model's. Only the trace reads it.
        self.phase = "model"
        self.trace = NULL_TRACE

    @property
    def ledger(self):
        return self._code.ledger

    @property
    def searched_scope(self):
        return self._code.searched_scope

    @property
    def selected_modules(self):
        return {target: tuple(sorted(ids)) for target, ids in self.catalog.expand_links(self._code._selected).items()}

    @property
    def files_read(self):
        return self._code.files_read

    @property
    def lines_read(self):
        return self._code.lines_read

    def normalized(self, name, args):
        """The arguments as they will run and the repairs made; the call as sent when they cannot run."""
        if isinstance(name, str) and name in _CODE_TOOL_NAMES:
            return self._code.normalized(name, args)
        return args, []

    def read_excerpt(self, target, path, first, last):
        return self._code._read_excerpt(target, path, first, last)

    def schemas(self):
        enabled = {"get_messages"}
        if self.case.images_available:
            enabled.add("get_image")
        if self.case.issue_number is not None and self._ticket_loader is not None:
            enabled.add("get_ticket")
        return (*self._code.schemas(), *(schema for schema in _SCHEMAS if schema["function"]["name"] in enabled))

    def signature(self, name, args):
        if isinstance(name, str) and name in _CODE_TOOL_NAMES:
            return self._code.signature(name, args)
        name = name if isinstance(name, str) and name in _INPUT_TOOL_NAMES else "unknown"
        try:
            value = json.dumps((self._job, name, args), ensure_ascii=True, sort_keys=True, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            value = name
        return hashlib.sha256(value.encode()).hexdigest()

    def _image(self, identifier):
        if not isinstance(identifier, str) or not identifier.isascii() or not identifier.isdecimal() or len(identifier) > 3:
            raise ToolError("bad_args")
        source = self._refs.get(int(identifier))
        if (not self.case.images_available or source is None or not source.has_image
                or self._image_loader is None
                or isinstance(source.image_size, int) and source.image_size > MAX_IMAGE_BYTES):
            raise ToolError("denied")
        with self._cancel.watch("image", self._timeout_s):
            data = self._image_loader(source, cancel=self._cancel)
        if isinstance(data, tuple):
            data = data[0] if data else None
        if type(data) is not bytes or len(data) > MAX_IMAGE_BYTES:
            raise ToolError("unavailable")
        encoded = base64.b64encode(data).decode("ascii")
        mime = _image_mime(encoded)
        if mime is None:
            raise ToolError("unavailable")
        return dict(image_id=identifier, mime=mime, bytes_base64=encoded)

    def _ticket(self, number):
        if (type(number) is not int or number != self.case.issue_number or self._ticket_loader is None):
            raise ToolError("denied")
        with self._cancel.watch("ticket", self._timeout_s):
            ticket = self._ticket_loader(self.case.repo, number, cancel=self._cancel)
        if (type(ticket) is not dict or ticket.get("number") != number
                or str(ticket.get("repo", "")).casefold() != self.case.repo.casefold()
                or ticket.get("state") not in ("open", "closed")):
            raise ToolError("unavailable")
        data = {key: _clean(ticket[key]) for key in ("title", "body")
                if isinstance(ticket.get(key), str) and (key != "body" or not ticket.get("body_truncated"))}
        return dict(data, number=number, state=ticket["state"])

    def _input(self, name, args):
        if type(args) is not dict:
            raise ToolError("bad_args")
        if name == "get_messages" and args.keys() == {"ids"}:
            data = self.case.messages(args["ids"])
        elif name == "get_image" and args.keys() == {"image_id"}:
            return self._image(args["image_id"])
        elif name == "get_ticket" and args.keys() == {"number"}:
            data = self._ticket(args["number"])
        else:
            raise ToolError("bad_args")
        if len(json.dumps(data, ensure_ascii=False).encode("utf-8")) > _MAX_TEXT_TOOL_BYTES:
            raise ToolError("too_large")
        return data

    def _trace(self, tool, args, response, started_at, latency_ms):
        """Best-effort record for the admin trace, written after the call's transaction has closed."""
        try:
            shown = self.normalized(tool, args)[0] if tool in _CODE_TOOL_NAMES else args
            if response["tool"] != tool:
                shown = {key: shown[key] for key in ("target", "path", "scope") if key in shown}
            self.trace.tool_call(self.phase, response["tool"], shown, response, started_at, latency_ms,
                                 list(response.get("normalized", ())))
        except Exception:
            LOG.warning("code repro trace unavailable")

    def call(self, name, args, *, record_read=True):
        started = monotonic()
        started_at = self._store.clock().timestamp()
        tool = name if isinstance(name, str) and name in _INPUT_TOOL_NAMES | _CODE_TOOL_NAMES else "unknown"
        signature = self.signature(tool, args)
        try:
            if self._cancel.is_set():
                raise ToolError("cancelled")
            if tool in _INPUT_TOOL_NAMES:
                response = {"tool": tool, "ok": True, "untrusted_data": self._input(tool, args)}
            else:
                response = self._code.call(tool, args, record_read=record_read)
        except ToolError as error:
            response = error_envelope(tool, error)
        except ToolDenied:
            response = {"tool": tool, "ok": False, "error": "denied"}
        except (ToolUnavailable, OSError, TimeoutError, UnicodeError):
            response = {"tool": tool, "ok": False, "error": "unavailable"}
        if self._cancel.is_set():
            return {"tool": tool, "ok": False, "error": "cancelled"}
        outcome = "ok" if response["ok"] else response.get("error")
        if outcome not in _TOOL_OUTCOMES | {"ok"}:
            outcome = "unavailable"
        elapsed_ms = max(0, int((monotonic() - started) * 1000))
        with self._store.transaction() as connection:
            saved = code_repro_store.record_tool_call(
                connection, self._job, self._epoch, seq=self.calls, tool=response["tool"], outcome=outcome,
                signature=signature, elapsed_ms=elapsed_ms, now=self._store.clock())
        if not saved:
            raise RuntimeError("repro tool lost job ownership")
        self.calls += 1
        self._trace(tool, args, response, started_at, elapsed_ms)
        return response
