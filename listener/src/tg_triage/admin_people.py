"""Personal Listener identities. The server password and Owner never live in this file."""
from contextlib import contextmanager
from pathlib import Path
import json
import os
import re
import secrets
import stat
import unicodedata

from . import delivery_files as files, delivery_gate as gate
from .delivery_profiles import NEXORA

ROOT = Path("/var/lib/tg-triage-people")
OWNER = "admin-ui.000000000000"
PREFIX = "admin-ui."
ID = re.compile("[0-9a-f]{12}")
TOKEN = re.compile("[0-9a-f]{64}")
TTL = 48 * 3600
LIMIT = 4 << 20
ROLES = ("reviewer", "viewer")
ACCOUNT_ACTIONS = ("invite", "edit", "block", "remove", "reset", "revoke")
ACTIONS = {
    "review": {"approve", "reject", "answer", "refresh", "cancel", "execute", "approve_patch",
               "rework", "reject_patch", "stop_ticket", "resume_ticket", "edit_draft", "approve_send"},
    "merge": {"merge"},
    "owner": {"set_policy", "emergency_stop", "resume", "recheck", "verify_source", "create_pr", "link_pr",
              "approve_head", "reconcile", "skip", "self_replied", "approve_external", "confirm_live",
              "check", "save", "restore", "order", "main-preview", "main-save", "invite", "edit", "block", "remove", "reset", "revoke"},
}
# Only exact full matches can grant a non-Owner access. Even new subroutes start closed.
NUMBER = r"[1-9][0-9]{0,9}"
ROUTES = {
    "GET": {
        "self": ("/api/me", "/api/projects", "/api/overview"),
        "read": ("/api/agent-reports", rf"/api/agent-reports/{NUMBER}",
                 rf"/api/agent-reports/{NUMBER}/(?:preview\.png|changes\.patch|progress|(?:before|after|live)\.png)",
                 "/api/delivery", "/api/delivery/history", rf"/api/delivery/tickets/{NUMBER}",
                 "/api/gd2/progress", rf"/api/gd2/progress/{NUMBER}"),
        "owner": ("/api/people", "/api/agent-reports/(?:models|vendors|stages)", "/api/secrets(?:/.*)?",
                  "/api/stream", "/api/costs", "/api/prices(?:/agent)?", "/api/messages", "/api/runs/.*", "/api/rounds/.*", "/api/batches/.*"),
    },
    "POST": {
        "public": ("/api/login", "/api/logout", "/api/invitation"),
        "self": ("/api/password",),
        "review": (rf"/api/agent-reports/{NUMBER}/decision", "/api/delivery/commands"),
        "owner": ("/api/people", "/api/quota", "/api/secrets/(?!projects/).*",
                  "/api/secrets/projects/(?:list|scan|drafts|check|save|freeze|main-preview|main-save)",
                  "/api/agent-reports/(?:models|vendors|stages|order|create)",
                  rf"/api/agent-reports/{NUMBER}/confirm-analysis", "/api/prices(?:/(?:preview|check|sync-check|agent))?"),
    },
}


def route(method, path):
    return next((right for right, patterns in ROUTES.get(method, {}).items()
                 if any(re.fullmatch(p, path) for p in patterns)), "owner")


def allowed(person, action, project=None, target=None):
    """Only the built-in identity may use an unclassified route, command or target."""
    if person is None:
        return False
    if person["actor"] == OWNER:
        return True
    if project is not None and project not in person["projects"]:
        return False
    if action in ("self", "read"):
        return True
    if person["role"] != "reviewer":
        return False
    if action == "merge":
        return project in person["merge"] and (project != NEXORA or target == "staging")
    return action == "review" or (isinstance(action, str) and action in ACTIONS["review"])


def valid_name(name):
    if not isinstance(name, str) or not 1 <= len(name) <= 60 or name != " ".join(name.split()):
        return False
    return (unicodedata.normalize("NFKC", name) == name and name.casefold() not in
            ("chủ", "chủ (phiên cũ)", "owner", "admin", "worker") and name[0].isalnum()
            and all(c.isalnum() or c in " ._-" or unicodedata.category(c) == "Mn" for c in name))


def valid_rights(role, projects, merge):
    return (role in ROLES and type(projects) is list and 1 <= len(projects) <= 200
            and all(isinstance(p, str) and re.fullmatch(r"legacy|[1-9][0-9]{0,18}", p) for p in projects)
            and len(set(projects)) == len(projects) and isinstance(merge, list)
            and all(p in projects for p in merge) and len(set(merge)) == len(merge)
            and (not merge or role == "reviewer"))


def public(row, now):
    state = ("removed" if row["removed"] else "blocked" if row["blocked"] else "active" if row["password"]
             else "pending" if row["expires"] > now else "expired" if row["invite"] else "revoked")
    return dict(id=row["id"], name=row["name"], role=row["role"], projects=row["projects"],
                merge=list(row["merge"]), revision=row["revision"], last_login=row["last_login"],
                state=state, expires=row["expires"])


