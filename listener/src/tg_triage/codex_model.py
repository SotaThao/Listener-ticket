"""Resolve a preset or a verified custom Code Repro model choice."""

from dataclasses import dataclass
from typing import Literal

from .codex_app_relay import EFFORT_VALUES, MODEL_RE
from .microbig_models import VENDOR_MODEL_RE


CODEX_MODEL_NAME = "codex-model"
CUSTOM_MODEL_PREFIX = "custom/"
CLEAR_BACKUP = " | ~"  # IPC-only marker. In storage, no separator means no backup.
MODEL_CHECK_FAILURES = frozenset(("auth", "network", "timeout", "model_refused", "rate_limited", "invalid_reply"))


def is_vendor(model: str | None) -> bool:
    """A model of a provider connected on Admin is named `vendor:model`."""
    return model is not None and ":" in model


def is_model(model) -> bool:
    return isinstance(model, str) and bool((VENDOR_MODEL_RE if is_vendor(model) else MODEL_RE).fullmatch(model))


def parse_choice(text: str) -> tuple[str, str | None]:
    """Parse a choice with or without its one optional LF delimiter. A provider's model always names its effort."""
    if not isinstance(text, str):
        raise ValueError("bad_format")
    model, separator, effort = text.removesuffix("\n").partition(" ")
    if not is_model(model) or (separator or is_vendor(model)) and effort not in EFFORT_VALUES:
        raise ValueError("bad_format")
    return model, effort if separator else None


def parse_selection(text: str) -> tuple[str, str | None, bool]:
    """Keep custom selections distinct from presets later removed from configuration."""
    custom = isinstance(text, str) and text.startswith(CUSTOM_MODEL_PREFIX)
    model, effort = parse_choice(text.removeprefix(CUSTOM_MODEL_PREFIX) if custom else text)
    if custom and is_vendor(model):
        raise ValueError("bad_format")  # the list of the connected providers decides, not the configured one
    return model, effort, custom


def format_choice(model: str, effort: str | None, custom: bool = False) -> str:
    """Format a choice without the store's LF delimiter."""
    value = model if effort is None else f"{model} {effort}"
    return CUSTOM_MODEL_PREFIX + value if custom else value


def parse_route(text: str, *, allow_clear: bool = False) -> tuple[str, str | None, bool, str | None, str | None]:
    """Read the primary selection and an optional backup with its own effort."""
    if not isinstance(text, str):
        raise ValueError("bad_format")
    primary, separator, backup = text.removesuffix("\n").partition(" | ")
    if "\n" in primary:
        raise ValueError("bad_format")
    model, effort, custom = parse_selection(primary)
    if not separator or (allow_clear and backup == "~"):
        return model, effort, custom, None, None
    if "\n" in backup:
        raise ValueError("bad_format")
    backup_model, backup_effort = parse_choice(backup)
    if backup_model == model:
        raise ValueError("bad_format")
    return model, effort, custom, backup_model, backup_effort


def format_route(model: str, effort: str | None, custom: bool, backup: str | None, backup_effort: str | None) -> str:
    primary = format_choice(model, effort, custom)
    return primary if backup is None else f"{primary} | {format_choice(backup, backup_effort)}"


@dataclass(frozen=True)
class EffectiveModel:
    model: str
    source: Literal["config", "admin"]
    state: Literal["none", "ok", "not_allowed", "effort_not_allowed", "bad_format", "unreadable"]
    selected: str | None
    effort: str | None
    effort_source: Literal["admin", "config", "model_default"]
    selected_effort: str | None
    selected_custom: bool = False
    backup: str | None = None
    backup_effort: str | None = None


def effective_model(app_config, store) -> EffectiveModel:
    """Read once and fall back to the configured pair when the choice cannot be used."""
    # The store imports CODEX_MODEL_NAME to register the setting.
    from .secrets_store import SecretError

    default_effort = app_config.effort
    effort_source = "model_default" if default_effort is None else "config"

    def fallback(state, selected=None, selected_effort=None, custom=False):
        return EffectiveModel(app_config.model, "config", state, selected,
                              default_effort, effort_source, selected_effort, custom)

    try:
        value = store.read(CODEX_MODEL_NAME, required=False)
    except SecretError as error:
        if error.kind == "missing":
            return fallback("none")
        if error.kind == "bad_format":
            return fallback("bad_format")
        return fallback("unreadable")
    except FileNotFoundError:
        return fallback("none")
    except UnicodeError:
        return fallback("bad_format")
    except ValueError as error:
        # Before the model setting is registered, SecretsStore.path raises this fixed error.
        state = "none" if error.args == ("unknown secret",) else "unreadable"
        return fallback(state)
    except OSError:
        return fallback("unreadable")
    if value is None:
        return fallback("none")
    try:
        selected, selected_effort, custom, backup, backup_effort = parse_route(value)
    except ValueError:
        return fallback("bad_format")
    levels = (level for model, level in ((selected, selected_effort), (backup, backup_effort)) if not is_vendor(model))
    if any(level is not None and level not in app_config.efforts for level in levels):
        return fallback("effort_not_allowed", selected, selected_effort, custom)
    if not custom and not is_vendor(selected) and selected not in app_config.models:
        return fallback("not_allowed", selected, selected_effort)
    if selected_effort is None:
        return EffectiveModel(selected, "admin", "ok", selected, default_effort, effort_source,
                              None, custom, backup, backup_effort)
    return EffectiveModel(selected, "admin", "ok", selected, selected_effort, "admin",
                          selected_effort, custom, backup, backup_effort)
