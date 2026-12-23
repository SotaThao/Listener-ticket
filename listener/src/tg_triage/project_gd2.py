"""Bind the ordinary GĐ2 worker to one live project's own Git revision.

The operator supplies a trusted Git clone and may include external QA results.
Neither the model nor a Telegram message can choose a worktree or execute its code.
"""

from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
import stat
import tempfile
import threading
import time
from types import SimpleNamespace
from urllib.parse import quote

from . import gd2_toolbox, gd2_worker
from .code_catalog import Catalog
from .code_tools import GitReader, GitTarget, Pin
from .config import ConfigError, Gd2Config, parse_gd2
from .project_worker import project_config
from .projects import ProjectGitHub, ProjectRegistry, project_chats, repository_metadata
from .provider import build_provider
from .scenario_plans import ScenarioContext, _digest
from .usage import UsageRecorder


def _require(condition):
    if not condition:
        raise ConfigError("Project QA binding unavailable or changed")


class _WaitingForProject(ConfigError):
    """No live activation is ready for this registered project yet."""


def _route(base, repo_id):
    registry = ProjectRegistry(base)
    _require(not registry.broken and registry.legacy and base.mode == "live" and base.decision_rules_enabled)
    row = next((r for r in registry.state["projects"] if r["id"] == repo_id), None)
    if row and row["mode"] in ("paused", "shadow"):
        raise _WaitingForProject("Project is not live")
    _require(row and row["mode"] == "live" and row["repo"].casefold() != base.gh_repo.casefold()
             and not project_chats(row).intersection(registry.legacy)
             and base.telegram.ops_chat_id not in project_chats(row))
    return row


class _ProjectReader(GitReader):
    """Reuse the bounded, redacted Git reader. Do not alter the primary target allowlist."""

    def __init__(self, root, repo, branch, sha, home):
        self._target = GitTarget("fe_webapp", root, repo, "refs/remotes/origin/" + branch)
        super().__init__(self._target, git=shutil.which("git") or "", home=home)
        result = self._run("config", "--local", "--get-all", "remote.origin.url", stdout_cap=512)
        origin = result.stdout.decode("utf-8").strip().removesuffix(".git").casefold()
        _require(not result.returncode and origin in {
            "https://github.com/" + repo.casefold(), "git@github.com:" + repo.casefold()})
        _require(self.last_good() == sha)

    def _allowed_target(self, target):
        return target == self._target


class _ProjectCatalog(Catalog):
    """One Webapp per Git repository, never the primary product's catalog."""

    def __init__(self, repo, sha):
        super().__init__(repo, sha, {"fe_webapp": sha})
        self._modules["fe_webapp"]["webapp"] = dict(
            id="webapp", name_vi=repo.split("/")[-1], fe_paths=["src/**", "worker/**"],
            routes=[], be_modules=[])

    def prefilter(self, text, *, platform, limit=10):
        return {"fe_webapp": [self._get_module("fe_webapp", "webapp")]}


def _path(root, name, max_size):
    path = root / name
    _require(path.resolve(strict=True) == path and path.is_file() and 0 < path.stat().st_size <= max_size)
    return path


def _tests(suites):
    for suite in suites:
        for spec in suite.get("specs", []):
            yield from spec["tests"]
        yield from _tests(suite.get("suites", []))


def _counts(report):
    _require(not report.get("errors"))
    counts = Counter()
    for test in _tests(report["suites"]):
        status = test["status"]
        _require(status in {"expected", "skipped", "unexpected"})
        if status == "expected":
            _require(test["expectedStatus"] == "passed" and test["results"]
                     and all(item["status"] == "passed" and not item.get("errors")
                             for item in test["results"]))
        counts[status] += 1
    for key in ("expected", "unexpected", "flaky", "skipped"):
        _require(type(report["stats"][key]) is int and report["stats"][key] == counts[key])
    _require(counts["expected"] + counts["unexpected"] > 0)
    return dict(passed=counts["expected"], failed=counts["unexpected"],
                skipped=counts["skipped"], total=sum(counts.values()))


