"""Names and wire format for Admin's staged workflow model pairs."""

import json
import re

from .codex_app_relay import EFFORT_VALUES, MODEL_RE
from .microbig_models import VENDOR_MODEL_RE

ASSISTANT = "assistant-models"
REPRO = "code-repro-models"
LIMITS = "assistant-limits"
FLASH = "deepseek-flash"
WORKFLOWS = (ASSISTANT, REPRO, LIMITS)
LIVE = (ASSISTANT, LIMITS)
CONNECTIONS = ("app_server", "deepseek", "router")
# A provider connected on Admin, with models named `vendor:model`. ASSISTANT and LIMITS take it in every slot.
VENDOR = "vendor"
PROVIDERS = (*CONNECTIONS, VENDOR)
# What GĐ1 itself can run on. The older two connections are only kept for a choice saved long ago.
ANSWERS_CHAT = ("app_server", VENDOR)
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
    "contract_mismatch", "model_mismatch", "identity_unverified", "picture_not_seen",
))


def model_id(connection, value):
    pattern = {"router": ROUTER_MODEL_RE, VENDOR: VENDOR_MODEL_RE}.get(connection, MODEL_RE)
    if (not isinstance(value, str) or len(value) > 128 or not pattern.fullmatch(value)
            or connection == "app_server" and ":" in value
            or any(part in {".", ".."} for part in value.split("/"))):
        raise ValueError("invalid model ID")
    return value


def selection(value):
    if value is None:
        return None
    if type(value) is not dict or value.keys() != {"connection", "model", "effort"}:
        raise ValueError("invalid selection")
    connection, model, effort = (value[key] for key in ("connection", "model", "effort"))
    if (connection not in PROVIDERS or (effort is not None and effort not in EFFORT_VALUES)
            or connection == VENDOR and effort is None):
        raise ValueError("invalid selection")
    return {"connection": connection, "model": model_id(connection, model), "effort": effort}


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def pair(value, *, empty_primary=False, name=None):
    parsed = json.loads(value, object_pairs_hook=_unique_object)
    if type(parsed) is not dict or parsed.keys() != set(SLOTS):
        raise ValueError("invalid pair")
    result = {slot: selection(parsed[slot]) for slot in SLOTS}
    chosen = [item for item in result.values() if item is not None]
    if name == LIMITS:
        if any(item != flash() and item["connection"] not in ANSWERS_CHAT for item in chosen):
            raise ValueError("invalid quota fallback")
    elif name != ASSISTANT and any(item["connection"] == VENDOR for item in chosen):
        raise ValueError("provider not supported here")
    elif result["primary"] is None and not empty_primary:
        raise ValueError("missing primary")
    return result


def encode(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def flash():
    return dict(connection="deepseek", model=FLASH, effort=None)


def limit_options(config):
    """The connections each slot may use. Primary and fallback encode text and image turns independently."""
    model = config.model
    offered = [*(["deepseek"] if model.provider == "deepseek" and model.name == FLASH else []), *ANSWERS_CHAT]
    text = offered if model.cloud_consent else []
    return {"primary": text, "fallback": text if model.cloud_image_consent else []}


def default_limits(config):
    allowed = limit_options(config)
    return {"primary": flash() if "deepseek" in allowed["primary"] else None,
            "fallback": flash() if "deepseek" in allowed["fallback"] and config.assistant.flash_vision else None}


def active_limits(config, store):
    """An invalid or unconfirmed journal can never authorize an image transfer."""
    from .secrets_store import SecretError
    if store is not None:
        try:
            choice = store.assistant_journal(LIMITS).active_assistant_choice()
            if choice is not None:
                allowed = limit_options(config)
                return {key: choice[key] if choice[key] and choice[key]["connection"] in allowed[key] else None
                        for key in SLOTS}
            if store.path(LIMITS).exists() or (store.paths.dir / ".assistant-limits-live.json").exists():
                return dict.fromkeys(SLOTS)
        except (OSError, SecretError):
            return dict.fromkeys(SLOTS)
    return default_limits(config)
