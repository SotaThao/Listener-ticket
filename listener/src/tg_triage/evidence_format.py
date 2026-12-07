"""Validate code_repro/v1 against read provenance and render GitHub Evidence."""

import math
import re
import unicodedata
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from urllib.parse import quote

from .code_catalog import _ID
from .code_redact import RedactError, contains_secret, is_denied, redact_code, redact_text
from .code_tools import ALLOWED_REFS, GITHUB_REPOS, TARGETS, Pin, _is_sha
from .issue_format import line_safe, sanitize
from .ticket_templates import active


CONTRACT = "code_repro/v1"
MAX_EXCERPTS = 3
MAX_EXCERPT_LINES = 15
MAX_TEXT = 600
MAX_FLOW = 8
MAX_MODULES = 3
MAX_QUESTIONS = 5
EVIDENCE_MAX_BYTES = 16384
BODY_MAX_CHARS = 65536

_PLATFORM = {"app": "App", "webapp": "Webapp", "both": "Webapp và App", "be": "Backend"}
_TARGET = {"be": "BE", "fe_webapp": "FE Webapp", "fe_app": "FE App"}
_SCOPE = {"modules": "Trong các module", "repo": "Đã mở rộng ra repo"}
_CONCLUSION = {"matched": "Khớp code", "located": "Đã định vị",
               "need_info": "Chưa đủ thông tin", "not_found": "Không tìm thấy"}
_CONFIDENCE = {"high": "Cao", "medium": "Trung bình", "low": "Thấp"}
_SUMMARY_FIELDS = (
    ("conclusion", "conclusion", _CONCLUSION),
    ("confidence", "confidence", _CONFIDENCE),
    ("platform", "platform", _PLATFORM),
    ("searched_scope", "scope", _SCOPE),
)
_KNOWLEDGE_LABELS = {"mcp": "Knowledge MCP", "pack": "gói dự phòng Knowledge MCP"}
_KNOWLEDGE_FOOTER = re.compile(
    r"\n\nNguồn tri thức (?:Knowledge MCP|gói dự phòng Knowledge MCP) tại SHA `[0-9a-f]{40}`\.\Z"
)
_MARKER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_SOURCE_MARKER = re.compile(r"<!-- tg:-?[0-9]+:[0-9]+ -->")
_HOST_MARKER = re.compile(r"<!-- tg(?:[:\-])", re.IGNORECASE)
_CONTRACT_DETAILS = frozenset({
    "missing_field", "unknown_field", "text_too_long", "too_many_items", "bad_value", "search_incomplete",
})


class EvidenceContractError(ValueError):
    """A model result needs repair, or a host argument is invalid."""

    def __init__(self, message="invalid_contract", *, detail="bad_value", fields=()):
        super().__init__(message)
        self.detail = detail if type(detail) is str and detail in _CONTRACT_DETAILS else "bad_value"
        self.fields = tuple(name for name in fields if name in _FIELD_NAMES)

class EvidenceTooLarge(ValueError):
    """Evidence or the whole issue cannot fit without cutting a section."""


@dataclass(frozen=True)
class ReproResult:
    contract: str
    platform: str
    platform_reason: str
    modules: tuple[dict, ...]
    searched_scope: str
    conclusion: str
    confidence: str
    flow: tuple[dict, ...]
    cause: str
    change_points: tuple[dict, ...]
    impact: str
    excerpts: tuple[dict, ...]
    questions: tuple[str, ...]
    needs_runtime_check: bool


RESULT_FIELDS = tuple(ReproResult.__dataclass_fields__)
_FIELD_NAMES = frozenset(RESULT_FIELDS)
_OPTIONAL_TEXT = frozenset({"cause", "impact"})
_REQUIRED_FIELDS = _FIELD_NAMES - _OPTIONAL_TEXT


def _shape(value, keys, *, optional=()):
    if type(value) is not dict:
        raise EvidenceContractError()
    missing = keys - value.keys()
    if missing:
        raise EvidenceContractError(detail="missing_field", fields=sorted(missing))
    if value.keys() - keys.union(optional):
        raise EvidenceContractError(detail="unknown_field")


@contextmanager
def _section(name):
    try:
        yield
    except EvidenceContractError as error:
        error.fields = (name,)
        raise
    except RedactError:
        raise EvidenceContractError("redact_failed", fields=(name,)) from None


