"""Explicit temporary production canary. Nothing here looks up test credentials."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import socket
import stat
import time

from . import editor_receipts as e
from .editor_supervisor import SupervisedEditor
from .gd2_transport import _pairs


ROOT = Path("/opt/agentfleet/gd2")
STATE = Path("/run/tg-bug")
GRANT = Path("/etc/tg-triage/bug-grant.json")
UID = 994
NAMES = ("01-before.png", "02-after.png")


def _pinned(path):
    for item in (path, *path.parents):
        meta = item.lstat()
        e.need(not stat.S_ISLNK(meta.st_mode) and meta.st_uid == 0 and not meta.st_mode & 0o022)


def _manifest(path):
    e.need(Path(path) == GRANT)
    _pinned(GRANT)
    e.need(GRANT.is_file() and GRANT.stat().st_size <= 32768)
    return json.loads(GRANT.read_bytes(), object_pairs_hook=_pairs)


def validate(g, config):
    e.need(type(g) is dict and set(g) == set(
        "id start end chat ops sender repo repo_id actor pins actions documents policy_sha".split()))
    e.need(all(type(g[k]) is int for k in ("start", "end", "chat", "ops", "sender", "repo_id")))
    e.need(g["chat"] < 0 < g["sender"] and 0 < g["repo_id"] < 2**53)
    e.need(0 < g["end"] - g["start"] <= 86400 and g["start"] <= time.time() < g["end"])
    e.need(re.fullmatch(r"[a-f0-9]{32}", g["id"]) and re.fullmatch(r"[a-f0-9]{64}", g["policy_sha"]))
    e.need(g["repo"].casefold() == "personalprojectjob/telegram-agent" and g["repo_id"] == 1411467012
           and g["repo"] == config.gh_repo and re.fullmatch(r"[\w-]+/[\w.-]+", g["repo"], re.ASCII)
           and re.fullmatch(r"[a-zA-Z0-9-]{1,39}", g["actor"]))
    e.need(set(g["pins"]) == {"issue", "append"} and
           all(re.fullmatch(r"[0-9a-f]{64}", pin) for pin in g["pins"].values()))
    e.need(type(g["actions"]) is list and 1 <= len(g["actions"]) <= 32
           and type(g["documents"]) is list and len(g["documents"]) <= 32)
    for option in g["actions"]:
        e.need(type(option) is dict and set(option) == set("action target_ref subject_ref control_ref path".split())
               and option["action"] in ("select_tab", "filter_local")
               and all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", option[k]) for k in ("target_ref", "subject_ref", "control_ref")))
    # This opt-in run must use a dedicated Telegram session, db, and single group.
    t = config.telegram
    e.need(config.mode == "live" and config.decision_rules_enabled and config.code_repro.enabled
           and config.assistant.enabled and config.assistant.authority == "decide"
           and config.assistant.mode == "live" and not t.listen_all_groups and not config.code_repro.board.enabled
           and t.ops_chat_id == g["ops"] and g["chat"] in config.assistant.decide_chat_ids
           and tuple(t.chat_ids) == (g["chat"],) and t.ops_chat_id and t.ops_chat_id != g["chat"]
           and Path(config.db_path).parent == Path("/var/lib/tg-bug")
           and Path(t.session_path).parent == Path("/var/lib/tg-bug"))
    return g


def sandbox(g, kind, number, reader):
    e.need(type(reader) is bool and ((kind == "issue" and number is None)
           or (kind == "append" and e.positive(number))))
    return sandbox_argv(ROOT, STATE, kind, number, reader, g["repo"], g["repo_id"], g["actor"], g["pins"])


def sandbox_argv(root, state, kind, number, reader, repo, repo_id, actor, pins):
    """Only assemble the isolated launcher. Each host validates its own authorization."""
    argv = ["/opt/agentfleet/gd2/bin/bwrap", "--cap-drop", "ALL",
            "--unshare-user", "--disable-userns", "--uid", str(UID),
            "--unshare-net", "--unshare-pid", "--unshare-ipc",
            "--die-with-parent", "--new-session", "--clearenv", "--ro-bind", "/usr", "/usr",
            "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
            "--symlink", "usr/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev",
            "--tmpfs", "/dev/shm", "--tmpfs", "/tmp", "--perms", "0700", "--dir", "/tmp/home",
            "--setenv", "HOME", "/tmp/home", "--setenv", "PATH", "/usr/bin:/bin",
            "--setenv", "LANG", "C.UTF-8", "--setenv", "PLAYWRIGHT_BROWSERS_PATH", "/browsers",
            "--chdir", "/tmp/home"]
    for path in ("/etc/fonts", "/etc/ssl/certs", "/etc/ld.so.cache"):
        argv += ["--ro-bind", path, path]
    for name in ("node", "node_modules", "browsers", "kit"):
        argv += ["--ro-bind", str(root / name), "/" + name]
    argv += ["--ro-bind", str(state / "github.sock"), "/proxy.sock"]
    for name in (("qa",) if reader else ("qa", "writer")):
        argv += ["--ro-bind", str(state / (name + ".json")), "/auth/" + name + ".json"]
    return tuple(argv + ["/node", "/kit/live.mjs", "reader" if reader else "writer", kind,
                         str(number or 0), repo, str(repo_id), actor, json.dumps(pins, separators=(",", ":"))])


def load(path, config):
    import pwd
    try:
        g = validate(_manifest(path), config)
        e.need(socket.gethostname().split(".")[0] == "gw-01" and os.getuid() == UID)
        for uid, name in ((994, "tglistener"), (966, "gd2play"), (967, "gd2store")):
            e.need(pwd.getpwuid(uid).pw_name == name)
        for name in ("node", "node_modules", "browsers", "kit/editor.mjs", "kit/live.mjs", "kit/boundary.mjs"):
            _pinned(ROOT / name)
        _pinned(STATE)
        for name in ("qa.json", "writer.json"):
            item = (STATE / name).lstat()
            e.need(item.st_uid == UID and item.st_nlink == 1 and stat.S_ISREG(item.st_mode)
                   and stat.S_IMODE(item.st_mode) == 0o600 and 0 < item.st_size <= 2**20)
        for name in ("github.sock", "gd2play/actor.sock", "gd2store/actor.sock"):
            e.need(stat.S_ISSOCK((STATE / name).lstat().st_mode))
        e.need(Path(f"/run/user/{UID}/bus").is_socket())
        return g
    except Exception:
        raise ValueError("Bug grant, service identity or isolated dependencies unavailable") from None


class ReadOnlyGitHub:
    """Keep GĐ1 read calls. Block every direct ticket mutation in a canary."""
    def __init__(self, github):
        self.repo = github.repo
        for method in ("lifecycle_snapshot", "verify_created_issue", "authenticated_comment_author",
                       "read_repro_ticket", "private_creation_destination_verified", "issue_node",
                       "list_comments", "get_comment"):
            setattr(self, method, getattr(github, method))

    def create_issue(self, *args, **kwargs):
        raise e.Hold()

    add_comment = refresh_issue = create_issue


class LiveEditor(SupervisedEditor):
    def __init__(self, store, host):
        self.host = host
        g = host.grant
        super().__init__(store, sandbox=lambda *args: sandbox(g, *args),
                         repo=g["repo"], repo_id=g["repo_id"], actor=g["actor"],
                         approved=host.approved, max_files=2, rehearsal=False)

    def send(self, pipeline, draft, pairs, **kwargs):
        from .bug_live import LiveEvidence
        receipt = kwargs.get("runtime")
        e.need(type(receipt) is LiveEvidence and receipt.host is self.host and
               receipt.pairs == pairs and receipt.current() and receipt.draft == draft
               and receipt.kind == kwargs.get("route") and receipt.number == kwargs.get("issue"))
        return super().send(pipeline, draft, pairs, **kwargs)


def fingerprint(obj):
    return e.sha(e.compact(obj))
