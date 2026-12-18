"""Provision only the GD2 worker on gw-01. Run with the deployed Listener Python and -B."""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import tomllib

if __package__:
    from . import grant
else:
    import grant

SOURCE = Path(__file__).resolve().parents[2]
RUNTIME = Path("/home/startechai/Listener-T3P-261213/runtime")
PYTHON = "/opt/agentfleet/listener/.venv/bin/python"
NODE = "/usr/bin/node"
CONFIG = "/etc/tg-triage/listener.toml"
DB_DIR = "/var/lib/tg-gd2"
LISTENER = "/var/lib/agentfleet/tg"
CODEX = "/run/tg-triage-codex-app/app.sock"
BUS = "/run/user/994/bus"
GD2 = "/opt/agentfleet/gd2"
BWRAP_SOURCE = "/usr/bin/bwrap"
BWRAP = GD2 + "/bin/bwrap"
BWRAP_GROUP = "tg-gd2-bwrap"
BWRAP_USERS = ("tglistener", "gd2play")
GROUP_RECORD = "/etc/tg-gd2/bwrap.gid"
STATE = "/run/tg-gd2"
POLICY = "/etc/tg-gd2/capture.json"
ACTIONS = "/etc/tg-gd2/actions.json"
UNIT_DIR = "/etc/systemd/system"
MASKS = {unit: f"{UNIT_DIR}/{unit}.d/gd2-isolation.conf"
         for unit in ("tg-triage.service", "tg-triage-admin.service")}
SESSION = LISTENER + "/gateway.session"
TMPFILES = "/etc/tmpfiles.d/tg-gd2.conf"
VAULT = "/data/agentfleet/gd2-evidence"
UIDS = {"tglistener": 994, "gd2play": 966, "gd2store": 967}
KIT = ("editor.mjs", "live.mjs", "boundary.mjs", "browser.mjs")
SOCKETS = ("tg-gd2-github-proxy.socket", "tg-gd2-nexora-proxy.socket")
ACTORS = ("tg-gd2-store.service", "tg-gd2-play.service")
MAIN = "tg-gd2-worker.service"
UNITS = (MAIN, *ACTORS, *SOCKETS, "tg-gd2-github-proxy.service", "tg-gd2-nexora-proxy.service")
AUTH = {"qa.json": 994, "writer.json": 994, "nexora.json": 966}
ALL_AUTH = {**AUTH, "staff.json": AUTH["nexora.json"]}
PROFILE = "/etc/apparmor.d/tg-gd2-bwrap"
AA_NAME = "tg-gd2-bwrap"
AA_PROFILE = b"""abi <abi/4.0>,
include <tunables/global>

profile tg-gd2-bwrap /opt/agentfleet/gd2/bin/bwrap flags=(unconfined) {
  userns,
}
"""
AA_LOADED = Path("/sys/kernel/security/apparmor/profiles")
SYSCTL = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")


class Refuse(RuntimeError):
    pass


def forbidden(path):
    p = PurePosixPath(path)
    if not p.is_absolute() or ".." in p.parts or "\\" in str(path):
        return True
    return (str(p) not in (PROFILE, TMPFILES, VAULT, "/etc/tg-gd2", POLICY, ACTIONS, GROUP_RECORD, *MASKS.values())
            and not (str(p.parent) == UNIT_DIR and p.name in UNITS)
            and not any(p.is_relative_to(base) for base in (GD2, STATE, DB_DIR, VAULT + "/worker",
                                                             "/var/lib/gd2play/claims")))


def guard(path):
    if forbidden(path):
        raise Refuse("outside GD2 paths: " + str(path))
    return path


class Layout:
    """Maps logical absolute paths onto `root` (a fake tree in tests). All writes go through guard()."""

    def __init__(self, root="/"):
        self.root = Path(root)

    def real(self, path):
        return self.root / str(guard(path)).lstrip("/")


def ancestor_problems(layout, path, owner_uid=0):
    """Every existing component of `path` must be a non-symlink owned by owner_uid and not group/other-writable
    (what editor_live._pinned demands of node, node_modules, browsers, kit and /run/tg-gd2)."""
    problems, parts = [], PurePosixPath(path)
    for item in (parts, *parts.parents):
        real = layout.root / str(item).lstrip("/")
        try:
            info = real.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or info.st_uid != owner_uid or info.st_mode & 0o022:
            problems.append(f"{item}: symlink, wrong owner or group/other-writable")
    return problems


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest(directory):
    """{relative posix path: sha256} for every regular file, symlinks recorded by target."""
    directory, result = Path(directory), {}
    for path in sorted(directory.rglob("*")):
        rel = path.relative_to(directory).as_posix()
        if path.is_symlink():
            result[rel] = "symlink:" + os.readlink(path)
        elif path.is_file():
            result[rel] = sha256_file(path)
    return result


def require(ok, message):
    if not ok:
        raise Refuse(message)


def check_ancestors(layout, logical):
    problems = ancestor_problems(layout, logical)
    require(not problems, "; ".join(problems))