def _one_of(value, choices):
    if type(value) is not str or value not in choices:
        raise EvidenceContractError("invalid_contract")
    return value


def _array(value, limit=None):
    if type(value) is not list:
        raise EvidenceContractError()
    if limit is not None and len(value) > limit:
        raise EvidenceContractError(detail="too_many_items")
    return value


def _text_value(value):
    if type(value) is not str:
        raise EvidenceContractError()
    if len(value) > MAX_TEXT:
        raise EvidenceContractError(detail="text_too_long")
    if any(unicodedata.category(c) == "Cs" for c in value):
        raise EvidenceContractError()
    return value


def _normalized_text(value):
    value = value.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    return "".join(c for c in value if c == "\n" or unicodedata.category(c) not in {"Cc", "Cf"})


def _free_text(value):
    return redact_text(_normalized_text(_text_value(value)))[:MAX_TEXT]


def _safe(value, *, inline=True):
    # Removing control characters must happen before scanning: otherwise
    # sanitize could join the pieces of a previously split credential. O9
    # retains account data while sanitize still neutralizes mentions/markup.
    return line_safe(sanitize(redact_text(_normalized_text(value)), inline=inline))


def _line(value):
    if type(value) is not int or value < 1:
        raise EvidenceContractError("invalid_contract")
    return value


def _valid_pin(target, pin):
    return (isinstance(pin, Pin) and pin.target == target and target in TARGETS
            and pin.ref == ALLOWED_REFS[target] and _is_sha(pin.sha40) and type(pin.stale) is bool)


def _proven(ledger, pins, target, path, first, last):
    if ledger is None or is_denied(path) or contains_secret(path):
        return False
    if pins is None:
        # With no explicit pin map the case-local ledger is still authoritative.
        return ledger._proven_range(target, ledger._sha.get(target), path, first, last)
    pin = pins.get(target)
    return _valid_pin(target, pin) and ledger._proven_range(target, pin.sha40, path, first, last)


def _locations(rows, ledger, pins):
    confirmed = []
    for row in _array(rows, MAX_FLOW):
        _shape(row, {"target", "path", "line", "note"}, optional={"symbol"})
        target, path, number = _one_of(row["target"], TARGETS), _text_value(row["path"]), _line(row["line"])
        note, symbol = _free_text(row["note"]), _free_text(row.get("symbol", "")).strip()
        if _proven(ledger, pins, target, path, number, number):
            confirmed.append(dict(target=target, path=path, line=number, symbol=symbol, note=note))
    return tuple(confirmed)


def _excerpts(rows, ledger, pins):
    confirmed = []
    for row in _array(rows):
        _shape(row, {"target", "path", "from", "to"})
        target, path = _one_of(row["target"], TARGETS), _text_value(row["path"])
        first, last = _line(row["from"]), _line(row["to"])
        if first > last:
            raise EvidenceContractError("invalid_contract")
        if len(confirmed) < MAX_EXCERPTS and _proven(ledger, pins, target, path, first, last):
            confirmed.append(dict(target=target, path=path, **{
                "from": first, "to": min(first + MAX_EXCERPT_LINES - 1, last),
            }))
    return tuple(confirmed)


def _module_rows(rows, selected_modules):
    if not isinstance(selected_modules, Mapping):
        raise EvidenceContractError("missing_selected_modules")
    for target, ids in selected_modules.items():
        if (target not in TARGETS or not isinstance(ids, (tuple, list, set, frozenset))
                or any(type(name) is not str or _ID.fullmatch(name) is None for name in ids)):
            raise EvidenceContractError("invalid_selected_modules")
    modules, seen = [], set()
    for row in _array(rows, MAX_MODULES):
        _shape(row, {"target", "id", "reason"})
        target, name = _one_of(row["target"], TARGETS), _text_value(row["id"])
        if _ID.fullmatch(name) is None or contains_secret(name):
            raise EvidenceContractError("invalid_contract")
        reason = _free_text(row["reason"])
        if (target, name) not in seen and name in selected_modules.get(target, ()):
            seen.add((target, name))
            modules.append(dict(target=target, id=name, reason=reason))
    return tuple(modules)


