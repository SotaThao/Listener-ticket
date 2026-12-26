"""Read-only export of the main Listener's roots and the Nexora Agent's checked files."""
import json
from pathlib import Path
import re
import sqlite3
import time

from . import admin_sources, delivery_files as files
from .code_redact import contains_secret, is_denied, redact_text
from .delivery_flow import SHA1, SHA256
from .delivery_intake import SQL, _agent_file, _REPORT_STATES
from .delivery_profiles import NEXORA, profile
from .delivery_worker import _timestamp
from .nexora_flow import positive

P = profile(NEXORA)
WEB = "https://github.com/" + P.repository("be").name
PROFILE = P.config / "profile.json"
CHECK_NAMES = {
    "be": {"restore": ("restore", "dotnet restore", "dotnet restore backend/Nexora.sln"),
           "build": ("build", "dotnet build", "dotnet build backend/Nexora.sln --no-restore")},
    "fe": {"install": ("install", "pnpm install", "pnpm install --frozen-lockfile"),
           "typecheck": ("typecheck", "pnpm typecheck"),
           "test": ("test", "pnpm test", "CI=true pnpm test"),
           "lint:tokens": ("lint:tokens", "pnpm lint:tokens"),
           "build:staging": ("build:staging", "pnpm build:staging")},
}
ROUTE_KEYS = "schema project_id live groups ops_group generation agent_floor at".split()
ENTRY_KEYS = "schema project_id number generation issue_id ticket_digest gd1_created_at source followups_open report at".split()
REPORT_KEYS = "state revision decision scope bases patches title reply agent".split()


class Hold(ValueError):
    """Only messages written by the worker may be shown in Admin."""


def require(ok, reason="Thiếu dữ kiện bàn giao"):
    if not ok:
        raise Hold(reason)


def read_profile(path=PROFILE):
    value = json.loads(files.read_bytes(path, 4096, mode=0o644))
    require(isinstance(value, dict) and set(value) == {"actor", "groups", "ops_group"})
    groups, ops = value["groups"], value["ops_group"]
    require(positive(value["actor"]) and isinstance(groups, list) and groups
            and all(type(g) is int and positive(-g) for g in [*groups, ops])
            and len(set(groups)) == len(groups) and ops not in groups)
    return value


def owned(settings, database):
    sources, valid = admin_sources.sources(database)
    return valid and all(admin_sources.owner(sources, sources[0], g) is sources[0] for g in settings["groups"])


def source_rows(profile, database, floor):
    """Reuse the cross-group uniqueness and all four joins from GĐ1."""
    if not owned(profile, database):
        return {}
    db = sqlite3.connect(Path(database).as_uri() + "?mode=ro", uri=True, timeout=.4)
    try:
        db.execute("BEGIN")
        result = {}
        for group in profile["groups"]:
            for n, msg, root, text, created, received in db.execute(SQL, (group, floor, WEB)):
                pending = db.execute("SELECT 1 FROM followup_jobs WHERE root_key=? AND status!='done'",
                                     (root,)).fetchone()
                if not pending:
                    result[n] = dict(chat_id=group, message_id=msg, text=str(text or "")[:2000],
                                     received_at=received, created_at=created)
        return result
    finally:
        db.close()


# The one rule for both sides, the same as `allowed` in nexora.mjs. A path one side accepts and the other refuses blocks a ticket.
DENIED = re.compile(r"(?:^|/)(?:migrations?|[^/]*ModelSnapshot|sql|docker\w*|deploy(?:ment)?s?|infra(?:structure)?|"
                    r"ci|workflows?|appsettings\w*|settings|env|dependencies|lock|node_modules|package(?:s|-lock)?|"
                    r"pnpm-lock|yarn|obj|bin|tests?)(?:[./-]|$)|\.(?:lock|sql|env|tests?)(?:[./]|$)", re.I)


def allowed(repo, path):
    return bool(repo in ("be", "fe") and isinstance(path, str) and len(path) <= 250
                and re.fullmatch(r"backend/.+\.cs" if repo == "be" else r"src/.+\.(?:[jt]sx?|s?css)", path)
                and all(re.fullmatch(r"[A-Za-z0-9_()\[\]-][A-Za-z0-9_.()\[\]-]*", part) for part in path.split("/"))
                and not DENIED.search(path) and not re.search(r"[a-z0-9_]Tests?\.cs$", path) and not is_denied(path))


def known(item):
    """Faults the source had before the fix. Only these two programs can tell old ones from new."""
    return "known" not in item or (item["name"] in ("typecheck", "pnpm typecheck", "test", "pnpm test")
                                   and type(item["known"]) is int and 0 < item["known"] <= 100000)


def checked(repo, items):
    if not isinstance(items, list) or len(items) != len(CHECK_NAMES[repo]):
        return False
    for item, name in zip(items, CHECK_NAMES[repo]):
        if (not isinstance(item, dict) or set(item)-{"known"} != {"name", "ok", "seconds"} or item["ok"] is not True
                or type(item["seconds"]) not in (int, float) or not 0 <= item["seconds"] <= 5400
                or item["name"] not in CHECK_NAMES[repo][name] or not known(item)):
            return False
    return True