def _branch(name):
    _require(type(name) is str and re.fullmatch("[A-Za-z0-9][A-Za-z0-9_./-]{0,199}", name)
             and ".." not in name and "//" not in name and not name.endswith("/"))
    return name


def browser_run(directory, repo, repo_id):
    """Check the operator-provided run, including the actual Playwright counts and screenshots."""
    from PIL import Image

    root = Path(directory)
    _require(root.is_absolute() and root.resolve(strict=True) == root)
    checksums = _path(root, "SHA256SUMS.txt", 1024 * 1024).read_bytes()
    entries = {}
    total = 0
    for line in checksums.decode("utf-8-sig").splitlines():
        sha, name = line.split("  ", 1)
        _require(re.fullmatch("[0-9a-f]{64}", sha) and name not in entries and len(entries) < 1024
                 and name and not Path(name).anchor and name == Path(name).as_posix()
                 and ".." not in Path(name).parts and "\\" not in name and ":" not in name)
        total += _path(root, name, 512 * 1024**2).stat().st_size
        _require(total <= 1024**3)
        entries[name] = sha

    def read(name, limit):
        data = _path(root, name, limit).read_bytes()
        _require(hashlib.sha256(data).hexdigest() == entries.get(name))
        return data

    manifest = json.loads(read("manifest.json", 4 * 1024**2))
    branch, commit = _branch(manifest["branch"]), manifest["commit"]
    _require(isinstance(manifest["repo"], str) and manifest["repo"].casefold() == repo.casefold()
             and type(manifest["repo_id"]) is int
             and manifest["repo_id"] == repo_id and re.fullmatch("[a-f0-9]{40}", commit))
    report = json.loads(read("playwright.json", 16 * 1024**2))
    counts = _counts(report)
    _require(counts == manifest["playwright"])
    screens = [n for n in entries if n.endswith(".png")]
    _require(0 < len(screens) <= 256 and manifest.get("screenshotCount", len(screens)) == len(screens))
    for name in screens:
        with Image.open(BytesIO(read(name, 16 * 1024**2)), formats=["PNG"]) as image:
            _require(image.width * image.height <= 32_000_000)
            image.verify()
    for name in entries.keys() - {"manifest.json", "playwright.json", *screens}:
        # Include traces and videos in the receipt without loading them into RAM.
        with _path(root, name, 512 * 1024**2).open("rb") as artifact:
            _require(hashlib.file_digest(artifact, "sha256").hexdigest() == entries[name])
    return dict(repo_id=repo_id, repo=repo, commit=commit, branch=branch, screenshots=len(screens),
                playwright=counts, digest=hashlib.sha256(checksums).hexdigest())


def _settings(base, repo, repo_id):
    # Publishing is an independent editor grant. Never inherit a primary
    # repo's writer session, even if its issue number happens to match.
    raw = base.gd2_raw
    if raw.get("repo") != repo or not raw.get("publish"):
        return Gd2Config(enabled=True, repo=repo, repo_id=repo_id)
    cfg = parse_gd2(raw)
    _require(cfg.repo_id == repo_id and gd2_toolbox.text_granted(cfg)
             and cfg.root == f"/opt/agentfleet/gd2/projects/{repo_id}"
             and cfg.state_dir == f"/run/tg-gd2/projects/{repo_id}")
    return cfg


def _verify_editor(cfg):
    from .editor_live import _pinned
    grant = Path(cfg.root) / "kit/project-gd2.json"
    _pinned(grant)
    info = grant.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= 4096
             and json.loads(grant.read_bytes()) == dict(repo=cfg.repo, repo_id=cfg.repo_id, actor=cfg.actor)
             and gd2_toolbox.text_granted(cfg))