def validate_result(raw, ledger, *, pins=None, kind=None, searched_scope="modules", selected_modules=None):
    """Validate the model object against host scope, module selection and provenance.

    W2-D must supply selected_modules from approved/linked IDs, or {} if none.
    Unproven locations are discarded. A positive conclusion that loses all
    location evidence asks the caller to run its contract repair/fallback.
    """
    _shape(raw, _REQUIRED_FIELDS, optional=_OPTIONAL_TEXT)
    with _section("contract"):
        _one_of(raw["contract"], (CONTRACT,))
    with _section("platform"):
        platform = _one_of(raw["platform"], _PLATFORM)
    with _section("searched_scope"):
        _one_of(raw["searched_scope"], _SCOPE)
        scope = _one_of(searched_scope, _SCOPE)
    with _section("conclusion"):
        conclusion = _one_of(raw["conclusion"], _CONCLUSION)
        if ((kind is not None and kind not in ("bug", "task"))
                or (kind == "bug" and conclusion == "located") or (kind == "task" and conclusion == "matched")):
            raise EvidenceContractError()
    with _section("confidence"):
        confidence = _one_of(raw["confidence"], _CONFIDENCE)
    with _section("needs_runtime_check"):
        if type(raw["needs_runtime_check"]) is not bool:
            raise EvidenceContractError()
    with _section("flow"):
        flow = _locations(raw["flow"], ledger, pins)
    with _section("change_points"):
        changes = _locations(raw["change_points"], ledger, pins)
    with _section("excerpts"):
        excerpts = _excerpts(raw["excerpts"], ledger, pins)
    if conclusion in ("matched", "located") and not (flow or changes or excerpts):
        raise EvidenceContractError("unproven_conclusion", fields=("conclusion",))
    with _section("questions"):
        questions = tuple(text for item in _array(raw["questions"], MAX_QUESTIONS)
                          if (text := _free_text(item).strip()))
        if conclusion == "need_info" and not questions:
            raise EvidenceContractError("missing_questions")
    with _section("platform_reason"):
        platform_reason = _free_text(raw["platform_reason"])
    with _section("modules"):
        modules = _module_rows(raw["modules"], selected_modules)
    with _section("cause"):
        cause = _free_text(raw.get("cause", ""))
    with _section("impact"):
        impact = _free_text(raw.get("impact", ""))
    return ReproResult(
        CONTRACT, platform, platform_reason, modules, scope, conclusion, confidence,
        flow, cause, changes, impact, excerpts, questions, raw["needs_runtime_check"],
    )


def code_link(target, sha, path, line, end_line=None):
    """Build a GitHub link only from typed target, pin, exact path and line numbers."""
    _one_of(target, TARGETS)
    if not _is_sha(sha) or is_denied(path) or contains_secret(path):
        raise EvidenceContractError("invalid_location")
    first = _line(line)
    end = first if end_line is None else _line(end_line)
    if end < first:
        raise EvidenceContractError("invalid_location")
    encoded = "/".join(quote(part, safe="") for part in path.split("/"))
    fragment = f"#L{first}" if first == end else f"#L{first}-L{end}"
    return f"https://github.com/{GITHUB_REPOS[target]}/blob/{sha}/{encoded}{fragment}"


def _marker(family, value):
    if type(value) is not str or _MARKER_ID.fullmatch(value) is None or "--" in value:
        raise EvidenceContractError("invalid_marker")
    return f"<!-- {family}:{value} -->"


def evidence_marker(run_id):
    return _marker("tg-evidence:v1", run_id)


def update_marker(job_id):
    return _marker("tg-evidence-update", job_id)


def status_target(conclusion, confidence):
    return "Todo" if conclusion in ("matched", "located") and confidence in ("medium", "high") else "Define"


def _symbol_key(symbol):
    return "".join(symbol.split()).strip("()").casefold()


def _places(result):
    places = {}
    if result is not None:
        for row in (*result.flow, *result.change_points):
            places.setdefault((row["target"], row["path"], _symbol_key(row.get("symbol", ""))), row)
        located_files = {key[:2] for key in places}
        for row in result.excerpts:
            file = (row["target"], row["path"])
            if file not in located_files:
                places.setdefault((*file, ""), dict(
                    target=row["target"], path=row["path"], line=row["from"], symbol="", note="",
                ))
    return places


