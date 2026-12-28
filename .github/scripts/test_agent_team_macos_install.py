"""Real LaunchAgents on an empty disposable macOS runner, no sudo or external accounts."""
import fcntl
import http.client
import json
import os
from pathlib import Path
import pty
import secrets
import select
import socket
import sqlite3
import subprocess
import sys
import termios
import time

SCRIPT = Path(__file__).resolve().parents[2] / "deploy/agent-team/install-agent-team-macos.sh"
CMD = ["/bin/bash", str(SCRIPT)]
ROOT = Path.home() / "Library/Application Support/AgentTeam"
AGENTS = Path.home() / "Library/LaunchAgents"
LABELS = ("agent-team", "agent-team-admin")
DOMAIN = f"gui/{os.getuid()}"
BIND = "127.0.0.1:8788"
PASSWORD = secrets.token_urlsafe(32)


def run(*args, fails=False):
    result = subprocess.run([*CMD, *args], text=True, capture_output=True, timeout=240)
    output = result.stdout + result.stderr
    assert PASSWORD not in output
    print(output)
    assert bool(result.returncode) == fails, args
    return output


def first_install():
    pid, fd = pty.fork()
    if pid == 0:
        os.execv(CMD[0], [*CMD, "install", "--dia-chi", "127.0.0.1", "--cong-admin", "8788", "--cong-may", "8790"])
    log = b""
    prompts = 0
    deadline = time.monotonic() + 240
    try:
        while True:
            if time.monotonic() >= deadline:
                os.kill(pid, 9)
                raise TimeoutError("install")
            if not select.select([fd], [], [], 1)[0]:
                continue
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            log += chunk
            if log.endswith(b"password: ") and prompts < 2:
                assert not termios.tcgetattr(fd)[3] & termios.ECHO
                os.write(fd, PASSWORD.encode() + b"\n")
                prompts += 1
    finally:
        os.close(fd)
    assert PASSWORD.encode() not in log
    print(log.decode(errors="replace"))
    assert os.waitpid(pid, 0)[1] == 0 and prompts == 2


def request(path, cookie=None, login=False):
    conn = http.client.HTTPConnection(BIND, timeout=20)
    headers = {"Origin": "http://" + BIND, "Content-Type": "application/json"}
    if cookie:
        headers["Cookie"] = cookie
    try:
        conn.request("POST" if login else "GET", path, json.dumps({"password": PASSWORD}) if login else None, headers)
        response = conn.getresponse()
        return response.status, response.read(), response.getheader("Set-Cookie")
    finally:
        conn.close()


def check_live():
    assert request("/")[0] == 200
    assert request("/api/me")[0] == 401
    status, _, header = request("/api/login", login=True)
    assert status == 204
    cookie = header.split(";")[0]
    status, body, _ = request("/api/me", cookie)
    assert status == 200 and json.loads(body)["agent_team_only"] is True
    assert request("/api/secrets", cookie)[0] == 404
    status, body, _ = request("/api/agent-team", cookie)
    assert status == 200 and json.loads(body)["configured"]
    bots = json.loads(body)["bo_chay"]["bot"]
    assert "cong-may" not in bots
    assert all(bots[b]["trang_thai"] == "dang-chay" for b in ("listener", "ba", "dev", "qa", "giao", "dieu-phoi"))
    assert "OK" in run("status")


def check_off():
    for label in LABELS:
        assert not (AGENTS / (label + ".plist")).exists()
        assert subprocess.run(["launchctl", "print", f"{DOMAIN}/{label}"], capture_output=True).returncode


def lifecycle():
    run("install", "--dia-chi", "0.0.0.0", fails=True)
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 8788))
        busy.listen()
        run("install", fails=True)
    assert not (ROOT / "releases").exists()
    with (ROOT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run("install", fails=True)
    first_install()
    current, previous, staged = [ROOT / name for name in ("current", "previous", "staged")]
    password = ROOT / "config/secrets/admin-password"
    assert not current.is_symlink() and staged.is_dir()
    check_off()
    for path in (ROOT, ROOT / "data", ROOT / "config", password.parent):
        assert path.stat().st_mode & 0o777 == 0o700
    files = [password, ROOT / "config/admin.toml", ROOT / "config/settings.json"]
    original = [p.read_bytes() for p in files]
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in files)
    assert original[0].startswith(b"scrypt$") and PASSWORD.encode() not in original[0]
    run("enable")
    first = current.resolve(strict=True)
    check_live()
    run("install")
    assert current.resolve() == first
    (staged / "agent-team/bots/run.mjs").write_text("process.exit(42)\n")
    run("enable", fails=True)
    assert current.resolve() == first and not staged.is_symlink()
    check_live()
    run("install")
    second = staged.resolve(strict=True)
    assert current.resolve() == first and second != first
    run("enable")
    assert current.resolve() == second and previous.resolve() == first
    check_live()
    run("rollback")
    assert current.resolve() == first
    check_live()
    db = sqlite3.connect(sorted((ROOT / "data/backups").glob("*.sqlite"))[-1])
    try:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        db.close()
    run("disable")
    check_off()
    run("enable")
    check_live()
    run("remove")
    check_off()
    assert not (ROOT / "releases").exists() and (ROOT / "data/team.sqlite").is_file()
    assert original == [p.read_bytes() for p in files]
    for log in (ROOT / "data").glob("*.log"):
        assert PASSWORD.encode() not in log.read_bytes()


if __name__ == "__main__":
    if sys.platform != "darwin" or os.getenv("GITHUB_ACTIONS") != "true" or os.path.lexists(ROOT):
        sys.exit("Requires a disposable clean macOS runner.")
    check_off()
    try:
        lifecycle()
    except BaseException:
        if ROOT.is_dir():
            run("disable")
        raise
    print("MACOS_INSTALL_E2E_PASS")
