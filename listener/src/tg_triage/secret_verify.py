"""Read-only probes. Only a dropped-privilege child probes for the root helper."""

from contextlib import closing
from dataclasses import dataclass
import http.client
import json
import math
import os
import signal
import subprocess
import sys
import time
from types import SimpleNamespace
from typing import Literal
from urllib.parse import urlsplit

from . import workflow_models
from .config import ConfigError, valid_gh_repo
from .github_projects import BoardRef, GitHubProjects, ProjectsError
from .secret_ipc import WRITE_NAMES, decode_object, harden_process
from .secrets_store import GITHUB_TOKENS

_TIMEOUT = 10
_PIPE_LIMIT = 16 * 1024
PROBE_ACCOUNT = "tg-triage-probe"
VERDICTS = frozenset(("verified", "format_only", "write_unconfirmed"))
WRITE_UNCONFIRMED = "authenticated and issues readable; Issues write unconfirmed"



@dataclass(frozen=True)
class ProjectsCapability:
    read: bool
    write: Literal["write_unconfirmed", "scope_missing"]
    reason_code: str


def _github_scope_header(value):
    headers = {"Authorization": f"Bearer {value}", "User-Agent": "tg-triage",
               "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    with closing(http.client.HTTPSConnection("api.github.com", timeout=_TIMEOUT)) as connection:
        connection.request("GET", "/user", headers=headers)
        with connection.getresponse() as response:
            if response.status != 200:
                return None
            return response.getheader("X-OAuth-Scopes")


class ProjectsCapabilityProbe:
    """Run explicitly outside startup/triage. Rebuild after credential rotation."""

    def __init__(self, token, *, projects_factory=GitHubProjects, scopes_probe=_github_scope_header):
        self._token = token
        self._projects_factory = projects_factory
        self._scopes_probe = scopes_probe
        self._cached = {}

    def verify(self, board, *, resolution=None) -> ProjectsCapability:
        ref = BoardRef(board.owner_type, board.owner, board.number, board.field, board.todo, board.define)
        now = time.monotonic()
        cached = self._cached.get(ref)
        if cached is not None and now >= cached[0]:
            cached = None
        if cached is not None and resolution is None:
            return cached[1]
        if resolution is None:
            try:
                resolution = self._projects_factory(self._token, timeout=_TIMEOUT).resolve_board(ref)
            except ProjectsError as error:
                resolution = error

        if isinstance(resolution, ProjectsError):
            write = cached[1].write if cached is not None else "write_unconfirmed"
            capability = ProjectsCapability(False, write, resolution.code)
        elif cached is not None and cached[1].read:
            return cached[1]
        else:
            try:
                header = self._scopes_probe(self._token)
            except (OSError, ValueError, http.client.HTTPException):
                header = None
            scopes = (header or "").replace(",", " ").split()
            classic_scopes = isinstance(header, str) and (bool(scopes) or not self._token.startswith("github_pat_"))
            write = "scope_missing" if classic_scopes and "project" not in scopes else "write_unconfirmed"
            capability = ProjectsCapability(True, write, "read_verified")
        if ref not in self._cached and len(self._cached) >= 8:
            self._cached.pop(next(iter(self._cached)))
        self._cached[ref] = (now + (600 if capability.read else 60), capability)
        return capability


def github_verify(name, value, config):
    repos = ((config.gh_repo,) if name == "gh-token"
             else config.assistant.github_repos or (config.gh_repo,))
    if not all(valid_gh_repo(repo) for repo in repos):
        raise ConfigError("GH_REPO: expected owner/repo")
    headers = {"Authorization": f"Bearer {value}", "User-Agent": "tg-triage",
               "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}

    def get(path, *, metadata=False):
        with closing(http.client.HTTPSConnection("api.github.com", timeout=_TIMEOUT)) as connection:
            connection.request("GET", path, headers=headers)
            with connection.getresponse() as response:
                if response.status != 200:
                    raise ValueError()
                scope_header = response.getheader("X-OAuth-Scopes")
                scopes = set((scope_header or "").replace(",", " ").split())
                if not metadata:
                    return scopes, scope_header is not None
                raw = response.read(256 * 1024 + 1)
                if len(raw) > 256 * 1024:
                    raise ValueError()
                return json.loads(raw)

    scopes, scope_header_present = get("/user")
    for repo in repos:
        get(f"/repos/{repo}/issues?per_page=1")
    if name == "gh-token":
        metadata = get(f"/repos/{repos[0]}", metadata=True)
        permissions = metadata.get("permissions", {})
        is_open = metadata.get("has_issues") is True and not (metadata.get("archived") or metadata.get("disabled"))
        if not is_open:
            raise ValueError()
        has_scope = "repo" in scopes or ("public_repo" in scopes and metadata.get("private") is False)
        if not (has_scope and permissions.get("push") is True):
            # No classic scopes can be attested for a fine-grained token. Reading
            # is proof only of reading. Preserve a hard failure for known bad classic scopes.
            if scopes or (scope_header_present and not value.startswith("github_pat_")):
                raise ConfigError(f"gh-token: {WRITE_UNCONFIRMED}")
            return "write_unconfirmed"
    return "verified"


def _router_in_use(config):
    """Only the Code Repro router transport still calls the router (classification moved to App Server).

    The unprivileged probe child has a reduced config without `code_repro`; it is only started for a
    router key that `isolated_verify` already decided to verify."""
    repro = getattr(config, "code_repro", None)
    return repro is None or repro.transport == "router"


def verify_value(name, value, config, *, github=github_verify, legacy_cloud=False):
    try:
        if name in GITHUB_TOKENS:
            return github(name, value, config)
        probe_message = [{"role": "user", "content": "OK?"}]
        if name == "model-key.json":
            model = config.model
            if model.provider == "ollama" or not (model.cloud_consent or legacy_cloud):
                return "format_only"
            from agentfleet_common.ai_transport import request_json

            body = {"model": model.name, "messages": probe_message, "stream": False}
            headers = {"Content-Type": "application/json"}
            if model.provider == "anthropic":
                path = "/v1/messages"
                headers.update({"x-api-key": value, "anthropic-version": "2023-06-01"})
                body["max_tokens"] = 8
            else:
                path = "/chat/completions"
                headers["Authorization"] = f"Bearer {value}"
                body["max_completion_tokens" if model.provider == "openai" else "max_tokens"] = 16
            request_json(model.base_url.rstrip("/") + path, body, headers, _TIMEOUT, model.provider)
            return "verified"
        if name == "router-key":
            if not _router_in_use(config):
                return "format_only"
            endpoint = urlsplit(config.assistant.router_base_url)
            if (endpoint.scheme not in ("http", "https") or endpoint.hostname not in ("127.0.0.1", "::1", "localhost")
                    or endpoint.username is not None or endpoint.password is not None
                    or endpoint.query or endpoint.fragment):
                raise ValueError()
            connect = http.client.HTTPSConnection if endpoint.scheme == "https" else http.client.HTTPConnection
            port = endpoint.port or (443 if endpoint.scheme == "https" else 80)
            path = endpoint.path.rstrip("/") + "/chat/completions"
            body = json.dumps({"model": config.assistant.models[0], "messages": probe_message,
                               "stream": False, "max_tokens": 8}).encode("utf-8")
            with closing(connect(endpoint.hostname, port, timeout=_TIMEOUT)) as connection:
                connection.request("POST", path, body, {
                    "Authorization": f"Bearer {value}", "Content-Type": "application/json",
                })
                with connection.getresponse() as response:
                    if response.status != 200:
                        raise ValueError()
            return "verified"
    except ConfigError:
        raise
    except (OSError, ValueError, http.client.HTTPException, AttributeError, TypeError, RecursionError):
        raise ConfigError(f"{name}: verify_failed") from None
    return "format_only"


def _payload(name, value, config):
    if name in GITHUB_TOKENS:
        settings = {"gh_repo": config.gh_repo, "github_repos": config.assistant.github_repos}
    elif name == "model-key.json":
        model = config.model
        settings = {"provider": model.provider, "base_url": model.base_url, "name": model.name,
                    "cloud_consent": model.cloud_consent}
    else:
        settings = {"url": config.assistant.router_base_url, "model": config.assistant.models[0]}
    return {"name": name, "value": value, "settings": settings}


def isolated_verify(name, value, config, *, invoke=None):
    if name not in GITHUB_TOKENS and name not in ("model-key.json", "router-key"):
        return "format_only"
    if name == "model-key.json" and (config.model.provider == "ollama" or not config.model.cloud_consent):
        return "format_only"
    if name == "router-key" and not _router_in_use(config):
        return "format_only"
    try:
        verdict = _invoke(_payload(name, value, config), _TIMEOUT, invoke)
        if verdict in VERDICTS:
            return verdict
    except (ImportError, OSError, KeyError, ValueError, subprocess.SubprocessError):
        pass
    raise ConfigError(f"{name}: verify_failed") from None


def _invoke(payload, timeout, invoke):
    import grp
    import pwd

    user = pwd.getpwnam(PROBE_ACCOUNT)
    group = grp.getgrnam(PROBE_ACCOUNT)
    if user.pw_uid == 0 or user.pw_gid != group.gr_gid or group.gr_gid == 0:
        raise ValueError()
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(raw) > _PIPE_LIMIT:
        raise ValueError()
    launch = subprocess.run if invoke is None else invoke
    result = launch(
        [sys.executable, "-I", "-m", "tg_triage", "secretd-probe"],
        input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=timeout, close_fds=True, cwd="/", env={"LANG": "C.UTF-8"},
        user=user.pw_uid, group=group.gr_gid, extra_groups=(), umask=0o077,
    )
    if hasattr(signal, "SIGALRM") and result.returncode == -signal.SIGALRM:
        raise TimeoutError()
    if result.returncode != 0 or len(result.stdout) > 64:
        return None
    return result.stdout.decode("ascii")


def isolated_workflow_verify(connection, value, settings, *, invoke=None):
    """Give the probe account just one credential and its synthetic probe settings."""
    try:
        verdict = _invoke({"connection": connection, "value": value, "settings": settings},
                          settings["timeout"] + 5, invoke)
    except (TimeoutError, subprocess.TimeoutExpired):
        return "timeout"
    except (ImportError, OSError, KeyError, ValueError, subprocess.SubprocessError):
        return "connection_unavailable"
    if verdict == "verified":
        return None
    return verdict if verdict in workflow_models.PROBE_FAILURES else "connection_unavailable"


def _workflow_probe(body):
    connection, key, settings = (body[field] for field in ("connection", "value", "settings"))
    if body.keys() != {"connection", "value", "settings"} or connection not in ("router", "deepseek"):
        raise ValueError()
    fields = {"url", "model", "contracts", "timeout"}
    if connection == "deepseek":
        fields.add("max_output")
    if settings.keys() != fields or not isinstance(key, str) or not isinstance(settings["url"], str):
        raise ValueError()
    contracts, timeout = settings["contracts"], settings["timeout"]
    workflow_models.model_id(connection, settings["model"])
    if (type(timeout) not in (int, float) or not 0 < timeout <= 135 or type(contracts) is not list
            or tuple(contracts) not in workflow_models.PROBE_CONTRACTS
            or (connection == "deepseek" and ("repro" in contracts or type(settings["max_output"]) is not int))):
        raise ValueError()
    # The probe account has its own deadline even when the parent cannot signal it.
    signal.alarm(math.ceil(timeout) + 1)
    try:
        from .workflow_model_smoke import provider_check

        verdict = provider_check(connection, key, settings)
        if verdict is None or verdict in workflow_models.PROBE_FAILURES:
            return verdict or "verified"
        raise ValueError()
    finally:
        signal.alarm(0)


def probe_main(input_stream, output_stream):
    try:
        import pwd
        import grp

        uid = pwd.getpwnam(PROBE_ACCOUNT).pw_uid
        gid = grp.getgrnam(PROBE_ACCOUNT).gr_gid
        if uid == 0 or gid == 0 or os.geteuid() != uid or os.getegid() != gid or os.getgroups():
            return 2
        harden_process()
        raw = input_stream.read(_PIPE_LIMIT + 1)
        if len(raw) > _PIPE_LIMIT:
            return 2
        body = decode_object(raw)
        if "connection" in body:
            output_stream.write(_workflow_probe(body))
            return 0
        name = body["name"]
        if name not in WRITE_NAMES or not isinstance(body["value"], str):
            return 2
        data = body["settings"]
        if name in GITHUB_TOKENS:
            config = SimpleNamespace(gh_repo=data["gh_repo"],
                                     assistant=SimpleNamespace(github_repos=tuple(data["github_repos"])))
        elif name == "model-key.json":
            config = SimpleNamespace(model=SimpleNamespace(**data))
        elif name == "router-key":
            config = SimpleNamespace(assistant=SimpleNamespace(router_base_url=data["url"], models=(data["model"],)))
        else:
            return 2
        verdict = verify_value(name, body["value"], config)
        if verdict not in VERDICTS:
            return 2
        output_stream.write(verdict)
        return 0
    except Exception:
        # Deliberately no traceback, response body, fd data or exception text.
        return 2
