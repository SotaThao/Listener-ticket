"""User LaunchAgents for a dedicated signed-in account. Python 3.11+."""
import argparse
from contextlib import closing
import http.client
import ipaddress
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

if sys.version_info < (3, 11):
    sys.exit("Cần Python 3.11 trở lên.")

import tomllib

SOURCE = Path(__file__).resolve().parents[2]
LIBRARY = Path.home() / "Library"
ROOT = LIBRARY / "Application Support/AgentTeam"
RELEASES = ROOT / "releases"
DATA = ROOT / "data"
CONFIG = ROOT / "config"
SETTINGS = CONFIG / "settings.json"
ADMIN = CONFIG / "admin.toml"
PASSWORD = CONFIG / "secrets/admin-password"
AGENTS = LIBRARY / "LaunchAgents"
BOT, WEB = LABELS = ("agent-team", "agent-team-admin")
TAILNET = ipaddress.IPv4Network("100.64.0.0/10")
DOMAIN = f"gui/{os.getuid()}" if sys.platform == "darwin" else None


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(host, admin, gate):
    ip = ipaddress.IPv4Address(host)
    require(ip.is_loopback or ip in TAILNET, "Chỉ dùng IPv4 loopback hoặc Tailscale.")
    for port in ((admin, gate) if gate is not None else (admin,)):
        require(type(port) is int and 1024 <= port <= 65535, "Cổng phải từ 1024 đến 65535.")
    require(admin != gate, "Hai cổng phải khác nhau.")
    return ip in TAILNET


def configuration(args):
    if SETTINGS.exists() or ADMIN.exists():
        settings = json.loads(SETTINGS.read_bytes())
        config = tomllib.loads(ADMIN.read_text(encoding="utf-8"))
        require(config["admin"]["only_agent_team"] is True and settings["home"] == str(DATA),
                "Sai chế độ Admin hoặc thư mục dữ liệu.")
        host, port = config["admin"]["bind"].rsplit(":", 1)
        gate = settings.get("cong_may")
        machine = gate["cong"] if gate else None
        remote = validate(host, int(port), machine)
        require((gate is None and not remote) or (remote and gate and machine is not None and gate["dia_chi"] == host),
                "Sai địa chỉ cổng máy.")
        return host, int(port), machine if gate else None
    require(args.command == "install", "Chưa cài đặt.")
    remote = validate(args.dia_chi, args.cong_admin, args.cong_may)
    return args.dia_chi, args.cong_admin, args.cong_may if remote else None


def private_dir(path):
    require(not path.is_symlink(), f"Không dùng liên kết cho {path}")
    path.mkdir(mode=0o700, exist_ok=True)
    require(path.stat().st_uid == os.getuid(), f"Sai chủ sở hữu {path}")
    path.chmod(0o700)


