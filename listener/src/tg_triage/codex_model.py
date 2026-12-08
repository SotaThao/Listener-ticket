"""Resolve the Admin model choice against the configured App Server allowlist."""

from dataclasses import dataclass
from typing import Literal

from .codex_app_relay import MODEL_RE


CODEX_MODEL_NAME = "codex-model"


@dataclass(frozen=True)
class EffectiveModel:
    model: str
    source: Literal["config", "admin"]
    state: Literal["none", "ok", "not_allowed", "bad_format", "unreadable"]
    selected: str | None


def effective_model(app_config, store) -> EffectiveModel:
    """Read once and fall back to the configured model when the choice cannot be used."""
    # The store imports CODEX_MODEL_NAME to register the setting.
    from .secrets_store import SecretError

    default = app_config.model
    try:
        value = store.read(CODEX_MODEL_NAME, required=False)
    except SecretError as error:
        if error.kind == "missing":
            return EffectiveModel(default, "config", "none", None)
        if error.kind == "bad_format":
            return EffectiveModel(default, "config", "bad_format", None)
        return EffectiveModel(default, "config", "unreadable", None)
    except FileNotFoundError:
        return EffectiveModel(default, "config", "none", None)
    except UnicodeError:
        return EffectiveModel(default, "config", "bad_format", None)
    except ValueError as error:
        # Before the model setting is registered, SecretsStore.path raises this fixed error.
        state = "none" if error.args == ("unknown secret",) else "unreadable"
        return EffectiveModel(default, "config", state, None)
    except OSError:
        return EffectiveModel(default, "config", "unreadable", None)
    if value is None:
        return EffectiveModel(default, "config", "none", None)
    if not isinstance(value, str) or not MODEL_RE.fullmatch(selected := value.removesuffix("\n")):
        return EffectiveModel(default, "config", "bad_format", None)
    if selected not in app_config.models:
        return EffectiveModel(default, "config", "not_allowed", selected)
    return EffectiveModel(selected, "admin", "ok", selected)
