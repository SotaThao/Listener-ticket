"""Resolve a preset or a verified custom Code Repro model choice."""

from dataclasses import dataclass
from typing import Literal

from .codex_app_relay import EFFORT_VALUES, MODEL_RE


CODEX_MODEL_NAME = "codex-model"
CUSTOM_MODEL_PREFIX = "custom/"


def parse_choice(text: str) -> tuple[str, str | None]:
    """Parse a choice with or without its one optional LF delimiter."""
    if not isinstance(text, str):
        raise ValueError("bad_format")
    model, separator, effort = text.removesuffix("\n").partition(" ")
    if not MODEL_RE.fullmatch(model) or (separator and effort not in EFFORT_VALUES):
        raise ValueError("bad_format")
    return model, effort if separator else None


def parse_selection(text: str) -> tuple[str, str | None, bool]:
    """Keep custom selections distinct from presets later removed from configuration."""
    custom = isinstance(text, str) and text.startswith(CUSTOM_MODEL_PREFIX)
    model, effort = parse_choice(text.removeprefix(CUSTOM_MODEL_PREFIX) if custom else text)
    return model, effort, custom


def format_choice(model: str, effort: str | None, custom: bool = False) -> str:
    """Format a choice without the store's LF delimiter."""
    value = model if effort is None else f"{model} {effort}"
    return CUSTOM_MODEL_PREFIX + value if custom else value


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
        selected, selected_effort, custom = parse_selection(value)
    except ValueError:
        return fallback("bad_format")
    if selected_effort is not None and selected_effort not in app_config.efforts:
        return fallback("effort_not_allowed", selected, selected_effort, custom)
    if not custom and selected not in app_config.models:
        return fallback("not_allowed", selected, selected_effort)
    if selected_effort is None:
        return EffectiveModel(selected, "admin", "ok", selected, default_effort, effort_source, None, custom)
    return EffectiveModel(selected, "admin", "ok", selected, selected_effort, "admin", selected_effort, custom)
