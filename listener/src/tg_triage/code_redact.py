"""Path policy and secret-only scanner for code repro, including the P3 scan.

O9 keeps account emails, phones and IDs in both code and free text. Actual
credentials still get masked, including authenticated URL userinfo. Existing
ticket-body contact redaction (TG-31) is a separate policy.
"""

import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from html import unescape

REDACTED = "[ĐÃ CHE]"
DENY_PATTERNS = (
    "**/.env", "**/.env.*", "**/.env*", "**/*.env", "**/*.env.*",
    "**/.npmrc", "**/.pypirc", "**/.netrc", "**/.git-credentials",
    "**/credentials*", "**/secrets*", "**/id_rsa*", "**/id_ed25519*",
    "**/*.pem", "**/*.key", "**/*.p12", "**/*.pfx", "**/*.jks", "**/*.keystore",
    "**/*.p8", "**/*.mobileprovision", "**/*.pubxml*", "**/*.tfvars", "**/*.tfvars.json",
    "**/keystore.properties", "**/gradle.properties", "**/google-services.json",
    "**/GoogleService-Info.plist", "**/appsettings.*.json",
    "**/.git", "**/signing", "**/credential", "**/.credentials",
    "**/android/**/signing*", "**/ios/**/signing*",
    "backend/src/Infrastructure/Data/SeedData/SeedClient.cs",
)


class RedactError(ValueError):
    """A value could not be safely scanned."""


def _valid_path(path: str) -> bool:
    """Accept only exact, relative Git paths, never OS paths or revision syntax."""
    return (
        isinstance(path, str) and bool(path)
        and not path.startswith("-") and not re.match(r"^[A-Za-z]:", path)
        and "\\" not in path
        and all(part not in ("", ".", "..") for part in path.split("/"))
        and not any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in path)
    )


def _segment_pattern(segment: str) -> re.Pattern:
    parts = []
    for token in re.split(r"(\{[^{}]+\})", segment):
        alternatives = token[1:-1].split(",") if token.startswith("{") and token.endswith("}") else [token]
        if any(not part or "{" in part or "}" in part for part in alternatives) and token:
            raise ValueError("invalid path glob")
        patterns = [re.escape(part).replace(r"\*", ".*") for part in alternatives]
        parts.append("(?:" + "|".join(patterns) + ")")
    return re.compile("".join(parts))


class PathMatcher:
    """POSIX segment glob matcher; a matched directory also covers its descendants.

    Only a whole segment of '**' crosses directories. All other '*' and brace
    alternatives stay inside one segment. Scope checks can use exact case while
    the deny policy always case-folds.
    """

    def __init__(self, patterns, *, ignore_case=True):
        self._ignore_case = ignore_case
        self._patterns = tuple(self._compile(pattern) for pattern in patterns)

    def _compile(self, pattern):
        if not _valid_path(pattern):
            raise ValueError("invalid path glob")
        if self._ignore_case:
            pattern = pattern.casefold()
        return tuple(None if part == "**" else _segment_pattern(part) for part in pattern.split("/"))

    def matches(self, path: str) -> bool:
        if not _valid_path(path):
            return False
        return self._matches_valid(path)

    def _matches_valid(self, path: str) -> bool:
        if self._ignore_case:
            path = path.casefold()
        segments = path.split("/")
        size = len(segments)
        for pattern in self._patterns:
            positions = {0}
            for segment in pattern:
                if segment is None:
                    positions = set(range(min(positions), size + 1))
                else:
                    positions = {i + 1 for i in positions if i < size and segment.fullmatch(segments[i])}
                if not positions:
                    break
            if positions:
                return True
        return False


_DENIED = PathMatcher(DENY_PATTERNS)


def is_denied(path: str) -> bool:
    return not _valid_path(path) or _DENIED._matches_valid(path)


