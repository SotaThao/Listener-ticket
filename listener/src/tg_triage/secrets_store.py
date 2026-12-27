"""Listener credentials, their metadata, and the root CLI's local rotations."""

import hashlib
import json
import logging
import os
import posixpath
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import unicodedata
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from fnmatch import fnmatchcase
from itertools import islice
from pathlib import Path, PurePosixPath
from typing import Callable
from uuid import uuid4

from .codex_app_relay import EFFORT_VALUES, MODEL_PATTERN
from .codex_model import CODEX_MODEL_NAME, CUSTOM_MODEL_PREFIX, format_route, is_model, parse_route
from . import workflow_models


DEFAULT_DIR = Path("/etc/tg-triage/secrets")
_ASSISTANT_LIVE_FILE = ".assistant-model-live.json"
DEFAULT_AUDIT_LOG = Path("/var/lib/tg-triage-audit/secrets-audit.log")
LEGACY_AUDIT_LOG = Path("/var/log/tg-triage/secrets-audit.log")
LOGROTATE_CONFIG = Path("/etc/logrotate.conf")
AUDIT_CUTOVER_MARK = ".audit-var-lib"
_AUDIT_UNINITIALIZED = object()
AUDIT_BLOCK_MESSAGES = {
    "audit_migration_required": "secrets: audit not initialized; run sudo tg-triage secrets migrate-audit",
    "audit_legacy_changed": "secrets: legacy audit changed; reconcile appends or retire using a verified archive (deploy runbook)",
    "audit_legacy_unsafe": "secrets: legacy audit path is unsafe or unreadable; restore safe access (deploy runbook)",
    "audit_legacy_reappeared": "secrets: retired legacy audit reappeared; preserve it and follow the deploy runbook",
}
DEFAULT_ENV_FILE = Path("/etc/agentfleet/tg-triage.env")

CATALOG = {
    "gh-token": "Token GitHub tạo và cập nhật issue",
    "tg-api-id": "API ID Telegram",
    "tg-api-hash": "API hash Telegram",
    "tg-proxy-secret": "Mật khẩu MTProxy",
    "model-key.json": "Key nhà cung cấp model",
    "router-key": "Key router của trợ lý",
    "assistant-github-token": "Token GitHub chỉ đọc của trợ lý",
    "admin-password": "Mật khẩu Admin",
    "codex-auth": "Tài khoản Codex (App Server)",
    CODEX_MODEL_NAME: "Model Code Repro (App Server)",
}
RESOURCE_LABELS = {
    "main-project.json": "Dự án chính",
    **CATALOG,
    workflow_models.ASSISTANT: "Model Assistant",
    workflow_models.LIMITS: "Dự phòng khi App Server hết hạn mức",
    workflow_models.REPRO: "Model Code Repro",
}
# The OAuth account of the Code Repro App Server. Unlike every other name its token is not a file
# of this store: it lives only in CODEX_HOME (codexapp, 0600), written by a dropped-privilege child
# of secretd (codex_auth.py). The store keeps no copy and holds no metadata for it.
CODEX_NAME = "codex-auth"
GITHUB_TOKENS = ("gh-token", "assistant-github-token")
LEGACY_ENV = {
    "GH_TOKEN": "gh-token",
    "TG_API_ID": "tg-api-id",
    "TG_API_HASH": "tg-api-hash",
    "TG_PROXY_SECRET": "tg-proxy-secret",
}
MODE_ENV = ("GH_REPO", "TG_TRIAGE_MODE")
MODEL_ENV_OVERRIDES = ("AGENTFLEET_KEY_SCOPE", "AGENTFLEET_API_KEY")
LEGACY_TOML = {
    ("model", "key_file"): "model-key.json",
    ("assistant", "router_key_file"): "router-key",
    ("assistant", "github_token_file"): "assistant-github-token",
    ("admin", "password_hash_file"): "admin-password",
}
STATUS_LABELS = {
    "ok": "OK",
    "missing": "Thiếu",
    "bad_mode": "Sai quyền",
    "bad_owner": "Sai quyền",
    "bad_format": "Sai định dạng",
    "unreadable": "Không đọc được — chạy bằng sudo",
    "expiring": "Sắp hết hạn",
    "expired": "Đã hết hạn",
}
_ACTOR = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@-]{0,127}")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_AUDIT_LIMIT = 64 * 1024
_AUDIT_LINE = 1024
_AUDIT_RECONCILE_BATCH = 4096
# The upper bound in MODEL_PATTERN's trailing {min,max} quantifier.
_MODEL_MAX_LENGTH = int(MODEL_PATTERN.removesuffix("}").rsplit(",", 1)[1])
# One space, the longest effort, one LF, and one byte to detect overflow.
_CHOICE_READ_LIMIT = len(CUSTOM_MODEL_PREFIX) + 2 * (_MODEL_MAX_LENGTH + 1 + max(map(len, EFFORT_VALUES))) + len(" | \n") + 1
_LEGACY_OUTCOME = {
    "ok": "ok_restarted", "not_requested": "saved_next_start",
    "validation_failed_rolled_back": "config_invalid_rolled_back",
    "unhealthy_rolled_back": "restart_failed_rolled_back",
    "unhealthy_rollback_interrupted": "restart_interrupted",
    "unhealthy_rollback_restart_failed": "rollback_restart_failed",
    "rollback_failed": "rollback_failed",
}
LOG = logging.getLogger(__name__)


class WriterBusy(OSError):
    pass


class AuditMigrationError(OSError):
    """Fixed diagnostics safe to show to the operator."""

    def __init__(self, message, *, code=None):
        super().__init__(message)
        self.code = code


def _audit_block(code):
    return AuditMigrationError(AUDIT_BLOCK_MESSAGES[code], code=code)


class AuditError(OSError):
    def __init__(self, *, uncertain):
        super().__init__("secrets audit write failed")
        self.uncertain = uncertain


class SecretError(ValueError):
    """Names and fixed error kinds only; never wrap an upstream message."""

    def __init__(self, name, kind):
        self.kind = kind
        self.name = name
        hint = " (run secrets migrate or secrets set)" if kind == "missing" else ""
        if kind == "unreadable":
            hint = " (use sudo)"
        super().__init__(f"{name}: {kind}{hint}")


def _gid():
    import grp

    return grp.getgrnam("tglistener").gr_gid


@dataclass(frozen=True)
class Platform:
    """Unix operations are explicit so tests can exercise policy on Windows."""

    unix: bool = os.name == "posix"
    group_id: Callable = _gid
    euid: Callable = getattr(os, "geteuid", lambda: None)
    chown: Callable | None = getattr(os, "chown", None)
    fchmod: Callable | None = getattr(os, "fchmod", None)

    def permissions(self, path, gid, mode, *, fd=None):
        if self.unix:
            if self.chown is None:
                raise OSError()
            self.chown(path, 0, gid)
        if self.unix and fd is not None and self.fchmod is not None:
            self.fchmod(fd, mode)
        else:
            os.chmod(path, mode)


PLATFORM = Platform()


def check_legacy_logrotate():
    """Ask logrotate itself to resolve its includes, without rotating anything."""
    try:
        LOGROTATE_CONFIG.lstat()
    except FileNotFoundError:
        return
    try:
        result = subprocess.run(["/usr/sbin/logrotate", "--debug", "--state", "/dev/null", str(LOGROTATE_CONFIG)],
                                check=True, capture_output=True, encoding="utf-8", errors="replace", timeout=15,
                                env={"LC_ALL": "C"})
        legacy_dir = PurePosixPath(LEGACY_AUDIT_LOG.as_posix()).parent.parts
        for line in (result.stderr + "\n" + result.stdout).splitlines():
            line = line.lstrip()
            for prefix in ("rotating pattern: ", "considering log "):
                if not line.startswith(prefix):
                    continue
                for token in shlex.split(line[len(prefix):]):
                    if not token.startswith("/"):
                        continue
                    # Match path components, including wildcard rules for a directory whose log is now absent.
                    parts = PurePosixPath("/" + posixpath.normpath(token).lstrip("/")).parts
                    if len(parts) >= len(legacy_dir) and all(fnmatchcase(name, pattern)
                                                           for name, pattern in zip(legacy_dir, parts)):
                        raise AuditMigrationError("secrets: logrotate covers /var/log/tg-triage; remove that rule before audit migration")
    except AuditMigrationError:
        raise
    except (OSError, subprocess.SubprocessError, ValueError):
        raise AuditMigrationError("secrets: cannot verify logrotate rules for /var/log/tg-triage") from None


