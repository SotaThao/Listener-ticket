"""Entry points of the GĐ3 units. None of them reads listener.toml or a Telegram session."""
import json
import os
from pathlib import Path
import stat

from . import delivery_files as files
from . import delivery_flow as flow
from . import delivery_gate as gate
from .delivery_github import GitHub, GitHubError
from .delivery_profiles import MICROBIG, NEXORA, profile

UNITS = ("tg-triage-delivery-intake.service", "tg-triage-delivery-intake.timer",
         "tg-triage-delivery.service", "tg-triage-delivery.timer", "tg-triage-delivery.path")
DROPINS = ("tg-triage", "tg-triage-admin", "microbig-review")
GD2_UNITS = ("github-proxy", "nexora-proxy", "play", "project@", "store", "worker")
# What tg-delivery-tmpfiles.conf creates under files.ROOT; a test compares the two.
LAYOUT = {".": ("root", "mbdelivery", 0o750), "gate.lock": ("root", "mbdelivery", 0o640),
          "db": ("tgdelivery", "tgdelivery", 0o700),
          **{name: ("tglistener", "mbdelivery", 0o2750)
             for name in ("inbox", "commands", "revoke", "revoke/pending", "receipts")},
          **{name: ("tgdelivery", "mbdelivery", 0o2750)
             for name in ("policy", "view", "view/tickets", "outbox", "claims", "fixes")}}
REVIEW_STATE = Path("/var/lib/microbig-review")
# Admin runs under ProtectSystem=strict; its GĐ3 drop-in opens exactly these, nothing wider.
ADMIN_WRITES = frozenset(path.as_posix() for path in (
    files.ROOT / "commands", files.ROOT / "revoke", REVIEW_STATE / "decisions"))
ACCOUNT_HINT = ("groupadd --system mbdelivery; "
                "useradd --system --user-group --no-create-home --shell /usr/sbin/nologin tgdelivery")


def add_commands(commands):
    worker = commands.add_parser("delivery-worker", help="one GĐ3 delivery pass (separate account)")
    intake = commands.add_parser("delivery-intake", help="copy read-only GĐ1/Agent facts for GĐ3")
    preflight = commands.add_parser("delivery-preflight", help="read-only GĐ3 install check")
    for command in (worker, intake, preflight):
        command.add_argument("--project", choices=(MICROBIG, NEXORA), default=MICROBIG)
        command.add_argument("--root", type=Path)
    for command in (worker, preflight):
        command.add_argument("--gates", type=Path)
        command.add_argument("--token-file", type=Path)
    intake.add_argument("--review-state", type=Path)
    intake.add_argument("--routes", type=Path)


def _token(path):
    if path is None:
        folder = os.environ.get("CREDENTIALS_DIRECTORY")
        path = Path(folder) / "github-token" if folder else None
    if path is None:
        return None
    try:
        value = files.read_bytes(path, 512, owner=False, mode=0o640).decode("ascii").strip()
    except (OSError, ValueError):
        return None
    return value if value and not any(c.isspace() for c in value) else None


def _overlaps_nexora(args):
    other = profile(NEXORA)
    for key in ("root", "review_state", "routes", "gates", "token_file"):
        value = getattr(args, key, None)
        if value is not None:
            path = Path(value).resolve()
            if any(path == p or path in p.parents or p in path.parents for p in
                   (other.delivery, other.reports, other.config, other.work)):
                return True
    return False


def run_worker(args):
    if getattr(args, "project", MICROBIG) == NEXORA:
        from . import nexora_cli
        return nexora_cli.run(args)
    if _overlaps_nexora(args):
        print("Sai đường dẫn dự án")
        return 1
    from .delivery_worker import GATES_PATH, Worker, read_gates

    paths = files.Paths(args.root or files.ROOT)
    token = _token(args.token_file)
    gates = args.gates or GATES_PATH
    worker = Worker(paths, GitHub(token) if token else None, gates=lambda: read_gates(gates))
    if not worker.tick():
        print("delivery worker already running")
    return 0


def run_intake(args):
    if getattr(args, "project", MICROBIG) == NEXORA:
        from . import nexora_cli
        return nexora_cli.run(args)
    if _overlaps_nexora(args):
        print("Sai đường dẫn dự án")
        return 1
    from . import delivery_intake as intake

    options = {}
    if args.review_state:
        options["review_state"] = args.review_state
    if args.routes:
        options["routes"] = args.routes
    written = intake.run(files.Paths(args.root or files.ROOT), **options)
    print("delivery intake exported", len(written))
    return 0


def _missing_accounts():
    """Read-only. The operator creates these by hand; units grant the group, /etc/group need not."""
    import grp
    import pwd

    missing = []
    for name, lookup in (("tgdelivery", pwd.getpwnam), ("tgdelivery", grp.getgrnam), ("mbdelivery", grp.getgrnam)):
        try:
            lookup(name)
        except KeyError:
            missing.append(name)
    return sorted(set(missing))


def _lookup():
    import grp
    import pwd

    return lambda name: pwd.getpwnam(name).pw_uid, lambda name: grp.getgrnam(name).gr_gid