def trusted(layout, logical):
    check_ancestors(layout, logical)
    return layout.real(logical)


def write_file(layout, logical, data, mode=0o644, uid=0):
    """Use the already validated bytes. Rename within a root-owned directory, never follow a link."""
    dest = layout.real(logical)
    check_ancestors(layout, str(PurePosixPath(logical).parent))
    print(f"  install {logical} uid={uid} mode={mode:04o}")
    fd, name = tempfile.mkstemp(dir=dest.parent, prefix=".new-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(name, mode)
        if uid:
            os.chown(name, uid, -1)
        os.replace(name, dest)
    finally:
        Path(name).unlink(missing_ok=True)


def settings(layout, *, enabled):
    from tg_triage.config import parse_gd2
    # Read the main file only. Never put a credential or a state cookie on a command line.
    raw = tomllib.loads((layout.root / CONFIG.lstrip("/")).read_text(encoding="utf-8"))
    table = raw.get("gd2")
    require(isinstance(table, dict), "configure [gd2] in " + CONFIG)
    actual = parse_gd2(table)
    require(not enabled or actual.enabled, "gd2.enabled is false")
    cfg = actual if actual.enabled else parse_gd2(dict(table, enabled=True))
    require(cfg.actor and cfg.actor != "replace-with-company-login", "configure gd2.actor")
    require(cfg.root == GD2 and cfg.state_dir == STATE and cfg.actions_path == ACTIONS and cfg.policy_path == POLICY
            and cfg.db_path == DB_DIR + "/gd2.sqlite3" and cfg.listener_db_path == raw["storage"]["db_path"]
            and str(PurePosixPath(cfg.listener_db_path).parent) == LISTENER, "GD2 paths must match installed units")
    return cfg


def read_state(path):
    from tg_triage.gd2_transport import _pairs
    info = os.lstat(path)
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= 2**20,
            f"{path}: expected single-link regular file of 1 byte..1 MiB")
    with open(path, "rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())), "state file changed")
        payload = stream.read(2**20 + 1)
    require(len(payload) == info.st_size, "state size changed")
    try:
        value = json.loads(payload.decode("utf8"), object_pairs_hook=_pairs)
    except ValueError:
        raise Refuse("invalid storageState JSON") from None
    require(type(value) is dict and type(value.get("cookies")) is list and type(value.get("origins")) is list
            and all(type(c) is dict for c in value["cookies"] + value["origins"]), "invalid storageState")
    return value, payload


def staff_payload(path, owner):
    state, raw = read_state(path)
    require(state["cookies"] == [] and len(state["origins"]) == 1 and
            state["origins"][0].get("origin") == "https://nexoratouch.com", "invalid Staff origin")
    items = state["origins"][0].get("localStorage")
    require(type(items) is list and len(items) == 1 and type(items[0]) is dict and
            items[0].get("name") == "nexora_v3_nexora_auth_tokens", "Staff token storage required")
    try:
        from tg_triage.gd2_transport import _pairs
        tokens = json.loads(items[0]["value"], object_pairs_hook=_pairs)
        require(type(tokens) is dict and set(tokens) <= {"accessToken", "refreshToken", "tokenType", "expiresIn"}
                and all(isinstance(tokens.get(k), str) and tokens[k].strip() and tokens[k].encode() not in owner
                        for k in ("accessToken", "refreshToken")), "expected a separate Staff login")
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise Refuse("invalid Staff login") from None
    return raw


def check_state_files(qa, writer, nexora, actor):
    data, sessions = {}, []
    for name, path in (("qa.json", qa), ("writer.json", writer)):
        state, data[name] = read_state(path)
        cookies = state["cookies"]
        require(not state["origins"] and all(c.get("domain") in ("github.com", ".github.com") for c in cookies),
                f"{name}: expected GitHub-only export")
        tokens = [c.get("value") for c in cookies if c.get("name") == "user_session"]
        require(len(tokens) == 1 and type(tokens[0]) is str and tokens[0].strip(),
                f"{name}: expected exactly one github.com user_session")
        sessions.append(tokens[0])
        logins = [c.get("value") for c in cookies if c.get("name") == "dotcom_user"]
        if "login" in state:
            logins.append(state["login"])
        require(actor and logins and all(login == actor for login in logins),
                f"{name}: re-export using the company login matching gd2.actor")
    require(sessions[0] != sessions[1], "qa and writer need separate logins of the same account")
    state, data["nexora.json"] = read_state(nexora)
    require((state["cookies"] or state["origins"])
            and all(re.fullmatch(r"\.?(?:[a-z0-9-]+\.)*nexoratouch\.com", str(c.get("domain"))) for c in state["cookies"])
            and all(re.fullmatch(r"https://(?:[a-z0-9-]+\.)*nexoratouch\.com", str(o.get("origin"))) for o in state["origins"]),
            "expected Nexora-only storageState")
    return data


def run(*cmd, check=True, **kwargs):
    print("  +", *cmd, flush=True)
    return subprocess.run(cmd, check=check, text=True, stdin=subprocess.DEVNULL, **kwargs)


def ctl(action, *units, **kwargs):
    require(all(u in UNITS for u in units), "refusing systemctl outside GD2")
    return run("systemctl", action, *units, **kwargs)


def need_root():
    require(socket.gethostname().split(".")[0] == "gw-01" and os.geteuid() == 0, "run as root on gw-01")


def lookup_users():
    import grp
    import pwd
    for name, uid in UIDS.items():
        require(pwd.getpwnam(name).pw_uid == uid and pwd.getpwuid(uid).pw_name == name, f"{name} must be uid {uid}")
        grp.getgrnam(name)
    for group in ("tgcodex", "agentfleet"):
        grp.getgrnam(group)


def as_user(name, *cmd):
    return run("runuser", "-u", name, "--", "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "LANG=C.UTF-8",
               "/usr/bin/setpriv", "--no-new-privs", *cmd, timeout=60, stdout=subprocess.PIPE)


def check_session(layout):
    raw = tomllib.loads((layout.root / CONFIG.lstrip("/")).read_text(encoding="utf8"))
    require(raw["telegram"]["session_path"] == SESSION,
            "telegram.session_path differs from worker InaccessiblePaths: expected " + SESSION)


def check_model_lock():
    import grp
    gid = grp.getgrnam("agentfleet").gr_gid
    directory = Path("/run/agentfleet").lstat()
    lock = Path("/run/agentfleet/ollama.lock").lstat()
    require(stat.S_ISDIR(directory.st_mode) and directory.st_gid == gid and directory.st_mode & 0o070 == 0o070
            and stat.S_ISREG(lock.st_mode) and lock.st_gid == gid and lock.st_mode & 0o060 == 0o060,
            "check agentfleet tmpfiles and shared model lock permissions")


def mask_content(unit):
    return (SOURCE / "systemd" / (unit + ".d") / "gd2-isolation.conf").read_text(encoding="utf8").encode()


def listener_mask(layout, *, remove=False):
    # Validate both files before changing either. Recognize the previous managed Listener mask on upgrade.
    masks = []
    for unit, logical in MASKS.items():
        path, content = trusted(layout, logical), mask_content(unit)
        if path.exists():
            old = path.read_bytes()
            require(old == content or (unit == "tg-triage.service" and
                    old == content.replace(b"InaccessiblePaths=-", b"InaccessiblePaths=")),
                    f"different isolation drop-in already exists for {unit}")
        masks.append((logical, path, content))
    if remove:
        trusted(layout, STATE)
        require(all(not os.path.lexists(layout.real(STATE + "/" + n)) for n in ALL_AUTH),
                "keep Listener and Admin isolation until all GD2 state files are gone")
        for _, path, _ in masks:
            path.unlink(missing_ok=True)
        ctl("daemon-reload")
    else:
        for logical, path, content in masks:
            path.parent.mkdir(mode=0o755, exist_ok=True)
            write_file(layout, logical, content)
        print("  Restart tg-triage.service and tg-triage-admin.service before installing credentials.")


def check_listener_mask(layout):
    host = trusted(layout, STATE).stat()
    for unit, logical in MASKS.items():
        require(trusted(layout, logical).read_bytes() == mask_content(unit), f"wrong GD2 isolation drop-in for {unit}")
        pid = int(run("systemctl", "show", "-p", "MainPID", "--value", unit, capture_output=True).stdout)
        require(pid > 1, f"start {unit} before installing credentials")
        hidden = (layout.root / f"proc/{pid}/root{STATE}").stat()
        require(stat.S_IMODE(hidden.st_mode) == 0 and not os.path.samestat(hidden, host),
                f"restart {unit} to hide {STATE} before installing credentials")


def check_vault(layout, *, create=False):
    import grp
    path = layout.real(VAULT)
    require(path.absolute() == path.resolve(), "symlink in " + VAULT)
    if create and not path.exists():
        run("install", "-d", "-o", "gd2store", "-g", "gd2store", "-m", "0700", str(path))
    require(path.is_dir(), VAULT + " missing, install will create it as gd2store:gd2store 0700")
    info = path.lstat()
    require(info.st_uid == UIDS["gd2store"] and info.st_gid == grp.getgrnam("gd2store").gr_gid
            and stat.S_IMODE(info.st_mode) == 0o700, VAULT + " must be gd2store:gd2store 0700")


def group_id(layout):
    import grp
    import pwd
    record = trusted(layout, GROUP_RECORD)
    group = grp.getgrnam(BWRAP_GROUP)
    require(record.is_file() and record.read_text().strip() == str(group.gr_gid)
            and set(group.gr_mem) == set(BWRAP_USERS)
            and not any(p.pw_gid == group.gr_gid for p in pwd.getpwall()),
            "unmanaged GD2 group or unexpected membership")
    return group.gr_gid


def configure_bwrap(layout, *, remove=False):
    import grp
    record = trusted(layout, GROUP_RECORD)
    binary = trusted(layout, BWRAP)
    if remove:
        if not record.exists():
            return
        if binary.exists():
            binary.chmod(0o700)
            os.chown(binary, 0, 0)
        group_id(layout)
        run("groupdel", BWRAP_GROUP)
        record.unlink()
        return
    require(binary.is_file() and binary.stat().st_nlink == 1 and sha256_file(binary) == sha256_file(BWRAP_SOURCE),
            "missing or outdated private bwrap, stage again")
    if not record.exists():
        try:
            grp.getgrnam(BWRAP_GROUP)
        except KeyError:
            pass
        else:
            raise Refuse("refusing to adopt an existing group " + BWRAP_GROUP)
        run("groupadd", "--system", BWRAP_GROUP)
        try:
            run("gpasswd", "-M", ",".join(BWRAP_USERS), BWRAP_GROUP)
            write_file(layout, GROUP_RECORD, str(grp.getgrnam(BWRAP_GROUP).gr_gid).encode())
        except BaseException:
            run("groupdel", BWRAP_GROUP)
            raise
    gid = group_id(layout)
    os.chown(binary, 0, gid)
    binary.chmod(0o750)
    print(f"  {BWRAP} root:{BWRAP_GROUP} 0750")


def check_private_binary(layout):
    gid = group_id(layout)
    binary = trusted(layout, BWRAP)
    info = binary.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_gid == gid
            and stat.S_IMODE(info.st_mode) == 0o750 and sha256_file(binary) == sha256_file(BWRAP_SOURCE),
            "check private bwrap owner, contents and mode")
    return gid


