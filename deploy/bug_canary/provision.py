"""Root-only provisioning for the Bug canary on gw-01 (second Listener process, `--bug-grant`).

  preflight | stage --source CHECKOUT --playwright DIR | install-units | install-state --qa F --writer F --nexora F
  start | stop | status | rollback

Every step prints PASS/FAIL, is safe to repeat, and refuses to touch the main service: tg-triage*.service,
/opt/agentfleet/listener, /etc/tg-triage/listener.toml (see `forbidden`). Run as `python3 deploy/bug_canary/provision.py ...`
(run by path, next to the proxy and grant tools in deploy/bug_canary/).
"""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import socket
import stat
import subprocess
import sys
import tempfile

OPT = "/opt/agentfleet/tg-bug"
GD2 = "/opt/agentfleet/gd2"
STATE = "/run/tg-bug"                       # editor_live.STATE
GRANT = "/etc/tg-triage/bug-grant.json"     # editor_live.GRANT
POLICY = "/etc/tg-triage/bug-capture.json"  # bug_actor.POLICY
CONFIG = "/etc/tg-triage/bug-listener.toml"
ENV_FILE = "/etc/tg-triage/bug.env"
UNIT_DIR = "/etc/systemd/system"
TMPFILES = "/etc/tmpfiles.d/tg-bug.conf"
WHEELS = "/var/cache/agentfleet/wheels"
VAULT = "/data/agentfleet/gd2-evidence/bug-canary"   # bug_vault / bug_actor evidence root
UIDS = {"tglistener": 994, "gd2play": 966, "gd2store": 967}   # editor_live.load, bug_actor.UIDS
KIT = ("editor.mjs", "live.mjs", "boundary.mjs", "capture.mjs")  # editor_live.load pins three; bug_actor binds capture.mjs
SOCKETS = ("tg-bug-github-proxy.socket", "tg-bug-nexora-proxy.socket")
ACTORS = ("tg-bug-gd2store.service", "tg-bug-gd2play.service")
MAIN = "tg-bug.service"
UNITS = (MAIN, *ACTORS, *SOCKETS, "tg-bug-github-proxy.service", "tg-bug-nexora-proxy.service")
# State files of `install-state`: name -> (owner uid, required: user_session cookie check). qa/writer 994, nexora 966.
AUTH = {"qa.json": UIDS["tglistener"], "writer.json": UIDS["tglistener"], "nexora.json": UIDS["gd2play"]}
FORBIDDEN = ("/opt/agentfleet/listener", "/etc/tg-triage/listener.toml", "/etc/agentfleet", "/var/lib/agentfleet",
             "/etc/tg-triage/secrets")
FORBIDDEN_GLOBS = ("/etc/systemd/system/tg-triage*", "/etc/systemd/system/tg-triage*/*")


class Refuse(RuntimeError):
    pass


def forbidden(path):
    # Collapse "..", "." and duplicate slashes first so /etc/tg-bug/../tg-triage/listener.toml is caught too.
    p = PurePosixPath(os.path.normpath("/" + str(path).lstrip("/")).replace("\\", "/"))
    if p.parent != p and any(part == ".." for part in PurePosixPath(str(path)).parts):
        return True
    return (any(p == PurePosixPath(f) or PurePosixPath(f) in p.parents for f in FORBIDDEN)
            or any(fnmatch.fnmatchcase(str(p), g) for g in FORBIDDEN_GLOBS)
            or any(part.startswith("tg-triage") and part.endswith((".service", ".socket", ".timer")) for part in p.parts))


def guard(path):
    if forbidden(path):
        raise Refuse("refusing to touch main service path: " + str(path))
    return path


class Layout:
    """Maps logical absolute paths onto `root` (a fake tree in tests). All writes go through guard()."""

    def __init__(self, root="/"):
        self.root = Path(root)

    def real(self, path):
        return self.root / str(guard(path)).lstrip("/")


def ancestor_problems(layout, path, owner_uid=0):
    """Every existing component of `path` must be a non-symlink owned by owner_uid and not group/other-writable
    (what editor_live._pinned demands of the grant, node, node_modules, browsers, kit and /run/tg-bug)."""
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


def user_sessions(state):
    return [c["value"] for c in state.get("cookies", []) if c.get("name") == "user_session"
            and c.get("domain") in ("github.com", ".github.com")]