def atomic(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(content)
    os.replace(stream.name, path)


def point(name, target):
    link = ROOT / name
    if target is None:
        link.unlink(missing_ok=True)
        return
    tmp = ROOT / (name + ".new")
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(target)
    tmp.replace(link)


def release(name):
    path = ROOT / name
    if not path.is_symlink():
        require(not path.exists(), f"{name} phải là liên kết.")
        return None
    target = path.resolve(strict=True)
    require(target.parent == RELEASES and target.is_dir(), f"Sai liên kết {name}.")
    return target


def plist(rel, label, tools):
    node, git, _ = tools
    python = str(rel / ".venv/bin/python")
    home = DATA / ".home"
    paths = [str(Path(tool).parent) for tool in tools]
    env = {
        "PATH": ":".join(dict.fromkeys([str(rel / ".venv/bin"), *paths, "/opt/homebrew/bin",
                                       "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"])),
        "HOME": str(home), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1", "PYTHONSAFEPATH": "1", "NODE_NO_WARNINGS": "1",
    }
    if label == BOT:
        argv = [node, str(rel / "agent-team/bots/run.mjs"), str(SETTINGS), "tat-ca"]
        env.update(AGENT_TEAM_PYTHON=python, NODE_ENV="production", MICROBIG_GIT=git,
                   GH_NO_UPDATE_NOTIFIER="1", XDG_CONFIG_HOME=str(home / ".config"))
    else:
        argv = [python, str(rel / "macos_admin.py"), "serve", str(ADMIN)]
        env.update(AGENT_TEAM_ONLY="1", AGENT_TEAM_NODE=node, AGENT_TEAM_FILE=str(DATA / "team.sqlite"),
                   AGENT_TEAM_PROGRAM=str(rel / "agent-team/core/owner.mjs"),
                   PYTHONPATH=str(rel / "listener/src"))
    return plistlib.dumps({
        "Label": label, "ProgramArguments": argv, "EnvironmentVariables": env,
        "WorkingDirectory": str(rel), "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 10, "ExitTimeOut": 30, "Umask": 0o077,
        "SoftResourceLimits": {"Core": 0}, "StandardErrorPath": str(DATA / (label + ".log")),
    })


def ctl(*args, check=True):
    return subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True, check=check)


def pid(label):
    result = ctl("print", f"{DOMAIN}/{label}", check=False)
    match = re.search(r"^\s*pid = (\d+)", result.stdout, re.M)
    return int(match[1]) if match else 0


def alive(process):
    if not process:
        return False
    try:
        os.kill(process, 0)
        return True
    except ProcessLookupError:
        return False


def stop():
    # A matching label alone does not prove this installation owns a job.
    for label in LABELS:
        path = AGENTS / (label + ".plist")
        require(not path.is_symlink(), f"Liên kết lạ {path}")
        if path.exists():
            job = plistlib.loads(path.read_bytes())
            require(job["Label"] == label and Path(job["WorkingDirectory"]).parent == RELEASES,
                    f"LaunchAgent khác đang dùng {label}.")
        elif ctl("print", f"{DOMAIN}/{label}", check=False).returncode == 0:
            raise RuntimeError(f"Không xác định được chủ dịch vụ {label}.")
    for label in reversed(LABELS):
        path = AGENTS / (label + ".plist")
        target = f"{DOMAIN}/{label}"
        if ctl("print", target, check=False).returncode == 0:
            process = pid(label)
            ctl("bootout", target)
            # bootout can return before the old service releases its socket.
            for _ in range(175):
                if not alive(process) and ctl("print", target, check=False).returncode:
                    break
                time.sleep(0.2)
            else:
                raise RuntimeError(f"Chưa dừng {label}.")
        path.unlink(missing_ok=True)


def preflight_ports(address, upgrading=False):
    host, port, gate = address
    for label, number in ((WEB, port), (BOT, gate)):
        if number is None or (upgrading and pid(label)):
            continue
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, number))
                sock.listen()
            except OSError as exc:
                raise RuntimeError(f"Không thể mở {host}:{number}") from exc


def health(address, since=0):
    host, port, gate = address
    try:
        state = json.loads((DATA / "trang-thai.json").read_bytes())
        now = time.time() * 1000
        needed = ["listener", "ba", "dev", "qa", "giao", "dieu-phoi"]
        if gate:
            needed.append("cong-may")
        if not (state["pid"] and state["pid"] == pid(BOT) and pid(WEB)
                and since <= state["bat_dau"] <= state["nhip"] - 2000
                and 0 <= now - state["nhip"] <= 15000
                and all(state["bot"][b]["trang_thai"] == "dang-chay" for b in needed)):
            return False
        for path, code in (("/", 200), ("/api/me", 401)):
            with closing(http.client.HTTPConnection(host, port, timeout=2)) as conn:
                conn.request("GET", path)
                if conn.getresponse().status != code:
                    return False
        if gate:
            socket.create_connection((host, gate), timeout=2).close()
        return True
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        return False


