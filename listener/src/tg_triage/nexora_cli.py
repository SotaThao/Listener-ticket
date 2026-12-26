"""Nexora uses only operator paths and repository endpoints from the fixed profile."""
import os
from pathlib import Path
import re
import time
import tomllib

from . import delivery_files as files, nexora_git as git, nexora_proof as proof, nexora_intake as intake
from .config import _parse_delivery, _read_toml, load_database_path, ConfigError
from .delivery_cli import _token
from .delivery_github import GitHub
from .delivery_profiles import TARGETS
from .nexora_flow import positive
from .nexora_intake import P, PROFILE, require, read_profile
from .nexora_worker import ERRORS

CONFIG = Path("/etc/tg-triage/listener.toml")
GATES = P.config / "gates.toml"
SWITCHES = ("github_write", "merge_staging", "merge_master")


def read_gates(path=GATES):
    closed = dict(github_write=False, merge_staging=False, merge_master=False, allowed_issues=[], workflow_blob={})
    try:
        value = tomllib.loads(files.read_bytes(path, 4096, mode=0o644).decode())
        require(set(value) == set(closed) and all(type(value[k]) is bool for k in SWITCHES))
        allowed, pins = value["allowed_issues"], value["workflow_blob"]
        require(isinstance(allowed, list) and all(map(positive, allowed)) and len(set(allowed)) == len(allowed))
        require(set(pins) == {"be", "fe"} and all(set(pins[r]) == set(TARGETS)
                and all(git.sha(pins[r][t]) for t in TARGETS) for r in pins))
        return value
    except ERRORS:
        return closed


def preflight(github, gates, *, profile_path=PROFILE):
    passed = True
    def line(label, ok, detail=""):
        nonlocal passed
        passed = passed and bool(ok)
        print(("đạt" if ok else "thiếu") + " · " + label + (" · " + str(detail) if detail else ""))

    try:
        settings = read_profile(profile_path)
    except ERRORS:
        settings = {}
    line("Nhóm nguồn", settings, ", ".join(map(str, settings.get("groups", []))))
    line("Nhóm vận hành", settings, settings.get("ops_group"))
    actors = set()
    try:
        for issue in github["be"].get("/issues?state=all&labels=source%3Atelegram&sort=created&direction=desc&per_page=30"):
            if "pull_request" in issue:
                continue
            labels = {l["name"] for l in issue["labels"]}
            if ({"source:telegram", "triage"} <= labels and re.search(r"<!-- tg:-\d+:\d+ -->", issue["body"])
                    and positive(issue["user"]["id"])):
                actors.add(issue["user"]["id"])
    except ERRORS:
        actors.clear()
    line("Tài khoản tạo phiếu GĐ1, nhãn và dấu tin gốc", actors == {settings.get("actor")}, ", ".join(map(str, sorted(actors))))
    line("Danh sách phiếu được phép", gates["allowed_issues"], gates["allowed_issues"])
    for repo in P.repositories:
        hub = github.get(repo.key)
        try:
            info = git.repository(hub, repo)
            line(repo.name + " · mã kho", True, repo.id)
            line(repo.name + " · giữ nhánh", info.get("delete_branch_on_merge") is False)
            line(repo.name + " · quyền ghi đã xác nhận", info["permissions"]["push"] is True and "repo" in hub.scopes)
        except ERRORS:
            line(repo.name + " · mã kho hoặc quyền", False)
        try:
            workflow = hub.get(f"/actions/workflows/{repo.workflow_id}")
            valid = (workflow["id"] == repo.workflow_id and workflow["path"] == repo.workflow_path
                     and workflow["name"] == proof.workflow_name(repo) and workflow["state"] == "active")
        except ERRORS:
            valid = False
        line(repo.key + " · quy trình " + proof.workflow_name(repo), valid, repo.workflow_path)
        for target in TARGETS:
            label = f"{repo.key} · {target} · "
            method = git.method(hub, repo, target)
            line(label + "quyền gộp", method, method or "Chờ nhóm gộp trên GitHub")
            try:
                actual = git.sha(hub.get(f"/contents/{repo.workflow_path}?ref={target}")["sha"])
            except ERRORS:
                actual = None
            line(label + "mã quy trình", actual and actual == gates["workflow_blob"].get(repo.key, {}).get(target), actual)
            try:
                page = proof.page(repo, target)
                ok = page["status"] == 200 and (page["content_type"] == "text/plain" if repo.rollout_step else
                     page["content_type"] == "text/html" and proof.parsedate_to_datetime(page["last_modified"]).tzinfo)
            except ERRORS:
                ok = False
            line(label + repo.site(target) + ("/health" if repo.rollout_step else "/"), ok)
    return passed


def run(args):
    try:
        require(args.root in (None, P.delivery) and all(not getattr(args, k, None) for k in
                ("routes", "review_state", "gates", "token_file")) and all(p.resolve() == p for p in
                (P.delivery, P.reports, P.config)), "Sai đường dẫn Nexora")
        paths = files.Paths(P.delivery)
        if args.command == "delivery-intake":
            settings = _parse_delivery(_read_toml(CONFIG))
            if not settings["delivery_nexora_enabled"]:
                return 0
            now = int(time.time())
            numbers = intake.run(paths, source_db=Path(load_database_path(CONFIG)), now=now)
            # The writer cannot read listener.toml. Mirror only the public sender switch.
            files.write_json(paths.inbox / "switches.json", dict(schema=1, at=now,
                             telegram_send=settings["delivery_nexora_telegram_send"]))
            print("Đã nhận", len(numbers), "phiếu")
            return 0
        credentials = os.environ.get("CREDENTIALS_DIRECTORY")
        token = _token(Path(credentials)/"nexora-github-token" if credentials else P.config/"github-token")
        hubs = {r.key:GitHub(token, api=r.api) for r in P.repositories} if token else {}
        if args.command == "delivery-preflight":
            return 0 if preflight(hubs, read_gates()) else 1
        require(token and PROFILE.is_file())
        def gates():
            cfg = read_gates()
            value = files.read_json(paths.inbox / "switches.json", 4096, keys=("schema", "at", "telegram_send"))
            require(0 <= time.time()-value["at"] <= 180)
            return dict(cfg, telegram_send=value["telegram_send"] is True)
        gates()
        from . import nexora_worker
        nexora_worker.run(paths, hubs, gates=gates)
        return 0
    except (*ERRORS, ConfigError):
        print("thiếu · Cấu hình, quyền hoặc dữ liệu Nexora")
        return 1