def read_state(path):
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 2**20:
        raise Refuse(f"{path}: not a regular file of 1 byte..1 MiB")
    data = json.loads(Path(path).read_bytes())
    if type(data) is not dict or type(data.get("cookies")) is not list or type(data.get("origins")) is not list:
        raise Refuse(f"{path}: not a storageState (cookies/origins)")
    return data


def check_state_files(qa, writer, nexora):
    """qa and writer: exactly one github user_session each, and different accounts. nexora: a storageState."""
    values = []
    for label, path in (("qa", qa), ("writer", writer)):
        sessions = user_sessions(read_state(path))
        if len(sessions) != 1 or not sessions[0]:
            raise Refuse(f"{label}: expected exactly one github.com user_session cookie")
        values.append(sessions[0])
    if values[0] == values[1]:
        raise Refuse("qa and writer share a session: they must be two different GitHub accounts")
    read_state(nexora)


def install_file(layout, source, logical, uid, mode, *, chown=None):
    """Copy atomically: temp file in the destination folder (mode first, then owner), then rename."""
    chown = chown or (lambda p, u, g: os.chown(p, u, g))
    dest = layout.real(logical)
    fd, name = tempfile.mkstemp(dir=dest.parent, prefix=".new-")
    try:
        with os.fdopen(fd, "wb") as out, open(source, "rb") as src:
            shutil.copyfileobj(src, out)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(name, mode)
        chown(name, uid, -1)
        os.replace(name, dest)
    except BaseException:
        if os.path.exists(name):
            os.unlink(name)
        raise


# ---- command plumbing -------------------------------------------------------------------------------------------
FAILED = []


def say(ok, text):
    print(("PASS " if ok else "FAIL ") + text, flush=True)
    if not ok:
        FAILED.append(text)
    return ok