def present(value, person, names, project=None):
    """Enrich ticket events and remove controls, usage and operational data from personal views."""
    if isinstance(value, list):
        for item in value:
            present(item, person, names, project)
    if not isinstance(value, dict):
        return
    project = value.get("project_id", project)
    for field in ("actor", "decision_actor"):
        actor = value.get(field)
        if isinstance(actor, str) and re.fullmatch(r"admin-ui\.[a-f0-9]{12}", actor):
            value[field + "_name"] = names.get(actor, "Chủ (phiên cũ)")
    if person["actor"] != OWNER:
        for key in ("cost_estimate", "usage", "provider", "models", "model", "effort", "capabilities",
                    "revocable", "ops_alert", "off", "store_id", "manual_create"):
            value.pop(key, None)
        # A ticket needs to explain whether work is running. The switches, their
        # revisions and the counters for undoing pending work stay with the Owner.
        if isinstance(value.get("policy"), dict):
            value["policy"] = {key: value["policy"][key] for key in ("enabled", "stopped") if key in value["policy"]}
        if isinstance(value.get("gates"), dict):
            visible = {"github_write", "telegram_send"}
            if allowed(person, "merge", project, "staging"):
                visible.add("merge_staging")
            value["gates"] = {key: flag for key, flag in value["gates"].items() if key in visible}
        for key in ("alerts", "ops", "trace_steps", "recent_steps", "tools"):
            if key in value:
                value[key] = []
        if "rows" in value:
            value["rows"] = [row for row in value["rows"] if row.get("ticket")]
        if "actions" in value:
            target = value.get("target")
            if project == NEXORA and target is None and any(
                    cell.get("target") == "staging" and "merge" in cell.get("actions", []) for cell in value.get("prs", [])):
                target = "staging"
            actions = value["actions"]
            value["actions"] = [a for a in actions if allowed(person, a, project, target)]
            if "merge" in actions and "merge" not in value["actions"]:
                value["needs_owner_merge"] = True
                value["can_merge"] = False
        if person["role"] == "viewer":
            for key in ("answerable", "can_cancel", "approved_revision", "csrf_token"):
                value.pop(key, None)
    for item in value.values():
        present(item, person, names, project)


class Conflict(Exception):
    pass


class Unavailable(Exception):
    pass