def compute_delta(previous, current):
    """Publish new locations or a changed verdict, not missing old locations alone."""
    if current is None:
        return None
    before, after = _places(previous), _places(current)
    added = after.keys() - before.keys()
    if (previous is not None and previous.conclusion == current.conclusion
            and previous.confidence == current.confidence and not added):
        return None
    return dict(
        previous_conclusion=previous.conclusion if previous is not None else None,
        previous_confidence=previous.confidence if previous is not None else None,
        added=tuple(dict(after[key]) for key in sorted(added)),
        removed=tuple(sorted(before.keys() - after.keys())),
    )


def _link_label(target, path, first, last, pins):
    suffix = str(first) if first == last else f"{first}–{last}"
    return f"{_TARGET[target]} [{_safe(path)}:{suffix}]({code_link(target, pins[target].sha40, path, first, last)})"


def _location_text(row, pins, *, notes=True):
    text = _link_label(row['target'], row['path'], row['line'], row['line'], pins)
    if row.get('symbol'):
        text += ' · ' + _safe(row['symbol'])
    if notes and row.get('note'):
        text += ' — ' + _safe(row['note'])
    return text


def _location_lines(rows, pins, ledger, *, notes=True):
    rendered = []
    for row in rows:
        target, path, number = row["target"], row["path"], row["line"]
        if _proven(ledger, pins, target, path, number, number):
            rendered.append(_location_text(row, pins, notes=notes))
    return rendered


def published_create_projection(result, stored_pins, block):
    """Carry only locations visible in the exact verified publication."""
    if block is None:
        return replace(result, flow=(), change_points=(), excerpts=())
    pins = {target: Pin(**raw) for target, raw in stored_pins.items() if target in TARGETS}
    if any(not _valid_pin(target, pin) for target, pin in pins.items()):
        raise EvidenceContractError('invalid_pin')
    lines, fence = set(), None
    for line in block.splitlines():
        if fence is not None:
            if line == fence:
                fence = None
        elif re.fullmatch(r'`{3,}', line):
            fence = line
        else:
            lines.add(line)
    flow = {re.sub(r'^[1-9][0-9]*\. ', '', line) for line in lines if re.match(r'^[1-9][0-9]*\. ', line)}
    changes = {line[2:] for line in lines if line.startswith('- ')}
    return replace(result,
        flow=tuple(row for row in result.flow if row['target'] in pins and _location_text(row, pins) in flow),
        change_points=tuple(row for row in result.change_points
                            if row['target'] in pins and _location_text(row, pins) in changes),
        excerpts=tuple(row for row in result.excerpts if row['target'] in pins and _link_label(
            row['target'], row['path'], row['from'], min(row['to'], row['from'] + MAX_EXCERPT_LINES - 1), pins) in lines))


def _snippet_rows(rows, pins, ledger, read_excerpt):
    snippets = []
    if read_excerpt is None:
        return snippets
    for row in rows[:MAX_EXCERPTS]:
        target, path, first = row["target"], row["path"], row["from"]
        last = min(row["to"], first + MAX_EXCERPT_LINES - 1)
        if not _proven(ledger, pins, target, path, first, last):
            continue
        lines = read_excerpt(target, path, first, last)
        if (not isinstance(lines, (tuple, list)) or len(lines) != last - first + 1
                or any(type(line) is not str or "\n" in line for line in lines)):
            raise EvidenceContractError("invalid_excerpt")
        clean = redact_code("\n".join(line.replace("\r", "") for line in lines))
        # A literal repo line inside a fence is not a publishing receipt.
        clean = _HOST_MARKER.sub(lambda match: match[0].replace("<!--", "<!--\u200b"), clean)
        fence = "`" * (max(2, max((len(run) for run in re.findall(r"`+", clean)), default=0)) + 1)
        snippets.append(f"{_link_label(target, path, first, last, pins)}\n\n{fence}\n{clean}\n{fence}")
    return snippets


def _commits(pins):
    result = []
    for target in TARGETS:
        pin = pins.get(target)
        if pin is None:
            continue
        if not _valid_pin(target, pin):
            raise EvidenceContractError("invalid_pin")
        branch = ALLOWED_REFS[target].rsplit("/", 1)[1]
        stale = " · code có thể cũ" if pin.stale else ""
        result.append(f"{_TARGET[target]} `{GITHUB_REPOS[target]}@{pin.sha40}` ({branch}){stale}")
    return result


