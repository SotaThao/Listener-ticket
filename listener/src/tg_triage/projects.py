"""Owner-confirmed Telegram routes. Only the running Listener writes this registry."""

import json
import logging
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from .config import valid_gh_repo
from .github_issues import GitHubError, GitHubIssues, GitHubNotSent

MODES = ("paused", "shadow", "live")
LIMIT = 32


class ProjectError(ValueError):
    """Only stable error codes cross the Admin boundary."""


def repo_name(value):
    if isinstance(value, str):
        name = value.strip().removeprefix("https://github.com/").removesuffix("/").removesuffix(".git")
        if len(name) <= 140 and valid_gh_repo(name):
            return name
    raise ProjectError("invalid_repo")


def group_ids(values):
    if (not isinstance(values, list) or not values or len(values) > 1024
            or any(type(v) is not int or not -(2**53) < v < 0 for v in values)
            or len(set(values)) != len(values)):
        raise ProjectError("invalid_groups")
    return sorted(values)


def project_chats(row):
    """Reserve both source groups and the optional dedicated Ops destination."""
    ops = row.get("ops_chat_id")
    sources = set(group_ids(row["groups"]))
    if ops is not None:
        group_ids([ops])
        if ops in sources:
            raise ProjectError("invalid_groups")
        sources.add(ops)
    return sources


def display_name(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80 or not value.isprintable():
        raise ProjectError("invalid_name")
    return value.strip()


def access_token(value):
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,512}", value):
        raise ProjectError("missing_token")
    return value


def repository_id(github):
    return repository_metadata(github)["id"]


def repository_metadata(github):
    data, _ = github._readback_get("")
    if (not isinstance(data, dict) or type(data.get("id")) is not int or data["id"] < 1
            or not isinstance(data.get("full_name"), str)
            or data["full_name"].casefold() != getattr(github, "destination", github.repo).casefold()):
        raise ProjectError("repo_mismatch")
    if data.get("has_issues") is not True or data.get("archived") or data.get("disabled"):
        raise ProjectError("issues_disabled")
    return data


class ProjectGitHub(GitHubIssues):
    """Pin writes, including comments and edits, to the approved immutable repository ID."""

    def __init__(self, repo, token, repo_id, *, opener=None):
        super().__init__(repo, token, opener=opener)
        transport = self.opener

        def checked(request, **options):
            if request.get_method() != "GET":
                try:
                    if repository_id(self) != repo_id:
                        raise ProjectError("repo_mismatch")
                except (ProjectError, GitHubError):
                    raise GitHubNotSent("Project destination could not be verified") from None
            return transport(request, **options)

        self.opener = checked


def check_repository(repo, token):
    """Never perform a test write. A read probe cannot prove a fine-grained write grant."""
    try:
        github = GitHubIssues(repo, access_token(token))
        repo_id = repository_id(github)
        issues, _ = github._readback_get("issues?per_page=1")
        if not isinstance(issues, list):
            raise ProjectError("repo_access")
        return repo_id
    except GitHubError:
        raise ProjectError("repo_access") from None


def _check_state(state):
    if (not isinstance(state, dict) or state.get("version") != 1
            or not re.fullmatch("[0-9a-f]{32}", state["revision"])
            or not isinstance(state["projects"], list) or len(state["projects"]) > LIMIT):
        raise ProjectError("invalid_state")
    taken = set(group_ids(state["legacy"])) if state["legacy"] is not None else set()
    names, ids = set(), set()
    for row in state["projects"]:
        name = repo_name(row["repo"]).casefold()
        key = row["id"]
        chats = project_chats(row)
        if row.get("ops_chat_id") is not None and not isinstance(row.get("ops_title"), str):
            raise ProjectError("invalid_state")
        if (type(key) is not int or key <= 0 or key in ids or name in names or taken.intersection(chats)
                or row["repo"] != repo_name(row["repo"]) or row["mode"] not in MODES
                or not re.fullmatch("[0-9a-f]{32}", row["generation"])
                or type(row["since"]) is not int or row["since"] < 1
                or display_name(row["name"]) != row["name"]):
            raise ProjectError("invalid_state")
        if row["token"] is not None:
            access_token(row["token"])
        labels = row["titles"]
        if not isinstance(labels, dict) or any(not isinstance(labels.get(str(c)), str) for c in row["groups"]):
            raise ProjectError("invalid_state")
        names.add(name)
        ids.add(key)
        taken.update(chats)