def validate_patch(repo, item, report, patch):
    require(set(item) == {"base_sha", "changed", "patch_sha", "checks"}
            and item["base_sha"] == report["bases"][repo] and SHA1.fullmatch(item["base_sha"])
            and checked(repo, item["checks"]) and files.digest(patch) == item["patch_sha"]
            and 0 < len(patch) <= 65536, "Thiếu bản vá hoặc kết quả kiểm mã")
    paths = item["changed"]
    require(isinstance(paths, list) and 0 < len(paths) == len(set(paths)) <= 6
            and set(paths) <= set(report["scope"][repo]) and all(allowed(repo, p) for p in paths)
            and not contains_secret(patch.decode()), "Bản vá ngoài phạm vi")
    require(not re.search(rb"^(?:rename |copy |old mode |new mode |new file |deleted file |Binary files |GIT binary)",
                          patch, re.M), "Không được đổi loại tệp")
    if repo == "be":
        require(not re.search(rb"^\+.*(?:\b(?:Migrate(?:Async)?|EnsureCreated(?:Async)?|EnsureDeleted(?:Async)?|"
                              rb"MigrationBuilder|ModelBuilder|ToTable|IEntityTypeConfiguration|OnModelCreating|ExecuteSql\w*|HasColumn\w*)\b|(?:CREATE|ALTER|DROP)\s+TABLE)",
                              patch, re.I | re.M), "Không được thay cấu trúc dữ liệu")


def _report(folder, paths, n, source):
    raw = _agent_file(folder, f"issue-{n}.json", 131072)
    data = json.loads(raw)
    require(data["project_id"] == NEXORA and data["number"] == n and data["chat_id"] == source["chat_id"]
            and data["message"] == source["message_id"] and positive(data["issue_id"])
            and SHA256.fullmatch(data["ticket_digest"]) and data["state"] in _REPORT_STATES)
    decision = data.get("decision") or {}
    report = dict(state=data["state"], revision=files.digest(raw), bases=data.get("bases"),
                  title=redact_text(data["title"][:240]), scope={}, decision=None, patches=None,
                  reply=None, agent=None)
    if decision.get("action") == "approve":
        require(SHA256.fullmatch(decision["revision"]))
        report["decision"] = decision["revision"]
    if report["state"] in ("awaiting-approval", "executing", "review-ready"):
        plan = data["plan"]
        require(plan["status"] == "ready" and 0 < len(plan["findings"]) <= 6)
        for item in plan["findings"]:
            repo, path = item["repo"], item["path"]
            require(allowed(repo, path) and SHA1.fullmatch(report["bases"][repo]))
            scope = report["scope"].setdefault(repo, [])
            if path not in scope:
                scope.append(path)
        require(set(report["scope"]) <= set(report["bases"]) <= set(CHECK_NAMES))
    if report["state"] == "review-ready":
        require(report["decision"] and set(data["patches"]) == set(report["scope"]))
        for repo, item in data["patches"].items():
            patch = _agent_file(folder, f"issue-{n}-{repo}.patch", 65536)
            validate_patch(repo, item, report, patch)
            files.write_bytes(paths.inbox / f"issue-{n}-{repo}-{item['patch_sha']}.patch", patch)
        reply = data.get("reply")
        report.update(patches=data["patches"], agent=data.get("agent"),
                      reply=redact_text(reply[:201]) if isinstance(reply, str) else None)
    return data, report


def run(paths, *, review_state=P.reports, source_db, now=None, profile_path=PROFILE):
    now = int(time.time() if now is None else now)
    folder = Path(review_state)
    site = read_profile(profile_path)
    start = json.loads(_agent_file(folder, "start.json", 4096))
    floor, gen, since = start["floor"], start["generation"], start["enabled_at"]
    if isinstance(since, str):
        since = _timestamp(since)
    require(start["project_id"] == NEXORA and start["repo"] == P.repository("be").id
            and type(floor) is int and floor >= 0 and re.fullmatch("[0-9a-f]{32}", gen)
            and type(since) in (int, float) and since > 0)
    route = dict(schema=1, project_id=NEXORA, live=False, groups=site["groups"], ops_group=site["ops_group"],
                 generation=gen, agent_floor=floor, at=now)
    files.write_json(paths.inbox / "route.json", route)
    if start["groups"] != site["groups"] or not owned(site, source_db) or since >= now:
        return []
    rows = source_rows(site, source_db, floor)
    written = []
    for n, row in rows.items():
        try:
            created = row.pop("created_at")
            require(all(since < _timestamp(t) <= now for t in (created, row["received_at"])))
            data, report = _report(folder, paths, n, row)
            for kind in ("check", "live"):
                name = f"{kind}-{n}.json"
                try:
                    result = json.loads(_agent_file(folder, name, 65536))
                except FileNotFoundError:
                    continue
                require(result["schema"] == 1 and result["number"] == n
                        and re.fullmatch("[0-9a-f]{32}", result["request_id"]))
                files.write_json(paths.inbox / name, result)
            files.write_json(paths.inbox / f"issue-{n}.json", dict(
                schema=1, project_id=NEXORA, number=n, generation=gen, issue_id=data["issue_id"],
                ticket_digest=data["ticket_digest"], gd1_created_at=created, source=row,
                followups_open=0, report=report, at=now))
            written.append(n)
        except (OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError):
            continue
    # A refresh can run twice in one second. Withdraw invalid entries even if their stamp still matches.
    for name in files.names(paths.inbox):
        match = re.fullmatch(r"issue-(\d+)\.json", name)
        if match and int(match[1]) not in written:
            (paths.inbox / name).unlink(missing_ok=True)
    # Publish the snapshot last. Readers require the same timestamp on every entry.
    files.write_json(paths.inbox / "route.json", dict(route, live=owned(site, source_db)))
    return written
