"""Read the last completed code-sync run without contacting the sync service."""

import errno
import json
import os
import re
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .code_tools import ALLOWED_REFS, GITHUB_REPOS, TARGETS


DEFAULT_STATUS = "/var/lib/tg-triage-code-sync/status.json"
MAX_STATUS_BYTES = 4096
SYNC_CODES = frozenset({"ok", "auth", "timeout", "invalid_repo", "fetch_failed"})
_REPO_REFS = {
    github: frozenset(ALLOWED_REFS[target] for target in TARGETS if GITHUB_REPOS[target] == github)
    for github in set(GITHUB_REPOS.values())
}
_SHA = re.compile(r"[0-9a-f]{40}")
_UTC_ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                      r"(?:\.[0-9]{1,6})?(?:Z|\+00:00)")


@dataclass(frozen=True)
class RepoSync:
    github: str
    code: str
    refs: dict[str, str]


@dataclass(frozen=True)
class SyncStatus:
    started_at: datetime
    finished_at: datetime
    repos: dict[str, RepoSync]


class SyncStatusError(Exception):
    def __init__(self, code):
        self.code = code if code in {"missing", "unreadable", "invalid"} else "invalid"
        super().__init__(self.code)


def _unique_members(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError()
        result[key] = value
    return result


def _reject_constant(_):
    raise ValueError()


def is_sha(value):
    return type(value) is str and _SHA.fullmatch(value) is not None


def _timestamp(value):
    if type(value) is not str or _UTC_ISO.fullmatch(value) is None:
        raise ValueError()
    return datetime.fromisoformat(value)


def _validate_status(value):
    if (type(value) is not dict or value.keys() != {"v", "started_at", "finished_at", "repos"}
            or type(value["v"]) is not int or value["v"] != 1):
        raise ValueError()
    started_at, finished_at = _timestamp(value["started_at"]), _timestamp(value["finished_at"])
    repos = value["repos"]
    if finished_at < started_at or type(repos) is not dict or not repos:
        raise ValueError()
    results = {}
    for github, repo in repos.items():
        if github not in _REPO_REFS or type(repo) is not dict:
            raise ValueError()
        code = repo.get("code")
        if type(code) is not str or code not in SYNC_CODES:
            raise ValueError()
        if code == "ok":
            refs = repo.get("refs")
            if (repo.keys() != {"code", "refs"} or type(refs) is not dict
                    or refs.keys() != _REPO_REFS[github] or not all(map(is_sha, refs.values()))):
                raise ValueError()
        else:
            if repo.keys() != {"code"}:
                raise ValueError()
            refs = {}
        results[github] = RepoSync(github, code, dict(refs))
    return SyncStatus(started_at, finished_at, results)


def _require_regular(info):
    reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    if not stat.S_ISREG(info.st_mode) or reparse or info.st_size > MAX_STATUS_BYTES:
        raise SyncStatusError("invalid")


def read_sync_status(path=DEFAULT_STATUS) -> SyncStatus:
    """Read one bounded snapshot. Timestamps are timezone-aware UTC datetimes."""
    try:
        path = Path(path)
        _require_regular(path.lstat())
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        flags |= getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            _require_regular(os.fstat(stream.fileno()))
            raw = stream.read(MAX_STATUS_BYTES + 1)
    except FileNotFoundError:
        raise SyncStatusError("missing") from None
    except OSError as error:
        raise SyncStatusError("invalid" if error.errno == errno.ELOOP else "unreadable") from None
    except (ValueError, TypeError):
        raise SyncStatusError("unreadable") from None
    if len(raw) > MAX_STATUS_BYTES:
        raise SyncStatusError("invalid")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_members,
                           parse_constant=_reject_constant)
        return _validate_status(value)
    except (ValueError, RecursionError):
        raise SyncStatusError("invalid") from None