def ownership_problem(meta, expected, uid_of, gid_of):
    """None when a path has exactly the owner, group and mode of the release layout."""
    user, group, mode = expected
    try:
        wanted = uid_of(user), gid_of(group)
    except KeyError:
        return f"account_missing {user}:{group}"
    if (meta.st_uid, meta.st_gid) == wanted and stat.S_IMODE(meta.st_mode) == mode:
        return None
    return f"uid={meta.st_uid} gid={meta.st_gid} mode={stat.S_IMODE(meta.st_mode):o}, cần {user}:{group} {mode:o}"


def admin_write_paths(units):
    """ReadWritePaths that the GĐ3 Admin drop-in grants."""
    text = (units / "tg-triage-admin.service.d" / "delivery.conf").read_text(encoding="utf-8")
    return {word.lstrip("-") for line in text.splitlines() if line.strip().startswith("ReadWritePaths=")
            for word in line.split("=", 1)[1].split()}


def preflight(paths, github, *, gates, units=Path("/etc/systemd/system"), review=REVIEW_STATE):
    """Facts only; nothing is created or changed, and write access cannot be proven."""
    checks = {}

    def record(name, ok, detail=None):
        checks[name] = dict(ok=bool(ok), detail=detail)

    accounts = _lookup() if os.name == "posix" else None

    def place(name, path, kind, expected):
        try:
            meta = path.lstat()
        except OSError:
            record(name, False, "missing")
            return
        problem = None if kind(meta.st_mode) else "wrong_type"
        if problem is None and accounts:
            problem = ownership_problem(meta, expected, *accounts)
        record(name, problem is None, problem)

    for folder in (paths.root, *paths.directories()):
        relative = folder.relative_to(paths.root).as_posix()
        place("dir:" + relative, folder, stat.S_ISDIR, LAYOUT[relative])
    place("gate.lock", paths.gate_lock, stat.S_ISREG, LAYOUT["gate.lock"])
    record("ledger", gate.read_ledger(paths) is not None or not paths.ledger.exists(),
           "absent" if not paths.ledger.exists() else None)
    for unit in UNITS:
        record("unit:" + unit, (units / unit).is_file())
    # A GD2 unit needs its isolation drop-in only when that unit is installed.
    isolated = [*DROPINS, *("tg-gd2-" + n for n in GD2_UNITS if (units / f"tg-gd2-{n}.service").is_file())]
    for service in isolated:
        name = service + ".service.d/delivery.conf"
        record("dropin:" + name, (units / name).is_file())
    try:
        granted = admin_write_paths(units)
        record("admin:write_paths", granted == ADMIN_WRITES,
               None if granted == ADMIN_WRITES else dict(missing=sorted(ADMIN_WRITES - granted),
                                                         extra=sorted(granted - ADMIN_WRITES)))
    except OSError:
        record("admin:write_paths", False, "missing")
    if accounts:
        # The Admin writes rework requests here; it must already belong to it, never be re-owned.
        try:
            meta = (review / "decisions").lstat()
            record("review:decisions", stat.S_ISDIR(meta.st_mode) and meta.st_uid == accounts[0]("tglistener")
                   and stat.S_IMODE(meta.st_mode) & 0o700 == 0o700 and not meta.st_mode & 0o022,
                   f"uid={meta.st_uid} mode={stat.S_IMODE(meta.st_mode):o}")
        except (OSError, KeyError):
            record("review:decisions", False, "missing")
        missing = _missing_accounts()
        record("accounts", not missing, f"missing {', '.join(missing)}: {ACCOUNT_HINT}" if missing else None)
    record("gates", True, {k: gates[k] for k in ("github_write", "github_merge")}
           | {"workflow_blob_pinned": bool(gates["workflow_blob"])})
    record("templates", bool(files.frames()))
    if github is None:
        record("github", False, "token_missing")
    else:
        def read(name, path, judge):
            try:
                ok, detail = judge(github.get(path))
                record(name, ok, detail)
            except (GitHubError, KeyError, TypeError) as error:
                record(name, False, getattr(error, "status", None) or type(error).__name__)

        read("github:repo", "", lambda v: (v["id"] == flow.RID and v["full_name"] == flow.REPO, None))
        read("github:workflow", f"/actions/workflows/{flow.WORKFLOW_ID}",
             lambda v: (v["path"] == flow.WORKFLOW_PATH and v["state"] == "active", v["state"]))
        read("github:workflow_blob", f"/contents/{flow.WORKFLOW_PATH}?ref=main",
             lambda v: (v["sha"] == gates["workflow_blob"], v["sha"]))
        read("github:main", "/branches/main", lambda v: (True, {"protected": bool(v.get("protected"))}))
    return dict(ok=all(c["ok"] for c in checks.values()), checks=checks,
                note="Chỉ đọc. Không chứng minh được quyền ghi của token.")


def run_preflight(args):
    if getattr(args, "project", MICROBIG) == NEXORA:
        from . import nexora_cli
        return nexora_cli.run(args)
    if _overlaps_nexora(args):
        print("Sai đường dẫn dự án")
        return 1
    from .delivery_worker import GATES_PATH, read_gates

    token = _token(args.token_file)
    report = preflight(files.Paths(args.root or files.ROOT), GitHub(token) if token else None,
                       gates=read_gates(args.gates or GATES_PATH))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


RUNNERS = {"delivery-worker": run_worker, "delivery-intake": run_intake, "delivery-preflight": run_preflight}