def check_bwrap(layout):
    gid = check_private_binary(layout)
    # The lingering user manager passes its existing groups to transient editor units.
    pid = int(run("systemctl", "show", "-p", "MainPID", "--value", "user@994.service", capture_output=True).stdout)
    require(pid > 1, "tglistener user manager missing")
    groups = next((s.split()[1:] for s in Path(f"/proc/{pid}/status").read_text().splitlines()
                   if s.startswith("Groups:")), [])
    require(str(gid) in groups, "restart user@994.service while GD2 is stopped to refresh supplementary groups")


def check_tmpfs(layout):
    path = trusted(layout, STATE)
    require(path.is_dir(), "run install first")
    result = run("findmnt", "-n", "-o", "FSTYPE", "-T", str(path), capture_output=True)
    require(result.stdout.strip() == "tmpfs", "refusing persistent browser state")


def check_directories(layout):
    for path in (GD2, STATE, POLICY, ACTIONS, TMPFILES, UNIT_DIR, "/var/lib"):
        check_ancestors(layout, path)
    for line in (SOURCE / "systemd/tg-gd2-tmpfiles.conf").read_text().splitlines() + [
            f"d {VAULT} 0700 gd2store gd2store -"]:
        if not line.startswith("d "):
            continue
        _, logical, mode, owner, *_ = line.split()
        path = layout.real(logical)
        require(path.absolute() == path.resolve(), "symlink in " + logical)
        info = path.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == UIDS.get(owner, 0)
                and stat.S_IMODE(info.st_mode) == int(mode, 8), "bad owner/mode: " + logical)
    check_tmpfs(layout)


