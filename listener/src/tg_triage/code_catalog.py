"""Load the reviewed Nexora catalog and derive the host's module scope."""

import copy
import hashlib
import json
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .code_redact import PathMatcher, _valid_path, contains_secret, is_denied, redact_text
from .code_tools import ALLOWED_REFS, GITHUB_REPOS, TARGETS


_FILE = "nexora-modules.json"
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,119}")
_METHOD = re.compile(r"^(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|ANY|WS)[ \t]+", re.IGNORECASE)
_ROUTE = re.compile(r"""https?://[^\s<>"'`]+|(?<![\w/:])/[^\s<>"'`]*""", re.IGNORECASE)
_BRACE = re.compile(r"\{([^{}]+)\}")
_VI_DIACRITIC = re.compile(r"đ|[aeiouy][\u0300\u0301\u0302\u0303\u0306\u0309\u031b\u0323]")
_ACCENTED_WORD_THRESHOLD = 0.5
_RATIO_TOKEN = re.compile(r"\w+(?:[./-]\w+)*")
# Folded Vietnamese onset, vowel group, and optional coda.
_VI_SYLLABLE = re.compile(r"(?:ch|gh|gi|kh|ngh?|nh|ph|qu|th|tr|[bcdghklmnprstvx])?[aeiouy]{1,3}(?:ch|ng|nh|[cmnpt])?")
_FE_FOR_PLATFORM = {
    "be": (), "webapp": ("fe_webapp",), "app": ("fe_app",), "both": ("fe_webapp", "fe_app"),
}


class CatalogError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def normalize_vi(text):
    decomposed = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return " ".join("".join(c for c in decomposed if unicodedata.category(c) != "Mn").split())


def _words(text, *, fold=True):
    normalized = normalize_vi(text) if fold else unicodedata.normalize("NFC", text.casefold())
    return " ".join(re.findall(r"[^\W_]+", normalized))


def _uses_accented_keywords(text):
    tokens = _RATIO_TOKEN.findall(_ROUTE.sub(" ", unicodedata.normalize("NFC", text)))
    words = [
        word for word in tokens
        if word.isalpha() and (not word.isascii() or word.islower() or word.isupper() or word.istitle())
        and _VI_SYLLABLE.fullmatch(normalize_vi(word))
    ]
    accented = sum(bool(_VI_DIACRITIC.search(unicodedata.normalize("NFD", word.casefold()))) for word in words)
    return bool(words) and accented / len(words) >= _ACCENTED_WORD_THRESHOLD


def _route_path(text):
    text = _METHOD.sub("", text.strip())
    try:
        url = urlsplit(text)
        path = unquote(url.path or ("/" if url.netloc else ""), errors="strict")
    except (ValueError, UnicodeError):
        return None
    if not path.startswith("/") or (url.scheme and url.scheme not in {"http", "https"}):
        return None
    if url.username is not None or url.password is not None:
        return None
    path = path.rstrip("/") or "/"
    if path != "/" and (is_denied(path[1:]) or contains_secret(path[1:])):
        return None
    return path.casefold()


def _route_pattern(path):
    if path == "/":
        return re.compile(r"/"), 0
    segments = []
    static_chars = 0
    for segment in path.split("/")[1:]:
        if segment == "*":
            segments.append(r"/.+")
        elif segment.startswith(":") or _BRACE.fullmatch(segment):
            segments.append(r"/[^/]+")
        else:
            segments.append("/" + re.escape(segment))
            static_chars += len(segment)
    return re.compile("".join(segments)), static_chars


def _list_of_text(value):
    if type(value) is not list or any(type(item) is not str or not item.strip() for item in value):
        raise CatalogError("invalid_schema")
    return value


def _text(value):
    if type(value) is not str or not value.strip():
        raise CatalogError("invalid_schema")
    return redact_text(value)


def _variants(path):
    brace = _BRACE.search(path)
    if brace is None:
        yield path
    else:
        for alternative in brace[1].split(","):
            yield from _variants(path[:brace.start()] + alternative + path[brace.end():])


