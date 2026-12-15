"""Fixed POS services template. Only normalized codes cross the storage boundary."""

import json

TEMPLATE = "7fcf87c19e9e7ac10554027fb538113a423a6d75db7423de7ed6e91145ce6e68"
_GEL = "Gel Demo"
_WAX = "Wax Demo"
_FLAGS = {
    "selected": True, "filter": "all", "busy": False, "error": False,
    "dirty": False, "complete": True,
}
_KEYS = frozenset((*_FLAGS, "query", "cards", "empty"))
_OUTCOMES = {
    "wax": ("WAX_VISIBLE", "REPRODUCED", "WAX_VISIBLE", 13),
    "pair": ("WAX_VISIBLE", "REPRODUCED", "WAX_VISIBLE", 13),
    "gel": ("GEL_ONLY", "NOT_REPRODUCED", "GEL_ONLY", 13),
    "empty": ("EMPTY_ANOMALY", "NOT_REPRODUCED", "CONFIRMED_EMPTY", 13),
}
_UI_STOPS = {
    "REQUEST_DENIED": 1, "SHOP_MISMATCH": 4, "PAIR_MISMATCH": 4,
    "MISSING_GEL": 7, "MISSING_WAX": 9, "INCOMPLETE": 13, "UNSTABLE": 13,
}
_STOPS = {
    **_UI_STOPS,
    "INVALID_BASELINE": 7,
    "INVALID_RESULT": 13, "OBSERVATION_UNAVAILABLE": 13,
    # No assertion about which UI step ran when a host operation failed.
    "QUEUE_TIMEOUT": 0, "RUN_TIMEOUT": None, "CLOCK_ROLLBACK": None,
    "INVALID_STOP": None, "BINDING_INVALID": None, "CAPTURE_FAILED": None, "STORAGE_UNVERIFIED": None,
}


class InvalidObservation(ValueError):
    def __init__(self, reason: str):
        self.reason = reason
        self.step = _STOPS[reason]
        super().__init__(reason, self.step)


def _valid(sample, query):
    if type(sample) is not dict or sample.keys() != _KEYS:
        return False
    if type(sample["query"]) is not str or sample["query"] != query:
        return False
    for key, expected in _FLAGS.items():
        value = sample[key]
        if type(value) is not type(expected) or value != expected:
            return False
    cards = sample["cards"]
    return (
        type(cards) is list
        and len(cards) <= 2
        and all(type(c) is str and c in (_GEL, _WAX) for c in cards)
        and len(set(cards)) == len(cards)
        and sample["empty"] is (not cards)
    )


def _stable(samples, query, reason):
    if (type(samples) is not list or len(samples) != 2
            or not all(_valid(s, query) for s in samples) or samples[0] != samples[1]):
        raise InvalidObservation(reason)
    return samples[0]["cards"]


def judge(before, after) -> str:
    baseline = _stable(before, "", "INVALID_BASELINE")
    if _GEL not in baseline:
        raise InvalidObservation("MISSING_GEL")
    if _WAX not in baseline:
        raise InvalidObservation("MISSING_WAX")
    cards = _stable(after, "gel", "INVALID_RESULT")
    if not cards:
        return "empty"
    if len(cards) == 2:
        return "pair"
    return "wax" if _WAX in cards else "gel"


def outcome(tag) -> tuple[str, str, str, int]:
    if type(tag) is not str or tag not in _OUTCOMES:
        raise InvalidObservation("INVALID_RESULT")
    return _OUTCOMES[tag]


def _require(ok):
    if not ok:
        raise InvalidObservation("INVALID_RESULT")


def _integer(n, low, high):
    return type(n) is int and low <= n <= high