def aa_loaded():
    return any(line.startswith(AA_NAME + " ") for line in AA_LOADED.read_text().splitlines())


def matches_bwrap(pattern):
    # AppArmor attachments can include alternatives, e.g. /{opt,srv}/.../bwrap.
    pattern = re.sub(r"@\{[^}]+\}", "*", pattern.strip('"'))
    choices = re.search(r"\{([^{}]+)\}", pattern)
    if choices:
        return any(matches_bwrap(pattern[:choices.start()] + item + pattern[choices.end():])
                   for item in choices[1].split(","))
    return fnmatch.fnmatchcase(BWRAP, pattern)


def resolved_attachment(path, pattern):
    """Disambiguate only simple, file-local declarations verified after expanding includes.

    A variable may contain multiple path components. The initial wildcard check deliberately
    overmatches. Keep the refusal if the parser, definitions or expansions are ambiguous.
    """
    names = set(re.findall(r"@\{[a-zA-Z0-9_]+\}", pattern))
    if not names:
        return pattern
    try:
        parsed = subprocess.run(["/usr/sbin/apparmor_parser", "-K", "-p", str(path)],
                                check=True, timeout=10, capture_output=True, text=True)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return pattern
    text = re.sub(r"(?m)#.*$", "", parsed.stdout)
    expanded = pattern
    for name in names:
        definitions = re.findall(r"(?m)^[ \t]*" + re.escape(name) + r"[ \t]*(\+?=.*)$", text)
        if len(definitions) != 1:
            return pattern
        match = re.fullmatch(r"=[ \t]*([/a-zA-Z0-9_.,{}-]+)[ \t]*", definitions[0])
        if not match or not re.fullmatch(r"(?:[/a-zA-Z0-9_.-]|\{[/a-zA-Z0-9_.,-]+\})+", match[1]):
            return pattern
        expanded = expanded.replace(name, match[1])
    # Keep the conservative wildcard result on unsupported syntax or combinatorial expansion.
    if "@" in expanded or len(expanded) > 512 or expanded.count("{") > 4 or expanded.count(",") > 12:
        return pattern
    return expanded