def _clean_paths(value):
    clean = []
    for path in _list_of_text(value):
        path = path.removesuffix("/")  # the catalog can mark a directory with a trailing slash
        if not _valid_path(path):
            raise CatalogError("invalid_path")
        try:
            PathMatcher((path,), ignore_case=False)
        except ValueError:
            raise CatalogError("invalid_path") from None
        # Never publish a concrete denied name hidden inside a catalog glob.
        if not any(is_denied(p) or contains_secret(p) for p in _variants(path)):
            clean.append(path)
    return clean


def _clean_routes(value):
    return [redact_text(route) for route in _list_of_text(value) if _route_path(route) is not None]


def _id(value):
    if type(value) is not str or _ID.fullmatch(value) is None or contains_secret(value):
        raise CatalogError("invalid_schema")
    return value


def _module(row, target):
    if type(row) is not dict:
        raise CatalogError("invalid_schema")
    plain = {"id": _id(row.get("id")), "name_vi": _text(row.get("name_vi"))}
    plain["keywords"] = [_text(item) for item in _list_of_text(row.get("keywords"))]
    plain["related"] = [_id(item) for item in _list_of_text(row.get("related", []))]
    for name in ("name_en", "summary_vi"):
        if name in row:
            plain[name] = _text(row[name])
    if target == "be":
        plain["be_paths"] = _clean_paths(row.get("be_paths"))
        plain["controllers"] = _clean_paths(row.get("controllers", []))
        plain["api_routes"] = _clean_routes(row.get("api_routes"))
        plain["entities"] = [_text(item) for item in _list_of_text(row.get("entities", []))]
        linked = row.get("fe_modules")
        if type(linked) is not dict or linked.keys() != {"webapp", "app"}:
            raise CatalogError("invalid_schema")
        plain["fe_modules"] = {key: [_id(item) for item in _list_of_text(items)] for key, items in linked.items()}
    else:
        platforms = _list_of_text(row.get("platforms"))
        if set(platforms) - {"app", "webapp"} or target.removeprefix("fe_") not in platforms:
            raise CatalogError("invalid_schema")
        plain["platforms"] = platforms[:]
        plain["fe_paths"] = _clean_paths(row.get("fe_paths"))
        plain["routes"] = _clean_routes(row.get("routes"))
        plain["api_endpoints"] = _clean_routes(row.get("api_endpoints"))
        if "native_paths" in row:
            plain["native_paths"] = _clean_paths(row["native_paths"])
        links = row.get("be_modules")
        if type(links) is not list:
            raise CatalogError("invalid_schema")
        plain["be_modules"] = []
        for link in links:
            if (type(link) is not dict or link.keys() != {"be", "endpoints"} or
                    type(link["endpoints"]) is not int or link["endpoints"] < 1):
                raise CatalogError("invalid_schema")
            plain["be_modules"].append(dict(be=_id(link["be"]), endpoints=link["endpoints"]))
    return plain


def _sections(value):
    if (type(value) is not dict or type(value.get("version")) is not int or value["version"] != 2
            or type(value.get("fe")) is not dict or value["fe"].keys() != {"app", "webapp"}):
        raise CatalogError("invalid_schema")
    sections = {"be": value.get("be"), **{"fe_" + key: item for key, item in value["fe"].items()}}
    modules, commits, router_files = {}, {}, {}
    for target in TARGETS:
        section = sections[target]
        if (type(section) is not dict or section.get("repo") != GITHUB_REPOS[target]
                or section.get("branch") != ALLOWED_REFS[target].removeprefix("refs/remotes/origin/")
                or type(section.get("commit")) is not str
                or not re.fullmatch(r"[a-f0-9]{7,40}", section["commit"])
                or type(section.get("modules")) is not list):
            raise CatalogError("invalid_schema")
        if target != "be" and section.get("platform") != target.removeprefix("fe_"):
            raise CatalogError("invalid_schema")
        if target != "be":
            router_files[target] = tuple(_clean_paths(section.get("router_files", [])))
        commits[target] = section["commit"]
        modules[target] = by_id = {}
        for row in section["modules"]:
            clean = _module(row, target)
            if clean["id"] in by_id:
                raise CatalogError("duplicate_id")
            by_id[clean["id"]] = clean
    for target, rows in modules.items():
        for module in rows.values():
            if set(module["related"]) - rows.keys():
                raise CatalogError("missing_link")
            if target == "be":
                if any(set(ids) - modules["fe_" + key].keys() for key, ids in module["fe_modules"].items()):
                    raise CatalogError("missing_link")
            elif any(link["be"] not in modules["be"] for link in module["be_modules"]):
                raise CatalogError("missing_link")
    return modules, commits, router_files


