"""Step 1 of a repro turn: the host reads the code, by fixed rules, before any model call.

The model used to choose every first argument itself, and one malformed call per tool was enough to
lose a turn. Here the host picks the module, the search strings and the lines to read from the case
text alone. Every command goes through the same `tools.call` a model command would, so scope, ledger,
call record and caps are the same, and `validate_result` accepts the lines it read as proof. The same
case text, catalog and pinned code give the same commands and the same ledger ranges.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import html
import json
import re
import time
from urllib.parse import urlsplit

from .code_catalog import CatalogError, normalize_vi
from .code_redact import contains_secret, redact_text
from .code_tools import TARGETS, GITHUB_REPOS, path_kind


SEED_MIN_SCORE = 9
SEED_MAX_MODULES = 2
SEED_MAX_QUERIES = 3
SEED_MAX_FILES = 3
SEED_WINDOW_BEFORE = 20
SEED_WINDOW_AFTER = 40
SEED_FALLBACK_LINES = 80
SEED_FALLBACK_FILES = 2
SEED_MAX_CALLS = 12
SEED_BUDGET_S = 20
SEED_MAX_EVIDENCE_BYTES = 32768
SEED_MAX_SEARCH_TARGETS = 2
SEED_MAX_HITS = 20
_QUERY_LIMIT = 200
_MESSAGE_LIMIT = 20
_FACT_ORDER = ("object", "observed", "work", "expected", "problem", "proposal", "summary")
_MODULE_PATH_FIELDS = ("controllers", "be_paths", "fe_paths", "native_paths")
_QUOTED = re.compile(r"\"([^\"\n]{4,80})\"|“([^”\n]{4,80})”")
_URL = re.compile(r"https?://[^\s<>\"'`)\]]+")
_PATHLIKE = re.compile(r"(?<![\w/:.])/[A-Za-z0-9._~%:{}\-/]{3,}")
_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{4,79}")
_VARIABLE = re.compile(r"[0-9]+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
_TOKEN = re.compile(r"(?<![\w-])[A-Za-z][A-Za-z0-9_-]{3,63}(?![\w-])")
_IDENTIFIER = re.compile(r"[a-z0-9][A-Z]|[A-Za-z][_-][A-Za-z0-9]|[A-Za-z][0-9]|[0-9][A-Za-z]")
_MARKDOWN_ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|<>~])")
_METHOD = re.compile(r"^(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|ANY|WS)\s+", re.IGNORECASE)
_WEBAPP_TERMS = r"(?:(?:ung dung|trang|tren) web(?:[ -]?app)?|web[ -]?app|trinh duyet(?: mobile)?)"
_WEBAPP_MENTION = re.compile(
    rf"\b(?:{_WEBAPP_TERMS}(?: (?:tren|bang) (?:trinh duyet )?mobile)?|mobile (?:mo|vao) {_WEBAPP_TERMS})\b"
)
_APP_MENTION = re.compile(r"\b(?:ung dung|mobile)\b|(?<![./])\bapp\b(?!/|\.\w| store\b)")
_SEGMENT_STOP = frozenset(("merchant", "public", "assets", "static", "index", "localhost", "https"))
_TOKEN_STOP = frozenset((
    "http", "https", "localhost", "undefined", "null", "true", "false", "error", "exception",
    "timeout", "payload", "response", "request", "status", "message", "button", "click",
))
_SEARCH_ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError)


@dataclass
class SeedResult:
    """What step 1 did and found. `host_evidence` is the only part the model sees."""

    status: str = "skipped"
    host_evidence: dict = field(default_factory=dict)
    calls: list = field(default_factory=list)       # [(tool, args)] in the order they ran
    signatures: list = field(default_factory=list)  # for the turn's repeat guard
    replay: list = field(default_factory=list)      # [(tool, envelope)] for the turn's progress book
    latency_ms: int = 0


def case_text(case):
    """Facts in a fixed order, then the first source messages by ref; normalized, never timestamps."""
    parts = [str(case.facts[key]) for key in _FACT_ORDER if case.facts.get(key)]
    parts += [str(value) for key, value in sorted(case.facts.items()) if key not in _FACT_ORDER and value]
    refs = sorted(ref for ref, _ in case.sources)[:_MESSAGE_LIMIT]
    if refs:
        parts += [row["text"] for row in case.messages(refs) if row.get("text")]
    text = _MARKDOWN_ESCAPE.sub(r"\1", html.unescape("\n".join(parts)))
    return " ".join(text.split())


def _clip(text, limit=_QUERY_LIMIT):
    if len(text) <= limit:
        return text
    cut = text[:limit]
    head, space, _ = cut.rpartition(" ")
    return head if space and len(head) >= limit // 2 else cut


def _static_segments(path):
    for segment in path.split("/"):
        if (_SEGMENT.fullmatch(segment) and not _VARIABLE.fullmatch(segment)
                and segment.casefold() not in _SEGMENT_STOP):
            yield segment


def _route_segments(text):
    for match in _URL.finditer(text):
        try:
            path = urlsplit(match[0].rstrip(".,;")).path
        except ValueError:
            continue
        yield from _static_segments(path)
    for match in _PATHLIKE.finditer(_URL.sub(" ", text)):
        yield from _static_segments(match[0].rstrip(".,;"))


def _anchors(module):
    """Catalog landmarks of the chosen module: FE routes and endpoints, BE entities and routes."""
    for key in ("routes", "api_endpoints", "api_routes"):
        for route in module.get(key, ()):
            yield from _static_segments(_METHOD.sub("", route.strip()).split("?", 1)[0])
    for entity in module.get("entities", ()):
        if _TOKEN.fullmatch(entity):
            yield entity


def search_strings(text, module=None):
    """Up to SEED_MAX_QUERIES literal strings: quoted text, URL segments, identifiers, catalog anchors."""
    candidates = []
    candidates += [(a or b).strip() for a, b in _QUOTED.findall(text)]
    candidates += _route_segments(text)
    candidates += [token for token in _TOKEN.findall(text)
                   if _IDENTIFIER.search(token) and token.casefold() not in _TOKEN_STOP]
    if module is not None:
        candidates += list(_anchors(module))
    chosen = []
    for candidate in candidates:
        if (candidate and len(candidate) <= _QUERY_LIMIT and not contains_secret(candidate)
                and not any(candidate in earlier for earlier in chosen)):
            chosen.append(candidate)
        if len(chosen) == SEED_MAX_QUERIES:
            break
    return chosen


def _message_platform(text):
    text = _URL.sub(" ", normalize_vi(text))
    # A web phrase can include the device used to open it.
    remaining, web_mentions = _WEBAPP_MENTION.subn(" ", text)
    if _APP_MENTION.search(remaining):
        return "both" if web_mentions else "app"
    return "webapp" if web_mentions else "both"


def pick_modules(rows, catalog, pins, *, platform="both"):
    """Pick the highest-scoring module, then one from the other repo."""
    preferred_target = {"webapp": "fe_webapp", "app": "fe_app"}.get(platform)
    ranked = sorted(
        ((target, row) for target in TARGETS if target in pins for row in rows.get(target, ())
         if type(row.get("score")) is int and row["score"] >= SEED_MIN_SCORE and type(row.get("id")) is str),
        key=lambda item: (-item[1]["score"], item[0] != preferred_target,
                          -item[1].get("matched_keyword_words", 0), TARGETS.index(item[0]), item[1]["id"]),
    )
    if not ranked:
        return []
    main_target, main = ranked[0]
    linked = catalog.expand_links({main_target: [main["id"]]})
    picked = [("main", main["score"], main_target, main["id"])]
    for target, row in ranked[1:]:
        if GITHUB_REPOS[target] != GITHUB_REPOS[main_target] and row["id"] not in linked.get(target, ()):
            picked.append(("secondary", row["score"], target, row["id"]))
            break
    return picked[:SEED_MAX_MODULES]


def _size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


class _Seed:
    def __init__(self, tools, cancel, clock):
        self.tools, self.cancel, self.clock = tools, cancel, clock
        self.started = clock()
        self.result = SeedResult()
        self.stopped = False
        self.partial = False
        self.read_limit_reached = False
        self.queries = []
        self.searches = []
        self.repeatable_reads = set()

    def spent(self):
        """True once a cap, the soft deadline or a stop request ends step 1."""
        if (len(self.result.calls) >= SEED_MAX_CALLS or self.clock() - self.started >= SEED_BUDGET_S
                or (self.cancel is not None and self.cancel.is_set())):
            self.stopped = True
            self.partial = True
        return self.stopped

    def call(self, tool, args):
        if self.spent():
            return None
        self.result.calls.append((tool, dict(args)))
        if tool == "search_code":
            # A failed call has no cursor and has not covered its scope.
            search = dict(target=args["target"], query=self.queries.index(args["query"]),
                          hits=0, more=False, cursor=None, scan_incomplete=True)
            self.searches.append(search)
        envelope = self.tools.call(tool, args, record_read=False) if tool == "read_file" else self.tools.call(tool, args)
        if tool == "search_code":
            self.result.replay.append((envelope.get("tool", tool), envelope))
            if envelope.get("ok"):
                data = envelope["untrusted_data"]
                cursor = data.get("cursor")
                search.update(hits=len(data.get("hits", ())), more=cursor is not None, cursor=cursor,
                              scan_incomplete=data.get("scan_incomplete") is True)
        if not envelope.get("ok"):
            error = envelope.get("error")
            if error == "cancelled":
                self.stopped = True
            if error in {"git_failed", "sha_missing", "redact_failed", "timeout", "truncated", "cancelled"}:
                self.partial = True
        return envelope

    def modules(self, text):
        query = _clip(text)
        if not query:
            return [], {}
        platform = _message_platform(text)
        envelope = self.call("find_modules", dict(query=query, platform="both"))
        if not envelope or not envelope.get("ok"):
            return [], {}
        picked, details = [], {}
        for role, score, target, module_id in pick_modules(
            envelope["untrusted_data"], self.tools.catalog, self.tools.pins, platform=platform
        ):
            got = self.call("get_module", dict(target=target, id=module_id))
            if got and got.get("ok"):
                picked.append(dict(target=target, id=module_id, score=score, role=role))
                details[(target, module_id)] = got["untrusted_data"]["module"]
        return picked, details

    def search_targets(self, picked):
        ordered = [item["target"] for item in picked]
        try:
            linked = self.tools.catalog.expand_links({item["target"]: [item["id"]] for item in picked})
        except (CatalogError, AttributeError):
            linked = {}
        ordered += [target for target in TARGETS if linked.get(target)]
        pins = getattr(self.tools, "pins", {})
        targets = []
        for target in ordered:
            if target in pins and target not in targets:
                targets.append(target)
        return targets[:SEED_MAX_SEARCH_TARGETS]

    def hits(self, targets):
        found = {}
        failed_targets = set()
        for index, query in enumerate(self.queries):
            for target in targets:
                if target in failed_targets:
                    continue
                envelope = self.call("search_code", dict(target=target, query=query))
                if envelope is None:
                    return found
                if not envelope.get("ok"):
                    if envelope.get("error") in {"timeout", "git_failed"}:
                        failed_targets.add(target)
                    continue
                for hit in envelope["untrusted_data"].get("hits", ()):
                    entry = found.setdefault((target, hit["path"]), dict(queries=set(), first=index, line=hit["line"]))
                    entry["queries"].add(index)
        return found

    def read(self, evidence, target, path, first, last):
        if self.read_limit_reached or _size(evidence) >= SEED_MAX_EVIDENCE_BYTES:
            self.partial = True
            return False
        envelope = self.call("read_file", {"target": target, "path": path, "from": first, "to": last})
        if not envelope or not envelope.get("ok") or envelope["tool"] != "read_file":
            return False
        data = envelope["untrusted_data"]
        if data.get("cursor"):
            self.repeatable_reads.add(len(self.result.calls) - 1)
        read = {"target": target, "path": path, "from": data["from"], "to": data["to"], "lines": list(data["lines"])}
        evidence["reads"].append(read)
        while read["lines"] and _size(evidence) > SEED_MAX_EVIDENCE_BYTES:
            read["lines"].pop()
            read["to"] = read["from"] + len(read["lines"]) - 1
            read["truncated"] = True
        if read.get("truncated"):
            self.read_limit_reached = True
            self.partial = True
            self.repeatable_reads.add(len(self.result.calls) - 1)
        if not read["lines"]:
            evidence["reads"].pop()
            return False
        shown = {**data, "lines": read["lines"], "to": read["to"]}
        self.result.replay.append(("read_file", {**envelope, "untrusted_data": shown}))
        return True

    def fallback_path(self, module):
        files = [path for key in _MODULE_PATH_FIELDS for path in module.get(key, ()) if path_kind(path) == "file"]
        return files[:SEED_FALLBACK_FILES]

    def run(self, text):
        text = redact_text(text)
        picked, details = self.modules(text)
        evidence = dict(status="no_module", modules=picked, queries=self.queries, searches=self.searches,
                        hits=[], reads=[])
        metadata_clipped = False
        if picked:
            main = picked[0]
            self.queries.extend(search_strings(text, details.get((main["target"], main["id"]))))
            targets = self.search_targets(picked)
            found = self.hits(targets)
            ranked = sorted(found.items(), key=lambda item: (-len(item[1]["queries"]), item[1]["first"],
                                                             TARGETS.index(item[0][0]), item[0][1]))
            evidence["hits"] = [dict(target=t, path=p, line=e["line"]) for (t, p), e in ranked[:SEED_MAX_HITS]]
            while evidence["hits"] and _size(evidence) > SEED_MAX_EVIDENCE_BYTES:
                evidence["hits"].pop()
                metadata_clipped = True
            for (target, path), entry in ranked[:SEED_MAX_FILES]:
                if self.spent():
                    break
                line = entry["line"]
                self.read(evidence, target, path, max(1, line - SEED_WINDOW_BEFORE), line + SEED_WINDOW_AFTER)
            if not ranked and not self.partial:
                for path in self.fallback_path(details[(main["target"], main["id"])]):
                    if self.read(evidence, main["target"], path, 1, SEED_FALLBACK_LINES):
                        break
            evidence["status"] = "ok" if evidence["reads"] else "no_hits"
        if self.partial or metadata_clipped:
            evidence["status"] = "partial"
        return evidence


def run_seed(text, tools, *, cancel=None, clock=time.monotonic):
    """Run step 1 on `tools` and return what it found. Any failure leaves a partial, usable result."""
    seed = _Seed(tools, cancel, clock)
    previous = getattr(tools, "phase", "model")
    tools.phase = "seed"
    try:
        evidence = seed.run(text)
        signatures = [tools.signature(name, args) for index, (name, args) in enumerate(seed.result.calls)
                      if index not in seed.repeatable_reads]
        for name, envelope in seed.result.replay:
            if name == "read_file":
                data = envelope["untrusted_data"]
                tools.ledger._record(data["target"], data["sha"], data["path"], data["from"], data["to"])
        seed.result.signatures = signatures
    except _SEARCH_ERRORS:
        evidence = dict(status="partial", modules=[], queries=seed.queries, searches=seed.searches, hits=[], reads=[])
        seed.result.replay.clear()
    finally:
        tools.phase = previous
    result = seed.result
    result.status = evidence["status"]
    result.host_evidence = evidence
    result.latency_ms = max(0, int((clock() - seed.started) * 1000))
    return result