def check_attachments(layout):
    ours = trusted(layout, PROFILE)
    if ours.exists():
        require(ours.read_bytes() == AA_PROFILE, "different AppArmor profile in " + PROFILE)
    # Named and unnamed headers, with optional flags. Do not mistake path access rules for attachments.
    header = re.compile(r'(?m)^[ \t]*(?:profile\s+(?:(?:"[^"]+"|\S+)\s+)?)?'
                        r'("?(?:/|@\{)[^\s"]+"?)\s*(?:flags\s*=\s*)?(?:\([^)]*\)\s*)?\{(?=\s|\}|$)')
    for path in ours.parent.rglob("*"):
        if path == ours or not path.is_file():
            continue
        text = re.sub(r"(?m)#.*$", "", path.read_text(encoding="utf8", errors="replace"))
        for match in header.finditer(text):
            if matches_bwrap(match[1]):
                resolved = resolved_attachment(path, match[1])
                require(not matches_bwrap(resolved), f"conflicting AppArmor attachment in {path}")


def apparmor(layout, remove):
    path = trusted(layout, PROFILE)
    exists = path.exists()
    if exists:
        require(path.is_file() and path.read_bytes() == AA_PROFILE, "refusing to replace a different AppArmor profile")
    if remove:
        if exists:
            if aa_loaded():
                run("apparmor_parser", "-R", PROFILE)
            path.unlink()
        return
    check_attachments(layout)
    check_private_binary(layout)
    if not exists:
        require(not aa_loaded(), "profile already loaded outside GD2")
        write_file(layout, PROFILE, AA_PROFILE)
    run("apparmor_parser", "-r", PROFILE)


def aa_status():
    print("  apparmor_restrict_unprivileged_userns =", SYSCTL.read_text().strip() if SYSCTL.exists() else "absent")
    print("  GD2 bwrap profile loaded =", aa_loaded() if AA_LOADED.exists() else "unavailable")


def check_codex():
    import grp
    parent = Path(CODEX).parent.lstat()
    info = Path(CODEX).lstat()
    require(stat.S_ISDIR(parent.st_mode) and parent.st_uid == 0 and stat.S_IMODE(parent.st_mode) == 0o750
            and stat.S_ISSOCK(info.st_mode) and parent.st_gid == info.st_gid == grp.getgrnam("tgcodex").gr_gid
            and stat.S_IMODE(info.st_mode) == 0o660, "check socket ownership and mode")
    run("systemctl", "is-active", "tg-triage-codex-app.socket")


def check_bus():
    result = run("loginctl", "show-user", "tglistener", "-p", "Linger", "--value", capture_output=True)
    require(result.stdout.strip() == "yes" and Path(BUS).is_socket(), "linger or user bus missing")
    as_user("tglistener", "env", "XDG_RUNTIME_DIR=/run/user/994", "systemctl", "--user", "show", "-p", "Version")


def sandbox_prefix(name):
    return [BWRAP, "--cap-drop", "ALL", "--unshare-user", "--disable-userns", "--uid", str(UIDS[name]),
            "--unshare-net", "--unshare-pid", "--unshare-ipc"]


# Executed by Ubuntu's /usr/bin/python3 inside the disposable namespace. An unavailable syscall,
# a broken probe or a mismapped uid must never be counted as a successful denial.
USERNS_PROBE = """
import errno
import os
import sys

uid = int(sys.argv[1])
if os.getuid() != uid or os.geteuid() != uid:
    sys.exit("unexpected sandbox uid")
with open("/proc/self/status") as stream:
    caps = dict(line.split(":", 1) for line in stream if ":" in line)
if any(int(caps[key], 16) for key in ("CapInh", "CapPrm", "CapEff", "CapAmb")):
    sys.exit("unexpected sandbox capabilities")
try:
    os.unshare(os.CLONE_NEWUSER)
except OSError as exc:
    if exc.errno not in (errno.ENOSPC, errno.EPERM, errno.EACCES, errno.EUSERS):
        raise
else:
    sys.exit("nested user namespace creation succeeded")
"""


def probe_userns(name):
    as_user(name, *sandbox_prefix(name), "--new-session", "--die-with-parent", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib",
            "--symlink", "usr/lib64", "/lib64", "--proc", "/proc",
            "/usr/bin/python3", "-IB", "-c", USERNS_PROBE, str(UIDS[name]))