def _write_private(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _sync_parent(path):
    if os.name == "posix":
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


class ProjectRegistry:
    def __init__(self, config):
        self.config = config
        self.path = Path(config.db_path).parent / "project-routes.json"
        self.scope = self.path.parent / "projects" / "legacy.json"
        self.state = {"version": 1, "revision": uuid4().hex, "legacy": None, "projects": []}
        self.broken = False
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            # The independent activation marker prevents a lost registry from silently
            # restoring wildcard writes after a restart.
            self.broken = self.scope.parent.exists()
            return
        except OSError:
            self.broken = True
            return
        try:
            if (not stat.S_ISREG(info.st_mode) or info.st_size > 2**20 or
                    (os.name == "posix" and (info.st_mode & 0o077 or info.st_uid != os.getuid()))):
                raise ProjectError("invalid_state")
            state = json.loads(self.path.read_text(encoding="utf-8"))
            _check_state(state)
            self.state = state
            if state["legacy"] is not None and set(state["legacy"]) != self.recovery_groups():
                # A crash between two renames may leave an older, still valid registry.
                self.broken = True
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            self.broken = True

    def recovery_groups(self):
        try:
            return set(group_ids(json.loads(self.scope.read_text(encoding="utf-8"))))
        except (ValueError, OSError, RecursionError):
            return set()

    @property
    def legacy(self):
        tg = self.config.telegram
        if not tg.listen_all_groups:
            return set(tg.chat_ids)
        if self.state["legacy"] is not None:
            return set(self.state["legacy"])
        # A switch to wildcard in listener.toml must not capture an existing project.
        return set() if self.broken or self.state["projects"] else None

    def persist(self, *, legacy=None, project=None):
        if self.broken:
            raise ProjectError("invalid_state")
        state = dict(self.state, revision=uuid4().hex)
        if legacy is not None:
            state["legacy"] = group_ids(legacy)
        if project is not None:
            state["projects"] = [p for p in state["projects"] if p["id"] != project["id"]] + [project]
        _check_state(state)
        data = json.dumps(state, ensure_ascii=False).encode()
        if len(data) > 2**20:
            raise ProjectError("limit")
        update_scope = legacy is not None or not self.scope.exists()
        if update_scope:
            # Narrow recovery *before* the authoritative swap. After a crash a
            # missing registry must never send a transferred group back to the old repo.
            self.scope.parent.mkdir(mode=0o700, exist_ok=True)
            _write_private(self.scope, json.dumps(state["legacy"] or list(self.config.telegram.chat_ids)).encode())
        try:
            if update_scope:
                _sync_parent(self.scope)
            _write_private(self.path, data)
        except OSError:
            if update_scope and self.state["legacy"] is not None:
                _write_private(self.scope, json.dumps(self.state["legacy"]).encode())
            raise
        self.state = state
        try:
            _sync_parent(self.path)
        except OSError:
            # The rename already committed. Keep this process on the published route.
            logging.getLogger(__name__).error("Could not sync project registry directory")

    def find(self, key):
        if key is None:
            return None
        if type(key) is int:
            for row in self.state["projects"]:
                if row["id"] == key:
                    return row
        raise ProjectError("stale")

    def resolve(self, args):
        repo = repo_name(args.get("repo"))
        old = self.find(args.get("id"))
        if old and old["repo"].casefold() != repo.casefold():
            raise ProjectError("repo_mismatch")
        from .main_project import destination
        if (repo.casefold() in (self.config.gh_repo.casefold(), destination(self.config).casefold()) or
                any(p is not old and p["repo"].casefold() == repo.casefold() for p in self.state["projects"])):
            raise ProjectError("repo_taken")
        kind = args.get("credential")
        if kind == "custom":
            token = access_token(args.get("token"))
        elif kind == "saved" and old and old["token"]:
            token = old["token"]
        elif kind == "default":
            token = None
        else:
            raise ProjectError("missing_token")
        return repo, token, old

    def project(self, args, groups, history, repo_id, transferable):
        repo, token, old = self.resolve(args)
        if self.legacy is None:
            raise ProjectError("freeze_first")
        if old and old["id"] != repo_id:
            raise ProjectError("repo_mismatch")
        main = getattr(self.config, "main_project", None)
        if main and main["choice"]["id"] == repo_id:
            raise ProjectError("repo_taken")
        if not old and any(p["id"] == repo_id for p in self.state["projects"]):
            raise ProjectError("repo_taken")
        if not old and len(self.state["projects"]) >= LIMIT:
            raise ProjectError("limit")
        mode = args.get("mode")
        ids = group_ids(args.get("groups"))
        existing = set(old["groups"]) if old else set()
        added = set(ids) - existing
        previous_ops = old.get("ops_chat_id") if old else None
        ops = args.get("ops_chat_id", previous_ops)
        requested = project_chats(dict(groups=ids, ops_chat_id=ops))
        owned = project_chats(old) if old else set()
        if not existing.issubset(ids) or not (requested - owned).issubset(groups):
            raise ProjectError("invalid_groups")
        if old and (previous_ops in ids or (old["mode"] == "live" and ops != previous_ops)):
            raise ProjectError("group_taken")
        moved = requested & self.legacy
        confirmed = args.get("confirmed_transfer_ids", [])
        if moved and (old or not moved <= transferable or moved == self.legacy):
            raise ProjectError("group_taken")
        if confirmed != []:
            confirmed = group_ids(confirmed)
        if sorted(moved) != confirmed:
            raise ProjectError("confirm_transfer")
        reserved = (history - moved - owned) | {self.config.telegram.ops_chat_id}
        for p in self.state["projects"]:
            if p is not old:
                reserved.update(project_chats(p))
        if reserved.intersection(requested):
            raise ProjectError("group_taken")
        if mode not in MODES:
            raise ProjectError("bad_request")
        if mode == "live":
            if self.config.mode != "live" or args.get("confirm_live") is not True:
                raise ProjectError("live_disabled")
            if old and (added or old["mode"] == "paused"):
                raise ProjectError("shadow_first")
        same_mode = old and old["mode"] == mode and not added
        titles = {str(c): groups.get(c) or old["titles"][str(c)] for c in ids}
        ops_title = (groups.get(ops) or old["ops_title"]) if ops is not None else ""
        # New activation gets a fresh store. A shadow decision or a paused backlog can
        # never be consumed by a live worker, even after a crash and restart.
        return dict(id=repo_id, repo=repo, token=token, name=display_name(args.get("name")),
                    groups=ids, titles=titles, mode=mode, ops_chat_id=ops, ops_title=ops_title,
                    since=old["since"] if same_mode else int(time.time()) + 1,
                    generation=old["generation"] if same_mode else uuid4().hex)