_PEM = re.compile(
    r"-----BEGIN (?P<label>(?:[0-9A-Z]+ )*PRIVATE KEY(?: BLOCK)?)-----"
    r"[\s\S]*?(?:-----END (?P=label)-----|\Z)", re.IGNORECASE,
)
_NAME = r"\$?[A-Za-z_][A-Za-z0-9_.$-]*"
_KEY = r""""(?:[A-Za-z0-9_.$: -]|\\u[0-9a-fA-F]{4})+"|'[A-Za-z0-9_.$: -]+'|""" + _NAME
_LEX = re.compile(
    r"(?P<newline>\r\n|\r|\n)|(?P<space>[ \t]+)|(?P<block>/\*)|"
    r"(?P<comment>(?<!:)//[^\r\n]*|(?<!\S)(?:--|\#)[^\r\n]*)|"
    rf"(?P<marker>{re.escape(REDACTED)})|"
    r"""(?P<literal>(?:[Nn](?=')|[rRbBuUfF]{1,2}(?=['"])|[$@]{1,2}(?="))?["'`])|"""
    rf"(?P<word>{_NAME})|(?P<symbol>===|!==|==|!=|:=|=>|\?\?|\|\||&&|.)",
)
_BIND_HINT = re.compile(r"password|passwd|passphrase|pwd|secret|token|key|credential|"
                        r"authorization|connection|string|cookie|sig|\\u", re.IGNORECASE)
_YAML_NAME = re.compile(
    rf"""(?<![^\r\n])[ \t]*(?:-[ \t]+)?(?P<field>name|key|"name"|"key"|'name'|'key')"""
    rf"[ \t]*:[ \t]*(?P<key>{_KEY})"
    r"[ \t]*(?:#[^\r\n]*)?(?=\r\n|\r|\n|\Z)", re.IGNORECASE,
)
_YAML_VALUE = re.compile(r"""[ \t]*(?P<key>value|"value"|'value')[ \t]*:[ \t]*""", re.IGNORECASE)
_XML_VALUE_PAIRS = (
    re.compile(r"<key\b[^>]*>(?P<key>[^<]+)</key\s*>\s*<string\b[^>]*>"
               r"(?P<value>.*?)</string\s*>", re.IGNORECASE | re.DOTALL),
    re.compile(r"""<string\b[^>]*?\bname\s*=\s*(?P<q>['"])(?P<key>[^'"]+)(?P=q)[^>]*>"""
               r"(?P<value>.*?)</string\s*>", re.IGNORECASE | re.DOTALL),
    re.compile(r"""<add\b(?=[^>]*?\bkey\s*=\s*(?P<q>['"])(?P<key>[^'"]+)(?P=q))"""
               r"""[^>]*?\bvalue\s*=\s*(?P<vq>['"])(?P<value>.*?)(?P=vq)[^>]*>""",
               re.IGNORECASE | re.DOTALL),
)
_KEY_FAMILIES = (
    "password", "passwd", "passphrase", "pwd", "secret", "secrets", "token", "tokens",
    "authorization", "credential", "credentials",
)
_KEY_EXACT = frozenset(("sig", "cookie", "setcookie"))
_COMPOUND_KEYS = ("apikey", "signingkey", "privatekey", "accesskey", "accountkey",
                  "connectionstring", "clientsecret", "jwtsecret", "dbpassword",
                  "accesstoken", "refreshtoken")
_VALUE_QUALIFIERS = frozenset(("value", "pem", "base64", "b64", "raw", "bytes", "hash"))
_DECLARATORS = frozenset(("const", "let", "var", "val", "def", "private", "public",
                          "protected", "internal", "readonly", "static", "string",
                          "override", "final", "export"))