def _d2(report, files):
    """D2 is narrowly qualified for the pair -> gel path only."""
    checks, sent, verified, events = (report[k] for k in ("checks", "sent", "verified", "events"))
    _require(type(checks) is list and len(checks) == 2)
    _require(all(type(d) is dict for d in (sent, verified, events)))
    _require(set(events) <= {"blocked", "chatDenied"}
             and all(_integer(n, 0, 100000) for n in events.values()))
    required = {"business", "me", "services", "categories", "tags", "progress", "signin"}
    _require(set(sent) in (required, required | {"refresh"}) and set(verified) == set(sent))
    for key in sent:
        _require(_integer(sent[key], 1, 1 if key in ("signin", "refresh") else 4))
        _require(_integer(verified[key], sent[key], sent[key]))
    for i, part in enumerate(("before", "after")):
        d = checks[i]
        optional = {"legacy", "legacyVisibility", "legacyY", "legacySearchY"}
        fields = {"part", "phase", "reason", "idle", "checked", "attempts",
                  "categoryCount", "legacyH", "visits"}
        _require(type(d) is dict and fields <= set(d) <= fields | optional)
        _require(d.get("legacyVisibility", "OK") in ("OK", "OFFSCREEN")
                 and d.get("legacy", "FIT") in ("FIT", "PANEL_BOUNDS", "SEARCH_OFFSCREEN")
                 and all(_integer(d.get(k, 0), -65535, 65535) for k in ("legacyY", "legacySearchY")))
        _require(d["part"] == part and d["phase"] == "checked"
                 and d["reason"] == "OK" and d["idle"] is True
                 and _integer(d["checked"], 2-i, 2-i) and _integer(d["attempts"], 1, 3)
                 and _integer(d["categoryCount"], 2, 65535)
                 and d["categoryCount"] == checks[0]["categoryCount"])
        h = files[f"0{i+1}-{part}.png"]["clip"]["height"]
        _require(_integer(d["legacyH"], h, h) and type(d["visits"]) is list
                 and 1 <= len(d["visits"]) <= 12 and all(_integer(n, 0, 32000) for n in d["visits"]))
    return "d2.gel"


def fixture_stop(report):
    """Accept an early stop from the explicit offline adapter, never an image or verdict."""
    fields = {"host", "uid", "mode", "run", "publication", "result", "template", "reason", "step"}
    reason = report.get("reason")
    if (set(report) != fields or report["template"] != TEMPLATE or type(reason) is not str
            or reason not in _UI_STOPS or type(report["step"]) is not int
            or report["step"] != _UI_STOPS[reason]):
        raise InvalidObservation("INVALID_STOP")
    raise InvalidObservation(reason)


def observation(report, files):
    """Only a trusted offline fixture transport can submit the richer rehearsal."""
    samples = report["samples"]
    _require(type(samples) is list and len(samples) == 2 and samples[0] == "pair")
    details = {"checks", "sent", "verified", "events"}
    if "pos" not in report:
        _require(samples[1] == "gel")
        if not details.intersection(report):
            return "unobserved"  # Legacy storage receipt, never a positive POS verdict.
        try:
            return _d2(report, files)
        except (KeyError, TypeError) as exc:
            raise InvalidObservation("INVALID_RESULT") from exc
    p = report["pos"]
    _require(report["mode"] == "rehearse" and "producer" not in report
             and not details.intersection(report) and type(p) is dict
             and set(p) == {"template", "capture_id", "sha256", "before", "after", "role"}
             and p["role"] == "owner" and p["template"] == TEMPLATE and p["capture_id"] == report["run"]
             and p["sha256"] == {name: v["sha256"] for name, v in files.items()})
    tag = judge(p["before"], p["after"])
    _require(samples[1] == tag)
    return "fixture." + tag


def _record(observation, verdict, reason, step):
    return json.dumps(dict(observation=observation, verdict=verdict, reason=reason, step=step),
                      sort_keys=True, separators=(",", ":"))


def blocked(reason):
    return _record(None, "BLOCKED", reason, _STOPS[reason])


def verified(tag, mode):
    if tag in (None, "unobserved"):
        return blocked("OBSERVATION_UNAVAILABLE")
    if tag == "d2.gel":
        return _record(*outcome("gel"))
    _require(mode == "rehearse" and tag.startswith("fixture."))
    return _record(*outcome(tag.removeprefix("fixture.")))


def check_row(row):
    tag, result = row.get("pos_observation"), row.get("pos_result")
    if tag is None and result is None:
        return  # Legacy terminal rows are readable, no retrospective verdict.
    stage = row["stage"]
    _require(tag is None or row["manifest"] is not None)
    expected = verified(tag, row["mode"])
    if stage == "verified":
        _require(result == expected)
    elif stage == "expired":
        _require(result == blocked("QUEUE_TIMEOUT" if row["started_at"] is None else "RUN_TIMEOUT"))
    elif stage == "failed":
        _require(result in (blocked(k) for k in _STOPS if k not in
                            ("OBSERVATION_UNAVAILABLE", "QUEUE_TIMEOUT", "RUN_TIMEOUT")))
    else:
        _require(result is None)