def _metrics(tool_calls, elapsed_s):
    parts = []
    if type(tool_calls) is int and tool_calls >= 0:
        parts.append(f"{tool_calls} lượt tool")
    if type(elapsed_s) in (int, float) and math.isfinite(elapsed_s) and elapsed_s >= 0:
        mins, secs = divmod(int(elapsed_s), 60)
        parts.append((f"{mins} phút " if mins else "") + f"{secs} giây")
    return " " + " · ".join(parts) + "." if parts else ""


def _common(result, pins, tool_calls, elapsed_s):
    return dict(conclusion=_CONCLUSION[result.conclusion], confidence=_CONFIDENCE[result.confidence],
                platform=_PLATFORM[result.platform], scope=_SCOPE[result.searched_scope],
                commits=_commits(pins), metrics=_metrics(tool_calls, elapsed_s))


def _evidence_fits(block, max_chars):
    return (len(block) <= max_chars and len(block.encode("utf-8")) <= EVIDENCE_MAX_BYTES)


def _fit(templates, filename, slots, snippets, marker, max_chars, *,
         optional=(), optional_lists=(), module_labels=None, provenance=""):
    while True:
        if snippets:
            slots["excerpts"] = "\n\n".join(snippets)
        else:
            slots.pop("excerpts", None)
        block = templates.render(filename, "body", slots) + provenance + "\n\n" + marker
        if _evidence_fits(block, max_chars):
            return block
        if snippets:
            snippets.pop()
            continue
        if module_labels is not None and slots.get("modules") != module_labels:
            slots["modules"] = module_labels
            continue
        for name, minimum in optional_lists:
            if len(slots.get(name, ())) > minimum:
                slots[name].pop()
                break
        else:
            for name in optional:
                if slots.get(name):
                    slots.pop(name)
                    break
            else:
                raise EvidenceTooLarge("evidence_too_large")


