"""Names and wire format for Admin's staged workflow model pairs."""

import json
import re

from .codex_app_relay import EFFORT_VALUES, MODEL_RE

ASSISTANT = "assistant-models"
REPRO = "code-repro-models"
WORKFLOWS = (ASSISTANT, REPRO)
CONNECTIONS = ("app_server", "deepseek", "router")
SLOTS = ("primary", "fallback")
PROBE_CONTRACTS = (
    ("repro",), ("topic_facts",), ("facts", "topic_facts"),
    ("decide", "topic_facts"), ("decide_upcoming", "topic_facts"),
    ("decide", "facts", "topic_facts"), ("decide_upcoming", "facts", "topic_facts"),
)
ROUTER_MODEL_RE = re.compile(r"[A-Za-z0-9._:-]+(?:/[A-Za-z0-9._:-]+)*")
PROBE_FAILURES = frozenset((
    "auth", "network", "timeout", "model_refused", "rate_limited", "invalid_reply",
    "connection_unavailable", "adapter_unavailable", "effort_unsupported", "tool_round_failed",
    "contract_mismatch", "model_mismatch", "identity_unverified",
))


def model_id(connection, value):
    pattern = ROUTER_MODEL_RE if connection == "router" else MODEL_RE
    if (not isinstance(value, str) or len(value) > 128 or not pattern.fullmatch(value)
            or any(part in {".", ".."} for part in value.split("/"))):
        raise ValueError("invalid model ID")
    return value


def selection(value):
    if value is None:
        return None
    if type(value) is not dict or value.keys() != {"connection", "model", "effort"}:
        raise ValueError("invalid selection")
    connection, model, effort = (value[key] for key in ("connection", "model", "effort"))
    if connection not in CONNECTIONS or (effort is not None and effort not in EFFORT_VALUES):
        raise ValueError("invalid selection")
    return {"connection": connection, "model": model_id(connection, model), "effort": effort}


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def pair(value, *, empty_primary=False):
    parsed = json.loads(value, object_pairs_hook=_unique_object)
    if type(parsed) is not dict or parsed.keys() != set(SLOTS):
        raise ValueError("invalid pair")
    result = {slot: selection(parsed[slot]) for slot in SLOTS}
    if result["primary"] is None and not empty_primary:
        raise ValueError("missing primary")
    return result


def encode(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
