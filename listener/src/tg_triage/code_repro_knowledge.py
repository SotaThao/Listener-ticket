"""Pin trusted Knowledge MCP guidance and the reviewed Nexora module catalog."""

import copy
import hashlib
import hmac
import json
import os
import queue
import re
import stat
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .code_catalog import Catalog, CatalogError, _invalid_constant, _unique_keys, load_document


_ROLE = "repro"
_ROUTE = "code-repro"
_SOURCE = "nexora-modules"
_SOURCE_REPO = "listener-ticket"
_SHA = re.compile(r"[0-9a-f]{40}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_TASK_ID = re.compile(r"[A-Za-z0-9._#-]{1,80}")
_REPO_ID = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)?")
_MODULE_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,119}")
_TOOLS = {"rule": ("get_rule", "name"), "skill": ("get_skill", "name"),
          "doc": ("get_doc", "id"), "role": ("get_role", "role")}
_MAX_MESSAGE = 262_144
_MAX_PACK = 8 * 1024 * 1024
_MAX_MODULES = 512
_MAX_DOCS = 32
_MAX_PAGES = 32
_MAX_GUIDANCE = 128 * 1024
_CALL_TIMEOUT = 5
_SESSION_TIMEOUT = 90


class KnowledgeError(RuntimeError):
    """A log-safe condition for the worker's normal technical fallback."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class KnowledgeBundle:
    sha: str
    catalog: Catalog
    guidance: str
    mode: str
    catalog_repo_sha: str


def _require(condition, code="knowledge_invalid"):
    if not condition:
        raise KnowledgeError(code)


def _cancelled(cancel):
    if cancel is not None and cancel():
        raise KnowledgeError("cancelled")


def _absolute(path, *, directory=False):
    try:
        path = Path(path)
        _require(path.is_absolute() and path.resolve(strict=True) == path, "knowledge_config")
        info = path.stat()
        kind = stat.S_ISDIR if directory else stat.S_ISREG
        _require(kind(info.st_mode), "knowledge_config")
        if os.name == "posix":
            _require(not info.st_mode & 0o022 and info.st_uid in (0, os.getuid()), "knowledge_config")
        return path
    except KnowledgeError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError):
        raise KnowledgeError("knowledge_config") from None


def _read_pack(path):
    path = _absolute(path)
    try:
        options = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        options |= getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, options), "rb") as stream:
            before = os.fstat(stream.fileno())
            _require(stat.S_ISREG(before.st_mode) and before.st_size <= _MAX_PACK)
            if os.name == "posix":
                _require(not before.st_mode & 0o022 and before.st_uid in (0, os.getuid()))
            raw = stream.read(_MAX_PACK + 1)
            after = os.fstat(stream.fileno())
            _require((before.st_mtime_ns, before.st_ctime_ns, before.st_size) ==
                     (after.st_mtime_ns, after.st_ctime_ns, len(raw)) and len(raw) <= _MAX_PACK)
            return raw
    except OSError:
        raise KnowledgeError("knowledge_unavailable") from None


def _decode(raw):
    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_keys, parse_constant=_invalid_constant)
    except (CatalogError, UnicodeError, ValueError, RecursionError):
        raise KnowledgeError("knowledge_invalid") from None
    _require(isinstance(result, dict))
    return result


class _Stdio:
    """One sequential child process with bounded replies and a cancellable wait."""

    def __init__(self, settings, cancel):
        self.cancel = cancel
        self.deadline = time.monotonic() + _SESSION_TIMEOUT
        self.responses = queue.Queue(maxsize=2)
        self.overflow = threading.Event()
        self.identifier = 0
        code_dir = _absolute(settings.knowledge_code_dir, directory=True)
        config = _absolute(settings.knowledge_config)
        package = _absolute(code_dir / "knowledge_mcp", directory=True)
        for name in ("__init__.py", "server.py"):
            _absolute(package / name)
        for file in package.glob("*.py"):
            _absolute(file)
        env = {name: os.environ[name] for name in ("SystemRoot", "WINDIR") if name in os.environ}
        env.update(PYTHONPATH=str(code_dir), PYTHONNOUSERSITE="1", PYTHONSAFEPATH="1",
                   KNOWLEDGE_MCP_AGENT="tg-triage-repro")
        _cancelled(cancel)
        try:
            self.process = subprocess.Popen(
                [sys.executable, "-B", "-m", "knowledge_mcp.server", "--config", str(config)],
                cwd=code_dir, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, shell=False,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except OSError:
            raise KnowledgeError("knowledge_unavailable") from None
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            while True:
                line = self.process.stdout.readline(_MAX_MESSAGE + 1)
                self.responses.put_nowait(line)
                if not line or len(line) > _MAX_MESSAGE:
                    return
        except (OSError, queue.Full, ValueError):
            self.overflow.set()

    def __enter__(self):
        return self

    def __exit__(self, *_exception):
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=2)
        finally:
            self.reader.join(timeout=0.25)
            self.process.stdout.close()

    def _send(self, message):
        _cancelled(self.cancel)
        try:
            payload = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            _require(len(payload) < 4096)
            self.process.stdin.write(payload + b"\n")
            self.process.stdin.flush()
        except (OSError, ValueError, UnicodeError):
            raise KnowledgeError("knowledge_unavailable") from None

    def request(self, method, params):
        self.identifier += 1
        self._send(dict(jsonrpc="2.0", id=self.identifier, method=method, params=params))
        started = time.monotonic()
        while True:
            _cancelled(self.cancel)
            _require(not self.overflow.is_set())
            remaining = min(started + _CALL_TIMEOUT, self.deadline) - time.monotonic()
            _require(remaining > 0, "knowledge_timeout")
            try:
                line = self.responses.get(timeout=min(0.05, remaining))
                break
            except queue.Empty:
                continue
        _require(bool(line), "knowledge_unavailable")
        _require(len(line) <= _MAX_MESSAGE and line.endswith(b"\n"))
        reply = _decode(line)
        _require(reply.get("jsonrpc") == "2.0" and type(reply.get("id")) is int
                 and reply["id"] == self.identifier)
        _require("error" not in reply and isinstance(reply.get("result"), dict), "knowledge_unavailable")
        return reply["result"]

    def initialize(self):
        reply = self.request("initialize", dict(
            protocolVersion="2025-11-25", capabilities={},
            clientInfo=dict(name="tg-triage-repro", version="1"),
        ))
        _require(reply.get("protocolVersion") in ("2025-11-25", "2025-06-18")
                 and isinstance(reply.get("serverInfo"), dict)
                 and reply["serverInfo"].get("name") == "knowledge"
                 and isinstance(reply.get("capabilities"), dict) and "tools" in reply["capabilities"])
        self._send(dict(jsonrpc="2.0", method="notifications/initialized"))

    def tool(self, name, /, **arguments):
        reply = self.request("tools/call", dict(name=name, arguments=arguments))
        _require(reply.get("isError") is False, "knowledge_unavailable")
        result = reply.get("structuredContent")
        _require(isinstance(result, dict))
        return result


def _route_info(reply, task_id, expected_sha):
    sha = reply.get("sha")
    _require(isinstance(sha, str) and _SHA.fullmatch(sha) and (not expected_sha or sha == expected_sha)
             and reply.get("task_id") == task_id and reply.get("role") == _ROLE
             and reply.get("matched_routes") == [_ROUTE])
    card = reply.get("role_card")
    reads = reply.get("must_read")
    _require(isinstance(card, dict) and isinstance(card.get("desc"), str) and card["desc"].strip()
             and isinstance(reads, list) and 0 < len(reads) <= _MAX_DOCS)
    found = set()
    for item in reads:
        _require(isinstance(item, dict) and isinstance(item.get("kind"), str)
                 and item["kind"] in _TOOLS and isinstance(item.get("id"), str)
                 and 0 < len(item["id"]) <= 1024 and type(item.get("size")) is int
                 and 0 <= item["size"] <= _MAX_GUIDANCE)
        pair = item["kind"], item["id"]
        _require(pair not in found)
        found.add(pair)
    return sha, card["desc"], reads


def _page_text(result, *, kind, ident, sha, page):
    _require(isinstance(result, dict) and result.get("id") == ident
             and result.get("kind") == kind and result.get("tier") == "authoritative"
             and result.get("untrusted") in (None, False) and result.get("sha") == sha
             and result.get("section") is None and type(result.get("page")) is int
             and result["page"] == page and type(result.get("pages")) is int
             and page <= result["pages"] <= _MAX_PAGES and isinstance(result.get("content"), str))
    _require(kind != "skill" or result.get("part") == "SKILL.md")
    more = page < result["pages"]
    _require(result.get("next") == ({"page": page + 1} if more else None))
    return result["content"], result["pages"]


def _read_document(client, entry, sha):
    kind, ident = entry["kind"], entry["id"]
    tool, field = _TOOLS[kind]
    count = _MAX_PAGES
    for page in range(1, _MAX_PAGES + 1):
        args = {field: ident}
        if kind != "role":
            args["page"] = page
        result = client.tool(tool, **args)
        if kind == "role":
            result = result.get("document")
        _, actual_count = _page_text(result, kind=kind, ident=ident, sha=sha, page=page)
        if page == 1:
            count = actual_count
        _require(count == actual_count and (kind != "role" or count == 1))
        yield result
        if page == count:
            break


def _guidance(sha, description, reads, documents, cancel):
    segments = [description]
    size = len(description.encode("utf-8"))
    for entry, rows in zip(reads, documents, strict=True):
        _cancelled(cancel)
        kind, ident = entry["kind"], entry["id"]
        contents = []
        count = None
        for page, result in enumerate(rows, 1):
            _cancelled(cancel)
            text, actual_count = _page_text(result, kind=kind, ident=ident, sha=sha, page=page)
            if count is None:
                count = actual_count
            _require(count == actual_count)
            size += len(text.encode("utf-8"))
            _require(size <= _MAX_GUIDANCE)
            contents.append(text)
        _require(count == len(contents) and sum(len(text.encode("utf-8")) for text in contents) == entry["size"])
        segments.append(f"## {kind}: {ident}\n\n" + "".join(contents))
    return "\n\n".join(segments)


def _module_records(client):
    cursor = None
    seen_cursors = set()
    seen_ids = set()
    for _ in range((_MAX_MODULES + 49) // 50):
        listing = client.tool("list", kind="module", **({"cursor": cursor} if cursor is not None else {}))
        items = listing.get("items")
        _require(isinstance(items, list) and 0 < len(items) <= 50)
        for item in items:
            _require(isinstance(item, dict) and item.get("tier") == "reference")
            ident = item.get("id")
            _require(isinstance(ident, str) and _MODULE_ID.fullmatch(ident)
                     and ident not in seen_ids and len(seen_ids) < _MAX_MODULES)
            seen_ids.add(ident)
            entry = client.tool("get_module", id=ident)
            _require(entry.get("id") == ident)
            yield entry
        cursor = listing.get("next_cursor")
        if cursor is None:
            return
        _require(isinstance(cursor, str) and cursor and len(cursor) <= 64 and cursor not in seen_cursors)
        seen_cursors.add(cursor)
    raise KnowledgeError("knowledge_invalid")


def _catalog(records, mode, cancel):
    metadata, repo_sha = None, None
    seen = set()
    partitions = {"be": [], "webapp": [], "app": []}
    for record in records:
        _cancelled(cancel)
        _require(isinstance(record, dict) and record.get("tier") == "reference"
                 and record.get("untrusted") is True and record.get("repo") == _SOURCE_REPO
                 and record.get("source") == _SOURCE)
        ident = record.get("id")
        sha = record.get("repo_sha")
        identity = record.get("catalog")
        platforms = record.get("platforms")
        _require(isinstance(ident, str) and _MODULE_ID.fullmatch(ident)
                 and ident not in seen and len(seen) < _MAX_MODULES and isinstance(sha, str)
                 and _SHA.fullmatch(sha) and isinstance(identity, dict) and isinstance(platforms, dict)
                 and platforms and platforms.keys() <= partitions.keys())
        if repo_sha is None:
            repo_sha = sha
            metadata = identity
        _require(repo_sha == sha and metadata == identity)
        seen.add(ident)
        for platform, module in platforms.items():
            _require(isinstance(module, dict) and module.get("id") == ident)
            partitions[platform].append(module)
    _require(metadata is not None and all(partitions.values()) and isinstance(metadata.get("be"), dict)
             and isinstance(metadata.get("fe"), dict) and metadata["fe"].keys() == {"webapp", "app"}
             and all(isinstance(value, dict) for value in metadata["fe"].values()))
    document = copy.deepcopy(metadata)
    document["be"]["modules"] = sorted(partitions["be"], key=lambda item: item["id"])
    for platform, section in document["fe"].items():
        section["modules"] = sorted(partitions[platform], key=lambda item: item["id"])
    try:
        return load_document(document, source=f"knowledge_{mode}"), repo_sha
    except CatalogError:
        raise KnowledgeError("knowledge_invalid") from None

def _from_server(settings, task_id, repo, sha, cancel):
    with _Stdio(settings, cancel) as client:
        client.initialize()
        reply = client.tool("route", task_id=task_id, role=_ROLE, repo=repo, routes=[_ROUTE],
                            task="Tái hiện lỗi nghiệp vụ từ code đã ghim.", **({"sha": sha} if sha else {}))
        pinned, description, reads = _route_info(reply, task_id, sha)
        documents = (_read_document(client, entry, pinned) for entry in reads)
        guidance = _guidance(pinned, description, reads, documents, cancel)
        catalog, catalog_sha = _catalog(_module_records(client), "mcp", cancel)
    return KnowledgeBundle(pinned, catalog, guidance, "mcp", catalog_sha)


def _from_pack(settings, expected_sha, cancel):
    digest = settings.knowledge_pack_sha256
    _require(bool(expected_sha) and isinstance(digest, str) and _DIGEST.fullmatch(digest), "knowledge_config")
    _cancelled(cancel)
    raw = _read_pack(settings.knowledge_pack_path)
    _require(hmac.compare_digest(hashlib.sha256(raw).hexdigest(), digest), "knowledge_pack_digest")
    pack = _decode(raw)
    route = pack.get("route")
    documents = pack.get("documents")
    records = pack.get("modules")
    _require(type(pack.get("schema")) is int and pack["schema"] == 1 and isinstance(route, dict)
             and isinstance(documents, list) and isinstance(records, list))
    # Export packs are reusable across jobs. Only the snapshot, role and route remain pinned.
    pinned, description, reads = _route_info(dict(route, task_id="pack"), "pack", expected_sha)
    _require(len(documents) == len(reads) and all(isinstance(rows, list) for rows in documents))
    guidance = _guidance(pinned, description, reads, documents, cancel)
    catalog, catalog_sha = _catalog(records, "pack", cancel)
    return KnowledgeBundle(pinned, catalog, guidance, "pack", catalog_sha)


def load_knowledge(settings, *, task_id, repo, cancel=None) -> KnowledgeBundle:
    """Read only configured local Knowledge. Fall back only to an approved pinned pack."""
    sha = getattr(settings, "knowledge_sha", "") or ""
    _require(isinstance(task_id, str) and _TASK_ID.fullmatch(task_id)
             and isinstance(repo, str) and len(repo) <= 240 and _REPO_ID.fullmatch(repo)
             and isinstance(sha, str) and (not sha or _SHA.fullmatch(sha)), "knowledge_config")
    _cancelled(cancel)
    try:
        return _from_server(settings, task_id, repo, sha, cancel)
    except KnowledgeError as error:
        if error.code == "cancelled" or not getattr(settings, "knowledge_pack_path", ""):
            raise
    except (AttributeError, TypeError, ValueError, OverflowError, OSError, RecursionError):
        if not getattr(settings, "knowledge_pack_path", ""):
            raise KnowledgeError("knowledge_invalid") from None
    try:
        return _from_pack(settings, sha, cancel)
    except (AttributeError, TypeError, ValueError, OverflowError, RecursionError):
        raise KnowledgeError("knowledge_invalid") from None