def start(rel, address):
    preflight_ports(address)
    since = int(time.time() * 1000)
    for label in LABELS:
        path = AGENTS / (label + ".plist")
        atomic(path, (rel / path.name).read_bytes())
        target = f"{DOMAIN}/{label}"
        ctl("enable", target)
        ctl("bootstrap", DOMAIN, str(path))
        if not pid(label):
            ctl("kickstart", target)
    for _ in range(60):
        if health(address, since):
            return
        time.sleep(0.5)
    raise RuntimeError(f"Bản {rel.name} không lên được. Xem {DATA}/*.log.")


def backup():
    db = DATA / "team.sqlite"
    if not db.exists():
        return
    folder = DATA / "backups"
    private_dir(folder)
    out = folder / f"team-{time.time_ns()}.sqlite"
    with closing(sqlite3.connect(db)) as src, closing(sqlite3.connect(out)) as dst:
        src.backup(dst)
    for old in sorted(folder.glob("team-*.sqlite"))[:-5]:
        old.unlink()


def activate(command, address):
    current, previous, staged = map(release, ("current", "previous", "staged"))
    target = previous if command == "rollback" else staged or current
    require(target, "Không có bản phù hợp.")
    check_admin(target, "check")
    AGENTS.mkdir(exist_ok=True)
    # If stopped between the two link updates and removing staged, previous
    # still names the last known good release.
    if target == staged == current and previous and previous != current:
        current, previous = previous, None
    running = any(map(pid, LABELS))
    stop()
    try:
        backup()
        start(target, address)
        if current != target:
            point("previous", current)
            point("current", target)
        if target == staged:
            point("staged", None)
    except BaseException:
        stop()
        point("current", current)
        point("previous", previous)
        if current and target == staged and target != current:
            point("staged", None)
        if running and current:
            print("Đang quay về bản trước.", file=sys.stderr)
            start(current, address)
        raise
    keep = set(map(release, ("current", "previous", "staged")))
    for rel in RELEASES.glob("release-*"):
        if rel not in keep and rel.is_dir() and not rel.is_symlink():
            shutil.rmtree(rel)
    print(f"Đã bật {target.name}. Admin http://{address[0]}:{address[1]}/")


def check_admin(rel, action):
    job = plistlib.loads((rel / "agent-team-admin.plist").read_bytes())
    python, script, _, config = job["ProgramArguments"]
    subprocess.run([python, script, action, config], env=job["EnvironmentVariables"], check=True)