def _audit_fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@contextmanager
def _legacy_audit_parent(path):
    """Transient O_PATH directory pins for no-follow metadata access, not trust for writes."""
    from .secretd import _trusted_parents

    log_dir = path.parent.parent
    _trusted_parents(log_dir)
    dir_flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        log_fd = os.open(log_dir, dir_flags)
        stack.callback(os.close, log_fd)
        info = os.fstat(log_fd)
        if info.st_uid != 0 or info.st_mode & 0o002:
            raise OSError("unsafe legacy audit ancestor")
        parent_fd = os.open(path.parent.name, dir_flags, dir_fd=log_fd)
        stack.callback(os.close, parent_fd)
        info = os.fstat(parent_fd)
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise OSError("unsafe legacy audit directory")
        identity = info.st_dev, info.st_ino

        def stat_leaf():
            info = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
            parent = os.stat(path.parent.name, dir_fd=log_fd, follow_symlinks=False)
            if (parent.st_dev, parent.st_ino) != identity:
                raise OSError("legacy audit directory changed")
            _check_legacy_audit_stat(info)
            return info

        yield parent_fd, stat_leaf


def _check_legacy_audit_stat(info):
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
        raise OSError("unsafe legacy audit file")


def _legacy_audit_fingerprint(path):
    # The helper and normal writers only stat the legacy leaf. They never open its contents.
    try:
        with _legacy_audit_parent(path) as (_, stat_leaf):
            return _audit_fingerprint(stat_leaf())
    except FileNotFoundError:
        return None


@contextmanager
def _legacy_audit_reader(path):
    # Only explicit, one-shot root migrate-audit may read through Ubuntu's
    # group-writable /var/log. No long-running helper or writer uses this reader.
    with _legacy_audit_parent(path) as (parent_fd, stat_leaf):
        with _open_pinned_legacy(path, parent_fd, stat_leaf) as opened:
            yield opened


@contextmanager
def _open_pinned_legacy(path, parent_fd, stat_leaf):
    """Only explicit migration and retirement may open legacy contents."""
    expected = stat_leaf()
    fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOATIME,
                 dir_fd=parent_fd)
    with os.fdopen(fd, "rb") as legacy:
        _check_legacy_audit_stat(os.fstat(fd))
        fingerprint = _audit_fingerprint(expected)

        def check_unchanged():
            if any(_audit_fingerprint(item) != fingerprint or item.st_ctime_ns != expected.st_ctime_ns
                   for item in (os.fstat(fd), stat_leaf())):
                raise OSError("legacy audit changed during migration")

        check_unchanged()
        yield legacy, fingerprint, check_unchanged


@dataclass(frozen=True)
class _AuditReceipt:
    legacy: tuple[int, int, int, int] | None
    digest: str | None
    retired: bool = False


@dataclass(frozen=True)
class SecretPaths:
    dir: Path = DEFAULT_DIR
    audit_log: Path = DEFAULT_AUDIT_LOG


def required_names(mode, *, proxy, hosted, router_live, admin, app_server=False):
    required = {"tg-api-id", "tg-api-hash"}
    if mode == "live":
        required.add("gh-token")
    if proxy:
        required.add("tg-proxy-secret")
    if hosted:
        required.add("model-key.json")
    if router_live:
        required.add("router-key")
    if admin:
        required.add("admin-password")
    if app_server:
        required.add(CODEX_NAME)
    return frozenset(required)


def model_scope(model):
    return model.provider + "|" + model.base_url


def parse_expiry(value):
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        raise ValueError()
    return date.fromisoformat(value)


def _validate_text(name, value):
    if name in workflow_models.WORKFLOWS:
        try:
            return workflow_models.encode(workflow_models.pair(value, name=name))
        except (ValueError, TypeError, RecursionError):
            raise SecretError(name, "bad_format") from None
    if name == CODEX_MODEL_NAME:
        if not isinstance(value, str) or value.endswith("\n"):
            raise SecretError(name, "bad_format")
        try:
            return format_route(*parse_route(value))
        except ValueError:
            raise SecretError(name, "bad_format") from None
    if not isinstance(value, str) or not value or any(
            char.isspace() or unicodedata.category(char) == "Cc" for char in value):
        raise SecretError(name, "bad_format")
    if name in GITHUB_TOKENS and not 20 <= len(value) <= 255:
        raise SecretError(name, "bad_format")
    if name == "tg-api-id":
        try:
            if not re.fullmatch(r"[0-9]+", value) or int(value) <= 0:
                raise ValueError()
        except ValueError:
            raise SecretError(name, "bad_format") from None
    if name == "tg-api-hash" and not re.fullmatch(r"[0-9a-fA-F]{32}", value):
        raise SecretError(name, "bad_format")
    return value


def _validate_hash(value):
    from .admin import _parse_password_hash

    try:
        _parse_password_hash(value)
    except ValueError:
        raise SecretError("admin-password", "bad_format") from None


@dataclass(frozen=True)
class SecretValue:
    data: bytes = field(repr=False)
    length: int


def format_value(name, value, scope, *, existing_hash=False):
    """Build the bytes to store, without ever representing a plaintext password."""
    if name == CODEX_NAME:
        raise SecretError(name, "bad_format")  # Only the Admin UI sets it, through codex_auth.
    try:
        if name == "admin-password":
            if existing_hash:
                encoded = value.encode("ascii")
                _validate_hash(encoded)
                return SecretValue(encoded.strip() + b"\n", len(encoded.strip()))
            if not value:
                raise SecretError(name, "bad_format")
            from .admin import _encode_password_hash

            encoded = _encode_password_hash(value)
            return SecretValue(encoded, len(encoded.rstrip(b"\n")))
        value = _validate_text(name, value)
        encoded = (json.dumps({"scope": scope, "key": value})
                   if name == "model-key.json" else value)
        return SecretValue((encoded + "\n").encode("utf-8"), len(value))
    except UnicodeError:
        raise SecretError(name, "bad_format") from None


def legacy_declarations(data, environ):
    for var in (*LEGACY_ENV, *MODEL_ENV_OVERRIDES):
        if var in environ:
            yield var
    for section, key in LEGACY_TOML:
        table = data.get(section)
        if isinstance(table, dict) and key in table:
            yield f"{section}.{key}"


def _check_stat(path, name, platform, *, follow=False):
    from .config import _validate_admin_secret_stat

    try:
        _validate_admin_secret_stat(path.stat(follow_symlinks=follow),
                                    name=name, platform=platform)
    except FileNotFoundError:
        raise SecretError(name, "missing") from None
    except OSError:
        raise SecretError(name, "bad_mode") from None


