"""Run one scheduled fetch of the allowed refs and publish its status."""

import contextlib
import json
import os
import shlex
import signal
import stat
import sys
import tempfile
import threading
import time
import tomllib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .code_sync_status import DEFAULT_STATUS, MAX_STATUS_BYTES, _validate_status, is_sha
from .code_tools import (
    ALLOWED_REFS, GITHUB_REPOS, TARGETS, GitTarget, ToolError, base_git_args,
    hardened_env, run_git,
)


_CONFIG_DIR = Path("/etc/tg-triage-code-sync")
_REPOS_FILE = _CONFIG_DIR / "repos.toml"
_CREDENTIALS_FILE = _CONFIG_DIR / "git-credentials"
_GIT = Path("/usr/bin/git")
_DEADLINE_S = 240
_FETCH_FLAGS = (
    "--atomic", "--refmap=", "--no-tags", "--no-prune", "--no-prune-tags",
    "--no-write-fetch-head", "--no-recurse-submodules", "--no-auto-maintenance",
    "--no-write-commit-graph",
)


@dataclass(frozen=True)
class _Repo:
    targets: tuple[GitTarget, ...]
    url: str
    refspecs: tuple[str, ...]

    @property
    def github(self):
        return self.targets[0].github

    @property
    def path(self):
        return self.targets[0].path


def _refspec(ref):
    return f"+refs/heads/{ref.rsplit('/', 1)[1]}:{ref}"


def load_repos(stream):
    """Read a TOML allowlist from a binary stream. No request can select a URL or ref."""
    try:
        data = tomllib.load(stream)
    except ValueError:
        raise ValueError("Invalid sync allowlist") from None
    repos = data.get("repos")
    githubs = tuple(dict.fromkeys(GITHUB_REPOS[target] for target in TARGETS))
    if data.keys() != {"repos"} or type(repos) is not dict or not repos or repos.keys() - set(githubs):
        raise ValueError("Invalid sync allowlist")
    result, paths = [], set()
    for github in githubs:
        if github not in repos:
            continue
        entry = repos[github]
        if type(entry) is not dict or entry.keys() != {"path", "url", "refspecs"}:
            raise ValueError("Invalid sync allowlist")
        raw_path, url, refspecs = (entry[key] for key in ("path", "url", "refspecs"))
        if type(raw_path) is not str or any(ord(char) < 32 or ord(char) == 127 for char in raw_path):
            raise ValueError("Invalid sync clone path")
        path = Path(raw_path)
        if not path.is_absolute() or path == Path(path.anchor) or ".." in path.parts or path in paths:
            raise ValueError("Invalid sync clone path")
        if url != f"https://github.com/{github}.git":
            raise ValueError("Invalid sync fetch URL")
        targets = tuple(GitTarget(target, path, github, ALLOWED_REFS[target])
                        for target in TARGETS if GITHUB_REPOS[target] == github)
        expected = tuple(_refspec(target.ref) for target in targets)
        if (type(refspecs) is not list or len(refspecs) != len(expected)
                or any(type(ref) is not str for ref in refspecs) or set(refspecs) != set(expected)):
            raise ValueError("Invalid sync refspecs")
        paths.add(path)
        result.append(_Repo(targets, url, expected))
    return tuple(result)