class ProjectQA:
    def __init__(self, base, repo_id, source, evidence=None, *, state=None):
        self.base, self.repo_id = base, repo_id
        self.row = _route(base, repo_id)
        self.scope = (repo_id, self.row["generation"])
        self.source = Path(source)
        self.evidence = Path(evidence) if evidence is not None else None
        cfg = project_config(base, self.row, Path(base.db_path).parent)
        db = Path(cfg.db_path)
        if not db.exists():
            raise _WaitingForProject("Project listener database is not ready")
        self.run = browser_run(self.evidence, cfg.gh_repo, repo_id) if self.evidence else None
        state = Path(state or "/var/lib/tg-gd2/projects")
        _require(state.is_absolute() and state.resolve() == state and not state.is_relative_to(db.parent))
        jobs = state / str(repo_id) / self.row["generation"] / "gd2.sqlite3"
        _require(db.is_absolute() and db.is_file() and db.resolve(strict=True) == db and
                 jobs.resolve() == jobs and (not jobs.exists() or jobs.stat().st_nlink == 1))
        jobs.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        settings = _settings(base, cfg.gh_repo, repo_id)
        self.config = replace(cfg, gd2=replace(settings, db_path=str(jobs), listener_db_path=str(db)))

    def check(self):
        _require(_route(self.base, self.repo_id) == self.row)
        if self.config.gd2.publish:
            _verify_editor(self.config.gd2)

    def _reader(self, home):
        return _ProjectReader(self.source, self.config.gh_repo, self.run["branch"], self.run["commit"], home)

    def preflight(self):
        self.check()
        github = ProjectGitHub(self.config.gh_repo, self.config.gh_token, self.repo_id)
        metadata = repository_metadata(github)
        _require(metadata["id"] == self.repo_id)
        branch = self.run["branch"] if self.evidence else _branch(metadata["default_branch"])
        ref, _ = github._readback_get("git/ref/heads/" + quote(branch, safe="/"))
        sha = ref["object"]["sha"]
        _require(ref["ref"] == "refs/heads/" + branch and ref["object"]["type"] == "commit"
                 and re.fullmatch("[a-f0-9]{40}", sha))
        if self.evidence:
            _require(sha == self.run["commit"])
        else:
            self.run = dict(commit=sha, branch=branch, digest=_digest([self.repo_id, branch, sha]))
        with tempfile.TemporaryDirectory() as home:
            self._reader(home)

    @contextmanager
    def session(self, conn, row):
        self.check()
        repo, sha = self.config.gh_repo, self.run["commit"]
        with tempfile.TemporaryDirectory() as home:
            reader = self._reader(home)
            catalog = _ProjectCatalog(repo, sha)
            ctx = ScenarioContext(SimpleNamespace(_lock=threading.RLock(), connection=conn), row["topic_id"])
            # Bind reads to the project revision, not the original product's knowledge pack.
            bundle = SimpleNamespace(catalog=catalog, guidance="Git source for " + repo, sha=sha)
            pin = Pin("fe_webapp", sha, reader.target.ref, False)
            ctx.bind_tools(bundle, {pin.target: reader}, {pin.target: pin})
            yield gd2_worker.ReadOnlySession(ctx, gd2_worker._Context(ctx), {pin.target: sha},
                                             policy_ref=self.run["digest"], catalog=catalog,
                                             project_scope=self.scope)

    def with_evidence(self, result, plan):
        self.check()
        _require(plan["source_sha"] == self.run["commit"] and plan["knowledge_sha"] == self.run["commit"])
        if not self.evidence:
            return result
        _require(browser_run(self.evidence, self.config.gh_repo, self.repo_id) == self.run)
        # The suite describes the revision, not whether this particular report was reproduced.
        return json.dumps(dict(json.loads(result), browser_run=self.run), sort_keys=True)


def run_project(base, repo_id, source, evidence=None, *, state=None, once=False):
    # Reload the activation and close its DB between sweeps. A pause, a
    # credential rotation or a new generation cannot reuse an old binding.
    while True:
        try:
            project = ProjectQA(base, repo_id, source, evidence, state=state)
        except _WaitingForProject:
            if once:
                raise
            time.sleep(Gd2Config().poll_seconds)
            continue
        except (KeyError, TypeError, OSError, ValueError, SyntaxError, AttributeError):
            raise ConfigError("Invalid project route, Git clone or browser evidence") from None
        cfg = project.config
        classifier = build_provider(cfg, usage=UsageRecorder(gd2_worker._NoUsage(), cfg))
        status = gd2_worker.Gd2Worker(cfg, classifier=classifier, project=project).run(once=True)
        if once:
            return status
        time.sleep(cfg.gd2.poll_seconds)