class Accounts:
    def __init__(self, root, clock, parse_hash):
        self.root = Path(root)
        self.path = self.root / "accounts.json"
        self.clock = clock
        self.parse_hash = parse_hash

    def _directory(self):
        info = self.root.lstat()
        if not stat.S_ISDIR(info.st_mode) or os.name == "posix" and (
                info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700):
            raise Unavailable()

    def _validate(self, rows):
        names = set()
        for key, r in rows.items():
            if (not ID.fullmatch(key) or PREFIX + key == OWNER or r["id"] != key or not valid_name(r["name"])
                    or not valid_rights(r["role"], r["projects"], list(r["merge"]))
                    or any(not TOKEN.fullmatch(v) for v in r["merge"].values())
                    or type(r["blocked"]) is not bool or type(r["removed"]) is not bool
                    or any(type(r[f]) is not int or r[f] < 0 for f in ("expires", "last_login", "revision", "epoch"))
                    or not isinstance(r["password"], str) or not isinstance(r["invite"], str)
                    or bool(r["invite"]) != bool(r["expires"]) or r["invite"] and not TOKEN.fullmatch(r["invite"])
                    or r["password"] and r["invite"] or r["removed"] and (r["password"] or r["invite"])
                    or not r["removed"] and r["name"].casefold() in names):
                raise Unavailable()
            if r["password"]:
                salt, n, cost, p, _ = self.parse_hash(r["password"].encode("ascii"))
                if (len(salt), n, cost, p) != (16, 65536, 8, 1):
                    raise Unavailable()
            if not r["removed"]:
                names.add(r["name"].casefold())

    def read(self):
        try:
            self._directory()
            value = json.loads(files.read_bytes(self.path, LIMIT, mode=0o600))
            checksum = value.pop("checksum")
            if (value["schema"] != 1 or files.digest(value) != checksum or not isinstance(value["audit"], list)
                    or not isinstance(value["accounts"], dict)):
                raise Unavailable()
            self._validate(value["accounts"])
            return value
        except (OSError, TypeError, KeyError, ValueError, AttributeError, RuntimeError, RecursionError):
            raise Unavailable() from None

    @contextmanager
    def writer(self):
        try:
            self.root.mkdir(mode=0o700, exist_ok=True)
            self._directory()
            lock = self.root / "accounts.lock"
            os.close(os.open(lock, os.O_CREAT | os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), 0o600))
            with gate.file_lock(lock, 3):
                if self.path.exists() or self.path.is_symlink():
                    data = self.read()
                else:
                    data = dict(schema=1, accounts={}, audit=[])
                yield data["accounts"], data["audit"]
                self._validate(data["accounts"])
                raw = files.canonical(dict(data, checksum=files.digest(data)))
                if len(raw) > LIMIT:
                    raise Unavailable()
                files.write_bytes(self.path, raw, mode=0o600)
        except (OSError, gate.LockBusy):
            raise Unavailable() from None

    def rows(self):
        try:
            return self.read()["accounts"]
        except Unavailable:
            return {}

    def person(self, actor, epoch=None, *, strict=False):
        if actor == OWNER:
            return dict(actor=OWNER, role="owner", name="Chủ")
        if not actor.startswith(PREFIX):
            return None
        # A failed login is always closed. A delivery worker must distinguish a failed
        # lookup from a confirmed revocation so it can retain a queued approval.
        rows = self.read()["accounts"] if strict else self.rows()
        row = rows.get(actor.removeprefix(PREFIX))
        if row and row["password"] and not row["blocked"] and not row["removed"] and (
                epoch is None or row["epoch"] == epoch):
            return dict(row, actor=actor)

    def names(self):
        return {OWNER: "Chủ", **{PREFIX + k: r["name"] for k, r in self.rows().items()}}

    def listing(self):
        if self.path.is_symlink() or self.path.exists():
            current = (public(r, self.clock()) for r in self.read()["accounts"].values() if not r["removed"])
            return sorted(current, key=lambda row: row["name"].casefold())
        return []

    def change(self, action, args, available):
        if action not in ACCOUNT_ACTIONS:
            raise ValueError()
        now = int(self.clock())
        token = None
        with self.writer() as (rows, audit):
            if action == "invite":
                key = secrets.token_hex(6)
                while key in rows or PREFIX + key == OWNER:
                    key = secrets.token_hex(6)
                r = rows[key] = dict(id=key, revision=0, epoch=0, blocked=False, removed=False,
                                     password="", invite="", expires=0, last_login=0, merge={})
            else:
                key, revision = args.pop("id", None), args.pop("revision", None)
                r = rows.get(key)
                if not r or r["removed"] or type(revision) is not int or r["revision"] != revision:
                    raise Conflict()
            if action in ("invite", "edit"):
                if args.keys() != {"name", "role", "projects", "merge"} or not valid_name(args["name"]) or not (
                        valid_rights(args["role"], args["projects"], args["merge"])
                        and set(args["projects"]) <= available):
                    raise ValueError()
                if any(other != key and not row["removed"] and row["name"].casefold() == args["name"].casefold()
                       for other, row in rows.items()):
                    raise Conflict()
                grants = {p: r["merge"].get(p) or secrets.token_hex(32) for p in args.pop("merge")}
                r.update(args, merge=grants)
            elif args:
                raise ValueError()
            if action in ("invite", "reset", "block", "remove", "revoke"):
                r.update(epoch=r["epoch"] + 1, invite="", expires=0)
                if action == "block":
                    r["blocked"] = True
                elif action == "remove":
                    r.update(removed=True, password="", merge={})
                elif action in ("invite", "reset"):
                    token = secrets.token_hex(32)
                    r.update(invite=files.digest(token), expires=now + TTL, password="", blocked=False)
                elif r["password"]:
                    raise Conflict()
                r["merge"] = {p: secrets.token_hex(32) for p in r["merge"]}
            r["revision"] += 1
            audit.append(dict(actor=OWNER, action=action, account=key, at=now, rights=public(r, now)))
        return dict(person=public(r, now), **({"token": token} if token else {}))

    def invited(self, token):
        digest = files.digest(token)
        return any(secrets.compare_digest(r["invite"], digest) and r["expires"] > self.clock()
                   for r in self.rows().values())

    def consume(self, token, encoded):
        digest = files.digest(token)
        with self.writer() as (rows, audit):
            now = int(self.clock())
            r = next((r for r in rows.values() if secrets.compare_digest(r["invite"], digest)), None)
            if not r or r["blocked"] or r["removed"] or not now < r["expires"] <= now + TTL:
                raise Conflict()
            r.update(password=encoded, invite="", expires=0, revision=r["revision"] + 1)
            audit.append(dict(actor=PREFIX + r["id"], action="accept", at=now))
            return r["name"]

    def signed_in(self, actor, epoch, password=None):
        with self.writer() as (rows, audit):
            r = rows.get(actor.removeprefix(PREFIX))
            if not r or r["blocked"] or r["removed"] or not r["password"] or r["epoch"] != epoch:
                raise Conflict()
            if password is None:
                r["last_login"] = int(self.clock())
            else:
                r.update(password=password, epoch=epoch + 1, revision=r["revision"] + 1)
                audit.append(dict(actor=actor, action="password", at=int(self.clock())))