def _unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise CatalogError("duplicate_key")
        obj[key] = value
    return obj


def _invalid_constant(_value):
    raise CatalogError("invalid_schema")


def _packaged_path():
    directory = Path(__file__).resolve().parents[2] / "assistant"
    if not directory.is_dir():
        directory = Path(sys.prefix) / "share" / "tg-triage" / "assistant"
    return directory / _FILE


def _override_bytes(path):
    file = Path(path)
    if not file.is_absolute() or file.resolve(strict=True) != file:
        raise CatalogError("invalid_override_path")
    before = file.lstat()
    if not stat.S_ISREG(before.st_mode) or (os.name == "posix" and before.st_mode & 0o022):
        raise CatalogError("invalid_override_path")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(file, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
                or (os.name == "posix" and opened.st_mode & 0o022)):
            raise CatalogError("invalid_override_path")
        data = stream.read()
        after = os.fstat(stream.fileno())
        if (opened.st_mtime_ns, opened.st_ctime_ns, opened.st_size) != (
                after.st_mtime_ns, after.st_ctime_ns, len(data)):
            raise CatalogError("override_changed")
    return data


def load(path=None, *, expected_sha256="", live):
    """Load bytes once. A live override must match its reviewed exact-byte digest."""
    source = "packaged" if path in (None, "") else "override"
    try:
        if source == "override":
            if live and not expected_sha256:
                raise CatalogError("digest_required")
            raw = _override_bytes(path)
        else:
            raw = _packaged_path().read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if source == "override" and expected_sha256 and digest != expected_sha256:
            raise CatalogError("digest_mismatch")
        document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_keys,
                              parse_constant=_invalid_constant)
        return _catalog(document, source=source, digest=digest)
    except CatalogError:
        raise
    except (OSError, TypeError, ValueError, RecursionError):
        raise CatalogError("invalid_catalog") from None

def load_document(document, *, source):
    """Validate an in-memory catalog and digest its canonical representation."""
    try:
        serialized = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        return _catalog(document, source=source, digest=digest)
    except CatalogError:
        raise
    except (TypeError, ValueError, RecursionError):
        raise CatalogError("invalid_catalog") from None


def _catalog(document, *, source, digest):
    modules, commits, router_files = _sections(document)
    catalog = Catalog(source, digest, commits)
    catalog._modules = modules
    catalog._router_files = router_files
    catalog._index = {
        target: {key: _search_terms(module) for key, module in rows.items()} for target, rows in modules.items()
    }
    return catalog


def _search_terms(module):
    paths = {_route_path(route) for key in ("routes", "api_routes", "api_endpoints") for route in module.get(key, ())}
    phrases, single_words = set(), {}
    for keyword in module["keywords"]:
        folded = _words(keyword)
        if " " in folded:
            phrases.add(folded)
        elif folded:
            single_words[_words(keyword, fold=False)] = folded
    accented_spellings = {folded for exact, folded in single_words.items() if exact != folded}
    return (
        tuple(_route_pattern(path) for path in sorted(paths - {None})),
        frozenset(_words(module[key]) for key in ("id", "name_vi", "name_en") if key in module),
        frozenset(_words(word) for word in module.get("entities", ())),
        frozenset(phrases),
        frozenset(single_words.values()),
        frozenset(single_words.keys() - accented_spellings),
    )