def install(address):
    host, port, gate = address
    tools = []
    for name in ("node", "git", "gh"):
        path = shutil.which(name)
        require(path and os.path.isabs(path), f"Thiếu {name} trong PATH.")
        tools.append(path)
        subprocess.run([path, "--version"], check=True)
    subprocess.run([tools[0], "-e", """
        const [major, minor] = process.versions.node.split('.').map(Number)
        if (major < 22 || (major === 22 && minor < 13)) process.exit(1)
        require('node:sqlite')
    """], check=True)
    require(len(os.fsencode(DATA / "telegram.sock")) <= 100, "Đường dẫn socket Telegram quá dài.")
    require(shutil.disk_usage(LIBRARY).free >= 512 * 1024**2, "Cần 512 MB trống.")
    power = subprocess.run(["/usr/bin/pmset", "-g", "custom"], capture_output=True, text=True)
    if power.returncode or re.search(r"^\s*sleep\s+[1-9]", power.stdout, re.M):
        print("Kiểm tra chế độ ngủ bằng pmset -g custom. Máy ngủ sẽ ngắt dịch vụ.", file=sys.stderr)
    preflight_ports(address, upgrading=True)
    for directory in (RELEASES, DATA, DATA / ".home", CONFIG, PASSWORD.parent):
        private_dir(directory)
    rel = Path(tempfile.mkdtemp(prefix="release-", dir=RELEASES))
    try:
        for folder in ("agent-team", "listener/src/tg_triage", "listener/gd2-native"):
            shutil.copytree(SOURCE / folder, rel / folder, symlinks=True,
                            ignore=shutil.ignore_patterns("test", "__pycache__", "node_modules", ".env*"))
        shutil.copyfile(Path(__file__).with_name("macos_admin.py"), rel / "macos_admin.py")
        subprocess.run([tools[0], "--check", rel / "agent-team/bots/run.mjs"], check=True)
        subprocess.run([sys.executable, "-I", "-m", "venv", rel / ".venv"], check=True)
        python = rel / ".venv/bin/python"
        subprocess.run([python, "-I", "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
                        "telethon>=1.45,<2", "Pillow==13.0.0"], check=True)
        subprocess.run([python, "-I", "-B", "-c", "import telethon, PIL, pyaes, rsa, pyasn1"], check=True)
        for label in LABELS:
            path = rel / (label + ".plist")
            atomic(path, plist(rel, label, tools))
            subprocess.run(["/usr/bin/plutil", "-lint", path], check=True)
        if not SETTINGS.exists():
            settings = {"home": str(DATA), "models": str(CONFIG / "models.json"), "sandbox": "/usr/bin/false"}
            if gate:
                settings["cong_may"] = {"dia_chi": host, "cong": gate}
            atomic(SETTINGS, (json.dumps(settings, indent=2) + "\n").encode())
            secrets = json.dumps(str(PASSWORD.parent), ensure_ascii=False)
            atomic(ADMIN, (f'[admin]\nbind = "{host}:{port}"\nonly_agent_team = true\n'
                           f'\n[secrets]\ndir = {secrets}\n').encode())
        else:
            print("Giữ nguyên cấu hình hiện có.")
        check_admin(rel, "setup")
        point("staged", rel)
    except BaseException:
        shutil.rmtree(rel)
        raise
    print(f"Đã chuẩn bị {rel.name}. Chạy enable để bật Admin http://{host}:{port}/")


def main():
    import fcntl
    require(sys.platform == "darwin" and os.getuid() != 0, "Chạy trên macOS, không dùng sudo.")
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("install")
    setup.add_argument("--dia-chi", default="127.0.0.1")
    setup.add_argument("--cong-admin", type=int, default=8788)
    setup.add_argument("--cong-may", type=int, default=8790)
    for name in ("enable", "rollback", "disable", "status", "remove"):
        commands.add_parser(name)
    args = parser.parse_args()
    ctl("print", DOMAIN)
    if args.command == "install":
        validate(args.dia_chi, args.cong_admin, args.cong_may)
    private_dir(ROOT)
    with (ROOT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for path in (CONFIG, PASSWORD.parent, PASSWORD, SETTINGS, ADMIN, RELEASES, DATA, AGENTS):
            require(not path.is_symlink(), f"Không dùng liên kết cho {path}")
        if args.command in ("disable", "remove"):
            stop()
            if args.command == "remove":
                for name in ("current", "previous", "staged"):
                    point(name, None)
                if RELEASES.exists():
                    shutil.rmtree(RELEASES)
                print(f"Giữ nguyên {CONFIG} và {DATA}.")
            return
        for path in (PASSWORD, SETTINGS, ADMIN):
            if path.exists():
                require(path.is_file() and path.stat().st_uid == os.getuid() and
                        path.stat().st_mode & 0o777 == 0o600, f"Cần quyền 0600 cho {path}")
        if args.command == "status":
            for name in ("current", "previous", "staged"):
                print(name, release(name) or "-")
            for label in LABELS:
                print(label, "PID", pid(label))
            if ADMIN.exists():
                address = configuration(args)
                print(f"http://{address[0]}:{address[1]}/", "OK" if health(address) else "Chưa sẵn sàng")
        elif args.command == "install":
            install(configuration(args))
        else:
            activate(args.command, configuration(args))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