def _read_secret(path, name, scope, platform, *, follow=False, legacy=False):
    """Read one secret. `legacy` is only for migrate sources: the old loaders stripped
    surrounding whitespace, so a pre-cutover file such as " key\\n" must migrate as "key"."""
    if name == CODEX_MODEL_NAME:
        return format_route(*_read_codex_choice(path, platform))
    if name in workflow_models.WORKFLOWS:
        return workflow_models.encode(_read_workflow_pair(path, name, platform))
    _check_stat(path, name, platform, follow=follow)
    try:
        if name == "model-key.json":
            from agentfleet_common.ai_transport import ProviderError, read_key

            try:
                value = read_key(path, scope, environ={}, group_name="tglistener")
            except ProviderError:
                raise SecretError(name, "bad_format") from None
            if legacy and isinstance(value, str):
                value = value.strip()
        elif name in ("router-key", "assistant-github-token"):
            from .config import _assistant_token

            value = _assistant_token(path, name=name, platform=platform, strip_all=legacy)
            if value is None:  # It existed at stat time, so an empty file is invalid.
                raise SecretError(name, "bad_format")
        elif name == "admin-password":
            with path.open("rb") as stream:
                value = stream.read(1025)
            _validate_hash(value)
            return value.strip().decode("ascii")
        else:
            value = path.read_text(encoding="utf-8")
            value = value.strip() if legacy else value.rstrip("\r\n")
        return _validate_text(name, value)
    except FileNotFoundError:
        raise SecretError(name, "missing") from None
    except OSError:
        raise SecretError(name, "bad_mode") from None
    except UnicodeError:
        raise SecretError(name, "bad_format") from None