def smoke(name):
    # Same unprivileged bwrap mounts as the actors, without any production state or egress socket.
    cmd = [*sandbox_prefix(name),
           "--new-session", "--die-with-parent", "--clearenv", "--ro-bind", "/usr", "/usr",
           "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
           "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/dev/shm",
           "--setenv", "HOME", "/tmp", "--setenv", "PLAYWRIGHT_BROWSERS_PATH", "/browsers",
           "--setenv", "PATH", "/usr/bin:/bin", "--chdir", "/tmp"]
    for path in ("/etc/fonts", "/etc/ssl/certs", "/etc/ld.so.cache"):
        cmd.extend(("--ro-bind", path, path))
    for item in ("node", "node_modules", "browsers"):
        cmd.extend(("--ro-bind", GD2 + "/" + item, "/" + item))
    result = as_user(name, *cmd, "/node", "-e", """
const {chromium} = require('/node_modules/playwright');
chromium.launch({headless:true}).then(async browser => {
  try { await browser.newPage(); console.log(process.version, browser.version()); }
  finally { await browser.close(); }
}).catch(e => { console.error(e); process.exitCode = 1 })
""")
    print(result.stdout.strip())


def seal(root):
    for item in (root, *root.rglob("*")):
        os.lchown(item, 0, 0)
        if item.is_symlink():
            require(not os.path.isabs(os.readlink(item))
                    and item.resolve(strict=True).is_relative_to(root / item.relative_to(root).parts[0]),
                    f"escaping link: {item}")
            continue
        mode = item.stat().st_mode
        require(stat.S_ISDIR(mode) or stat.S_ISREG(mode), "unexpected runtime file type")
        item.chmod(0o755 if item.is_dir() or mode & 0o111 else 0o644)


def check_seal(item):
    st = item.lstat()
    require(st.st_uid == 0 and (item.is_symlink() or not st.st_mode & 0o6022), "unsealed " + str(item))


def verify_runtime(layout):
    root = trusted(layout, GD2)
    for name in ("node", "node_modules", "browsers", "package.json", "proxy.py", "MANIFEST.json", "bin/bwrap",
                 *("kit/" + k for k in KIT)):
        require(trusted(layout, GD2 + "/" + name).exists(), "missing " + name)
    for item in root.rglob("*"):
        check_seal(item)
    expected = json.loads((root / "MANIFEST.json").read_bytes())
    actual = manifest(root)
    del actual["MANIFEST.json"]
    require(actual == expected, "runtime manifest mismatch")


def require_idle():
    listing = ("list-units", "--no-legend", "--no-pager", "--plain",
               "--state=active,activating,reloading,deactivating")
    active = run("systemctl", *listing, "tg-gd2-*", capture_output=True)
    require(not active.stdout.strip(), "stop all tg-gd2-* units before staging")
    if Path(BUS).is_socket():
        editors = as_user("tglistener", "env", "XDG_RUNTIME_DIR=/run/user/994", "systemctl", "--user",
                          *listing, "tg-editor-*")
        require(not editors.stdout.strip(), "stop all tg-editor-* units before staging")
    else:
        state = run("systemctl", "show", "-p", "ActiveState", "--value", "user@994.service", capture_output=True)
        require(state.stdout.strip() in ("inactive", "failed"), "cannot inspect tglistener user units")


def check_source(source, listener_stage):
    require(listener_stage, "set LISTENER_STAGE or pass --listener-stage")
    build = json.loads((Path(listener_stage) / "build.json").read_bytes())
    git = ("git", "-C", str(source))
    commit = run(*git, "rev-parse", "HEAD", capture_output=True).stdout.strip()
    require(re.fullmatch("[0-9a-f]{40}", commit) and build["service"] == "listener" and build["commit"] == commit,
            "checkout HEAD must match the Listener build.json commit")
    run(*git, "diff", "--quiet", "HEAD", "--", "listener/editor", "deploy/gd2", "systemd")
    print("  Listener commit", commit)


def stage(layout, source, runtime, listener_stage):
    require_idle()
    check_source(source, listener_stage)
    check_attachments(layout)
    dest = trusted(layout, GD2)
    require(not dest.exists() or (dest / "MANIFEST.json").is_file(), "unmanaged GD2 tree")
    for name in ("node_modules", "browsers", "package.json"):
        require(not (runtime / name).is_symlink() and (runtime / name).exists(), "missing or linked " + name)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".gd2-") as work:
        root = Path(work) / "new"
        (root / "kit").mkdir(parents=True)
        for name in ("node_modules", "browsers"):
            print("  copy", runtime / name)
            shutil.copytree(runtime / name, root / name, symlinks=True, copy_function=shutil.copy)
        shutil.copy(runtime / "package.json", root / "package.json")
        shutil.copy(NODE, root / "node")
        shutil.copy(source / "deploy/gd2/proxy.py", root / "proxy.py")
        for name in KIT:
            print("  kit", name)
            shutil.copy(source / "listener/editor" / name, root / "kit" / name)
        seal(root)
        # Keep this copy root-only until install has created and verified its dedicated group.
        (root / "bin").mkdir(mode=0o755)
        (root / "bin").chmod(0o755)
        shutil.copyfile(BWRAP_SOURCE, root / "bin/bwrap")
        (root / "bin/bwrap").chmod(0o700)
        (root / "MANIFEST.json").write_text(json.dumps(manifest(root), indent=1, sort_keys=True) + "\n")
        (root / "MANIFEST.json").chmod(0o444)
        previous = Path(work) / "old"
        require_idle()
        if dest.exists():
            dest.rename(previous)
        try:
            root.rename(dest)
            verify_runtime(layout)
        except BaseException:
            if dest.exists():
                dest.rename(root)
            if previous.exists():
                previous.rename(dest)
            raise