_CONTROL = frozenset(("if", "while", "for", "switch", "catch", "with", "using", "lock", "return"))
_SENTINELS = frozenset(("null", "undefined", "none", "nil", "default", "true", "false"))
_CONTINUE_OPS = frozenset(("??", "||", "&&", "?", ":", "+", "."))
_COMPARE = frozenset(("===", "!==", "==", "!="))
_PAIRS = {"(": ")", "[": "]", "{": "}"}
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_BREAK = re.compile(r"\r\n|\r|\n")
_HSPACE = re.compile(r"[ \t]*")
_BLOCK_SCALAR = re.compile(r"[|>][1-9+-]{0,2}[ \t]*(?:#[^\r\n]*)?(?=\r\n|\r|\n|\Z)")
_QUERY_SECRET = re.compile(
    r"""(?P<key>[?&](?:sig|api[_-]?key|(?:access|refresh)[_-]?token)=)"""
    r"""(?P<value>[^&#\s"'`<>\[\])]+)""", re.IGNORECASE,
)
_COMPOUND_CONNECTION = re.compile(
    r"""(?i)\b(?:server|host|data source|database|initial catalog|uid|user id|accountname|defaultendpointsprotocol)"""
    r"""=[^;'"\r\n(){}]+(?:;[ \t]*[A-Za-z][A-Za-z ]{0,30}=[^;'"\r\n]*)+""",
)
_CONNECTION_VALUE = re.compile(r"(;[ \t]*(?:password|pwd|accountkey)=[ \t]*)([^;\r\n]+)", re.IGNORECASE)
_CONNECTION_FIELD = re.compile(r"(?:^|;)[ \t]*(?:password|pwd|accountkey)[ \t]*=(?!=|>)",
                               re.IGNORECASE)
_URL_USERINFO = re.compile(r"(\b[a-z][a-z0-9+.-]*://)[^/\s<>\"'`@]+@", re.IGNORECASE)
_WEBHOOK = re.compile(
    r"(\bhttps?://(?:hooks\.slack(?:-gov)?\.com/services/[A-Za-z0-9_%.-]+/[A-Za-z0-9_%.-]+/"
    r"|(?:(?:canary|ptb)\.)?discord(?:app)?\.com/api/(?:v[0-9]+/)?webhooks/[0-9]+/))"
    r"[A-Za-z0-9_%.-]+", re.IGNORECASE,
)
_BEARER = re.compile(r"\bbearer[ \t]+(?!(?:tokens?|scheme|authentication|header|credentials)\b)"
                     r"[A-Za-z0-9._~+/-]+=*", re.IGNORECASE)