def step(text, action):
    try:
        action()
    except (Refuse, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        return say(False, f"{text}: {error}")
    return say(True, text)


def run(*cmd, check=True, **kwargs):
    return subprocess.run(cmd, check=check, text=True, stdin=subprocess.DEVNULL, **kwargs)


def ctl(*args, check=True, **kwargs):
    """systemctl, limited to tg-bug* units."""
    for arg in args:
        if "tg-triage" in arg or (arg.endswith((".service", ".socket")) and not arg.startswith("tg-bug")):
            raise Refuse("refusing systemctl on " + arg)
    return run("systemctl", *args, check=check, **kwargs)


def require(ok, message):
    if not ok:
        raise Refuse(message)


def need_root():
    if os.geteuid() != 0 or socket.gethostname().split(".")[0] != "gw-01":
        raise Refuse("must run as root on gw-01")


def readable_by_actors(path):
    """Every directory on the way must be searchable and the file readable by uid 966 and 967 (other bits;
    they share no group with root)."""
    item = Path(path)
    if not item.exists():
        raise ValueError("missing (write the capture policy first)")
    for part in (*reversed(item.parents), item):
        mode = part.stat().st_mode
        need = stat.S_IXOTH if part != item else stat.S_IROTH
        if not mode & need:
            raise ValueError(f"{part} lacks other {'x' if part != item else 'r'}")


def no_symlink(path):
    """bug_vault.directory requires absolute() == resolve() for the evidence vault."""
    item = Path(path)
    if item.exists() and item.resolve() != item.absolute():
        raise ValueError(f"{path} resolves to {item.resolve()}")


def lookup_users():
    import pwd
    for name, uid in UIDS.items():
        if pwd.getpwnam(name).pw_uid != uid:
            raise Refuse(f"{name} is not uid {uid}")


# ---- commands ---------------------------------------------------------------------------------------------------
def preflight(layout):
    step("hostname gw-01 and uid 0", need_root)
    for tool in ("bwrap", "node", "python3", "systemctl", "systemd-tmpfiles", "runuser"):
        say(shutil.which(tool) is not None, "found " + tool)
    sysctl = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
    say(not sysctl.exists() or sysctl.read_text().strip() == "0", f"{sysctl} is 0 or absent (bwrap needs user namespaces)")
    step("users tglistener=994 gd2play=966 gd2store=967", lookup_users)
    import grp
    step("group tgcodex exists", lambda: grp.getgrnam("tgcodex"))
    step("uids 966/967 can read " + POLICY, lambda: readable_by_actors(POLICY))
    step("vault path has no symlink: " + VAULT, lambda: no_symlink(VAULT))
    say(Path("/run/user/994/bus").is_socket(), "/run/user/994/bus exists (linger on, dbus-user-session installed)")
    for path in (GRANT, GD2 + "/node", GD2 + "/kit/live.mjs", STATE, OPT + "/proxy.py"):
        problems = ancestor_problems(layout, path)
        say(not problems, "parents of " + path + " root-owned, not group/other-writable" + (": " + "; ".join(problems) if problems else ""))


def git_show(source, commit, path):
    return subprocess.run(["git", "-C", str(source), "show", f"{commit}:{path}"], check=True, capture_output=True).stdout


def write_root_file(layout, logical, data, mode):
    dest = layout.real(logical)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Fresh, unpredictable temp name created with O_EXCL: never follows a planted symlink.
    fd, name = tempfile.mkstemp(dir=dest.parent, prefix="." + dest.name + ".")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.chmod(name, mode)
        os.replace(name, dest)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def seal(directory):
    """root:root, no group/other write, for the whole tree (symlinks left alone)."""
    for base, dirs, files in os.walk(directory):
        for name in (base, *[os.path.join(base, n) for n in dirs + files]):
            os.lchown(name, 0, 0)
            if not os.path.islink(name):
                os.chmod(name, os.stat(name).st_mode & ~0o022)


def stage(layout, source, playwright):
    source, playwright = Path(source), Path(playwright)
    commit = run("git", "-C", str(source), "rev-parse", "HEAD", capture_output=True).stdout.strip()
    say(True, "source commit " + commit)
    for sub in ("node_modules", "browsers"):
        if not (playwright / sub).is_dir():
            raise Refuse(f"--playwright must contain {sub}/")
    old = os.umask(0o022)
    try:
        def venv():
            with tempfile.TemporaryDirectory() as tmp:
                run(sys.executable, str(source / "deploy/build_wheel.py"), "--service", "listener", "--commit", commit,
                    "--repo", str(source), "--stage", tmp, capture_output=True)
                wheel = next(Path(tmp).glob("*.whl"))
                python = layout.real(OPT + "/.venv/bin/python")
                if not python.exists():
                    layout.real(OPT).mkdir(parents=True, exist_ok=True)
                    run("python3", "-m", "venv", str(layout.real(OPT + "/.venv")))
                pip = [str(python), "-m", "pip", "install", "--no-index", "--find-links", WHEELS]
                run(*pip, "telethon", "agentfleet-common==1.0.0", "pillow")   # Pillow: bug_vault, not in the wheel metadata
                run(*pip, "--no-deps", "--force-reinstall", str(wheel))       # same version string on every commit
        step("venv " + OPT + "/.venv with the committed wheel", venv)
        step("proxy.py", lambda: write_root_file(layout, OPT + "/proxy.py",
                                                 git_show(source, commit, "deploy/bug_canary/proxy.py"), 0o644))

        def gd2():
            root = layout.real(GD2)
            for name in ("kit", "node_modules", "browsers", "node"):
                target = root / name
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                else:
                    target.unlink(missing_ok=True)
            root.mkdir(parents=True, exist_ok=True)
            shutil.copy2(shutil.which("node"), root / "node")
            shutil.copytree(playwright / "node_modules", root / "node_modules", symlinks=True)
            shutil.copytree(playwright / "browsers", root / "browsers", symlinks=True)
            (root / "kit").mkdir()
            for name in KIT:
                (root / "kit" / name).write_bytes(git_show(source, commit, "listener/editor/" + name))
            os.chmod(root / "node", 0o755)
            seal(root)
            os.chmod(root, 0o755)
        step("stage " + GD2 + " (node, node_modules, browsers, kit) root-owned go-w", gd2)

        def write_manifest():
            files = {**{"gd2/" + k: v for k, v in manifest(layout.real(GD2)).items()},
                     "proxy.py": sha256_file(layout.real(OPT + "/proxy.py")), "commit": commit}
            write_root_file(layout, OPT + "/MANIFEST.json", (json.dumps(files, indent=1, sort_keys=True) + "\n").encode(), 0o644)
        step("sha256 manifest " + OPT + "/MANIFEST.json", write_manifest)
    finally:
        os.umask(old)


def install_units(layout):
    here = Path(__file__).resolve().parents[2] / "systemd"

    def copy():
        for name in UNITS:
            text = (here / name).read_text(encoding="utf-8")
            if "[Install]" in text or "WantedBy" in text:
                raise Refuse(name + " must not be installable")
            write_root_file(layout, f"{UNIT_DIR}/{name}", text.encode(), 0o644)
        write_root_file(layout, TMPFILES, (here / "tg-bug-tmpfiles.conf").read_bytes(), 0o644)
    step("copy tg-bug units + tmpfiles (not enabled)", copy)
    step("systemd-tmpfiles --create", lambda: run("systemd-tmpfiles", "--create", TMPFILES))
    step("systemctl daemon-reload", lambda: ctl("daemon-reload"))


def install_state(layout, qa, writer, nexora):
    step("qa/writer: one github user_session each, different accounts; nexora: storageState",
         lambda: check_state_files(qa, writer, nexora))
    if FAILED:
        return
    step(STATE + " exists (run install-units first) and is root-owned",
         lambda: require(layout.real(STATE).is_dir() and not ancestor_problems(layout, STATE), "bad " + STATE))
    for name, source in (("qa.json", qa), ("writer.json", writer), ("nexora.json", nexora)):
        step(f"{STATE}/{name} owner {AUTH[name]} mode 0600",
             lambda name=name, source=source: install_file(layout, source, f"{STATE}/{name}", AUTH[name], 0o600))


def start(layout):
    step("grant exists", lambda: require(layout.real(GRANT).is_file(), GRANT + " missing"))
    step("policy exists", lambda: require(layout.real(POLICY).is_file(), POLICY + " missing"))
    if FAILED:
        return
    step("start proxies and actors", lambda: ctl("start", *SOCKETS, *ACTORS))

    def check_config():
        env = dict(line.split("=", 1) for line in Path(ENV_FILE).read_text().splitlines() if "=" in line and not line.startswith("#"))
        run("runuser", "-u", "tglistener", "--", "env", "GH_REPO=" + env.get("GH_REPO", ""),
            OPT + "/.venv/bin/python", "-m", "tg_triage", "check-config", "--config", CONFIG, "--bug-grant", GRANT,
            stdout=subprocess.DEVNULL)
    if step("check-config --bug-grant exits 0", check_config):
        step("start " + MAIN, lambda: ctl("start", MAIN))


def stop():
    step("stop tg-bug units", lambda: ctl("stop", MAIN, *ACTORS, *SOCKETS, "tg-bug-github-proxy.service", "tg-bug-nexora-proxy.service"))


def status():
    for unit in (MAIN, *ACTORS, *SOCKETS):
        out = ctl("is-active", unit, check=False, capture_output=True)
        say(True, f"{unit}: {out.stdout.strip() or 'unknown'}")
    say(Path(GRANT).is_file(), "grant file " + ("present" if Path(GRANT).is_file() else "absent"))


def rollback(layout):
    def drop_grant():
        layout.real(GRANT).unlink(missing_ok=True)   # first: current() refuses every write from here on
    step("delete " + GRANT + " (first)", drop_grant)
    step("stop tg-bug units", lambda: ctl("stop", MAIN, *ACTORS, *SOCKETS, "tg-bug-github-proxy.service", "tg-bug-nexora-proxy.service", check=False))
    step("stop transient editor units of tglistener", lambda: run(
        "runuser", "-u", "tglistener", "--", "env", "XDG_RUNTIME_DIR=/run/user/994", "systemctl", "--user", "stop",
        "tg-editor-*.service", check=False))
    step("remove auth files in " + STATE, lambda: [layout.real(f"{STATE}/{n}").unlink(missing_ok=True) for n in AUTH])
    step("loginctl disable-linger tglistener", lambda: run("loginctl", "disable-linger", "tglistener"))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("preflight", "install-units", "start", "stop", "status", "rollback"):
        sub.add_parser(name)
    s = sub.add_parser("stage")
    s.add_argument("--source", required=True, type=Path, help="git checkout; HEAD is built")
    s.add_argument("--playwright", required=True, type=Path, help="directory holding node_modules/ and browsers/")
    s = sub.add_parser("install-state")
    for name in ("qa", "writer", "nexora"):
        s.add_argument("--" + name, required=True, type=Path)
    args = p.parse_args(argv)
    layout = Layout("/")
    try:
        if args.command != "preflight":
            need_root()
        if args.command == "preflight":
            preflight(layout)
        elif args.command == "stage":
            stage(layout, args.source, args.playwright)
        elif args.command == "install-units":
            install_units(layout)
        elif args.command == "install-state":
            install_state(layout, args.qa, args.writer, args.nexora)
        elif args.command == "start":
            start(layout)
        elif args.command == "stop":
            stop()
        elif args.command == "status":
            status()
        else:
            rollback(layout)
    except Refuse as error:
        say(False, str(error))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