def knowledge_provenance(knowledge_sha=None, knowledge_mode=None):
    if knowledge_sha is None and knowledge_mode is None:
        return ""
    if (not isinstance(knowledge_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", knowledge_sha)
            or type(knowledge_mode) is not str or knowledge_mode not in _KNOWLEDGE_LABELS):
        raise EvidenceContractError("invalid_knowledge_receipt")
    label = _KNOWLEDGE_LABELS[knowledge_mode]
    return f"\n\nNguồn tri thức {label} tại SHA `{knowledge_sha}`."


def _summary_slots(result):
    if not isinstance(result, Mapping) or result.get("contract") != CONTRACT:
        return None
    try:
        return {slot: labels[result[field]] for field, slot, labels in _SUMMARY_FIELDS}
    except (KeyError, TypeError):
        return None


def _summary_provenance(knowledge):
    if knowledge is None:
        return ""
    if not isinstance(knowledge, Mapping):
        raise EvidenceContractError("invalid_knowledge_receipt")
    return knowledge_provenance(knowledge.get("sha"), knowledge.get("mode"))


def render_creation_summary(result, *, run_id, knowledge=None):
    """Render only the fixed labels approved for GitHub, including when replaying an old run."""
    slots = _summary_slots(result)
    block_name = "body" if slots is not None else "technical_failure"
    body = active().render("evidence.md", block_name, slots)
    return body + _summary_provenance(knowledge) + "\n\n" + evidence_marker(run_id)


def is_creation_summary(block, *, run_id):
    """Check the whole suffix against the template with only host-selected labels."""
    body, _, marker = block.rpartition("\n\n")
    if marker != evidence_marker(run_id):
        return False
    body = _KNOWLEDGE_FOOTER.sub("", body)
    templates = active()
    if body == templates.render("evidence.md", "technical_failure"):
        return True
    placeholders = {slot: "{" + slot + "}" for _, slot, _ in _SUMMARY_FIELDS}
    pattern = re.escape(templates.render("evidence.md", "body", placeholders))
    for _, name, labels in _SUMMARY_FIELDS:
        allowed = "|".join(map(re.escape, labels.values()))
        pattern = pattern.replace(re.escape(placeholders[name]), f"(?:{allowed})")
    return re.fullmatch(pattern, body) is not None


def render_update_summary(result, delta, *, job_id, knowledge=None, promoted=False):
    """Describe verified changes without copying example text, paths or source lines."""
    slots = _summary_slots(result)
    if slots is None:
        raise EvidenceContractError("invalid_summary")
    previous_conclusion, previous_confidence = delta["previous_conclusion"], delta["previous_confidence"]
    changes = []
    if previous_conclusion is None and previous_confidence is None:
        changes.append("Lần trước chưa có kết quả xác minh trên code.")
    else:
        if previous_conclusion != result["conclusion"]:
            changes.append(f"Kết luận trước: {_CONCLUSION[previous_conclusion]}.")
        if previous_confidence != result["confidence"]:
            changes.append(f"Độ tin cậy trước: {_CONFIDENCE[previous_confidence]}.")
    if delta["added"]:
        changes.append("Có thêm vị trí đã xác minh trên code.")
    if delta["removed"]:
        changes.append("Tập vị trí đã xác minh thay đổi.")
    if not changes:
        raise EvidenceContractError("empty_summary_update")
    slots.update(delta=changes, promoted="yes" if promoted else "")
    body = active().render("evidence-update.md", "body", slots)
    return body + _summary_provenance(knowledge) + "\n\n" + update_marker(job_id)


def evidence_contains_secret(evidence, *, run_id=None, job_id=None, stored_pins, provenance):
    """Scan all release text; exclude the exact host-generated receipt projections."""
    text, _, marker = evidence.rpartition("\n")
    if (run_id is None) == (job_id is None):
        return True
    expected = evidence_marker(run_id) if run_id is not None else update_marker(job_id)
    if marker != expected:
        return True
    if provenance and text.endswith(provenance + "\n"):
        text = text[:-len(provenance) - 1]
    for target in TARGETS:
        raw = stored_pins.get(target)
        try:
            pin = Pin(**raw) if isinstance(raw, dict) else None
        except TypeError:
            return True
        if pin is None:
            continue
        if not _valid_pin(target, pin):
            return True
        repo = GITHUB_REPOS[target]
        branch = ALLOWED_REFS[target].rsplit("/", 1)[1]
        text = text.replace(f"`{repo}@{pin.sha40}` ({branch})", f"`{repo}@commit` ({branch})")
        text = text.replace(f"](https://github.com/{repo}/blob/{pin.sha40}/",
                            f"](https://github.com/{repo}/blob/commit/")
    return contains_secret(text)


def render_evidence(result, *, run_id, pins=None, ledger=None, read_excerpt=None,
                    templates=None, tool_calls=None, elapsed_s=None, max_chars=BODY_MAX_CHARS,
                    knowledge_sha=None, knowledge_mode=None):
    """Render host-verified Evidence, or pass None for the technical fallback."""
    templates = active() if templates is None else templates
    marker = evidence_marker(run_id)
    provenance = knowledge_provenance(knowledge_sha, knowledge_mode)
    if result is None:
        block = templates.render("evidence.md", "technical_failure") + provenance + "\n\n" + marker
        if not _evidence_fits(block, max_chars):
            raise EvidenceTooLarge("evidence_too_large")
        return block

    pins = {} if pins is None else pins
    slots = _common(result, pins, tool_calls, elapsed_s)
    modules = [f'{_TARGET[row["target"]]} {_safe(row["id"])}' for row in result.modules]
    slots.update(
        platform_reason=_safe(result.platform_reason),
        modules=[label + (" — " + _safe(row["reason"]) if row["reason"] else "")
                 for label, row in zip(modules, result.modules)],
        flow=_location_lines(result.flow, pins, ledger),
        change_points=_location_lines(result.change_points, pins, ledger),
        cause=_safe(result.cause, inline=False),
        impact=_safe(result.impact, inline=False),
        questions=[_safe(text) for text in result.questions],
        runtime="Cần kiểm lại bằng thao tác trên app." if result.needs_runtime_check else "",
    )
    if result.conclusion in ("matched", "located") and not (slots["flow"] or slots["change_points"]):
        # A minimal body still needs at least one proof link even if the
        # code snippet is later omitted to meet a size limit.
        rows = (row for row in _places(result).values() if not row.get("symbol"))
        slots["flow"] = _location_lines(rows, pins, ledger, notes=False)[:1]
        if not slots["flow"]:
            raise EvidenceContractError("unproven_conclusion")
    snippets = _snippet_rows(result.excerpts, pins, ledger, read_excerpt)
    min_flow = int(bool(slots["flow"]) and (result.conclusion == "matched" or not slots["change_points"]))
    min_changes = int(bool(slots["change_points"]) and (result.conclusion == "located" or not slots["flow"]))
    return _fit(templates, "evidence.md", slots, snippets, marker, max_chars,
                optional_lists=(("flow", min_flow), ("change_points", min_changes),
                                ("questions", int(result.conclusion == "need_info"))),
                optional=("platform_reason", "impact", "cause", "metrics"), module_labels=modules,
                provenance=provenance)


def render_update(previous, current, *, job_id, pins=None, ledger=None, read_excerpt=None,
                  promoted=False, templates=None, tool_calls=None, elapsed_s=None, max_chars=BODY_MAX_CHARS,
                  knowledge_sha=None, knowledge_mode=None):
    """Return no comment for a technical failure or unchanged proven outcome."""
    delta = compute_delta(previous, current)
    if delta is None:
        return None
    pins = {} if pins is None else pins
    rows = _location_lines(delta["added"], pins, ledger)
    if len(rows) != len(delta['added']):
        raise EvidenceContractError('unproven_delta')
    verified_new = bool(rows)
    if previous is None:
        rows.insert(0, "Lần trước chưa có kết quả xác minh trên code.")
    if previous is not None and previous.conclusion != current.conclusion:
        rows.insert(0, f"Kết luận trước: {_CONCLUSION[previous.conclusion]}.")
    if previous is not None and previous.confidence != current.confidence:
        rows.insert(0, f"Độ tin cậy trước: {_CONFIDENCE[previous.confidence]}.")
    if delta["removed"]:
        rows.append("Tập vị trí đã xác minh thay đổi.")
    if not rows:
        return None
    if current.conclusion in ("matched", "located") and not _location_lines(_places(current).values(), pins, ledger):
        raise EvidenceContractError("unproven_conclusion")
    slots = _common(current, pins, tool_calls, elapsed_s)
    slots.update(delta=rows, promoted="yes" if promoted is True and
                 status_target(current.conclusion, current.confidence) == "Todo" else "")
    new_files = {(row["target"], row["path"]) for row in delta["added"]}
    excerpts = tuple(row for row in current.excerpts if (row["target"], row["path"]) in new_files)
    snippets = _snippet_rows(excerpts, pins, ledger, read_excerpt) if verified_new else []
    return _fit(active() if templates is None else templates, "evidence-update.md", slots, snippets,
                update_marker(job_id), max_chars, optional=("metrics",),
                provenance=knowledge_provenance(knowledge_sha, knowledge_mode))


def compose_body(base_body, evidence, *, render_smaller_evidence=None, render_base=None):
    """Append evidence and guard the complete POST body, including all markers.

    Optional renderers take a character budget and rebuild whole sections.
    With no renderer a persisted Evidence block is preserved exactly.
    """
    if type(base_body) is not str or (evidence is not None and type(evidence) is not str):
        raise EvidenceContractError("invalid_body")
    evidence = evidence or ""
    separator = "\n\n" if evidence else ""

    def fits():
        return _evidence_fits(evidence, BODY_MAX_CHARS - len(base_body) - len(separator))

    if not fits() and evidence and render_smaller_evidence is not None:
        budget = BODY_MAX_CHARS - len(base_body) - len(separator)
        if budget > 0:
            try:
                candidate = render_smaller_evidence(budget)
            except EvidenceTooLarge:
                pass
            else:
                marker = evidence.rsplit("\n", 1)[-1]
                if (type(candidate) is not str or not candidate
                        or (_HOST_MARKER.match(marker) and candidate.rsplit("\n", 1)[-1] != marker)):
                    raise EvidenceContractError("invalid_body")
                if _evidence_fits(candidate, budget):
                    evidence = candidate
    if not fits() and render_base is not None and _evidence_fits(evidence, BODY_MAX_CHARS):
        previous_marker = base_body.partition("\n")[0]
        candidate = render_base(BODY_MAX_CHARS - len(separator) - len(evidence))
        if (type(candidate) is not str or (_SOURCE_MARKER.fullmatch(previous_marker)
                and candidate.partition("\n")[0] != previous_marker)):
            raise EvidenceContractError("invalid_body")
        base_body = candidate
    if not fits():
        raise EvidenceTooLarge("body_too_large")
    return base_body + separator + evidence
