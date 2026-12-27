"""Load TOML settings and credentials without exposing input in errors."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import math
import os
import re
import stat
import tomllib
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from . import rules
from . import secrets_store as secrets
from .code_repro_store import MAX_CRASH_ATTEMPTS
from .code_sync_status import DEFAULT_STATUS
from .code_tools import ALLOWED_REFS, GITHUB_REPOS, TARGETS, GitTarget
from .codex_app_relay import EFFORT_VALUES, MODEL_RE
from .evidence_format import EVIDENCE_MAX_BYTES


class ConfigError(ValueError):
    """A configuration error with a safe, field-specific message."""


@dataclass(frozen=True)
class ProxyConfig:
    host: str = ""
    port: int = 443
    secret: str = field(default="", repr=False)


@dataclass(frozen=True)
class TelegramConfig:
    session_path: str
    chat_ids: tuple[int, ...]
    min_text_length: int
    proxy: ProxyConfig
    listen_all_groups: bool = False
    ignored_command_prefixes: tuple[str, ...] = ()
    ops_chat_id: int | None = None
    source_reactions: bool = True


@dataclass(frozen=True)
class OllamaConfig:
    url: str
    model: str
    timeout_seconds: float
    confidence_threshold: float


SUPPORTED_PROVIDERS = ("ollama", "anthropic", "openai", "deepseek", "compatible")
# Assistant definition 12.12: reasoning is slow on CPU, so the default wait is generous.
DEFAULT_MODEL_TIMEOUT_SECONDS = 600.0


DEFAULT_PEAK_HOURS_UTC = ("01:00-04:00", "06:00-10:00")
_PEAK_WINDOW = re.compile(r"([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)")


def parse_peak_window(value):
    """"HH:MM-HH:MM" (UTC, start < end) -> (start_minute, end_minute); None when malformed."""
    match = _PEAK_WINDOW.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        return None
    start = int(match[1]) * 60 + int(match[2])
    end = int(match[3]) * 60 + int(match[4])
    return (start, end) if start < end else None


@dataclass(frozen=True)
class PricingConfig:
    """Cost of a hosted model call, per 1M tokens at peak hours (defaults: deepseek-flash, USD,
    api-docs.deepseek.com/quick_start/pricing, measured 2026-10-15). Outside `peak_hours_utc`
    (and all weekend) the price is multiplied by `offpeak_factor`. Local Ollama always costs 0."""

    currency: str = "USD"
    input_cache_hit: float = 0.006
    input_cache_miss: float = 0.3
    output: float = 1.2
    offpeak_factor: float = 0.5
    peak_hours_utc: tuple[str, ...] = DEFAULT_PEAK_HOURS_UTC


@dataclass(frozen=True)
class ModelConfig:
    """Which model judges chat / bug / task / feedback (12.12), behind a provider layer.

    `name` and `timeout_seconds` are the values the provider uses; `[ollama]` keeps the server
    address and the confidence threshold. Only provider "ollama" exists today.
    """

    provider: str = "ollama"
    name: str = "qwen3.5:9b"
    think: bool = True
    timeout_seconds: float = DEFAULT_MODEL_TIMEOUT_SECONDS
    base_url: str = "http://127.0.0.1:11434"
    max_output: int = 2048
    cloud_consent: bool = False
    key_file: str = ""
    # A hosted provider may receive images only when both consents are true (OpenAI-compatible only).
    cloud_image_consent: bool = False
    # Backup when the hosted provider fails or may not receive the request: "ollama" | "none".
    fallback: str = "ollama"
    fallback_model: str = "qwen3.5:9b"
    fallback_think: bool = True
    pricing: PricingConfig = field(default_factory=PricingConfig)


@dataclass(frozen=True)
class AggregationConfig:
    """Case grouping (Assistant definition 12.1). window_minutes = 0 disables waiting."""

    window_minutes: int = 2
    max_messages_per_case: int = 20
    # 12.9: a closed window longer than this is split into consecutive chunks by time and each
    # chunk is sent to the model and verified on its own.
    max_messages_per_window: int = 40


@dataclass(frozen=True)
class AttachmentsConfig:
    """Attachment limits (Assistant definition 12.8 images, 12.14 documents).

    max_per_case = 0 disables images; max_documents_per_case = 0 disables documents. The two
    per-case counts are separate. max_bytes applies to each file; max_per_hour counts every
    attachment write (images and documents together)."""

    max_bytes: int = 10 * 1024 * 1024
    max_per_case: int = 5
    max_per_hour: int = 60
    max_documents_per_case: int = 5


# `link_timeout_s` of the classification link must outlast the App Server handshake
# (codex_app_server._INITIALIZE_S; a test keeps the two equal) and fit the turn deadline.
APP_SERVER_MIN_LINK_S = 25
APP_SERVER_MAX_LINK_S = 180


@dataclass(frozen=True)
class AssistantAppServerConfig:
    """`[assistant.app_server]`: the classification (decide) link over the Codex App Server.

    It shares the relay socket, the workspace and the OAuth account with `[code_repro.app_server]`;
    only the model, the link budget, the image cap and the call cap are its own. `daily_cap` counts
    this link's calls (0 = off). `model` is required when `authority = "decide"`; for the propose, shadow and
    topic_ref turns an explicit `model` makes the App Server their primary link (an empty one leaves them
    on the consented DeepSeek fallback only)."""

    model: str = ''
    link_timeout_s: float = 120
    max_images: int = 4
    daily_cap: int = 0


@dataclass(frozen=True)
class AssistantConfig:
    retention_days: int = 90
    github_token_file: str = ''
    github_repos: tuple[str, ...] = ()
    max_tool_calls: int = 8
    github_token: str | None = field(default=None, repr=False)
    enabled: bool = False
    mode: str = 'shadow'
    router_base_url: str = 'http://127.0.0.1:20128/v1'
    router_key_file: str = ''
    router_key: str | None = field(default=None, repr=False)
    models: tuple[str, ...] = ('ag/gemini-3.8-flash-medium', 'cx/gpt-6.1-sol')
    gemini_timeout_s: float = 75
    gpt_timeout_s: float = 65
    deepseek_timeout_s: float = 40
    flash_vision: bool = False
    turn_deadline_s: float = 180
    max_calls_per_minute: int = 20
    queue_max: int = 200
    daily_cap: int = 0
    authority: str = 'propose'
    decide_chat_ids: tuple[int, ...] = ()
    append_confidence: float = 0.8
    pack_mode: str = 'full'
    max_rule_lookups: int = 6
    app_server: AssistantAppServerConfig = field(default_factory=AssistantAppServerConfig)


@dataclass(frozen=True)
class CodeReproBoardConfig:
    enabled: bool = False
    owner: str = "SotaThao"
    owner_type: str = "user"
    number: int = 1
    field: str = "Status"
    todo: str = "Todo"
    define: str = "Define"


REPRO_TRANSPORTS = ("router", "app_server")
# A turn of the App Server adapter may use up to this long (codex_app_server._TURN_TIMEOUT_S; a test
# keeps the two equal). A case must outlast two turns, so case_timeout_s lies in (110, 900].
APP_SERVER_TURN_BUDGET_S = 55
MIN_CASE_TIMEOUT_S = 2 * APP_SERVER_TURN_BUDGET_S
MAX_CASE_TIMEOUT_S = 900


@dataclass(frozen=True)
class CodeReproAppServerConfig:
    """Codex App Server transport for Code Repro. `socket` and `workspace` belong to the Linux host
    that runs the bot, so they are POSIX paths. `model` is the default in the approved `models`."""

    socket: str = "/run/tg-triage-codex-app/app.sock"
    workspace: str = "/var/lib/tg-triage-codex-workspace"
    model: str = ""
    case_timeout_s: float = 135
    max_turns: int = 8
    max_images: int = 2
    models: tuple[str, ...] = ()
    effort: str | None = None
    efforts: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.models:
            object.__setattr__(self, "models", (self.model,))
        if self.effort is not None and not self.efforts:
            object.__setattr__(self, "efforts", (self.effort,))


def _default_repro_repos() -> tuple[GitTarget, ...]:
    return tuple(GitTarget(name, Path("/data/repos") / GITHUB_REPOS[name].split("/")[1],
                           GITHUB_REPOS[name], ALLOWED_REFS[name]) for name in TARGETS)


@dataclass(frozen=True)
class CodeReproConfig:
    enabled: bool = False
    catalog_path: str = ""
    catalog_sha256: str = ""
    knowledge_config: str = ""
    knowledge_code_dir: str = ""
    knowledge_sha: str = ""
    knowledge_pack_path: str = ""
    knowledge_pack_sha256: str = ""
    sync_status: str = DEFAULT_STATUS
    sync_stale_after_h: float = 16
    models: tuple[str, ...] = ("cx/gpt-6.1-sol", "ag/gemini-3.8-flash-medium")
    model_call_timeout_s: float = 120
    tool_call_timeout_s: float = 30
    stall_rounds: int = 6
    max_crash_attempts: int = MAX_CRASH_ATTEMPTS
    evidence_max_bytes: int = EVIDENCE_MAX_BYTES
    repos: tuple[GitTarget, ...] = field(default_factory=_default_repro_repos)
    board: CodeReproBoardConfig = field(default_factory=CodeReproBoardConfig)
    transport: str = "router"
    app_server: CodeReproAppServerConfig = field(default_factory=CodeReproAppServerConfig)


@dataclass(frozen=True)
class Gd2Config:
    """`[gd2]`: the separate Webapp reproduction worker. Off unless the table says enabled = true."""
    enabled: bool = False
    db_path: str = ""
    listener_db_path: str = ""
    policy_path: str = "/etc/tg-gd2/capture.json"
    actions_path: str = ""
    poll_seconds: int = 60
    max_attempts: int = 3
    max_captures_per_hour: int | str = 6
    publish: bool = False
    repo: str = ""
    repo_id: int = 0
    actor: str = ""
    root: str = "/opt/agentfleet/gd2"
    state_dir: str = "/run/tg-gd2"


@dataclass(frozen=True)
class AdminConfig:
    bind: str
    password_hash_file: Path | None
    session_hours: int
    secrets: secrets.SecretPaths = field(default_factory=secrets.SecretPaths)
    required_secrets: frozenset[str] = frozenset()
    telegram_session_path: str = ""
    delivery_enabled: bool = False
    delivery_telegram_send: bool = False
    delivery_nexora_enabled: bool = False
    delivery_nexora_telegram_send: bool = False

    @property
    def address(self):
        host, port = self.bind.rsplit(":", 1)
        return host, int(port)

    @property
    def configured(self):
        return self.password_hash_file is not None and self.password_hash_file.is_file()


@dataclass(frozen=True)
class Config:
    mode: str
    telegram: TelegramConfig
    ollama: OllamaConfig
    max_issues_per_hour: int
    db_path: str
    api_id: int = field(repr=False)
    api_hash: str = field(repr=False)
    gh_token: str = field(default="", repr=False)
    gh_repo: str = ""
    main_project: dict | None = field(default=None, repr=False, compare=False, hash=False, kw_only=True)
    aggregation: AggregationConfig = field(default_factory=AggregationConfig)
    attachments: AttachmentsConfig = field(default_factory=AttachmentsConfig)
    model: ModelConfig = field(default_factory=ModelConfig)
    thinking_enabled: bool = True
    topic_memory_enabled: bool = False
    autonomous_enabled: bool = False
    context_quiet_seconds: int = 60
    context_max_wait_seconds: int = 120
    decision_rules_enabled: bool = False
    assistant: AssistantConfig = field(default_factory=AssistantConfig)
    admin: AdminConfig | None = field(default=None, repr=False)
    secrets: secrets.SecretPaths = field(default_factory=secrets.SecretPaths)
    required_secrets: frozenset[str] = frozenset()
    code_repro: CodeReproConfig = field(default_factory=CodeReproConfig)
    gd2: Gd2Config = field(default_factory=Gd2Config)
    gd2_raw: dict = field(default_factory=dict, repr=False, compare=False, hash=False)  # unvalidated [gd2]; only gd2-worker parses it
    source_path: Path | None = field(default=None, repr=False, compare=False)
    delivery_enabled: bool = False
    delivery_telegram_send: bool = False
    delivery_nexora_enabled: bool = False
    delivery_nexora_telegram_send: bool = False

    def redacted(self) -> dict:
        result = asdict(self)
        result.pop("admin")
        result.pop("required_secrets")
        result.pop("source_path")
        result.pop("gd2_raw")
        result.pop("main_project")
        if not self.delivery_nexora_enabled:
            result.pop("delivery_nexora_enabled")
            result.pop("delivery_nexora_telegram_send")
        if not self.delivery_enabled:
            result.pop("delivery_telegram_send")
        result["secrets"] = {"dir": str(self.secrets.dir), "audit_log": str(self.secrets.audit_log)}
        if self.admin is not None:
            result["admin"] = {"bind": self.admin.bind, "configured": self.admin.configured}
        result["model"].pop("key_file")
        result['assistant'].pop('github_token')
        result['assistant'].pop('github_token_file')
        result['assistant'].pop('router_key')
        result['assistant'].pop('router_key_file')
        result['assistant']['router_key_configured'] = bool(self.assistant.router_key)
        result['assistant']['models'] = list(self.assistant.models)
        result['assistant']['decide_chat_ids'] = list(self.assistant.decide_chat_ids)
        result['assistant'].pop('max_tool_calls')
        if self.assistant.pack_mode != 'core':
            result['assistant'].pop('max_rule_lookups')
        result['assistant'].pop('github_repos')
        if self.assistant.github_token_file or self.assistant.github_repos:
            result['assistant']['github_repos'] = list(self.assistant.github_repos)
            result['assistant']['github_token_configured'] = bool(self.assistant.github_token)
        result["code_repro"]["repos"] = {
            repo.name: {"path": repo.path.as_posix(), "github": repo.github, "ref": repo.ref}
            for repo in self.code_repro.repos
        }
        for key in ("api_hash", "gh_token"):
            result[key] = {"length": len(getattr(self, key))}
        result["api_id"] = {"length": len(str(self.api_id))}
        result["telegram"]["proxy"]["secret"] = {
            "length": len(self.telegram.proxy.secret)
        }
        return result


def _table(data, name):
    value = data.get(name)
    if not isinstance(value, dict):
        raise ConfigError(f"{name}: required TOML table")
    return value


def _string(data, key, name, *, empty=False, default=None):
    value = data.get(key, default)
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise ConfigError(f"{name}: expected {'a string' if empty else 'a non-empty string'}")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ConfigError(f"{name}: control characters are not allowed")
    return value


def _integer(value, name, minimum=1):
    if type(value) is not int or value < minimum:
        raise ConfigError(f"{name}: expected integer >= {minimum}")
    return value


def _optional_table(data, name):
    """An absent section means defaults; a present non-table value is an error."""
    if name not in data:
        return {}
    value = data[name]
    if not isinstance(value, dict):
        raise ConfigError(f"{name}: expected TOML table")
    return value


def _number(value, name, minimum, maximum=None):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or value < minimum or (maximum is not None and value > maximum)):
        raise ConfigError(f"{name}: expected finite number in the allowed range")
    return float(value)


def assistant_models(models, *, field_name='assistant.models'):
    """Shared model allowlist validation for startup and offline preflight."""
    if (not isinstance(models, list) or len(models) != 2 or any(
            not isinstance(m, str) or not re.fullmatch(r'(ag|cx)/[A-Za-z0-9_.-]+', m)
            or m.casefold().startswith('ag/claude-') for m in models)):
        raise ConfigError(f'{field_name}: expected two allowed ag/cx models')
    return tuple(models)


def check_provider(provider):
    """Fixed messages only: the configured value is never echoed back."""
    if provider == "claude":
        raise ConfigError("model.provider: 'claude' chưa hỗ trợ, hiện chỉ có 'ollama'")
    if provider not in SUPPORTED_PROVIDERS:
        raise ConfigError("model.provider: unsupported provider")
    return provider


def _pricing(model_table, provider):
    """`[model.pricing]`. Built-in prices are deepseek's; openai / anthropic / compatible have none, so
    their cost stays 0 until the table sets prices (ollama is always free, whatever the table says)."""
    table = _optional_table(model_table, "pricing")
    base = PricingConfig() if provider in ("deepseek", "ollama") else PricingConfig(input_cache_hit=0.0, input_cache_miss=0.0, output=0.0)
    currency = _string(table, "currency", "model.pricing.currency", default=base.currency)
    if not re.fullmatch(r"[A-Za-z]{3}", currency):
        raise ConfigError("model.pricing.currency: expected a 3-letter code")
    hours = table.get("peak_hours_utc", list(base.peak_hours_utc))
    if (not isinstance(hours, list) or len(hours) > 8
            or any(parse_peak_window(item) is None for item in hours)):
        raise ConfigError("model.pricing.peak_hours_utc: expected HH:MM-HH:MM windows (UTC, start before end)")
    return PricingConfig(
        currency.upper(),
        *(_number(table.get(key, getattr(base, key)), f"model.pricing.{key}", 0, 100000)
          for key in ("input_cache_hit", "input_cache_miss", "output")),
        _number(table.get("offpeak_factor", base.offpeak_factor), "model.pricing.offpeak_factor", 0, 1),
        tuple(hours))


def _read_toml(path):
    try:
        with Path(path).open("rb") as stream:
            data = tomllib.load(stream)
    except (OSError, ValueError):
        raise ConfigError("config: cannot read valid TOML") from None
    return data


def load_database_path(path):
    """CSV export requires only storage settings, never account credentials."""
    return _string(_table(_read_toml(path), "storage"), "db_path", "storage.db_path")


def _validate_admin_secret_stat(info, *, name="admin-password", platform=None):
    platform = secrets.PLATFORM if platform is None else platform
    if not stat.S_ISREG(info.st_mode):
        raise secrets.SecretError(name, "bad_mode")
    if platform.unix:
        if info.st_mode & 0o027:
            raise secrets.SecretError(name, "bad_mode")
        if info.st_mode & 0o040:
            try:
                group = platform.group_id()
            except (OSError, KeyError):
                raise secrets.SecretError(name, "bad_owner") from None
            if info.st_gid != group:
                raise secrets.SecretError(name, "bad_owner")


def _secrets_paths(data):
    table = _optional_table(data, "secrets")

    def absolute(key, default):
        value = _string(table, key, f"secrets.{key}", default=default.as_posix())
        target = Path(value)
        # Unix deployment configs can still be parsed by a Windows preflight.
        if not target.is_absolute() and not (os.name == "nt" and PurePosixPath(value).is_absolute()):
            raise ConfigError(f"secrets.{key}: expected absolute path")
        if ".." in target.parts or value.startswith("//"):
            raise ConfigError(f"secrets.{key}: expected canonical path without '..'")
        return target

    audit_log = absolute("audit_log", secrets.DEFAULT_AUDIT_LOG)
    # Old documented overrides must converge on the same log as the new default.
    if audit_log == secrets.LEGACY_AUDIT_LOG:
        audit_log = secrets.DEFAULT_AUDIT_LOG
    return secrets.SecretPaths(absolute("dir", secrets.DEFAULT_DIR), audit_log)


def _mode(data, env, *, default=None):
    mode = env.get("TG_TRIAGE_MODE") or data.get("mode", default)
    if mode not in ("dry-run", "live"):
        raise ConfigError("mode: expected dry-run or live")
    return mode


def _required_secrets(data, mode, *, include_admin):
    telegram = _optional_table(data, "telegram")
    proxy = _optional_table(telegram, "proxy")
    model = _optional_table(data, "model")
    assistant = _optional_table(data, "assistant")
    code_repro = _optional_table(data, "code_repro")
    return secrets.required_names(
        mode, proxy=bool(proxy.get("host")),
        hosted=model.get("provider", "ollama") != "ollama" and model.get("cloud_consent") is True,
        # Classification no longer calls the router; only the Code Repro router transport (the Phase 5a
        # rollback path) still reads the router key. It stays required for a live assistant only while that
        # transport is in use, and is optional for Code Repro alone (a technical fallback finishes the case).
        router_live=(assistant.get("enabled") is True and assistant.get("mode") == "live"
                     and code_repro.get("enabled") is True
                     and code_repro.get("transport", CodeReproConfig.transport) == "router"),
        admin=include_admin and "admin" in data,
        app_server=code_repro.get("transport", CodeReproConfig.transport) == "app_server",
    )


def load_admin_config(path, environ=None):
    data = _read_toml(path)
    if "admin" not in data:
        return None
    env = os.environ if environ is None else environ
    mode = _mode(data, env, default="dry-run")
    paths = _secrets_paths(data)
    config = _parse_admin_config(data, paths, _required_secrets(data, mode, include_admin=True))
    try:
        _validate_admin_secret_stat(config.password_hash_file.stat(follow_symlinks=False))
    except FileNotFoundError:
        pass  # Admin startup will fail closed if the hash was not provisioned.
    except secrets.SecretError as error:
        raise ConfigError(str(error)) from None
    except OSError:
        raise ConfigError("admin-password: bad_mode") from None
    return config


def _parse_admin_config(data, paths, required):
    if "admin" not in data:
        return None
    table = _optional_table(data, "admin")
    bind = _string(table, "bind", "admin.bind", default="127.0.0.1:8787")
    try:
        host, port = bind.rsplit(":", 1)
        address = ipaddress.IPv4Address(host)
        allowed = address.is_loopback or address in ipaddress.IPv4Network("100.64.0.0/10")
        if not allowed or not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
            raise ValueError()
    except ValueError:
        raise ConfigError("admin.bind: expected a loopback or Tailscale IPv4 address and port") from None
    hours = _integer(table.get("session_hours", 12), "admin.session_hours")
    if hours > 72:
        raise ConfigError("admin.session_hours: expected integer from 1 to 72")
    session = _string(_optional_table(data, "telegram"), "session_path",
                      "telegram.session_path", empty=True, default="")
    return AdminConfig(bind, paths.dir / "admin-password", hours, paths, required, session,
                       **_parse_delivery(data))


def _parse_delivery(data):
    """GĐ3 is off unless the operator says otherwise; both switches default closed."""
    result = {}
    for section in ("delivery","delivery_nexora"):
        table = _optional_table(data, section)
        if set(table) - {"enabled", "telegram_send"}:
            raise ConfigError(f"{section}: unknown configuration key")
        for name in ("enabled", "telegram_send"):
            value = table.get(name, False)
            if type(value) is not bool:
                raise ConfigError(f"{section}.{name}: expected boolean")
            result[section + "_" + name] = value
    return result


def load_secrets_setup(path, environ=None, *, paths_only=False):
    """Parse settings for local secret management without opening any credentials."""
    data = _read_toml(path)
    env = os.environ if environ is None else environ
    from .main_project import apply
    config = _parse_config(data, env, include_admin=True)
    # The root helper needs its store path before recovering an interrupted save.
    return (config if paths_only else apply(config)), data


def secret_model_status(model):
    identity = "\0".join((model.provider, model.base_url, model.name, str(model.cloud_consent))).encode("utf-8")
    parts = urlsplit(model.base_url)
    if parts.username or parts.password or parts.query or parts.fragment or len(model.base_url) > 1024:
        raise ConfigError("model.base_url: invalid endpoint")
    return {"provider": model.provider, "base_url": model.base_url,
            "ref": hashlib.sha256(identity).hexdigest()}


def load_config(path, environ=None, *, validate_only=False, include_admin=False,
                warn_legacy=None) -> Config:
    env = os.environ if environ is None else environ
    source_path = Path(path).absolute()
    data = _read_toml(source_path)
    if warn_legacy is not None:
        for declaration in secrets.legacy_declarations(data, env):
            warn_legacy(declaration)
    if validate_only:
        # Validate the persisted TOML without probing accounts, credentials or env overrides.
        return replace(_parse_config(data, {}, include_admin=include_admin), source_path=source_path)
    from .main_project import apply
    config = apply(_parse_config(data, env, include_admin=include_admin))
    store = secrets.SecretsStore(config.secrets)

    def read(name, scope=None):
        return store.read(name, scope, required=name in config.required_secrets)

    try:
        api_id = int(read("tg-api-id"))
        api_hash = read("tg-api-hash")
        gh_token = read("gh-token") or ""
        proxy_secret = read("tg-proxy-secret") or ""
        router_key = None
        if config.code_repro.enabled and config.code_repro.transport == "router":
            try:
                router_key = read("router-key")
            except secrets.SecretError:
                # Repro can finish with a technical fallback unless the key is required.
                if "router-key" in config.required_secrets:
                    raise
        # Owner decision 2026-11-27: the read-only assistant token may equal gh-token.
        assistant_token = read("assistant-github-token")
        if "model-key.json" in config.required_secrets:
            read("model-key.json", secrets.model_scope(config.model))
        if config.admin is not None:
            read("admin-password")
    except secrets.SecretError as error:
        raise ConfigError(str(error)) from None
    if (config.mode == "live" or config.gh_repo) and not valid_gh_repo(config.gh_repo):
        raise ConfigError("GH_REPO: expected owner/repo")
    return replace(config, api_id=api_id, api_hash=api_hash, gh_token=gh_token, source_path=source_path,
                   telegram=replace(config.telegram, proxy=replace(config.telegram.proxy, secret=proxy_secret)),
                   assistant=replace(config.assistant, router_key=router_key, github_token=assistant_token,
                                     router_key_file=str(store.path("router-key")) if router_key else "",
                                     github_token_file=str(store.path("assistant-github-token"))
                                     if assistant_token else ""))


def valid_gh_repo(repo):
    return (isinstance(repo, str) and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)
            and all(part not in (".", "..") for part in repo.split("/")))


def _validate_model_base_url(provider, base_url):
    from agentfleet_common.ai_transport import validate_endpoint, ProviderError

    try:
        if provider == "compatible":
            # Schema validation is offline. The shared transport still resolves and pins
            # a public address before it sends a credential to a compatible endpoint.
            parsed = urlsplit(base_url)
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                    or parsed.password is not None or parsed.query or parsed.fragment
                    or parsed.port not in (None, 443)
                    or any(ord(c) < 33 or ord(c) == 127 for c in base_url)):
                raise ValueError()
            try:
                literal = ipaddress.ip_address(parsed.hostname)
            except ValueError:
                literal = None
            if parsed.hostname == "localhost" or (literal is not None and not literal.is_global):
                raise ValueError()
        else:
            validate_endpoint(provider, base_url)
    except (ProviderError, TypeError, ValueError, AttributeError):
        raise ConfigError("model.base_url: invalid endpoint") from None


def _parse_repro_app_server_models(table, transport):
    prefix = "code_repro.app_server"
    model = _string(table, "model", f"{prefix}.model", empty=True, default=CodeReproAppServerConfig.model)
    if transport == "app_server" and not model:
        raise ConfigError(f"{prefix}.model: required when code_repro.transport is app_server")
    # The same pattern the relay applies, so no model it would refuse gets past the config check.
    # An empty model stays valid on the router transport, where this table is unused.
    if model and not MODEL_RE.fullmatch(model):
        raise ConfigError(f"{prefix}.model: expected 1..128 characters from A-Z a-z 0-9 . _ : -")
    models = (model,)
    if "models" in table:
        values = table["models"]
        if not isinstance(values, list) or not 1 <= len(values) <= 8:
            raise ConfigError(f"{prefix}.models: expected an array of 1..8 model IDs")
        if any(not isinstance(value, str) or not MODEL_RE.fullmatch(value) for value in values):
            raise ConfigError(f"{prefix}.models: expected model IDs using 1..128 characters from A-Z a-z 0-9 . _ : -")
        if len(set(values)) != len(values):
            raise ConfigError(f"{prefix}.models: duplicate model ID")
        if model and model not in values:
            raise ConfigError(f"{prefix}.models: must include the default model")
        models = tuple(values)
    effort = None
    efforts = ()
    effort_values = ", ".join(EFFORT_VALUES)
    if "effort" in table:
        effort = table["effort"]
        if effort not in EFFORT_VALUES:
            raise ConfigError(f"{prefix}.effort: expected one of {effort_values}")
        efforts = (effort,)
    if "efforts" in table:
        values = table["efforts"]
        if not isinstance(values, list) or not 1 <= len(values) <= len(EFFORT_VALUES):
            raise ConfigError(f"{prefix}.efforts: expected an array of 1..{len(EFFORT_VALUES)} efforts")
        if any(value not in EFFORT_VALUES for value in values):
            raise ConfigError(f"{prefix}.efforts: expected values from {effort_values}")
        if len(set(values)) != len(values):
            raise ConfigError(f"{prefix}.efforts: duplicate effort")
        if effort is not None and effort not in values:
            raise ConfigError(f"{prefix}.efforts: must include the default effort")
        efforts = tuple(values)
    return model, models, effort, efforts


def load_repro_app_server_choice_config(path) -> tuple[str, tuple[str, ...], str | None, tuple[str, ...]]:
    """Reload the live choice settings for a bot already using App Server."""
    repro = _optional_table(_read_toml(path), "code_repro")
    return _parse_repro_app_server_models(_optional_table(repro, "app_server"), "app_server")


def load_repro_app_server_models(path):
    """Reload the live model settings for callers that only need the models."""
    model, models, _, _ = load_repro_app_server_choice_config(path)
    return model, models


def _parse_repro_app_server(table, transport) -> CodeReproAppServerConfig:
    """`[code_repro.app_server]`: values only. Whether the socket exists or AF_UNIX is available
    is a host check (`check-config`, worker creation), never a parse-time one."""
    prefix = "code_repro.app_server"
    if table.keys() - CodeReproAppServerConfig.__dataclass_fields__.keys():
        raise ConfigError(f"{prefix}: unknown configuration key")
    defaults = CodeReproAppServerConfig()

    def posix_path(key):
        value = _string(table, key, f"{prefix}.{key}", default=getattr(defaults, key))
        if not PurePosixPath(value).is_absolute():
            raise ConfigError(f"{prefix}.{key}: expected absolute POSIX path")
        return value

    model, models, effort, efforts = _parse_repro_app_server_models(table, transport)
    timeout = table.get("case_timeout_s", defaults.case_timeout_s)
    _number(timeout, f"{prefix}.case_timeout_s", MIN_CASE_TIMEOUT_S, MAX_CASE_TIMEOUT_S)
    if timeout <= MIN_CASE_TIMEOUT_S:
        raise ConfigError(f"{prefix}.case_timeout_s: expected number above {MIN_CASE_TIMEOUT_S} "
                          f"and at most {MAX_CASE_TIMEOUT_S}")
    turns = _integer(table.get("max_turns", defaults.max_turns), f"{prefix}.max_turns", 3)
    if turns > 16:
        raise ConfigError(f"{prefix}.max_turns: expected integer 3..16")
    images = _integer(table.get("max_images", defaults.max_images), f"{prefix}.max_images", 0)
    if images > 4:
        raise ConfigError(f"{prefix}.max_images: expected integer 0..4")
    return CodeReproAppServerConfig(socket=posix_path("socket"), workspace=posix_path("workspace"),
                                    model=model, case_timeout_s=timeout, max_turns=turns,
                                    max_images=images, models=models, effort=effort, efforts=efforts)


def _parse_assistant_app_server(table, *, required) -> AssistantAppServerConfig:
    """`[assistant.app_server]`: values only; the socket and workspace come from `[code_repro.app_server]`."""
    prefix = "assistant.app_server"
    defaults = AssistantAppServerConfig()
    if table.keys() - AssistantAppServerConfig.__dataclass_fields__.keys():
        raise ConfigError(f"{prefix}: unknown configuration key")
    model = _string(table, "model", f"{prefix}.model", empty=True, default=defaults.model)
    if required and not model:
        raise ConfigError(f"{prefix}.model: required when assistant.authority is decide")
    # The same pattern the relay applies, so no model it would refuse gets past the config check.
    if model and not MODEL_RE.fullmatch(model):
        raise ConfigError(f"{prefix}.model: expected 1..128 characters from A-Z a-z 0-9 . _ : -")
    timeout = table.get("link_timeout_s", defaults.link_timeout_s)
    _number(timeout, f"{prefix}.link_timeout_s", APP_SERVER_MIN_LINK_S, APP_SERVER_MAX_LINK_S)
    if timeout <= APP_SERVER_MIN_LINK_S:
        raise ConfigError(f"{prefix}.link_timeout_s: expected number above {APP_SERVER_MIN_LINK_S} "
                          f"and at most {APP_SERVER_MAX_LINK_S}")
    images = _integer(table.get("max_images", defaults.max_images), f"{prefix}.max_images", 0)
    if images > 4:
        raise ConfigError(f"{prefix}.max_images: expected integer 0..4")
    cap = _integer(table.get("daily_cap", defaults.daily_cap), f"{prefix}.daily_cap", 0)
    return AssistantAppServerConfig(model=model, link_timeout_s=float(timeout), max_images=images, daily_cap=cap)


_DEPRECATED_ROUTER_KEYS = ("router_base_url", "models")
_LOG = logging.getLogger(__name__)


def _warn_deprecated_router_keys(assistant_table, transport):
    """Classification no longer reads these keys. They stay valid under `code_repro.transport = "router"`,
    where Code Repro still uses them, so the warning is only for a deployment that has left the router."""
    if transport == "app_server" and any(key in assistant_table for key in _DEPRECATED_ROUTER_KEYS):
        _LOG.warning("assistant.router_base_url and assistant.models are deprecated: "
                     "classification uses the Codex App Server and Code Repro no longer reads them")


def _parse_code_repro(data: dict) -> CodeReproConfig:
    def reject_unknown(table, allowed, name):
        if table.keys() - allowed:
            raise ConfigError(f"{name}: unknown configuration key")

    def flag(table, name):
        value = table.get("enabled", False)
        if type(value) is not bool:
            raise ConfigError(f"{name}.enabled: expected true or false")
        return value

    def path(table, key, name, default, *, empty=False):
        value = _string(table, key, name, default=default, empty=empty)
        if value and not (PurePosixPath(value).is_absolute() or Path(value).is_absolute()):
            raise ConfigError(f"{name}: expected absolute path")
        return value

    table = _optional_table(data, "code_repro")
    reject_unknown(table, CodeReproConfig.__dataclass_fields__.keys(), "code_repro")
    repos_table = _optional_table(table, "repos")
    reject_unknown(repos_table, set(TARGETS), "code_repro.repos")
    repos = []
    for target in _default_repro_repos():
        values = _optional_table(repos_table, target.name)
        name = f"code_repro.repos.{target.name}"
        reject_unknown(values, {"path", "github", "ref"}, name)
        if values.get("github", target.github) != target.github:
            raise ConfigError(f"{name}.github: repository not allowed for target")
        if values.get("ref", target.ref) != target.ref:
            raise ConfigError(f"{name}.ref: ref not allowed for target")
        repos.append(replace(target, path=Path(path(values, "path", f"{name}.path", target.path.as_posix()))))

    board = _optional_table(table, "board")
    reject_unknown(board, CodeReproBoardConfig.__dataclass_fields__.keys(), "code_repro.board")
    labels = {key: _string(board, key, f"code_repro.board.{key}", default=getattr(CodeReproBoardConfig, key))
              for key in ("owner", "owner_type", "field", "todo", "define")}
    if labels["owner_type"] not in ("user", "organization"):
        raise ConfigError("code_repro.board.owner_type: expected user or organization")
    board_config = CodeReproBoardConfig(enabled=flag(board, "code_repro.board"), **labels,
        number=_integer(board.get("number", CodeReproBoardConfig.number), "code_repro.board.number"))
    transport = _string(table, "transport", "code_repro.transport", default=CodeReproConfig.transport)
    if transport not in REPRO_TRANSPORTS:
        raise ConfigError("code_repro.transport: expected router or app_server")
    app_server = _parse_repro_app_server(_optional_table(table, "app_server"), transport)
    cap = _integer(table.get("evidence_max_bytes", EVIDENCE_MAX_BYTES), "code_repro.evidence_max_bytes")
    if cap > EVIDENCE_MAX_BYTES:
        raise ConfigError("code_repro.evidence_max_bytes: exceeds Evidence limit")
    crash_limit = _integer(table.get("max_crash_attempts", CodeReproConfig.max_crash_attempts),
                           "code_repro.max_crash_attempts")
    if crash_limit != CodeReproConfig.max_crash_attempts:
        raise ConfigError("code_repro.max_crash_attempts: must be 2")
    digests = {}
    for key, digits in (("catalog_sha256", 64), ("knowledge_sha", 40), ("knowledge_pack_sha256", 64)):
        value = _string(table, key, f"code_repro.{key}", empty=True, default="")
        if value and re.fullmatch(rf"[0-9a-fA-F]{{{digits}}}", value) is None:
            label = "SHA-1" if digits == 40 else "SHA-256"
            raise ConfigError(f"code_repro.{key}: expected {label} digest")
        digests[key] = value.lower()
    knowledge_paths = {key: path(table, key, f"code_repro.{key}", "", empty=True)
                       for key in ("knowledge_config", "knowledge_code_dir", "knowledge_pack_path")}
    if bool(knowledge_paths["knowledge_config"]) != bool(knowledge_paths["knowledge_code_dir"]):
        raise ConfigError("code_repro: knowledge_config and knowledge_code_dir must be set together")
    if bool(knowledge_paths["knowledge_pack_path"]) != bool(digests["knowledge_pack_sha256"]):
        raise ConfigError("code_repro: knowledge_pack_path and knowledge_pack_sha256 must be set together")
    timings = {key: _number(table.get(key, getattr(CodeReproConfig, key)), f"code_repro.{key}", .001)
               for key in ("sync_stale_after_h", "model_call_timeout_s", "tool_call_timeout_s")}
    return CodeReproConfig(
        enabled=flag(table, "code_repro"),
        catalog_path=path(table, "catalog_path", "code_repro.catalog_path", "", empty=True),
        sync_status=path(table, "sync_status", "code_repro.sync_status", DEFAULT_STATUS),
        models=assistant_models(table.get("models", list(CodeReproConfig.models)), field_name="code_repro.models"),
        stall_rounds=_integer(table.get("stall_rounds", CodeReproConfig.stall_rounds), "code_repro.stall_rounds"),
        max_crash_attempts=crash_limit, evidence_max_bytes=cap, repos=tuple(repos), board=board_config,
        transport=transport, app_server=app_server, **digests, **knowledge_paths, **timings)


def _parse_config(data, env, *, include_admin):
    mode = _mode(data, env)
    paths = _secrets_paths(data)
    tg = _table(data, "telegram")
    ignored_prefixes = tg.get("ignored_command_prefixes", [])
    # COMMAND's first capturing group is the canonical alternation of owned names.
    command_names = rules.COMMAND.pattern.split("(", 1)[1].split(")", 1)[0].split("|")
    if (not isinstance(ignored_prefixes, list) or any(
            not isinstance(prefix, str) or re.fullmatch(r"/[A-Za-z0-9_]+", prefix) is None
            for prefix in ignored_prefixes)):
        raise ConfigError("telegram.ignored_command_prefixes: expected command names")
    names = [prefix[1:].casefold() for prefix in ignored_prefixes]
    if (len(set(names)) != len(names) or any(
            command.casefold().startswith(name) for name in names for command in command_names)):
        raise ConfigError("telegram.ignored_command_prefixes: duplicate or overlapping listener command")
    listen_all = tg.get("listen_all_groups", False)
    if type(listen_all) is not bool:
        raise ConfigError("telegram.listen_all_groups: expected true or false")
    chats = tg.get("chat_ids", [] if listen_all else None)
    if listen_all:
        if chats != []:
            raise ConfigError("telegram.chat_ids: must be empty or absent when listen_all_groups is true")
    elif (not isinstance(chats, list) or not chats
            or any(type(chat) is not int or chat >= 0 for chat in chats)):
        raise ConfigError("telegram.chat_ids: required non-empty list of group IDs")
    ops_chat_id = tg.get('ops_chat_id')
    if ops_chat_id is not None and (type(ops_chat_id) is not int or ops_chat_id >= 0):
        raise ConfigError('telegram.ops_chat_id: expected group ID')
    source_reactions = tg.get("source_reactions", True)
    if type(source_reactions) is not bool:
        raise ConfigError("telegram.source_reactions: expected true or false")
    proxy = tg.get("proxy", {})
    if not isinstance(proxy, dict):
        raise ConfigError("telegram.proxy: expected TOML table")
    host = _string(proxy, "host", "telegram.proxy.host", empty=True, default="")
    port = _integer(proxy.get("port", 443), "telegram.proxy.port")
    if port > 65535:
        raise ConfigError("telegram.proxy.port: expected port <= 65535")
    if "secret" in proxy:
        raise ConfigError("telegram.proxy.secret: forbidden in TOML; use secrets set tg-proxy-secret")
    ollama = _table(data, "ollama")
    url = _string(ollama, "url", "ollama.url")
    try:
        parsed = urlsplit(url)
        valid_url = (parsed.scheme in ("http", "https") and bool(parsed.hostname)
                     and parsed.username is None and parsed.password is None
                     and not parsed.query and not parsed.fragment)
        parsed.port
    except ValueError:
        valid_url = False
    if not valid_url:
        raise ConfigError("ollama.url: expected HTTP(S) URL without credentials")
    model_table = _optional_table(data, "model")
    provider = check_provider(_string(model_table, "provider", "model.provider", default="ollama"))
    think = model_table.get("think", True)
    if type(think) is not bool:
        raise ConfigError("model.think: expected true or false")
    # [model] wins over the older [ollama] model / timeout_seconds keys, which stay accepted.
    model_name = (_string(model_table, "model", "model.model") if "model" in model_table
                  else _string(ollama, "model", "ollama.model"))
    if "timeout_seconds" in model_table:
        timeout = _number(model_table["timeout_seconds"], "model.timeout_seconds", 0.001)
    elif "timeout_seconds" in ollama:
        timeout = _number(ollama["timeout_seconds"], "ollama.timeout_seconds", 0.001)
    else:
        timeout = DEFAULT_MODEL_TIMEOUT_SECONDS
    from agentfleet_common.ai_transport import ENDPOINTS
    base_url = model_table.get("base_url", ENDPOINTS.get(provider, url))
    _validate_model_base_url(provider, base_url)
    max_output = _integer(model_table.get("num_predict", 2048), "model.num_predict", 256)
    consent = model_table.get("cloud_consent", False)
    if max_output > 8192 or type(consent) is not bool or (provider != "ollama" and think):
        raise ConfigError("model: invalid capability or limits")
    image_consent = model_table.get("cloud_image_consent", False)
    fallback = model_table.get("fallback", "ollama")
    fallback_think = model_table.get("fallback_think", True)
    if (type(image_consent) is not bool or type(fallback_think) is not bool
            or fallback not in ("ollama", "none")):
        raise ConfigError("model: invalid fallback or image consent")
    fallback_model = _string(model_table, "fallback_model", "model.fallback_model", default="qwen3.5:9b")
    pricing = _pricing(model_table, provider)
    aggregation_table = _optional_table(data, "aggregation")
    attachments_table = _optional_table(data, "attachments")
    default_aggregation, default_attachments = AggregationConfig(), AttachmentsConfig()
    aggregation = AggregationConfig(
        _integer(aggregation_table.get("window_minutes", default_aggregation.window_minutes),
                 "aggregation.window_minutes", 0),
        _integer(aggregation_table.get("max_messages_per_case", default_aggregation.max_messages_per_case),
                 "aggregation.max_messages_per_case"),
        _integer(aggregation_table.get("max_messages_per_window", default_aggregation.max_messages_per_window),
                 "aggregation.max_messages_per_window"))
    attachments = AttachmentsConfig(
        _integer(attachments_table.get("max_bytes", default_attachments.max_bytes),
                 "attachments.max_bytes"),
        _integer(attachments_table.get("max_per_case", default_attachments.max_per_case),
                 "attachments.max_per_case", 0),
        _integer(attachments_table.get("max_per_hour", default_attachments.max_per_hour),
                 "attachments.max_per_hour", 0),
        _integer(attachments_table.get("max_documents_per_case", default_attachments.max_documents_per_case),
                 "attachments.max_documents_per_case", 0))
    topic_memory_enabled = _optional_table(data, 'thinking').get('topic_memory_enabled', False)
    if type(topic_memory_enabled) is not bool:
        raise ConfigError('thinking.topic_memory_enabled: expected boolean')
    thinking_enabled = _optional_table(data, 'thinking').get('enabled', True)
    if type(thinking_enabled) is not bool:
        raise ConfigError('thinking.enabled: expected boolean')
    autonomous_enabled = _optional_table(data, 'thinking').get('autonomous_enabled', False)
    if type(autonomous_enabled) is not bool:
        raise ConfigError('thinking.autonomous_enabled: expected boolean')
    if autonomous_enabled and not thinking_enabled:
        raise ConfigError('thinking.autonomous_enabled requires thinking.enabled')
    thinking_table=_optional_table(data,'thinking')
    decision_rules_enabled = thinking_table.get('decision_rules_enabled', False)
    if type(decision_rules_enabled) is not bool:
        raise ConfigError('thinking.decision_rules_enabled: expected boolean')
    if decision_rules_enabled and not (thinking_enabled and autonomous_enabled):
        raise ConfigError('thinking.decision_rules_enabled requires thinking.enabled and autonomous_enabled')
    if decision_rules_enabled and (ops_chat_id is None or ops_chat_id in chats):
        raise ConfigError('telegram.ops_chat_id: required and must differ from source groups')
    context_quiet_seconds=_integer(thinking_table.get('context_quiet_seconds',60),'thinking.context_quiet_seconds',30)
    context_max_wait_seconds=_integer(thinking_table.get('context_max_wait_seconds',120),'thinking.context_max_wait_seconds',30)
    if not context_quiet_seconds<=context_max_wait_seconds<=120:
        raise ConfigError('thinking: expected 30 <= context_quiet_seconds <= context_max_wait_seconds <= 120')
    assistant_table = _optional_table(data, 'assistant')
    retention_days = _integer(assistant_table.get('retention_days', 90), 'assistant.retention_days')
    if retention_days > 3650:
        raise ConfigError('assistant.retention_days: expected integer 1..3650')
    repos = assistant_table.get('github_repos', [])
    if (not isinstance(repos, list) or any(not isinstance(repo, str) or not re.fullmatch(
            r'[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?/[A-Za-z0-9_.-]+', repo)
            or repo.split('/')[-1] in ('.', '..') for repo in repos)):
        raise ConfigError('assistant.github_repos: expected list of owner/name repositories')
    max_calls = _integer(assistant_table.get('max_tool_calls', 8), 'assistant.max_tool_calls')
    if max_calls > 8:
        raise ConfigError('assistant.max_tool_calls: expected integer 1..8')
    enabled = assistant_table.get('enabled', False)
    assistant_mode = assistant_table.get('mode', 'shadow')
    if type(enabled) is not bool or assistant_mode not in ('shadow', 'live'):
        raise ConfigError('assistant: invalid enabled or mode')
    authority = assistant_table.get('authority', 'propose')
    if authority not in ('propose', 'decide'):
        raise ConfigError('assistant.authority: expected propose or decide')
    if authority == 'decide' and (not enabled or assistant_mode != 'live'):
        raise ConfigError('assistant.authority=decide requires enabled=true and mode=live')
    pack_mode = assistant_table.get('pack_mode', 'full')
    if pack_mode not in ('full', 'core'):
        raise ConfigError('assistant.pack_mode: expected full or core')
    if pack_mode == 'core' and authority != 'decide':
        raise ConfigError('assistant.pack_mode=core requires authority=decide')
    max_rule_lookups = assistant_table.get('max_rule_lookups', AssistantConfig.max_rule_lookups)
    if pack_mode == 'core' and (type(max_rule_lookups) is not int or not 0 <= max_rule_lookups <= 12):
        raise ConfigError('assistant.max_rule_lookups: expected integer 0..12')
    decide_chats = assistant_table.get('decide_chat_ids', [])
    if not isinstance(decide_chats, list) or any(type(chat) is not int for chat in decide_chats):
        raise ConfigError('assistant.decide_chat_ids: expected list of integer chat IDs')
    append_confidence = _number(assistant_table.get('append_confidence', 0.8),
                                'assistant.append_confidence', 0.5, 1.0)
    router_url = assistant_table.get('router_base_url', AssistantConfig.router_base_url)
    from .router_transport import validate_base_url, RouterError
    try:
        validate_base_url(router_url)
    except RouterError:
        raise ConfigError('assistant.router_base_url: invalid loopback endpoint') from None
    models = assistant_models(assistant_table.get('models', list(AssistantConfig.models)))
    _warn_deprecated_router_keys(
        assistant_table, _optional_table(data, "code_repro").get("transport", CodeReproConfig.transport))
    app_server = _parse_assistant_app_server(_optional_table(assistant_table, "app_server"),
                                             required=authority == 'decide')
    extra = dict(enabled=enabled, mode=assistant_mode, router_base_url=router_url,
                 models=tuple(models), app_server=app_server,
                 authority=authority, decide_chat_ids=tuple(decide_chats),
                 append_confidence=append_confidence, pack_mode=pack_mode,
                 max_rule_lookups=max_rule_lookups if pack_mode == 'core' else AssistantConfig.max_rule_lookups)
    extra["flash_vision"] = assistant_table.get("flash_vision", False)
    if type(extra["flash_vision"]) is not bool:
        raise ConfigError("assistant.flash_vision: expected boolean")
    for name, maximum in (('gemini_timeout_s', 75), ('gpt_timeout_s', 65),
                          ('deepseek_timeout_s', 40), ('turn_deadline_s', 180)):
        extra[name] = _number(assistant_table.get(name, maximum), 'assistant.' + name, .001, maximum)
    for name, default, minimum in (('max_calls_per_minute', 20, 1), ('queue_max', 200, 1), ('daily_cap', 0, 0)):
        extra[name] = _integer(assistant_table.get(name, default), 'assistant.' + name, minimum)
        if name != 'daily_cap' and extra[name] > default:
            raise ConfigError('assistant.' + name + ': exceeds hard limit')
    required = _required_secrets(data, mode, include_admin=include_admin)
    # Preserve the path field used by the installed model consumers. It is never taken from TOML.
    key_file = str(paths.dir / "model-key.json") if "model-key.json" in required else ""
    return Config(
        mode=mode,
        telegram=TelegramConfig(
            _string(tg, "session_path", "telegram.session_path"), tuple(chats),
            _integer(tg.get("min_text_length"), "telegram.min_text_length", 0),
            ProxyConfig(host, port), listen_all, tuple(ignored_prefixes), ops_chat_id,
            source_reactions),
        ollama=OllamaConfig(
            (base_url if provider == "ollama" else url).rstrip("/"), model_name, timeout,
            _number(ollama.get("confidence_threshold"), "ollama.confidence_threshold", 0, 1)),
        max_issues_per_hour=_integer(
            _table(data, "github").get("max_issues_per_hour"), "github.max_issues_per_hour"),
        db_path=_string(_table(data, "storage"), "db_path", "storage.db_path"),
        api_id=1, api_hash="0" * 32, gh_repo=env.get("GH_REPO", ""),
        aggregation=aggregation, attachments=attachments,
        model=ModelConfig(provider, model_name, think, timeout, base_url, max_output, consent, key_file,
                         image_consent, fallback, fallback_model, fallback_think, pricing),
        thinking_enabled=thinking_enabled,
        topic_memory_enabled=topic_memory_enabled,
        autonomous_enabled=autonomous_enabled,
        context_quiet_seconds=context_quiet_seconds,
        context_max_wait_seconds=context_max_wait_seconds,
        decision_rules_enabled=decision_rules_enabled,
        assistant=AssistantConfig(retention_days=retention_days, github_repos=tuple(repos),
                                  max_tool_calls=max_calls, **extra),
        admin=_parse_admin_config(data, paths, required) if include_admin else None,
        secrets=paths, required_secrets=required,
        code_repro=_parse_code_repro(data),
        gd2_raw=dict(data.get("gd2")) if isinstance(data.get("gd2"), dict) else {},
        **_parse_delivery(data),
    )


def parse_gd2(table):
    """Validate a raw `[gd2]` table. Called only by the gd2-worker entry point, never by the Listener."""
    if table.keys() - Gd2Config.__dataclass_fields__.keys():
        raise ConfigError("gd2: unknown configuration key")
    enabled = table.get("enabled", False)
    if type(enabled) is not bool:
        raise ConfigError("gd2.enabled: expected true or false")
    publish = table.get("publish", False)
    if type(publish) is not bool:
        raise ConfigError("gd2.publish: expected true or false")
    values = dict(publish=publish)
    if publish or "repo" in table:
        repo = _string(table, "repo", "gd2.repo")
        if not valid_gh_repo(repo) or not re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII):
            raise ConfigError("gd2.repo: expected owner/repo")
        values["repo"] = repo
    if publish or "repo_id" in table:
        values["repo_id"] = _integer(table.get("repo_id"), "gd2.repo_id")
        if values["repo_id"] >= 2**53:
            raise ConfigError("gd2.repo_id: expected safe integer")
    if publish or "actor" in table:
        actor = _string(table, "actor", "gd2.actor")
        if len(actor) > 39 or not re.fullmatch(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", actor):
            raise ConfigError("gd2.actor: expected GitHub login")
        values["actor"] = actor
    for key in ("root", "state_dir"):
        path = _string(table, key, "gd2." + key, default=getattr(Gd2Config, key))
        if not re.fullmatch(r"(?:/[a-zA-Z0-9_.-]+)+", path) or {"..", "."}.intersection(path.split("/")):
            raise ConfigError("gd2." + key + ": expected absolute directory")
        values[key] = path
    if not enabled:
        return Gd2Config()
    for key in ("db_path", "listener_db_path", "actions_path"):
        values[key] = _string(table, key, "gd2." + key)
    values["policy_path"] = _string(table, "policy_path", "gd2.policy_path", default=Gd2Config.policy_path)
    for key in ("poll_seconds", "max_attempts", "max_captures_per_hour"):
        value = table.get(key, getattr(Gd2Config, key))
        values[key] = value if key == "max_captures_per_hour" and value == "unlimited" else _integer(value, "gd2." + key)
    return Gd2Config(enabled=True, **values)


def _assistant_token(path, *, name=None, platform=None, strip_all=False):
    """Optional plain-text secret, with the same Unix access rules as model keys.

    `strip_all` keeps the pre-cutover loader behaviour (surrounding whitespace removed); only
    migrate sets it, files in the secrets directory are still read strictly."""
    if not path:
        return None
    label = name or "assistant-github-token"
    try:
        target = Path(path)
        _validate_admin_secret_stat(target.stat(), name=label, platform=platform)
        with target.open("rb") as stream:
            _validate_admin_secret_stat(os.fstat(stream.fileno()), name=label, platform=platform)
            value = stream.read().decode("utf-8")
        token = value.rstrip("\r\n") if name and not strip_all else value.strip()
        if any(ord(ch) < 33 or ord(ch) == 127 for ch in token):
            raise secrets.SecretError(label, "bad_format")
        return token or None
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, secrets.SecretError) as error:
        if name is None:
            raise ConfigError('assistant.github_token_file: credentials unavailable') from None
        if isinstance(error, secrets.SecretError):
            raise
        raise secrets.SecretError(label, "bad_mode" if isinstance(error, OSError) else "bad_format") from None