_SIGNATURES = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|"
    r"(?:AKIA|ASIA)[A-Z0-9]{16}|(?:sk|rk)_(?:live|test)_[A-Za-z0-9_]+|"
    r"AIza[A-Za-z0-9_-]{4,}|xox[a-zA-Z]-[A-Za-z0-9-]+|"
    r"SG\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+|"
    r"(?:eyJ[A-Za-z0-9_-]*|e30)\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*"
    r")(?![A-Za-z0-9_])"
)
_ACCOUNT_EMAIL = re.compile(r"(?<![\w.+%-])[\w.+%-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
_ACCOUNT_ID = re.compile(
    r"""(?<![\w.-])(?:account|merchant)[ _-]*id["']?(?:[ \t]*[:=][ \t]*|[ \t]+)"""
    r"""["'`]?(?P<id>[A-Za-z0-9_-]+)(?=$|[\s."'`,;#)>\]}])""", re.IGNORECASE,
)
_ENCODED = re.compile(r"(?<![A-Za-z0-9_+/-])[A-Za-z0-9_+/-]{32,}={0,2}")
_HEX = re.compile(r"[0-9A-Fa-f]{32,}")
_PASCAL_WORDS = re.compile(r"(?:[A-Z][a-z]{2,}){4,}")
_HEX_ENTROPY = 3.25
_BASE64_ENTROPY = 4.25
_SLASH_HEAVY_ENTROPY = 4.75
_PATH_IDENTIFIER_ENTROPY = 4.30


def _masked(text: str) -> str:
    # Removing the text between a lone CR and an LF must not merge the two.
    return REDACTED + "".join("\r " if br == "\r" else br for br in _BREAK.findall(text))


def _key_parts(key: str) -> tuple[str, ...]:
    if key.startswith('"') and "\\" in key:
        try:
            key = json.loads(key)
        except ValueError:
            pass  # Not every source language uses JSON string escapes.
    return tuple(re.findall(r"[a-z0-9]+", _CAMEL_BOUNDARY.sub("_", key).casefold()))


def _secret_key(parts: tuple[str, ...]) -> bool:
    while parts and parts[-1] in _VALUE_QUALIFIERS:
        parts = parts[:-1]
    if not parts:
        return False
    compact = "".join(parts)
    # A config alias like StripeSecretTokenName denotes the credential.
    # A generic tokenName, primaryKey or cancellationTokenSource does not.
    return (parts[-1] in _KEY_FAMILIES or compact in _KEY_EXACT
            or compact.endswith(_COMPOUND_KEYS) or parts[-3:] == ("secret", "token", "name"))


def _key_classifier():
    # Cache only within a blob, so no raw names persist across runs.
    split, classified = {}, {}

    def classify(name):
        if name not in split:
            split[name] = parts = _key_parts(name)
            if parts not in classified:
                classified[parts] = _secret_key(parts)
        parts = split[name]
        return parts, classified[parts]

    return classify


def _block_end(text: str, start: int, key_start: int) -> int:
    line_start = max(text.rfind("\n", 0, key_start), text.rfind("\r", 0, key_start)) + 1
    indent = len(text[line_start:key_start]) - len(text[line_start:key_start].lstrip(" \t"))
    end = start
    newline = _BREAK.match(text, start)
    while newline:
        line = newline.end()
        newline = _BREAK.search(text, line)
        line_end = newline.start() if newline else len(text)
        content = text[line:line_end]
        if content.strip() and len(content) - len(content.lstrip(" \t")) <= indent:
            break
        end = line_end
    return end


def _quoted_bounds(text: str, start: int, *, sql=False) -> tuple[int, int, int]:
    quote = text[start]
    delimiter = quote * 3 if not sql and quote != "`" and text.startswith(quote * 3, start) else quote
    first = end = start + len(delimiter)
    multiline = len(delimiter) == 3 or quote == "`"
    line_end = len(text)
    while end < len(text):
        if text[end] in "\r\n":
            line_end = min(line_end, end)
            if not multiline:
                break
        if sql and text.startswith("''", end):
            end += 2
        elif text.startswith(delimiter, end):
            return first, end, end + len(delimiter)
        elif not sql and text[end] == "\\" and text[end + 1:end + 2] in ("\r", "\n"):
            end += 1  # check the physical line break, even after an escape
        else:
            end += 2 if not sql and text[end] == "\\" else 1
    # A broken ordinary quote never consumes a later line. For a template or
    # triple quote, cross lines only when a closing delimiter really exists.
    return first, line_end, line_end


def _redact_split_values(text: str, classify) -> str:
    def mask_xml(match):
        value = match["value"]
        if not value or not classify(unescape(match["key"]).strip())[1]:
            return match[0]
        start, end = match.start("value") - match.start(), match.end("value") - match.start()
        return match[0][:start] + _masked(value) + match[0][end:]

    for pattern in _XML_VALUE_PAIRS:
        text = pattern.sub(mask_xml, text)
    pieces = []
    offset = 0
    for item in _YAML_NAME.finditer(text):
        if not classify(item["key"])[1]:
            continue
        newline = _BREAK.match(text, item.end())
        while newline:
            start = newline.end()
            newline = _BREAK.search(text, start)
            line_end = newline.start() if newline else len(text)
            trailing = text[start:line_end].strip()
            if not trailing or trailing.startswith("#"):
                continue
            field = _YAML_VALUE.match(text, start, line_end)
            if (field and field.start() >= offset
                    and field.start("key") - start == item.start("field") - item.start()):
                first = field.end()
                end = _block_end(text, line_end, field.start("key"))
                if end > first:
                    pieces.extend((text[offset:first], _masked(text[first:end])))
                    offset = end
            break
    return "".join((*pieces, text[offset:]))


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str
    value: str
    start: int
    end: int
    parent: int
    first: int = -1
    last: int = -1


def _tokens(text):
    tokens, stack, closing = [], [], {}

    def emit(kind, value, start, end, first=-1, last=-1):
        if kind == "symbol" and stack and _PAIRS[tokens[stack[-1]].value] == value:
            closing[stack.pop()] = len(tokens)
        tokens.append(_Token(kind, value, start, end, stack[-1] if stack else -1, first, last))
        if kind == "symbol" and value in _PAIRS:
            stack.append(len(tokens) - 1)

    pos = 0
    while match := _LEX.search(text, pos):
        kind, word, start, pos = match.lastgroup, match[0], match.start(), match.end()
        if kind == "block":
            end = text.find("*/", pos)
            pos = len(text) if end < 0 else end + 2
            for newline in _BREAK.finditer(text, start, pos):
                emit("newline", newline[0], newline.start(), newline.end())
            continue
        if kind in ("comment", "space"):
            continue
        if kind == "literal":
            if word == "'" and start > 0 and text[start - 1].isalnum():
                emit("symbol", word, start, pos)  # prose apostrophe
                continue
            first, last, pos = _quoted_bounds(text, pos - 1, sql=word in ("N'", "n'"))
            emit("literal", "", start, pos, first, last)
        else:
            emit(kind, word, start, pos)
    return tokens, closing


def _next_token(tokens, index):
    while index < len(tokens) and tokens[index].kind == "newline":
        index += 1
    return index


def _previous_token(tokens, index):
    index -= 1
    while index >= 0 and tokens[index].kind == "newline":
        index -= 1
    return index


def _name_text(text, token):
    if token.kind == "word":
        return token.value
    if token.kind == "literal" and token.end > token.last:
        if text[token.start] == '"':
            return text[token.start:token.end]
        return text[token.first:token.last]
    return ""


def _argument_slot(tokens, index):
    parent = tokens[index].parent
    if parent < 0 or tokens[parent].value != "(":
        return False
    caller, before = _previous_token(tokens, parent), _previous_token(tokens, index)
    return (caller >= 0 and before >= 0 and tokens[before].value in {"(", ","}
            and (tokens[caller].value in {")", "]"}
                 or (tokens[caller].kind == "word" and tokens[caller].value.casefold() not in _CONTROL)))


def _member_label(tokens, index):
    parent = tokens[index].parent
    before = _previous_token(tokens, index)
    # A colon in a ternary/value expression or function call is not a label.
    if (parent >= 0 and tokens[parent].value == "(") or _argument_slot(tokens, index):
        return False
    if before < 0 or tokens[before].value in {"{", ","}:
        return True
    return (tokens[index - 1].kind == "newline"
            and tokens[before].value not in (_CONTINUE_OPS | {"=", "=>", ":="}))


def _declared(tokens, index):
    for token in reversed(tokens[max(0, index - 12):index]):
        if token.kind == "newline" or token.value in {"=", "=>", ";", "{", "}", "?"}:
            return False
        if token.kind == "word" and token.value.casefold() in _DECLARATORS:
            return True
    return False


def _binding_operator(tokens, index, closing):
    at = index + 1
    brace = _next_token(tokens, at)
    if brace in closing and tokens[brace].value == "{":
        end = closing[brace]
        accessors = {token.value.casefold() for token in tokens[brace + 1:end] if token.kind != "newline"}
        if "get" in accessors and accessors <= {"get", "set", "init", "private", "protected", "internal", ";"}:
            at = _next_token(tokens, end + 1)
    return at


def _typed_initializer(tokens, op, parent):
    # A comma inside a TS generic or tuple belongs to the declared type.
    angle = 0
    for index in range(op + 1, len(tokens)):
        token = tokens[index]
        if token.parent != parent:
            continue
        if token.value == "<":
            angle += 1
        elif token.value == ">" and angle:
            angle -= 1
        elif token.value == "=" and not angle:
            return index
        elif not angle and (token.kind == "newline" or token.value in {";", ",", "}"}):
            return None
    return None


def _value_stop(tokens, first):
    """Scan a RHS up to its statement/sibling boundary, including line continuations."""
    depth, previous = [], None
    at = first
    while at < len(tokens):
        token = tokens[at]
        if token.kind == "newline":
            ahead = at + 1
            if (ahead >= len(tokens) or tokens[ahead].kind == "newline"
                    or (not depth and previous not in _CONTINUE_OPS
                        and tokens[ahead].value not in _CONTINUE_OPS)):
                break
        elif token.kind == "literal" and token.end == token.last:
            return at + 1
        elif token.kind == "symbol":
            if token.value in _PAIRS:
                depth.append(_PAIRS[token.value])
            elif token.value in (")", "]", "}"):
                if not depth or token.value != depth.pop():
                    break
            elif not depth and token.value in (",", ";"):
                break
            previous = token.value
        else:
            previous = token.value
        at += 1
    return at


def _literal_span(token, spans):
    if token.kind == "literal" and token.first < token.last:
        spans.append((token.first, token.last))


def _lookup_key(tokens, index, closing):
    parent = tokens[index].parent
    if parent < 0 or _next_token(tokens, parent + 1) != index:
        return False
    receiver = _previous_token(tokens, parent)
    if receiver < 0:
        return False
    if tokens[parent].value == "[" and _next_token(tokens, index + 1) == closing.get(parent):
        return tokens[receiver].kind == "word" or tokens[receiver].value in {")", "]"}
    name = tokens[receiver].value.casefold().rsplit(".", 1)[-1]
    return tokens[parent].value == "(" and name in {"getenvironmentvariable", "getenv"}


def _value_spans(text, tokens, op, closing, spans, *, bare=False, header=False, yaml=False):
    start = tokens[op].end
    if header:
        newline = _BREAK.search(text, start)
        end = newline.start() if newline else len(text)
        if text[start:end].strip():
            left = start + len(text[start:end]) - len(text[start:end].lstrip(" \t"))
            spans.append((left, end))
        return
    if yaml:
        block = _BLOCK_SCALAR.match(text, _HSPACE.match(text, start).end())
        if block:
            spans.append((block.start(), _block_end(text, block.end(), tokens[op].start)))
            return
    first = _next_token(tokens, op + 1)
    if first >= len(tokens) or first > op + 2:
        return
    begin = tokens[first].start
    if tokens[first].value in {"{", "["} and first in closing:
        spans.append((begin, tokens[closing[first]].end))
        return
    end = _value_stop(tokens, first)
    if end <= first:
        return
    if tokens[first].value in {"{", "["}:
        spans.append((begin, tokens[end - 1].end))
        return
    literals = [index for index in range(first, end) if tokens[index].kind == "literal"]
    if literals:
        for index in literals:
            if not _lookup_key(tokens, index, closing):
                _literal_span(tokens[index], spans)
        return
    tail = end - 1
    while tail >= first and tokens[tail].kind == "newline":
        tail -= 1
    raw = text[begin:tokens[tail].end]
    if (raw and raw.casefold() not in _SENTINELS and not raw.startswith(REDACTED)
            and not any(c in raw for c in "()[]{}")
            and (bare or re.fullmatch(r"[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)+", raw))):
        spans.append((begin, tokens[tail].end))


def _named_pair(text, tokens, index, classify):
    if index + 2 >= len(tokens) or tokens[index + 1].value != ":" or not _member_label(tokens, index):
        return None
    name = _next_token(tokens, index + 2)
    if name >= len(tokens) or not classify(_name_text(text, tokens[name]))[1]:
        return None
    comma = _next_token(tokens, name + 1)
    if comma >= len(tokens) or tokens[comma].value != ",":
        return None
    field = _next_token(tokens, comma + 1)
    if (field + 1 < len(tokens) and tokens[field].parent == tokens[index].parent
            and classify(_name_text(text, tokens[field]))[0] == ("value",) and tokens[field + 1].value == ":"):
        return field + 1
    return None


def _sql_values(text, tokens, index, closing, classify, spans):
    row = _next_token(tokens, index + 1)
    while row in closing and tokens[row].value == "(":
        key = _next_token(tokens, row + 1)
        comma = _next_token(tokens, key + 1)
        value = _next_token(tokens, comma + 1)
        end = closing[row]
        if (value < end and tokens[key].kind == "literal" and tokens[comma].value == ","
                and classify(_name_text(text, tokens[key]))[1]):
            _literal_span(tokens[value], spans)
        sep = _next_token(tokens, end + 1)
        if sep >= len(tokens) or tokens[sep].value != ",":
            return
        row = _next_token(tokens, sep + 1)


def _rewrite(text, spans):
    out, offset = [], 0
    start = end = 0
    for first, last in sorted(spans):
        if first <= end:
            end = max(end, last)
            continue
        if end > start:
            out.extend((text[offset:start], _masked(text[start:end])))
            offset = end
        start, end = first, last
    if end > start:
        out.extend((text[offset:start], _masked(text[start:end])))
        offset = end
    return "".join((*out, text[offset:]))


def _redact_bindings(text, classify):
    if not _BIND_HINT.search(text):
        return text
    tokens, closing = _tokens(text)
    spans = []
    for index, token in enumerate(tokens):
        if token.kind not in ("word", "literal"):
            continue
        if token.kind == "literal" and _CONNECTION_FIELD.search(text[token.first:token.last]):
            _literal_span(token, spans)
        if token.kind == "word" and token.value.casefold() == "values":
            _sql_values(text, tokens, index, closing, classify, spans)
        at = _binding_operator(tokens, index, closing)
        before = _previous_token(tokens, index)
        reverse = token.kind == "word" and index >= 2 and tokens[index - 1].value in _COMPARE
        if not reverse and (at >= len(tokens) or tokens[at].value not in (_COMPARE | {":", "=", ":=", "=>"})):
            continue
        parts, sensitive = classify(_name_text(text, token))
        if parts in {("name",), ("key",)}:
            pair = _named_pair(text, tokens, index, classify)
            if pair is not None:
                _value_spans(text, tokens, pair, closing, spans, bare=True)
        if not sensitive:
            continue
        if reverse:
            _literal_span(tokens[index - 2], spans)
        if at >= len(tokens):
            continue
        op = tokens[at].value
        if op in _COMPARE:
            right = _next_token(tokens, at + 1)
            if token.kind == "word" and right < len(tokens):
                _literal_span(tokens[right], spans)
            continue
        if op not in {":", "=", ":=", "=>"} or _argument_slot(tokens, index):
            continue
        member = _member_label(tokens, index)
        declared = token.kind == "word" and _declared(tokens, index)
        if token.kind == "literal" and not (member or
                (op == "=>" and before >= 0 and tokens[before].value == "[")):
            continue
        header = op == ":" and token.kind == "word" and member and (
            parts[-1:] == ("authorization",) or "".join(parts) in {"cookie", "setcookie"})
        if op == ":" and declared:
            # TypeScript annotations are not values. Only scan after their initializer.
            initializer = _typed_initializer(tokens, at, token.parent)
            if initializer is None:
                continue
            at = initializer
        elif (op == ":" and not member) or (op == "=>" and not (declared or token.kind == "literal")):
            continue
        bare = ((op == ":" and member and not declared) or token.value.isupper()
                or (not declared and token.kind == "word" and "." not in token.value
                    and tokens[at].start == token.end))
        _value_spans(text, tokens, at, closing, spans, bare=bare, header=header,
                     yaml=(op == ":" and member and not declared))
    return _rewrite(text, spans)


def _mask_encoded_value(value: str, *, path_component=False) -> str:
    token = value.rstrip("=")
    if len(token) < 32:
        return value
    is_hex = _HEX.fullmatch(token) is not None
    counter = Counter(token.casefold() if is_hex else token)
    entropy = math.log2(len(token)) - sum(n * math.log2(n) for n in counter.values()) / len(token)
    # Unlike opaque base64, whole directory hierarchies can cross the
    # ordinary threshold merely by adding more source identifiers. Still
    # scan each component, including a secret embedded in such a path.
    if token.count("/") >= 3 and entropy < _SLASH_HEAVY_ENTROPY:
        return "/".join(_mask_encoded_value(part, path_component=True) for part in value.split("/"))
    threshold = _HEX_ENTROPY if is_hex else _BASE64_ENTROPY
    if path_component and not is_hex and _PASCAL_WORDS.fullmatch(value):
        # Natural multiword type names in a directory path can sit just above
        # the base64 threshold. Do not relax signature or key-based masking.
        threshold = _PATH_IDENTIFIER_ENTROPY
    return REDACTED if entropy >= threshold else value


def _redact_entropy(text: str) -> str:
    # Opaque-token heuristics cannot by themselves turn an email or an
    # explicitly labelled account/merchant ID into a secret. Typed bindings
    # and known credential formats have already been checked on all text.
    spans = [match.span("id") for match in _ACCOUNT_ID.finditer(text)]
    if "@" in text:
        spans.extend(match.span() for match in _ACCOUNT_EMAIL.finditer(text))

    def scan(part):
        return _ENCODED.sub(lambda m: _mask_encoded_value(m[0]), part)

    if not spans:
        return scan(text)
    out = []
    offset = 0
    for first, last in sorted(spans):
        if first > offset:
            out.append(scan(text[offset:first]))
        if last > offset:
            out.append(text[max(offset, first):last])
            offset = last
    out.append(scan(text[offset:]))
    return "".join(out)


def redact_code(text: str) -> str:
    """Mask credentials before paging, while retaining account data and line breaks."""
    if not isinstance(text, str):
        raise RedactError("redact_failed")
    try:
        text.encode("utf-8", errors="strict")
        text = _PEM.sub(lambda m: _masked(m[0]), text)
        text = _URL_USERINFO.sub(lambda m: m[1] + REDACTED + "@", text)
        text = _WEBHOOK.sub(lambda m: m[1] + REDACTED, text)
        text = _QUERY_SECRET.sub(lambda m: m["key"] + REDACTED, text)
        text = _COMPOUND_CONNECTION.sub(
            lambda m: _CONNECTION_VALUE.sub(lambda field: field[1] + REDACTED, m[0]), text)
        classify = _key_classifier()
        text = _redact_split_values(text, classify)
        text = _redact_bindings(text, classify)
        text = _SIGNATURES.sub(REDACTED, text)
        text = _BEARER.sub(REDACTED, text)
        return _redact_entropy(text)
    except (UnicodeError, ValueError, RecursionError):
        raise RedactError("redact_failed") from None


def redact_text(text: str) -> str:
    """Apply the same secret-only policy to free text."""
    return redact_code(text)


def contains_secret(text: str) -> bool:
    """Sensitive paths must be omitted, not displayed with a changed name."""
    return redact_code(text) != text


# Version identifies scanner semantics not represented by a regex or threshold.
POLICY_DIGEST = hashlib.sha256(json.dumps((
    6, DENY_PATTERNS, REDACTED, _KEY_FAMILIES, _COMPOUND_KEYS, sorted(_KEY_EXACT),
    sorted(_VALUE_QUALIFIERS), sorted(_CONTINUE_OPS), sorted(_DECLARATORS), sorted(_CONTROL),
    sorted(_SENTINELS), sorted(_COMPARE),
    [(p.pattern, p.flags) for p in (_PEM, _LEX, _BIND_HINT, _YAML_NAME, _YAML_VALUE, *_XML_VALUE_PAIRS,
                                    _CAMEL_BOUNDARY, _BREAK, _HSPACE, _BLOCK_SCALAR, _QUERY_SECRET,
                                    _COMPOUND_CONNECTION, _CONNECTION_VALUE, _CONNECTION_FIELD, _URL_USERINFO,
                                    _WEBHOOK, _BEARER, _SIGNATURES, _ACCOUNT_EMAIL, _ACCOUNT_ID,
                                    _ENCODED, _HEX, _PASCAL_WORDS)],
    _HEX_ENTROPY, _BASE64_ENTROPY, _SLASH_HEAVY_ENTROPY, _PATH_IDENTIFIER_ENTROPY,
), ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