def install(layout):
    check_session(layout)
    check_vault(layout, create=True)
    check_attachments(layout)
    verify_runtime(layout)
    here = SOURCE / "systemd"
    for name in UNITS:
        content = (here / name).read_text(encoding="utf8")
        require("[Install]" not in content and "WantedBy=" not in content, "unexpected enablement")
        write_file(layout, f"{UNIT_DIR}/{name}", content.encode())
    write_file(layout, TMPFILES, (here / "tg-gd2-tmpfiles.conf").read_text().encode())
    run("systemd-tmpfiles", "--create", TMPFILES)
    check_directories(layout)
    configure_bwrap(layout)
    listener_mask(layout)
    ctl("daemon-reload")
    run("loginctl", "enable-linger", "tglistener")


def approval(layout, policy, actions, *, install=False):
    values = grant.load_json(policy), grant.load_json(actions)
    grant.validate(*values)
    if install:
        identity = values[0]["approval"]
        for folder in ("/var/lib/gd2play/claims", VAULT + "/worker/claims"):
            require(not any(p.name.startswith(identity + "-") for p in layout.real(folder).iterdir()),
                    "approval already claimed in " + folder)
        for receipt in layout.real(VAULT + "/worker/receipts").iterdir():
            meta = receipt.lstat()
            require(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1, "unexpected vault receipt")
            require(grant.load_json(receipt)["ticket"]["approval"] != identity,
                    "approval already recorded in worker receipts")
        for path, value in zip((POLICY, ACTIONS), values):
            payload = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()
            require(len(payload) <= 1 << 20, "approval file exceeds actor limit")
            write_file(layout, path, payload)


def install_state(layout, args):
    cfg = settings(layout, enabled=False)
    files = check_state_files(args.qa, args.writer, args.nexora, cfg.actor)
    if getattr(args, "staff", None):
        files["staff.json"] = staff_payload(args.staff, files["nexora.json"])
    else:
        require(not os.path.lexists(layout.real(STATE + "/staff.json")),
                "clear old Staff state before installing without --staff")
    check_tmpfs(layout)
    check_listener_mask(layout)
    for name, payload in files.items():
        write_file(layout, STATE + "/" + name, payload, 0o600, ALL_AUTH[name])


def readiness(layout):
    cfg = settings(layout, enabled=True)
    print("  publish =", cfg.publish)
    db = Path(cfg.listener_db_path)
    require(db.is_file() and db.resolve() == db, "missing or linked Listener DB")
    as_user("tglistener", "test", "-r", cfg.listener_db_path)
    approval(layout, trusted(layout, POLICY), trusted(layout, ACTIONS))
    paths = []
    for name, uid in AUTH.items():
        path = layout.real(STATE + "/" + name)
        info = path.lstat()
        require(info.st_uid == uid and stat.S_IMODE(info.st_mode) == 0o600, "bad state permissions: " + name)
        paths.append(path)
    states = check_state_files(*paths, cfg.actor)
    staff = layout.real(STATE + "/staff.json")
    if os.path.lexists(staff):
        info = staff.lstat()
        require(info.st_uid == ALL_AUTH["staff.json"] and stat.S_IMODE(info.st_mode) == 0o600,
                "bad state permissions: staff.json")
        staff_payload(staff, states["nexora.json"])


def start_actors(layout):
    ctl("start", *SOCKETS, *ACTORS)
    paths = [layout.real(STATE + "/" + name) for name in
             ("gd2play/actor.sock", "gd2store/actor.sock", "github.sock", "nexora.sock")]
    for _ in range(100):
        if all(path.is_socket() for path in paths):
            for unit in (*ACTORS, *SOCKETS):
                ctl("is-active", unit)
            return
        time.sleep(0.1)
    raise Refuse("actor/proxy sockets not ready")


def stop():
    ctl("stop", *UNITS)
    # Transient editors live outside the worker cgroup and could retain mounted credentials.
    if Path(BUS).is_socket():
        as_user("tglistener", "env", "XDG_RUNTIME_DIR=/run/user/994", "systemctl", "--user", "stop",
                "tg-editor-*.service")


def clear_state(layout):
    trusted(layout, STATE)
    failed = []
    for name in ALL_AUTH:
        print("  remove", name)
        try:
            layout.real(STATE + "/" + name).unlink(missing_ok=True)
        except OSError:
            failed.append(name)
    require(not failed, "unable to remove state files: " + ", ".join(failed))


def status():
    for unit in UNITS:
        result = ctl("is-active", unit, check=False, capture_output=True)
        print(unit, result.stdout.strip() or "unknown")
    for name in ALL_AUTH:
        print(name, "present" if (Path(STATE) / name).is_file() else "absent")