def _checked_node(path, owner, is_kind, *, optional=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise
    if (not is_kind(info.st_mode) or info.st_uid != owner or info.st_mode & 0o022
            or path.resolve(strict=True) != path):
        raise ValueError("Unsafe sync filesystem node")
    return info


def _system_repos(uid, config_gid):
    for directory in (_CONFIG_DIR, *_CONFIG_DIR.parents):
        _checked_node(directory, 0, stat.S_ISDIR)
    # Do not follow symlinks or block opening a special file.
    with os.fdopen(os.open(_REPOS_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_gid != config_gid
                or stat.S_IMODE(info.st_mode) != 0o640):
            raise ValueError("Unsafe sync allowlist")
        repos = load_repos(stream)
    # Git reads the provisioned credentials from a read-only config mount.
    info = _checked_node(_CREDENTIALS_FILE, uid, stat.S_ISREG)
    if stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError("Unsafe sync credentials file")
    return repos


def _fetch_args(base, repo, credentials, *, protocol="https"):
    executable = shlex.quote(base[0])
    store_path = shlex.quote(os.fspath(credentials))
    # Git invokes the helper again after authentication. Handle only reads
    # so the credential store never attempts to lock the read-only file.
    helper = f'!f() {{ if [ "$1" = get ]; then exec {executable} credential-store --file={store_path} get; fi; }}; f'
    return [
        *base, "-c", "gc.auto=0", "-c", "maintenance.auto=false",
        # Retain small fetches as packs. Creating new loose-object directories
        # can trigger setgid changes under core.sharedRepository.
        "-c", "fetch.unpackLimit=1",
        "-c", "protocol.allow=never", "-c", f"protocol.{protocol}.allow=always",
        "-c", "http.sslVerify=true", "-c", "http.followRedirects=false",
        "-c", "credential.useHttpPath=true", "-c", "credential.helper=",
        "-c", f"credential.helper={helper}",
        "fetch", *_FETCH_FLAGS, "--", repo.url, *repo.refspecs,
    ]


class _InvalidRepo(Exception):
    pass


def _clone_layout(repo):
    """Reject redirects of the Git directory, objects, target refs or their reflogs."""
    path, uid = repo.path, os.geteuid()
    git_dir = path / ".git"
    try:
        for directory in (path, git_dir, git_dir / "objects", git_dir / "refs", git_dir / "logs"):
            _checked_node(directory, uid, stat.S_ISDIR)
        config = _checked_node(git_dir / "config", uid, stat.S_ISREG)
        _checked_node(git_dir / "HEAD", uid, stat.S_ISREG)
        _checked_node(git_dir / "packed-refs", uid, stat.S_ISREG, optional=True)
        for relative in ("objects/info", "objects/pack"):
            _checked_node(git_dir / relative, uid, stat.S_ISDIR, optional=True)
        for relative in ("commondir", "shallow", "objects/info/alternates", "objects/info/http-alternates"):
            if os.path.lexists(git_dir / relative):
                raise _InvalidRepo()
        for prefix in (git_dir, git_dir / "logs"):
            for relative in ("refs", "refs/remotes", "refs/remotes/origin"):
                _checked_node(prefix / relative, uid, stat.S_ISDIR, optional=True)
            for target in repo.targets:
                entry = prefix / target.ref
                node = _checked_node(entry, uid, stat.S_ISREG, optional=True)
                if node is None:
                    continue
                if prefix == git_dir:
                    # A symbolic remote ref must not redirect Git's update to a local branch.
                    with entry.open("rb") as stream:
                        if not is_sha(stream.read(42).removesuffix(b"\n").decode("ascii")):
                            raise _InvalidRepo()
                elif node.st_nlink != 1:  # Git appends to reflogs in place.
                    raise _InvalidRepo()
        return config.st_dev, config.st_ino, config.st_mtime_ns, config.st_ctime_ns, config.st_size
    except (OSError, ValueError, RuntimeError):
        raise _InvalidRepo() from None


def _check_git_config(output):
    if output.returncode or (output.stdout and not output.stdout.endswith(b"\0")):
        raise _InvalidRepo()
    for key in output.stdout.lower().split(b"\0"):
        if (key.startswith((b"include.", b"includeif.", b"url.", b"http.", b"protocol.", b"extensions."))
                or key in {b"core.worktree", b"core.askpass", b"fetch.bundleuri", b"fetch.bundlecreationtoken"}
                or (key.startswith(b"credential.") and key != b"credential.helper")):
            raise _InvalidRepo()
        if key.startswith(b"remote."):
            name, _, option = key[7:].rpartition(b".")
            if b":" in name or option in {b"proxy", b"proxyauthmethod", b"vcs", b"uploadpack",
                                          b"promisor", b"partialclonefilter", b"serveroption"}:
                raise _InvalidRepo()


def _remove_stale_ref_locks(git_dir, *, deadline, cancel):
    """Clean only old, ordinary lock files directly under the origin ref dir."""
    origin = git_dir / "refs/remotes/origin"
    try:
        dir_fd = os.open(origin, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return
    try:
        uid = os.geteuid()
        directory = os.fstat(dir_fd)
        if directory.st_uid != uid or directory.st_mode & 0o022:
            raise _InvalidRepo()
        cutoff = time.time_ns() - _DEADLINE_S * 1_000_000_000
        with os.scandir(dir_fd) as entries:
            for entry in entries:
                if cancel.is_set():
                    raise ToolError("cancelled")
                if time.monotonic() >= deadline:
                    raise ToolError("timeout")
                if not entry.name.endswith(".lock"):
                    continue
                try:
                    node = os.stat(entry.name, dir_fd=dir_fd, follow_symlinks=False)
                    if (stat.S_ISREG(node.st_mode) and node.st_uid == uid and node.st_nlink == 1
                            and not node.st_mode & 0o022 and node.st_mtime_ns < cutoff):
                        os.unlink(entry.name, dir_fd=dir_fd)
                        print("code-sync: stale_ref_lock_removed", file=sys.stderr)
                except FileNotFoundError:
                    continue
    finally:
        os.close(dir_fd)


class _GitSync:
    def __init__(self, repos, *, home, credentials, git=_GIT, protocol="https"):
        # The production entry point passes only the system allowlist and HTTPS.
        # An in-process fixture can inject a local repo and the file transport.
        self.repos = repos
        self.home = home
        self.credentials = credentials
        self.git = git
        self.protocol = protocol
        self.env = hardened_env(home=home)

    def _sync_repo(self, repo, deadline, cancel):
        def git_run(argv, stdout_cap):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ToolError("timeout")
            return run_git(argv, cwd=self.home, env=self.env, timeout_s=remaining,
                           stdout_cap=stdout_cap, cancel=cancel)

        try:
            if time.monotonic() >= deadline:
                return {"code": "timeout"}
            stamp = _clone_layout(repo)
            git_dir = repo.path / ".git"
            base = base_git_args(self.git, repo.path)
            try:
                keys = git_run([*base, "config", "--file", str(git_dir / "config"),
                                "--no-includes", "--null", "--name-only", "--list"], 16 * 1024)
            except ToolError as error:
                if error.code in {"timeout", "cancelled"}:
                    raise
                raise _InvalidRepo() from None
            _check_git_config(keys)
            if _clone_layout(repo) != stamp:
                raise _InvalidRepo()
            try:
                _remove_stale_ref_locks(git_dir, deadline=deadline, cancel=cancel)
            except OSError:
                raise _InvalidRepo() from None
            base += [f"--git-dir={git_dir}", "-c", "core.bare=true"]
            fetched = git_run(_fetch_args(base, repo, self.credentials, protocol=self.protocol), 4096)
            if fetched.returncode:
                return {"code": "auth" if fetched.stderr_code == "auth" else "fetch_failed"}
            if _clone_layout(repo) != stamp:
                raise _InvalidRepo()
            refs = {}
            for target in repo.targets:
                resolved = git_run([*base, "rev-parse", "--verify", "--end-of-options",
                                    target.ref], 64)
                sha = resolved.stdout.removesuffix(b"\n").decode("ascii", errors="replace")
                if resolved.returncode or not is_sha(sha):
                    return {"code": "fetch_failed"}
                kind = git_run([*base, "cat-file", "-t", sha], 16)
                if kind.returncode or kind.stdout != b"commit\n":
                    return {"code": "fetch_failed"}
                refs[target.ref] = sha
            return {"code": "ok", "refs": refs}
        except _InvalidRepo:
            return {"code": "invalid_repo"}
        except ToolError as error:
            return {"code": "timeout" if error.code == "timeout" else "fetch_failed"}

    def __call__(self, deadline, cancel):
        return {repo.github: self._sync_repo(repo, deadline, cancel) for repo in self.repos}


class _InvalidConfig(Exception):
    pass


class _AlreadyRunning(Exception):
    pass


@contextlib.contextmanager
def _instance_lock(directory):
    import fcntl

    try:
        if directory.resolve(strict=True) != directory:
            raise _InvalidConfig()
        dir_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except (OSError, RuntimeError, ValueError):
        raise _InvalidConfig() from None
    try:
        info = os.fstat(dir_fd)
        if (info.st_uid != os.geteuid() or info.st_gid != os.getegid()
                or stat.S_IMODE(info.st_mode) != 0o750):
            raise _InvalidConfig()
        try:
            lock_fd = os.open("sync.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK,
                              0o600, dir_fd=dir_fd)
        except OSError:
            raise _InvalidConfig() from None
        try:
            info = os.fstat(lock_fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
                raise _InvalidConfig()
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise _AlreadyRunning() from None
            yield
        finally:
            os.close(lock_fd)  # Leave the lock inode in place for the next run.
    finally:
        os.close(dir_fd)


def _fsync_directory(path):
    dir_fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def _write_status(path, payload):
    _validate_status(payload)
    data = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"
    if len(data) > MAX_STATUS_BYTES:
        raise ValueError("Invalid sync status size")
    fd, name = tempfile.mkstemp(prefix=".status-", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            if hasattr(os, "fchmod"):
                os.fchmod(stream.fileno(), 0o640)
            else:
                os.chmod(temporary, 0o640)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def _run_once(sync, path, cancel):
    started_at = datetime.now(timezone.utc)
    repos = sync(time.monotonic() + _DEADLINE_S, cancel)
    if cancel.is_set():
        return 1
    finished_at = max(started_at, datetime.now(timezone.utc))

    def utc_iso(timestamp):
        return timestamp.isoformat().replace("+00:00", "Z")

    _write_status(path, {"v": 1, "started_at": utc_iso(started_at),
                         "finished_at": utc_iso(finished_at), "repos": repos})
    return 0


def _configuration():
    if sys.platform != "linux":
        raise _InvalidConfig()
    import grp
    import pwd

    uid = pwd.getpwnam("startechai").pw_uid
    group_gid = grp.getgrnam("tglistener").gr_gid
    config_gid = grp.getgrnam("startechai").gr_gid
    if not uid or uid != os.geteuid() or group_gid != os.getegid() or not _GIT.is_file():
        raise _InvalidConfig()
    return _system_repos(uid, config_gid)


def main():
    try:
        repos = _configuration()
    except (KeyError, OSError, RuntimeError, ValueError, _InvalidConfig):
        print("code-sync: invalid_config", file=sys.stderr)
        return 2

    path = Path(DEFAULT_STATUS)
    cancel = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: cancel.set())
    try:
        with _instance_lock(path.parent):
            with tempfile.TemporaryDirectory(prefix="git-home-", dir=path.parent) as home:
                sync = _GitSync(repos, home=Path(home), credentials=_CREDENTIALS_FILE)
                return _run_once(sync, path, cancel)
    except _AlreadyRunning:
        print("code-sync: already_running", file=sys.stderr)
    except _InvalidConfig:
        print("code-sync: invalid_config", file=sys.stderr)
        return 2
    except (OSError, ToolError, ValueError):
        print("code-sync: status_unavailable", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
