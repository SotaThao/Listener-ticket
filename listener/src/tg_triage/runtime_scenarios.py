"""Host-owned, fixture-only Webapp scenarios. No path, script or target from a ticket."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from types import MappingProxyType

from .code_tools import ALLOWED_REFS, GITHUB_REPOS
from .runtime_scope import resolve_terminal_scope

FE = "00496d2b36d362b6129697ec5411871a7d2db070"
BE = "d2f4102d72ef3e0ad88172ef20f4407fd78cf57a"
CATALOG = "a1bddd421457712223ea721286d9aef02749dacd05ddbc452e9ce2755f520489"
VERSION = "booking-selftest/1"
_PUBLIC = "src/components/public/booking/PublicBookingPage.jsx"
_STAFF = "src/components/staff-dashboard/calendar/StaffMyCalendar.tsx"
_BOOKING = "public-booking"
_CALENDAR = "staff-work-orders-calendar"


def _encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(_encode(value).encode()).hexdigest()


def _require(ok):
    if not ok:
        raise ValueError("invalid rehearsal contract")


@dataclass(frozen=True)
class Template:
    module_id: str
    actor: str
    route: str
    action: str
    flow_sha: str
    source: str
    line: int
    # (action, selected scope, expected state). Only a stale final state
    # reproduces the reported symptom. Intermediate controls must all pass.
    steps: tuple[tuple[str, str, str], ...]
    stale: str
    replies: tuple[str, ...]


TEMPLATES = MappingProxyType({
    "T01-01": Template(_BOOKING, "public", "/b/demo", "clear-search",
        "91767c37c65abf29acb2f707c992bfaca5ffd41d1a96c713967fc2c92a31c328", _PUBLIC, 811,
        (("open", "demo", "pair"), ("gel", "demo", "gel"), ("clear", "demo", "pair")), "gel", ()),
    "T01-02": Template(_BOOKING, "public", "/b/demo", "search-missing",
        "409fe766c889ed801ade67cc3f7c8990fd6499321f21d6a31e1f1ee77b7fed99", _PUBLIC, 803,
        (("open", "demo", "pair"), ("missing", "demo", "empty")), "pair", ()),
    "T02-01": Template(_CALENDAR, "staff", "/staff/calendar", "switch-back",
        "3b143d62dd22e8b688476f9eac767bec9181797d17702df256684263fd28da76", _STAFF, 76,
        (("open", "a", "a"), ("switch-b", "b", "b"), ("switch-a", "a", "a")), "b", ("a", "b", "a")),
    "T02-02": Template(_CALENDAR, "staff", "/staff/calendar", "switch-empty",
        "d465f2994702e692f1c5541aa591c3f3c65ad7c527e382163b0e4f98670ec663", _STAFF, 76,
        (("open", "a", "a"), ("switch-b", "b", "empty")), "a", ("a", "b")),
    "T04-01": Template(_CALENDAR, "staff", "/staff/calendar", "late-calendar",
        "473bb79349dcb6546e302462e67eddad23300afca2e4427f321a24a050ce5f1c", _STAFF, 76,
        (("open", "a", "pending"), ("switch-b", "b", "b")), "a", ("b", "a")),
})


def case_digest(case):
    """Fingerprint the complete reviewed case, not a truncated model excerpt."""
    refs = [(ref, asdict(msg) | {"received_at": msg.received_at.isoformat()})
            for ref, msg in case.sources]
    return digest([case.job_id, case.repo, case.issue_number, case.kind, dict(case.facts), refs])


@dataclass(frozen=True)
class Review:
    """Out-of-band QA choice. A model output never constructs a Review."""
    job_id: str
    case_sha: str
    key: str
    version: str
    module_id: str
    actor: str
    route: str
    action: str
    flow_sha: str
    fixture: str
    transport: str


def _descriptor(key, case_sha, transport):
    _require(type(key) is str and key in TEMPLATES and transport in ("app_server", "router"))
    _require(type(case_sha) is str and re.fullmatch("[0-9a-f]{64}", case_sha))
    spec = TEMPLATES[key]
    return dict(key=key, version=VERSION, module_id=spec.module_id, actor=spec.actor,
                route=spec.route, action=spec.action, flow_sha=spec.flow_sha, fixture=key,
                transport=transport, case_sha=case_sha, template_sha=digest(asdict(spec)),
                catalog_sha=CATALOG, fe_sha=FE, be_sha=BE, basis="observation")


_HOLDS = frozenset({"REVIEW_REQUIRED", "SOURCE_MISMATCH", "SCOPE_MISMATCH", "ACTION_UNPROVEN"})


def decode(text):
    data = json.loads(text)
    _require(type(data) is dict)
    if "hold" in data:
        _require(data["hold"] in _HOLDS and text == _encode({"hold": data["hold"]}))
    else:
        _require(text == _encode(_descriptor(data["key"], data["case_sha"], data["transport"])))
    return data


def run_digest(job_id, epoch, run, record):
    return digest([job_id, epoch, run.run_id, run.outcome, run.catalog_sha, run.pins, run.result, record])


@dataclass(frozen=True)
class Trial:
    record: str
    proof: str
    mode = "rehearse"


def held(job_id, epoch, run, reason="SOURCE_MISMATCH"):
    record = _encode({"hold": reason})
    decode(record)
    return Trial(record, run_digest(job_id, epoch, run, record))


def recheck(plan, job_id, epoch, run, current):
    """Re-read the verified message set under the same write lock as finish_job."""
    if plan.proof != run_digest(job_id, epoch, run, plan.record):
        return held(job_id, epoch, run)
    decision = decode(plan.record)
    if "hold" not in decision and (current is None or decision["case_sha"] != case_digest(current)):
        return held(job_id, epoch, run)
    return plan


class TrialPolicy:
    """Explicit opt-in only for a local QA worktree. No capability for live execution."""

    def __init__(self, catalog, reviews):
        self._catalog = catalog
        by_job = {}
        for review in reviews:
            _require(type(review) is Review and all(type(s) is str and s for s in asdict(review).values()))
            _require(review.job_id not in by_job)
            by_job[review.job_id] = review
        self._reviews = MappingProxyType(by_job)

    def choose(self, job_id, epoch, case, run, *, status_path, transport):
        from .codegraph_indexer import IndexFailure, read_ready_sync_status

        def hold(code):
            return held(job_id, epoch, run, code)

        request = self._reviews.get(job_id)
        if (request is None or case.job_id != job_id or case.kind != "bug"
                or request.case_sha != case_digest(case) or request.key not in TEMPLATES
                or transport not in ("router", "app_server")):
            return hold("REVIEW_REQUIRED")
        record = _descriptor(request.key, request.case_sha, transport)
        if any(record[k] != v for k, v in asdict(request).items() if k != "job_id"):
            return hold("SCOPE_MISMATCH")
        try:
            sync = read_ready_sync_status(status_path)
            pins = {t: sync.repos[GITHUB_REPOS[t]].refs[ALLOWED_REFS[t]] for t in ("fe_webapp", "be")}
            if (pins != {"fe_webapp": FE, "be": BE} or run.catalog_sha != CATALOG
                    or run.result.get("conclusion") != "matched" or run.result.get("confidence") != "high"):
                return hold("SOURCE_MISMATCH")
            selected = resolve_terminal_scope(self._catalog, run, expected_pins=pins,
                actor=request.actor, route=request.route, action_ids=[request.module_id])
            if selected.module_id != request.module_id or selected.reason != "selected":
                return hold("SCOPE_MISMATCH")
            spec = TEMPLATES[request.key]
            if not any(item.get("target") == "fe_webapp" and item.get("path") == spec.source
                       and type(item.get("from")) is int and type(item.get("to")) is int
                       and 0 < item["from"] <= spec.line <= item["to"]
                       for item in run.result.get("excerpts", ())):
                return hold("ACTION_UNPROVEN")
        except (IndexFailure, KeyError, ValueError, TypeError, AttributeError, OSError):
            return hold("SOURCE_MISMATCH")
        text = _encode(record)
        return Trial(text, run_digest(job_id, epoch, run, text))


def observe(key, samples, replies):
    """Only an independently observed stale final value can match a report."""
    _require(type(key) is str and key in TEMPLATES)
    spec = TEMPLATES[key]
    _require(type(samples) is list and len(samples) == len(spec.steps))
    _require(type(replies) is list and replies == list(spec.replies))
    for i, (sample, (action, scope, state)) in enumerate(zip(samples, spec.steps, strict=True)):
        _require(type(sample) is dict and sample.keys() == {"action", "state", "complete", "stable", "scope"})
        _require(sample["complete"] is True and sample["stable"] is True)
        _require(sample["action"] == action and sample["scope"] == scope)
        if sample["state"] != state:
            _require(i == len(samples) - 1 and sample["state"] == spec.stale)
            return "stale"
    return "expected"


def sample_digest(binding, hashes, steps, replies):
    return digest([binding, [["before", hashes["01-before.png"]], ["after", hashes["02-after.png"]]],
                   steps, replies])


def observation(report, files, binding):
    _require(set(report) == {"sample_id", "sha256", "steps", "replies"})
    hashes = {name: info["sha256"] for name, info in files.items()}
    _require(report["sha256"] == hashes)
    tag = observe(binding["scenario"]["key"], report["steps"], report["replies"])
    key = sample_digest(binding, hashes, report["steps"], report["replies"])
    _require(report["sample_id"] == key)
    # Only bounded, normalized action and state labels survive the host check.
    return _encode(dict(tag=tag, steps=report["steps"], replies=report["replies"], sample_id=key))


def verified(row, binding):
    sample = json.loads(row["web_observation"])
    hashes = {n: f["sha256"] for n, f in json.loads(row["manifest"]).items()}
    data = {k: sample[k] for k in ("sample_id", "steps", "replies")}
    recomputed = observation(data | {"sha256": hashes}, json.loads(row["manifest"]), binding)
    _require(row["web_observation"] == recomputed)
    return _encode(dict(observation=sample["tag"], verdict="OBSERVED" if sample["tag"] == "stale"
                        else "NOT_OBSERVED", basis="observation", sample_id=sample["sample_id"]))


def stopped(reason):
    _require(reason in _HOLDS or reason in ("BINDING_INVALID", "QUEUE_TIMEOUT", "RUN_TIMEOUT",
                                            "CLOCK_ROLLBACK", "CAPTURE_FAILED", "STORAGE_UNVERIFIED"))
    return _encode(dict(observation=None, verdict="BLOCKED", reason=reason))