def checks(layout):
    yield "service users and groups", lookup_users
    yield "Telegram session matches worker mask", lambda: check_session(layout)
    yield "shared model lock permissions", check_model_lock
    yield "vault parent permissions", lambda: check_vault(layout)
    yield "Listener and Admin cannot access browser state", lambda: check_listener_mask(layout)
    yield "AppArmor state", aa_status
    yield "system Node", lambda: run(NODE, "--version")
    yield "main venv readable by play", lambda: as_user("gd2play", PYTHON, "-IB", "-c", "import tg_triage.gd2_session")
    yield "vault actor with Pillow and capture_sha", lambda: as_user(
        "gd2store", PYTHON, "-IB", "-c", "from tg_triage import bug_vault; from tg_triage.gd2_session import upload_read")
    yield "Codex socket", check_codex
    yield "linger and user bus", check_bus
    yield "directory permissions, ancestors and tmpfs", lambda: check_directories(layout)
    yield "private bwrap attachments", lambda: check_attachments(layout)
    yield "sealed runtime and private bwrap", lambda: verify_runtime(layout)
    yield "private bwrap and user manager group", lambda: check_bwrap(layout)
    for user in BWRAP_USERS:
        yield f"bwrap uid {UIDS[user]} preserved and nested userns denied", lambda user=user: probe_userns(user)
    for user in BWRAP_USERS:
        yield f"offline Chromium launch uid {UIDS[user]}", lambda user=user: smoke(user)


def steps(args, layout):
    command = args.command
    if command == "preflight":
        yield from checks(layout)
    elif command == "apparmor":
        yield f"{args.action} {PROFILE}", lambda: apparmor(layout, args.action == "remove")
    elif command == "stage":
        yield f"seal {args.playwright} and {args.source}/listener/editor in {GD2}", lambda: stage(
            layout, args.source, args.playwright, args.listener_stage)
    elif command == "install":
        yield "service users and groups", lookup_users
        yield "install static units, tmpfiles, directories, reload and enable linger for tglistener", lambda: install(layout)
        if args.policy:
            yield "install approved capture policy and planner actions", lambda: approval(
                layout, args.policy, args.actions, install=True)
    elif command == "install-state":
        yield "validate company sessions and install three private states in tmpfs", lambda: install_state(layout, args)
    elif command == "start":
        yield from checks(layout)
        yield "check enabled config, policy window and installed state", lambda: readiness(layout)
        yield "start proxy sockets and actors and wait for sockets", lambda: start_actors(layout)
        if not args.actors_only:
            yield "start " + MAIN, lambda: ctl("start", MAIN)
    elif command == "status":
        yield "GD2 status", status
    else:
        if command == "rollback":
            yield "remove all browser state before stopping units", lambda: clear_state(layout)
        yield "stop worker, actors, proxies and transient editors", stop
        if command == "rollback":
            yield "disable GD2 units", lambda: ctl("disable", *UNITS)
            yield "remove Listener and Admin isolation drop-ins", lambda: listener_mask(layout, remove=True)
            yield "revoke private bwrap and remove its managed group", lambda: configure_bwrap(layout, remove=True)
            if args.remove_linger:
                yield "disable tglistener linger", lambda: run("loginctl", "disable-linger", "tglistener")
            if args.remove_apparmor:
                yield "remove GD2 AppArmor profile", lambda: apparmor(layout, True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("preflight", "apparmor", "stage", "install", "install-state", "start", "stop", "status", "rollback"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS)
        if name == "apparmor":
            cmd.add_argument("action", choices=["install", "remove"])
        elif name == "stage":
            cmd.add_argument("--source", type=Path, default=SOURCE)
            cmd.add_argument("--playwright", type=Path, default=RUNTIME)
            cmd.add_argument("--listener-stage", type=Path, default=os.environ.get("LISTENER_STAGE"))
        elif name == "install":
            cmd.add_argument("--policy", type=Path)
            cmd.add_argument("--actions", type=Path)
        elif name == "install-state":
            cmd.add_argument("--staff", type=Path)
            for option in ("qa", "writer", "nexora"):
                cmd.add_argument("--" + option, type=Path, required=True)
        elif name == "start":
            cmd.add_argument("--actors-only", action="store_true")
        elif name == "rollback":
            cmd.add_argument("--remove-linger", action="store_true")
            cmd.add_argument("--remove-apparmor", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "install" and bool(args.policy) != bool(args.actions):
        parser.error("provide both --policy and --actions")
    failed = False
    for label, action in [("root on gw-01", need_root), *steps(args, Layout())]:
        print("DRY RUN" if args.dry_run else "STEP", label, flush=True)
        if args.dry_run:
            continue
        try:
            action()
        except (Refuse, OSError, ValueError, KeyError, ImportError, subprocess.SubprocessError) as exc:
            print(f"FAIL {label}: {exc}", file=sys.stderr)
            failed = True
            if (action is need_root or args.command not in ("preflight", "rollback")
                    or label.startswith(("sealed runtime", "private bwrap"))):
                break
        else:
            print("PASS", label)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