def _read_choice_bytes(path, name, platform, limit, *, previous):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        # Check both the directory entry and the open file. Windows has no O_NOFOLLOW.
        if not stat.S_ISREG(path.lstat().st_mode):
            raise SecretError(name, "bad_mode")
        with os.fdopen(os.open(path, flags), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise SecretError(name, "bad_mode")
            if platform.unix:
                if stat.S_IMODE(info.st_mode) != (0o600 if previous else 0o640):
                    raise SecretError(name, "bad_mode")
                if info.st_uid != 0 or (not previous and info.st_gid != platform.group_id()):
                    raise SecretError(name, "bad_owner")
            content = stream.read(limit)
    except FileNotFoundError:
        raise SecretError(name, "missing") from None
    except (OSError, KeyError):
        raise SecretError(name, "unreadable") from None
    if len(content) == limit or not content.endswith(b"\n"):
        raise SecretError(name, "bad_format")
    return content


def _read_codex_choice(path, platform, *, previous=False):
    name = CODEX_MODEL_NAME
    content = _read_choice_bytes(path, name, platform, _CHOICE_READ_LIMIT, previous=previous)
    try:
        return parse_route(content.decode("ascii"))
    except ValueError:
        raise SecretError(name, "bad_format") from None


def _read_workflow_pair(path, name, platform, *, previous=False):
    raw = _read_choice_bytes(path, name, platform, 1025, previous=previous)
    try:
        return workflow_models.pair(raw, empty_primary=True, name=name)
    except (ValueError, RecursionError):
        raise SecretError(name, "bad_format") from None


def _manifest_metadata(entry):
    if not isinstance(entry, dict):
        return None
    ts, actor = entry.get("updated_at"), entry.get("updated_by")
    length, source, expiry = entry.get("length"), entry.get("source"), entry.get("expires_at")
    if (not isinstance(ts, str) or not isinstance(actor, str) or not _ACTOR.fullmatch(actor)
            or type(length) is not int or length < 0 or source not in ("cli", "ui", "migrate")):
        return None
    try:
        stamp = datetime.fromisoformat(ts)
        if stamp.tzinfo is None:
            return None
        if expiry is not None:
            expiry = parse_expiry(expiry).isoformat()
        ts = stamp.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (ValueError, OverflowError):
        return None
    return {
        "updated_at": ts,
        "updated_by": actor, "length": length, "source": source, "expires_at": expiry,
    }


@dataclass(frozen=True)
class _Revision:
    data: bytes = field(repr=False)
    metadata: dict | None


@dataclass(frozen=True)
class Snapshot:
    current: _Revision | None
    previous: _Revision | None


class SecretsStore:
    def __init__(self, paths, *, platform=None, now=None):
        self.paths = paths
        self.platform = PLATFORM if platform is None else platform
        self.now = now if now is not None else lambda: datetime.now(timezone.utc)

    def path(self, name):
        if name not in RESOURCE_LABELS:
            raise ValueError("unknown secret")
        if name == CODEX_NAME:
            raise SecretError(name, "missing")  # Never a file of this store.
        return self.paths.dir / name

    def read(self, name, scope=None, *, required=True):
        try:
            return _read_secret(self.path(name), name, scope, self.platform)
        except SecretError as error:
            if error.kind == "missing" and not required:
                return None
            raise

    def _directory(self, previous=False):
        return self.paths.dir / ".prev" if previous else self.paths.dir

    def _manifest(self, previous=False, *, strict=False):
        target = self._directory(previous) / "manifest.json"
        try:
            _check_stat(target, "manifest.json", self.platform)
            value = json.loads(target.read_text(encoding="utf-8"))
            if not isinstance(value, dict):
                raise ValueError()
        except SecretError as error:
            if strict and error.kind != "missing":
                raise
            return {}
        except (OSError, ValueError, RecursionError):
            if strict:
                raise SecretError("manifest.json", "bad_format") from None
            return {}
        return {name: metadata for name in RESOURCE_LABELS
                if (metadata := _manifest_metadata(value.get(name))) is not None}

    def check_status_directory(self):
        # Stat of the directory itself does not require search permission inside it.
        try:
            os.stat(os.path.join(self.paths.dir, "."))
        except PermissionError:
            raise SecretError("secrets.dir", "unreadable") from None
        except (FileNotFoundError, NotADirectoryError):
            pass  # Status still reports missing/bad files individually.

    def status(self, required, scope=None, *, metadata_only=False, today=None, codex=None):
        """`codex` is secretd's account metadata (the `codex` block of its status). Without it the
        row reads the root-only state file when this process may, and is `missing` otherwise."""
        today = date.today() if today is None else today
        manifest = self._manifest()
        rows = []
        for name, description in CATALOG.items():
            if name == CODEX_MODEL_NAME:
                continue  # Model selection has its own secretd status block.
            if name == CODEX_NAME:
                rows.append(self._codex_row(name, description, name in required, codex))
                continue
            entry = manifest.get(name, {})
            expires = entry.get("expires_at")
            expiry_status = None
            if expires:
                days = (parse_expiry(expires) - today).days
                expiry_status = "expired" if days < 0 else "expiring" if days <= 7 else None
            try:
                if metadata_only:
                    _check_stat(self.path(name), name, self.platform)
                else:
                    self.read(name, scope)
                state = expiry_status or "ok"
            except SecretError as error:
                state = error.kind
            rows.append({
                "name": name, "description": description, "required": name in required,
                "state": state, "status": STATUS_LABELS[state],
                "updated_at": entry.get("updated_at"), "updated_by": entry.get("updated_by"),
                "expires_at": expires, "expiry_state": expiry_status if state != "missing" else None,
                "command": f"sudo tg-triage secrets set {name} --restart",
            })
        return rows

    @staticmethod
    def _codex_row(name, description, required, codex):
        if codex is None:
            from .codex_auth import read_status

            codex = read_status()
        configured = bool(codex and codex.get("configured") is True)
        state = "ok" if configured else "missing"
        return {
            "name": name, "description": description, "required": required,
            "state": state, "status": STATUS_LABELS[state],
            "updated_at": codex.get("verified_at") if configured else None, "updated_by": None,
            "expires_at": None, "expiry_state": None,
            "command": None,  # Not settable from the CLI: the token comes from `codex login` elsewhere.
        }

    @contextmanager
    def writer(self, *, blocking=True):
        """Hold a single writer lock through the restart/rollback decision."""
        with self.writer_lock(blocking=blocking), self.audit_writer() as audit:
            yield audit

    @contextmanager
    def writer_lock(self, *, blocking=True):
        """Serialize on the same inode as CLI, helper and deploy."""
        try:
            group = self.platform.group_id() if self.platform.unix else 0
        except (OSError, KeyError):
            raise SecretError("secrets.dir", "bad_owner") from None
        self._ensure_dir(self.paths.dir, group, 0o750)
        self._ensure_dir(self._directory(True), 0, 0o700)
        with self._private_fd(self.paths.dir / ".lock", "secrets.dir") as lock:
            if os.name == "posix":
                import fcntl

                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
                except BlockingIOError:
                    raise WriterBusy("secrets writer busy") from None
            yield

    def _ensure_audit_dir(self):
        path = self.paths.audit_log
        if path == DEFAULT_AUDIT_LOG and self.platform.unix:
            from .secretd import _trusted_directory, _trusted_parents

            _trusted_parents(path.parent)  # The private destination directory may not exist yet.
            self._ensure_dir(path.parent, 0, 0o700)
            _trusted_directory(path.parent, gid=0, mode=0o700)
        else:
            self._ensure_dir(path.parent, 0, 0o700)

    def _audit_cutover_receipt(self):
        path = self.paths.dir / AUDIT_CUTOVER_MARK
        try:
            if os.name != "posix" and path.is_symlink():
                raise OSError("unsafe audit cutover marker")
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        except FileNotFoundError:
            return _AUDIT_UNINITIALIZED
        with os.fdopen(fd, "rb") as marker:
            self._check_migration_target(os.fstat(fd))
            raw = marker.read(512)
        if not raw:
            return _AUDIT_UNINITIALIZED  # Round E marks did not prove what was copied.
        try:
            record = json.loads(raw)
            fields = {"version", "legacy", "legacy_sha256"}
            if (not isinstance(record, dict) or record.keys() not in (fields, fields | {"retired"})
                    or record["version"] != 1 or type(record.get("retired", False)) is not bool):
                raise ValueError()
            fingerprint = record["legacy"]
            digest = record["legacy_sha256"]
            retired = record.get("retired", False)
            if fingerprint is None and digest is None and not retired:
                return _AuditReceipt(None, None)
            if (not isinstance(fingerprint, list) or len(fingerprint) != 4
                    or any(type(value) is not int for value in fingerprint) or min(fingerprint[:3]) < 0
                    or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                raise ValueError()
            return _AuditReceipt(tuple(fingerprint), digest, retired)
        except (ValueError, RecursionError):
            raise OSError("invalid audit cutover marker") from None

    def audit_write_block_reason(self):
        if self.paths.audit_log != DEFAULT_AUDIT_LOG:
            return None
        try:
            previous = self._audit_cutover_receipt()
        except OSError:
            return "audit_migration_required"
        if previous is _AUDIT_UNINITIALIZED:
            return "audit_migration_required"
        try:
            current = _legacy_audit_fingerprint(LEGACY_AUDIT_LOG)
        except OSError:
            return "audit_legacy_unsafe"
        if previous.retired:
            return None if current is None else "audit_legacy_reappeared"
        return None if previous.legacy == current else "audit_legacy_changed"

    def require_audit_write_ready(self):
        reason = self.audit_write_block_reason()
        if reason:
            raise _audit_block(reason)

    def migrate_audit(self, *, no_legacy=False, confirm_reconciled=False, archive=None):
        """Explicit root-only audit import/verification, separate from key migration."""
        if self.paths.audit_log != DEFAULT_AUDIT_LOG:
            raise AuditMigrationError("secrets: audit migration requires the default audit path")
        with self.writer_lock(blocking=False):
            self._ensure_audit_dir()
            self._clean_stale_audit_copies()
            if archive is None:
                self._migrate_default_audit(no_legacy, confirm_reconciled)
            else:
                self._retire_legacy_audit(archive)

    def _clean_stale_audit_copies(self):
        directory = self.paths.audit_log.parent
        removed = False
        for path in directory.glob(".audit-copy-*"):
            mode = path.lstat().st_mode
            if stat.S_ISREG(mode) or stat.S_ISLNK(mode):
                path.unlink()
                removed = True
        if removed:
            self._sync_dir(directory)

    def _check_migration_target(self, info):
        if not stat.S_ISREG(info.st_mode) or (self.platform.unix and (
                (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (0, 0, 0o600))):
            raise OSError("unsafe audit migration destination or marker")

    def _save_audit_receipt(self, fingerprint, digest, *, retired=False):
        record = {"version": 1, "legacy": fingerprint, "legacy_sha256": digest}
        if retired:
            record["retired"] = True
        marker = (json.dumps(record) + "\n").encode("ascii")
        self._atomic(self.paths.dir / AUDIT_CUTOVER_MARK, marker, private=True)

    @contextmanager
    def _archive_audit_reader(self, archive):
        if (not archive.is_absolute() or ".." in archive.parts or archive.as_posix().startswith("//")
                or archive == self.paths.audit_log or archive.is_relative_to(LEGACY_AUDIT_LOG.parent)):
            raise AuditMigrationError("secrets: use an absolute archive file separate from the audit logs")
        with ExitStack() as stack:
            try:
                if self.platform.unix:
                    from .secretd import _trusted_parents

                    _trusted_parents(archive)
                named = archive.lstat()
                if not stat.S_ISREG(named.st_mode):
                    raise OSError()
                flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                         | getattr(os, "O_NOATIME", 0) | getattr(os, "O_BINARY", 0))
                fd = os.open(archive, flags)
                handle = stack.enter_context(os.fdopen(fd, "rb"))
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or _audit_fingerprint(named)[:2] != _audit_fingerprint(info)[:2]
                        or (self.platform.unix and (info.st_uid != 0 or info.st_mode & 0o077
                                                   or _audit_fingerprint(named) != _audit_fingerprint(info)
                                                   or named.st_ctime_ns != info.st_ctime_ns))):
                    raise OSError()
            except OSError:
                raise AuditMigrationError("secrets: archive missing or unsafe; use a private root-owned regular file (mode 0600)") from None

            def verify_archive():
                try:
                    for current, expected in ((archive.lstat(), named), (os.fstat(fd), info)):
                        if (_audit_fingerprint(current) != _audit_fingerprint(expected)
                                or current.st_ctime_ns != expected.st_ctime_ns):
                            raise OSError()
                except OSError:
                    raise AuditMigrationError("secrets: archive changed during legacy retirement") from None

            verify_archive()
            yield handle, info, verify_archive

    def _retire_legacy_audit(self, archive):
        receipt = self._audit_cutover_receipt()
        if receipt is _AUDIT_UNINITIALIZED or receipt.legacy is None:
            raise AuditMigrationError("secrets: legacy retirement requires an already confirmed legacy audit")
        active = self.paths.audit_log.lstat()
        self._check_migration_target(active)
        confirmed_size = receipt.legacy[2]
        with self._archive_audit_reader(archive) as (saved, info, verify_archive):
            if (info.st_dev, info.st_ino) == (active.st_dev, active.st_ino):
                raise AuditMigrationError("secrets: archive must not share the active audit inode")
            if info.st_size != confirmed_size or self._audit_prefix_digest(saved, confirmed_size) != receipt.digest:
                raise AuditMigrationError("secrets: archive does not match the confirmed legacy audit")
            verify_archive()
            if self.platform.unix:
                os.fsync(saved.fileno())
                self._sync_dir(archive.parent)
            try:
                live = _legacy_audit_fingerprint(LEGACY_AUDIT_LOG)
                if live is not None:
                    self._remove_confirmed_legacy(saved, info, verify_archive)
                if _legacy_audit_fingerprint(LEGACY_AUDIT_LOG) is not None:
                    raise _audit_block("audit_legacy_reappeared")
            except AuditMigrationError:
                raise
            except OSError:
                raise _audit_block("audit_legacy_unsafe") from None
            verify_archive()
            self._save_audit_receipt(receipt.legacy, receipt.digest, retired=True)

    def _remove_confirmed_legacy(self, saved, archived, verify_archive):
        # Allow removal of the original, including a truncated copy, only when all live
        # bytes are already represented in its durable archive. Never discard a new tail.
        path = LEGACY_AUDIT_LOG
        with _legacy_audit_parent(path) as (parent_fd, stat_leaf):
            with _open_pinned_legacy(path, parent_fd, stat_leaf) as (legacy, fingerprint, verify_legacy):
                if fingerprint[:2] == (archived.st_dev, archived.st_ino):
                    raise AuditMigrationError("secrets: provide a separate archive copy before removing the legacy audit")
                saved.seek(0)
                if fingerprint[2] > archived.st_size or not self._same_audit_bytes(legacy, saved, fingerprint[2]):
                    raise AuditMigrationError("secrets: live legacy audit has unconfirmed bytes; preserve it for reconciliation")
                verify_archive()
                verify_legacy()
                directory = os.open(".", os.O_RDONLY | os.O_DIRECTORY, dir_fd=parent_fd)
                try:
                    os.unlink(path.name, dir_fd=parent_fd)
                    os.fsync(directory)
                finally:
                    os.close(directory)

    def _migrate_default_audit(self, no_legacy, confirm_reconciled):
        path = self.paths.audit_log
        receipt = self._audit_cutover_receipt()
        initialized = receipt is not _AUDIT_UNINITIALIZED
        previous = receipt.legacy if initialized else None
        changed = _audit_block("audit_legacy_changed")
        unavailable = AuditMigrationError("secrets: legacy audit missing or unreadable; use --no-legacy only on a fresh install")
        try:
            fingerprint = _legacy_audit_fingerprint(LEGACY_AUDIT_LOG)
        except OSError:
            if no_legacy:
                raise AuditMigrationError("secrets: --no-legacy refused because legacy absence could not be verified") from None
            raise _audit_block("audit_legacy_unsafe") from None
        if no_legacy and fingerprint is not None:
            raise AuditMigrationError("secrets: --no-legacy refused because the legacy audit exists")
        if initialized and receipt.retired:
            if fingerprint is None:
                self._check_migration_target(path.lstat())
                return  # A repeated migration must not remove the retirement record.
            if not confirm_reconciled:
                raise _audit_block("audit_legacy_reappeared")
        if initialized and previous != fingerprint and (not confirm_reconciled or fingerprint is None):
            raise changed
        if fingerprint is None and not no_legacy:
            raise unavailable
        if confirm_reconciled and not initialized:
            raise AuditMigrationError("secrets: reconciliation requires a recorded legacy fingerprint")

        try:
            self._check_migration_target(path.lstat())
            present = True
        except FileNotFoundError:
            if initialized:
                raise AuditMigrationError("secrets: migrated audit is missing; recover the active log") from None
            present = False
        # The marker proves the import. A normal rerun must not compare the active tail with the old log.
        if initialized and not receipt.retired and fingerprint == previous:
            return

        def confirm_absent():
            if _legacy_audit_fingerprint(LEGACY_AUDIT_LOG) is not None:
                raise AuditMigrationError("secrets: --no-legacy refused because the legacy audit exists")

        with ExitStack() as stack:
            legacy, check_unchanged = None, confirm_absent
            if fingerprint is not None:
                try:
                    legacy, opened, check_unchanged = stack.enter_context(_legacy_audit_reader(LEGACY_AUDIT_LOG))
                except FileNotFoundError:
                    raise unavailable from None
                except OSError:
                    raise _audit_block("audit_legacy_unsafe") from None
                if opened != fingerprint:
                    raise changed
            if not present:
                self._publish_audit_copy(legacy, check_unchanged)
            else:
                with self.audit_reader() as (current, _):
                    if initialized:
                        self._verify_reconciled_audit(current, legacy, receipt, fingerprint[2])
                    else:
                        size = 0 if fingerprint is None else fingerprint[2]
                        if os.fstat(current.fileno()).st_size != size or (
                                legacy is not None and not self._same_audit_bytes(current, legacy, size)):
                            raise AuditMigrationError("secrets: audit destination differs from the legacy log or is not empty")
                    if self.platform.unix:
                        os.fsync(current.fileno())
            self._sync_dir(path.parent)
            digest = None
            if legacy is not None:
                legacy.seek(0)
                digest = self._audit_prefix_digest(legacy, fingerprint[2])
            check_unchanged()
            self._save_audit_receipt(fingerprint, digest)

    @staticmethod
    def _same_audit_bytes(first, second, size):
        while size:
            count = min(size, _AUDIT_LIMIT)
            chunk = first.read(count)
            if len(chunk) != count or chunk != second.read(count):
                return False
            size -= count
        return True

    @staticmethod
    def _audit_prefix_digest(stream, size):
        digest = hashlib.sha256()
        while size:
            count = min(size, _AUDIT_LIMIT)
            chunk = stream.read(count)
            if len(chunk) != count:
                raise OSError("audit truncated during migration")
            digest.update(chunk)
            size -= count
        return digest.hexdigest()

    @staticmethod
    def _audit_row_keys(stream, start, stop):
        from .secret_ipc import valid_id

        stream.seek(start)
        while stream.tell() < stop:
            line = stream.readline(min(_AUDIT_LINE + 1, stop - stream.tell()))
            if not line.endswith(b"\n"):
                raise AuditMigrationError("secrets: cannot verify reconciliation with an oversized or incomplete audit row")
            try:
                entry = json.loads(line.decode("utf-8"))
            except (ValueError, RecursionError):
                entry = None
            event_id = entry.get("event_id") if isinstance(entry, dict) else None
            # Phase 1 rows may lack IDs. Compare the exact line in that case.
            yield event_id if valid_id(event_id) else line

    def _reject_reconciled_overlap(self, current, earlier_end, legacy, begin, end):
        reviewed = self._audit_row_keys(legacy, begin, end)
        # No total log size limit or scratch index. Keep only one batch of reviewed keys in memory.
        while keys := set(islice(reviewed, _AUDIT_RECONCILE_BATCH)):
            if any(key in keys for key in self._audit_row_keys(current, 0, earlier_end)):
                raise AuditMigrationError(
                    "secrets: reviewed rows already present earlier in the active audit; do not append twice")

    def _verify_reconciled_audit(self, current, legacy, receipt, legacy_size):
        # Verification only. Owner must append the inspected suffix under the shared lock first.
        baseline = 0 if receipt.legacy is None else receipt.legacy[2]
        missing = "secrets: append the reviewed legacy audit suffix before confirming reconciliation"
        if receipt.legacy is not None and (
                legacy_size < baseline or self._audit_prefix_digest(legacy, baseline) != receipt.digest):
            if not receipt.retired:
                raise AuditMigrationError("secrets: legacy audit is not an append-only continuation of the active audit")
            # After retirement a rollback can create a new legacy history from byte zero.
            baseline = 0
            missing = "secrets: append the entire reviewed reappeared legacy audit before confirming reconciliation"
        suffix = legacy_size - baseline
        start = os.fstat(current.fileno()).st_size - suffix
        if suffix:
            if baseline:
                legacy.seek(baseline - 1)
                if legacy.read(1) != b"\n":
                    raise AuditMigrationError("secrets: legacy audit suffix does not start at a complete row")
            legacy.seek(-1, os.SEEK_END)
            if legacy.read(1) != b"\n":
                raise AuditMigrationError("secrets: legacy audit suffix ends with an incomplete row")
            legacy.seek(baseline)
            if start < 0:
                raise AuditMigrationError(missing)
            current.seek(start)
            if not self._same_audit_bytes(current, legacy, suffix):
                raise AuditMigrationError(missing)
            if start:
                current.seek(start - 1)
                if current.read(1) != b"\n":
                    raise AuditMigrationError("secrets: reviewed legacy suffix does not start at a complete active row")
            self._reject_reconciled_overlap(current, start, legacy, baseline, legacy_size)

        if 0 < baseline < start:
            # Appending the whole legacy file can repeat the old prefix immediately before
            # a unique suffix. Only reject if that exact block also overlaps earlier rows.
            candidate = start - baseline
            current.seek(candidate - 1)
            legacy.seek(0)
            if current.read(1) == b"\n" and self._same_audit_bytes(current, legacy, baseline):
                self._reject_reconciled_overlap(current, candidate, legacy, 0, baseline)

    def _publish_audit_copy(self, legacy, check_unchanged):
        path = self.paths.audit_log
        fd, name = tempfile.mkstemp(prefix=".audit-copy-", dir=path.parent)  # O_EXCL
        temporary = Path(name)
        try:
            with os.fdopen(fd, "wb") as target:
                if legacy is not None:
                    shutil.copyfileobj(legacy, target, _AUDIT_LIMIT)
                target.flush()
                self.platform.permissions(temporary, 0, 0o600, fd=target.fileno())
                os.fsync(target.fileno())
            check_unchanged()
            # Publish the complete, fsynced inode atomically. link never overwrites
            # an existing destination, unlike replace, and never leaves a partial log.
            os.link(temporary, path, follow_symlinks=False)
        finally:
            temporary.unlink(missing_ok=True)

    @contextmanager
    def audit_writer(self, *, recovery=False):
        """Caller holds writer_lock. Only the explicit root ACK uses recovery mode."""
        path = self.paths.audit_log
        self.require_audit_write_ready()
        self._ensure_audit_dir()
        if recovery and self.platform.unix:
            try:
                info = path.stat(follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                # Don't trust the contents of an audit with unsafe permissions.
                # Preserve it in a private directory without opening it or changing its mode.
                if stat.S_ISREG(info.st_mode) and info.st_uid == 0 and stat.S_IMODE(info.st_mode) != 0o600:
                    quarantine = Path(tempfile.mkdtemp(prefix=".audit-recovery-", dir=path.parent))
                    os.replace(path, quarantine / path.name)
                    self._sync_dir(quarantine)
                    self._sync_dir(path.parent)
        with self._private_fd(path, "audit_log") as audit:
            self._audit_end(audit)
            yield audit
            if recovery:
                os.fsync(audit)
                self._sync_dir(path.parent)

    def _ensure_dir(self, path, gid, mode):
        try:
            path.mkdir(mode=mode, parents=True)
        except FileExistsError:
            info = path.stat(follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode) or (self.platform.unix and info.st_mode & 0o022):
                raise SecretError("secrets directory", "bad_mode") from None
            if self.platform.unix and info.st_uid != 0:
                raise SecretError("secrets directory", "bad_owner") from None
        else:
            self.platform.permissions(path, gid, mode)

    @contextmanager
    def _private_fd(self, path, label):
        flags = (os.O_RDWR | os.O_APPEND | getattr(os, "O_BINARY", 0)
                 | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        try:
            fd = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o600)
            created = True
        except FileExistsError:
            if not stat.S_ISREG(path.stat(follow_symlinks=False).st_mode):
                raise SecretError(label, "bad_mode") from None
            fd = os.open(path, flags)
            created = False
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise SecretError(label, "bad_mode")
            if self.platform.unix and not created:
                if info.st_mode & 0o077:
                    raise SecretError(label, "bad_mode")
                if info.st_uid != 0:
                    raise SecretError(label, "bad_owner")
            if created:
                self.platform.permissions(path, 0, 0o600, fd=fd)
            yield fd
        finally:
            os.close(fd)

    def _atomic(self, path, content, *, private):
        gid = self.platform.group_id() if self.platform.unix and not private else 0
        handle, name = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
                self.platform.permissions(temporary, gid, 0o600 if private else 0o640,
                                          fd=stream.fileno())
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            self._sync_dir(path.parent)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _sync_dir(path):
        if os.name == "posix" and hasattr(os, "O_DIRECTORY"):
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def _revision(self, name, previous):
        path = self._directory(previous) / self.path(name).name
        try:
            if not stat.S_ISREG(path.stat(follow_symlinks=False).st_mode):
                raise SecretError(name, "bad_mode")
            content = path.read_bytes()
        except FileNotFoundError:
            return None
        return _Revision(content, self._manifest(previous, strict=True).get(name))

    def _save_revision(self, name, revision, previous):
        manifest = self._manifest(previous, strict=True)
        directory = self._directory(previous)
        path = directory / name
        if revision is None:
            if path.exists():
                path.unlink()
                self._sync_dir(directory)
        else:
            self._atomic(path, revision.data, private=previous)
        if revision is None or revision.metadata is None:
            if name not in manifest:
                return
            del manifest[name]
        else:
            manifest[name] = revision.metadata
        self._atomic(directory / "manifest.json",
                     (json.dumps(manifest, sort_keys=True) + "\n").encode("utf-8"),
                     private=previous)

    def restore(self, name, snapshot):
        self._save_revision(name, snapshot.current, False)
        self._save_revision(name, snapshot.previous, True)

    def _replace(self, name, current, previous, snapshot):
        try:
            self._save_revision(name, previous, True)
            self._save_revision(name, current, False)
        except (OSError, SecretError, KeyboardInterrupt):
            try:
                self.restore(name, snapshot)
            except (OSError, SecretError, KeyboardInterrupt):
                raise SecretError(name, "rollback_failed") from None
            raise
        return snapshot

    def set(self, name, value, *, actor, source="cli", expires_at=None, initial_previous=None):
        snapshot = Snapshot(self._revision(name, False), self._revision(name, True))
        metadata = {"updated_at": self._timestamp(), "updated_by": actor, "length": value.length,
                    "source": source, "expires_at": expires_at}
        previous = snapshot.current
        if previous is None and initial_previous is not None:
            previous = _Revision(initial_previous, None)
        return self._replace(name, _Revision(value.data, metadata), previous, snapshot)

    def workflow_pair(self, name, *, previous=False):
        path = self._directory(previous) / self.path(name).name
        return _read_workflow_pair(path, name, self.platform, previous=previous)

    _journal_name = workflow_models.ASSISTANT
    _journal_file = _ASSISTANT_LIVE_FILE

    def assistant_journal(self, name):
        """Reuse the audited activation protocol with an independent revision chain."""
        if name == workflow_models.ASSISTANT:
            return self
        if name != workflow_models.LIMITS:
            raise ValueError("unknown routing journal")
        journal = SecretsStore(self.paths, platform=self.platform, now=self.now)
        journal._journal_name = name
        journal._journal_file = ".assistant-limits-live.json"
        return journal

    def _assistant_pair_ref(self, pair=None, *, previous=False):
        if pair is None:
            try:
                pair = self.workflow_pair(self._journal_name, previous=previous)
            except SecretError as error:
                if error.kind != "missing":
                    raise
        return hashlib.sha256(workflow_models.encode(pair).encode("ascii")).hexdigest()

    def _assistant_pair_revision(self, *, previous=False):
        path = self._directory(previous) / self._journal_name
        try:
            info = path.lstat()
        except FileNotFoundError:
            return None
        fields = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        return hashlib.sha256(workflow_models.encode(fields).encode("ascii")).hexdigest()

    def _assistant_live_state(self):
        name = self._journal_name
        try:
            raw = _read_choice_bytes(self.paths.dir / self._journal_file, name, self.platform, 4097, previous=False)
        except SecretError as error:
            if error.kind == "missing":
                return dict(current=None, previous=None, ref=None, previous_ref=None,
                            revision=None, previous_revision=None, pending=None)
            raise
        try:
            state = json.loads(raw, object_pairs_hook=workflow_models._unique_object)
            fields = {"current", "previous", "ref", "previous_ref", "revision", "previous_revision", "pending"}
            if type(state) is not dict or state.keys() != fields:
                raise ValueError()
            records = (state,) if state["pending"] is None else (state, state["pending"])
            for record in records:
                if record is not state and (type(record) is not dict
                        or record.keys() != {"job", "ref", "previous_ref", "current", "previous"}):
                    raise ValueError()
                if record is not state and not re.fullmatch(r"[a-f0-9-]{36}", record["job"]):
                    raise ValueError()
                for field in ("ref", "previous_ref"):
                    if record[field] is not None and not re.fullmatch(r"[a-f0-9]{64}", record[field]):
                        raise ValueError()
                if record is state:
                    for field in ("revision", "previous_revision"):
                        if state[field] is not None and not re.fullmatch(r"[a-f0-9]{64}", state[field]):
                            raise ValueError()
                for slot in ("current", "previous"):
                    if name == workflow_models.LIMITS and record[slot] is not None:
                        workflow_models.pair(workflow_models.encode(record[slot]), name=name)
                        continue
                    choice = workflow_models.selection(record[slot])
                    if choice is not None and choice["connection"] not in workflow_models.ANSWERS_CHAT:
                        raise ValueError()
            return state
        except (ValueError, TypeError, RecursionError):
            raise SecretError(name, "bad_format") from None

    def _write_assistant_live_state(self, state):
        raw = (workflow_models.encode(state) + "\n").encode("ascii")
        self._atomic(self.paths.dir / self._journal_file, raw, private=False)

    def active_assistant_choice(self):
        """Expose the last audited choice, including while its replacement is pending."""
        # During a save the files may be read across an atomic rename.
        for _ in range(2):
            state = self._assistant_live_state()
            if state["current"] is None:
                return None
            ref = self._assistant_pair_ref()
            pending = state["pending"]
            revision = self._assistant_pair_revision()
            if ((ref, revision) == (state["ref"], state["revision"])
                    or (pending is not None and ref in (state["ref"], pending["ref"]))):
                return state["current"]
        return None  # An older release or an operator replaced the staged pair.

    def previous_assistant_choice(self):
        state = self._assistant_live_state()
        if (state["previous"] is not None and state["ref"] == self._assistant_pair_ref()
                and state["revision"] == self._assistant_pair_revision()
                and state["previous_ref"] == self._assistant_pair_ref(previous=True)
                and state["previous_revision"] == self._assistant_pair_revision(previous=True)):
            return state["previous"]
        return None

    def prepare_assistant_choice(self, job, pair, choice):
        """Journal the routing transition before the existing pair writer may change its file."""
        state = self._assistant_live_state()
        current = self.active_assistant_choice()
        ref = self._assistant_pair_ref()
        state.update(current=current, ref=ref, revision=self._assistant_pair_revision(),
                     pending={"job": job, "ref": self._assistant_pair_ref(pair),
                              "previous_ref": ref, "current": choice, "previous": current})
        self._write_assistant_live_state(state)

    def finish_assistant_choice(self, job, *, committed):
        """Run after durable audit and again on recovery. A replay never toggles the choice."""
        state = self._assistant_live_state()
        pending = state["pending"]
        if pending is None or pending["job"] != job:
            return
        if committed:
            if self._assistant_pair_ref() != pending["ref"]:
                raise OSError("assistant selection changed before activation")
            state = {key: pending[key] for key in ("current", "previous", "ref", "previous_ref")}
            state.update(revision=self._assistant_pair_revision(),
                         previous_revision=self._assistant_pair_revision(previous=True))
        elif self._assistant_pair_ref() == state["ref"]:
            # A failed write can restore the same bytes through a new inode.
            state["revision"] = self._assistant_pair_revision()
            if self._assistant_pair_ref(previous=True) == state["previous_ref"]:
                state["previous_revision"] = self._assistant_pair_revision(previous=True)
        state["pending"] = None
        self._write_assistant_live_state(state)

    def reconcile_assistant_choice(self, job):
        """Close an uncertain transition before acknowledging its recovery latch."""
        state = self._assistant_live_state()
        pending = state["pending"]
        if pending is None or pending["job"] != job:
            return
        current = self.active_assistant_choice()
        ref = self._assistant_pair_ref()
        if ref == pending["ref"] and self._assistant_pair_ref(previous=True) == pending["previous_ref"]:
            previous = pending["previous"]
        elif ref == state["ref"] and self._assistant_pair_ref(previous=True) == state["previous_ref"]:
            previous = state["previous"]
        else:
            previous = None
        state.update(current=current, previous=previous, ref=ref, pending=None,
                     revision=self._assistant_pair_revision(), previous_ref=self._assistant_pair_ref(previous=True),
                     previous_revision=self._assistant_pair_revision(previous=True))
        self._write_assistant_live_state(state)

    def rollback(self, name, *, actor, source="cli"):
        snapshot = Snapshot(self._revision(name, False), self._revision(name, True))
        previous = snapshot.previous
        if previous is None:
            raise SecretError(name, "missing")
        metadata = previous.metadata or {}
        if "length" in metadata:
            length = metadata["length"]
        else:
            try:
                value = previous.data.decode("utf-8").rstrip("\r\n")
                if name == "model-key.json":
                    value = json.loads(value)["key"]
                length = len(value)
            except (KeyError, ValueError, TypeError, RecursionError):
                raise SecretError(name, "bad_format") from None
        restored = _Revision(previous.data, {
            "updated_at": self._timestamp(), "updated_by": actor, "length": length,
            "source": source, "expires_at": metadata.get("expires_at"),
        })
        return self._replace(name, restored, snapshot.current, snapshot), length

    def previous_route(self) -> tuple[str, str | None, bool, str | None, str | None]:
        path = self._directory(True) / CODEX_MODEL_NAME
        return _read_codex_choice(path, self.platform, previous=True)

    def previous_selection(self) -> tuple[str, str | None, bool]:
        model, effort, custom, _, _ = self.previous_route()
        return model, effort, custom

    def previous_choice(self) -> tuple[str, str | None]:
        model, effort, _ = self.previous_selection()
        return model, effort

    def previous_model(self):
        model, _ = self.previous_choice()
        return model

    def model_updated_at(self):
        return self._manifest().get(CODEX_MODEL_NAME, {}).get("updated_at")

    def previous_info(self, name):
        path = self._directory(True) / self.path(name).name
        try:
            info = path.stat(follow_symlinks=False)
        except FileNotFoundError:
            return {"available": False, "updated_at": None, "ref": None}
        if not stat.S_ISREG(info.st_mode) or (self.platform.unix and (info.st_uid or info.st_mode & 0o077)):
            raise SecretError(name, "bad_mode")
        identity = f"{info.st_dev}:{info.st_ino}:{info.st_ctime_ns}:{info.st_mtime_ns}".encode("ascii")
        metadata = self._manifest(True).get(name, {})
        return {"available": True, "updated_at": metadata.get("updated_at"),
                "ref": hashlib.sha256(identity).hexdigest()}

    @contextmanager
    def audit_reader(self):
        fd = os.open(self.paths.audit_log, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "rb") as reader:
            info = os.fstat(reader.fileno())
            if not stat.S_ISREG(info.st_mode) or (self.platform.unix and (info.st_uid or info.st_mode & 0o077)):
                raise OSError("secrets audit unavailable")
            yield reader, info

    def history(self):
        try:
            with self.audit_reader() as (reader, info):
                offset = max(0, info.st_size - _AUDIT_LIMIT)
                reader.seek(offset)
                rows = reader.read(info.st_size - offset).split(b"\n")
        except FileNotFoundError:
            return []
        entries = []
        corrupt = False
        for line in reversed(rows[1 if offset else 0:-1]):
            entry = audit_metadata(line)
            if entry is None:
                corrupt = True
                continue
            entry.pop("event_id", None)
            entries.append(entry)
            if len(entries) == 10:
                return entries
        if offset or corrupt:
            raise OSError("secrets audit history unavailable")
        return entries

    def audit_at(self, event_id, position):
        with self.audit_reader() as (reader, info):
            dev, inode, offset = position
            if (info.st_dev, info.st_ino) != (dev, inode) or offset > info.st_size:
                raise OSError("secrets audit position unavailable")
            reader.seek(offset)
            stop = min(info.st_size, offset + _AUDIT_LIMIT)
            while reader.tell() < stop:
                size = min(_AUDIT_LINE + 1, stop - reader.tell())
                line = reader.readline(size)
                if not line.endswith(b"\n"):
                    raise OSError("secrets audit position incomplete")
                entry = audit_metadata(line[:-1])
                if entry and entry.get("event_id") == event_id:
                    return entry
            if stop < info.st_size:
                raise OSError("secrets audit search incomplete")
        return None

    @staticmethod
    def _audit_end(fd):
        offset = os.lseek(fd, 0, os.SEEK_END)
        if offset:
            os.lseek(fd, max(0, offset - _AUDIT_LINE), os.SEEK_SET)
            tail = os.read(fd, min(offset, _AUDIT_LINE))
            if not tail.endswith(b"\n"):
                separator = tail.rfind(b"\n")
                if separator < 0 and offset > len(tail):
                    raise AuditError(uncertain=True)
                offset -= len(tail) - separator - 1
                os.ftruncate(fd, offset)
                os.fsync(fd)
        return offset

    def audit(self, fd, *, action, name, actor, source, length=None, restart_result,
              error_type=None, event_id=None, outcome=None, model=None, effort=None):
        from .secret_ipc import OUTCOMES

        # GĐ1 names and current result enums are both valid. Do not persist
        # an unknown diagnostic as if it were a public outcome.
        if not isinstance(restart_result, str) or (
                restart_result not in _LEGACY_OUTCOME and restart_result not in OUTCOMES):
            raise AuditError(uncertain=False)
        result = _LEGACY_OUTCOME.get(restart_result, restart_result) if outcome is None else outcome
        if not isinstance(result, str) or result not in OUTCOMES:
            raise AuditError(uncertain=False)
        entry = {"ts": self._timestamp(), "action": action, "name": name, "actor": actor,
                 "source": source, "restart_result": restart_result, "event_id": event_id or str(uuid4()),
                 "outcome": result}
        if length is not None:
            entry["length"] = length  # Preserve legacy CLI audit; never projected to HTTP/Telegram.
        if error_type is not None:
            entry["error_type"] = error_type
        entry.update(_audit_model_field(name, model, effort))
        line = (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8")
        offset = self._audit_end(fd)
        try:
            if os.write(fd, line) != len(line):
                raise OSError()
            os.fsync(fd)
        except AuditError:
            raise
        except (OSError, KeyboardInterrupt):
            try:
                os.lseek(fd, offset, os.SEEK_SET)
                tail = os.read(fd, len(line) + 1)
                if tail and tail != line:
                    if not line.startswith(tail) or b"\n" in tail:
                        raise AuditError(uncertain=True)
                    os.ftruncate(fd, offset)
                os.fsync(fd)
            except (OSError, KeyboardInterrupt):
                raise AuditError(uncertain=True) from None
            if tail != line:
                raise AuditError(uncertain=False) from None
        if self.platform.unix:
            from .secret_notices import publish
            try:
                publish(entry)
            except (OSError, ValueError, KeyboardInterrupt):
                LOG.warning("Secret notice deferred")
        return entry

    def _timestamp(self):
        return self.now().astimezone(timezone.utc).isoformat(timespec="seconds")


def audit_metadata(line):
    from .secret_ipc import OUTCOMES, valid_id

    if len(line) > _AUDIT_LINE:
        return None
    try:
        value = json.loads(line.decode("utf-8"))
        name, actor, ts, action, source = (value[k] for k in ("name", "actor", "ts", "action", "source"))
        if not all(isinstance(item, str) for item in (name, actor, ts, action, source)):
            return None
        if (name not in RESOURCE_LABELS or not _ACTOR.fullmatch(actor) or len(ts) > 64
                or action not in ("set", "rollback", "migrate") or source not in ("ui", "cli", "migrate")):
            return None
        stamp = datetime.fromisoformat(ts)
        if stamp.tzinfo is None:
            return None
        result = value.get("outcome") or _LEGACY_OUTCOME.get(value.get("restart_result"))
        if not isinstance(result, str) or result not in OUTCOMES:
            return None
        entry = {"ts": stamp.astimezone(timezone.utc).isoformat(timespec="seconds"),
                 "action": action, "name": name, "actor": actor, "source": source, "result": result}
        entry.update(_audit_model_field(name, value.get("model"), value.get("effort")))
        if valid_id(value.get("event_id")):
            entry["event_id"] = value["event_id"]
        return entry
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, RecursionError):
        return None


def _audit_model_field(name, model, effort=None):
    if name != CODEX_MODEL_NAME or not is_model(model):
        return {}
    fields = {"model": model}
    if effort in EFFORT_VALUES:
        fields["effort"] = effort
    return fields


def sudo_actor(environ):
    actor = environ.get("SUDO_USER", "")
    return actor if _ACTOR.fullmatch(actor) else "root"


def _legacy_env(path, names):
    """Parse only selected literal assignments. None marks the last assignment as invalid."""
    selected = {var.encode("ascii"): var for var in names}
    if not selected:
        return {}
    values = {}
    try:
        with path.open("rb") as stream:
            for number, line in enumerate(stream):
                if number == 0:
                    line = line.removeprefix(b"\xef\xbb\xbf")
                var, equals, raw = line.partition(b"=")
                name = selected.get(var.strip())
                if not equals or name is None:
                    continue
                try:
                    parts = shlex.split(raw.decode("utf-8"))
                    values[name] = None if len(parts) > 1 else parts[0] if parts else ""
                except ValueError:
                    values[name] = None
    except FileNotFoundError:
        return {}
    except PermissionError:
        raise SecretError("env-file", "unreadable") from None
    except OSError:
        raise SecretError("env-file", "bad_mode") from None
    return values


def service_environment(path, environ):
    """Pick the process value first, then fill only missing non-secret settings."""
    values = {var: environ[var] for var in MODE_ENV if var in environ}
    for var, value in _legacy_env(path, (var for var in MODE_ENV if var not in values)).items():
        if value is None:
            raise SecretError(var, "bad_format")
        values[var] = value
    return values


@dataclass(frozen=True)
class MigrationItem:
    name: str
    value: SecretValue


def migration_plan(data, env_file, store, scope, *, required):
    """Return copies, cleanup suggestions and safe warnings for skipped optional sources."""
    items, cleanup, skipped = {}, [], []

    def handle(error):
        if error.name in required:
            raise error from None
        skipped.append((error.name, error.kind))

    for var, value in _legacy_env(env_file, LEGACY_ENV).items():
        name = LEGACY_ENV[var]
        try:
            # Whitespace is never part of a valid key. None marks an unparsable line (bad_format).
            value = value.strip() if isinstance(value, str) else value
            items[name] = MigrationItem(name, format_value(name, value, scope))
        except SecretError as error:
            handle(error)
        else:
            cleanup.append(var)
    for (section, key), name in LEGACY_TOML.items():
        table = data.get(section)
        if not isinstance(table, dict) or key not in table or table[key] == "":
            continue
        try:
            raw = table[key]
            if not isinstance(raw, str) or any(unicodedata.category(c) == "Cc" for c in raw):
                raise SecretError(name, "bad_format")
            path = Path(raw)
            if not path.is_absolute():
                raise SecretError(name, "bad_format")
            value = _read_secret(path, name, scope, store.platform, follow=True, legacy=True)
            prepared = format_value(name, value, scope, existing_hash=name == "admin-password")
            if not path.resolve().is_relative_to(store.paths.dir.resolve()):
                cleanup.append(str(path))
            items[name] = MigrationItem(name, prepared)
        except SecretError as error:
            handle(error)
        except (OSError, RuntimeError):
            handle(SecretError(name, "bad_mode"))
    return [items[name] for name in CATALOG if name in items], cleanup, skipped


def apply_migration(store, items, audit, *, actor, scope):
    """Do not overwrite a key already installed by a previous migration or rotation."""
    # gh-token and assistant-github-token may hold the same value (Owner decision 2026-11-27).
    to_write = [item for item in items if store.read(item.name, scope, required=False) is None]
    for item in to_write:
        snapshot = store.set(item.name, item.value, actor=actor, source="migrate")
        try:
            store.audit(audit, action="migrate", name=item.name, actor=actor,
                        source="migrate", length=item.value.length, restart_result="not_requested")
        except OSError:
            store.restore(item.name, snapshot)
            raise