def _rank(index, words, exact_words, routes):
    patterns, names, entities, phrases, folded_singles, exact_singles = index
    route_score = max((100 + min(50, count) if count else 8
                       for pattern, count in patterns for route in routes if pattern.fullmatch(route)), default=0)

    def matches(choices):
        return {term for term in choices if term and f" {term} " in words}

    by_name, by_entity, by_keyword = map(matches, (names, entities, phrases))
    if exact_words is None:
        by_keyword.update(matches(folded_singles))
    else:
        by_keyword.update(_words(word) for word in exact_singles & exact_words)
    keyword_lengths = [len(phrase.split()) for phrase in by_keyword]
    score = (route_score + bool(by_entity) * 45 + bool(by_name) * 30
             + min(30, sum(3 + length * 3 for length in keyword_lengths)))
    if not score:
        return 0, "", 0
    reason = ("Khớp tuyến màn hình hoặc API" if route_score else "Khớp thực thể" if by_entity
              else "Khớp tên module" if by_name else "Khớp từ khóa")
    return score, reason, max(keyword_lengths, default=0)


class Catalog:
    def __init__(self, source, sha256, commits):
        self.source = source
        self.sha256 = sha256
        self.commits = dict(commits)
        self._modules = {target: {} for target in TARGETS}
        self._index = {target: {} for target in TARGETS}
        self._router_files = {}

    def prefilter(self, text, *, platform, limit=10):
        if (type(text) is not str or type(platform) is not str or platform not in _FE_FOR_PLATFORM
                or type(limit) is not int or limit < 1):
            raise CatalogError("bad_query")
        text = redact_text(text)
        words = " " + _words(text) + " "
        exact_words = None
        if _uses_accented_keywords(text):
            exact_words = set(_words(text, fold=False).split())
        routes = {_route_path(value) for match in _ROUTE.finditer(text)
                  if (value := match[0].rstrip(".,;)]")) != "/"} - {None}
        result = {}
        for target in ("be", *_FE_FOR_PLATFORM[platform]):
            ranked = []
            for key, index in self._index[target].items():
                score, reason, keyword_words = _rank(index, words, exact_words, routes)
                if score:
                    ranked.append((-score, -keyword_words, key, reason))
            result[target] = [
                dict(id=key, name_vi=self._modules[target][key]["name_vi"], reason=reason,
                     score=-score, matched_keyword_words=-keyword_words)
                for score, keyword_words, key, reason in sorted(ranked)[:min(limit, 10)]
            ]
        return result

    def _get_module(self, target, module_id):
        return copy.deepcopy(self._modules.get(target, {}).get(module_id))

    def expand_links(self, selected):
        ids = {target: set() for target in TARGETS}
        for target, selected_ids in selected.items():
            if target not in ids:
                raise CatalogError("invalid_selection")
            for key in selected_ids:
                row = self._modules[target].get(key)
                if row is None:
                    raise CatalogError("invalid_selection")
                ids[target].add(key)
                # One hop from an explicit choice, never recurse through the graph.
                if target == "be":
                    for platform, links in row["fe_modules"].items():
                        ids["fe_" + platform].update(links)
                else:
                    ids["be"].update(link["be"] for link in row["be_modules"])
        return {target: tuple(sorted(keys)) for target, keys in ids.items()}

    def scope_paths(self, target, ids):
        if target not in self._modules:
            raise CatalogError("invalid_selection")
        paths = set()
        for key in ids:
            row = self._modules[target].get(key)
            if row is None:
                raise CatalogError("invalid_selection")
            for name in ("be_paths", "controllers", "fe_paths", "native_paths"):
                paths.update(row.get(name, ()))
            paths.update(self._router_files.get(target, ()))
        return tuple(sorted(paths))
