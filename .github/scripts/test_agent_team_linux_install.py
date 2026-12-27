"""End-to-end Linux installation test for the agent-team package on a disposable CI VM.

Exercises real systemd units, bubblewrap sandbox, PTY admin-passwd input, HTTP Admin UI,
supervisor request queue (against a local 127.0.0.1 fake Telegram server), upgrade,
auto-rollback on a broken release, manual rollback, restart, disable, remove, and legacy
coexistence guarantees.
"""

from __future__ import annotations

import fcntl
import hashlib
import http.client
import json
import os
import pty
import select
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "deploy" / "agent-team" / "install-agent-team.sh"

ADMIN_PORT = 8788
ADMIN_HOST = "100.64.0.1"  # put on `lo` below: an address of the Tailscale range, so the gate for the machines runs too
ADMIN_BIND = f"{ADMIN_HOST}:{ADMIN_PORT}"
ADMIN_PASSWORD = "CiTestAdminPass-918273!"
BAD_TG_TOKEN = "999111222:AAFakeBadTelegramTokenForCiTest987654321"

FAKE_COMMON_INIT = '"""Minimal CI stub for agentfleet_common (no proprietary code)."""\n'
FAKE_AI_TRANSPORT = '''"""Minimal CI stub for agentfleet_common.ai_transport."""


class ProviderError(Exception):
    pass


ENDPOINTS = {}
PROVIDERS = ()
LIMIT = 1024
IMAGE_URL = ""


class PinnedHTTPS:
    pass


def redact(text):
    return text


def usage_of(*_args, **_kwargs):
    return {}


def validate_endpoint(*_args, **_kwargs):
    return None


def read_key(*_args, **_kwargs):
    raise ProviderError("stub")


def complete(*_args, **_kwargs):
    raise ProviderError("stub")


def request_json(*_args, **_kwargs):
    raise ProviderError("stub")
'''
FAKE_MODEL_LOCK = '''"""Minimal CI stub for agentfleet_common.model_lock."""


class LockUnavailable(Exception):
    pass


class LockStopped(Exception):
    pass


MODEL_LOCK = object()
'''


def run(cmd, *, check=True, capture=True, env=None):
    res = subprocess.run(cmd, text=True, capture_output=capture, env=env)
    if check and res.returncode != 0:
        raise AssertionError(
            f"Command failed ({res.returncode}): {cmd}\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return res


def run_with_pty(cmd, answers, timeout=180):
    """Run an interactive command connected to a real PTY (used for admin-passwd)."""
    master_fd, slave_fd = pty.openpty()
    proc = subprocess.Popen(
        cmd,
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        close_fds=True,
    )
    os.close(slave_fd)
    buf = ""
    pending = list(answers)
    deadline = time.monotonic() + timeout
    try:
        while True:
            if time.monotonic() > deadline:
                proc.kill()
                raise AssertionError(f"PTY command timed out: {cmd}\nOutput so far:\n{buf}")
            ready, _, _ = select.select([master_fd], [], [], 0.2)
            if ready:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError:
                    chunk = b""
                if not chunk:
                    break
                text = chunk.decode("utf-8", errors="replace")
                buf += text
                sys.stdout.write(text)
                sys.stdout.flush()
                if pending and text.strip() and buf.endswith("password: "):  # the prompt itself, not the line above it
                    ans = pending.pop(0)
                    os.write(master_fd, (ans + "\n").encode("utf-8"))
            elif proc.poll() is not None:
                break
        rc = proc.wait(timeout=10)
    finally:
        os.close(master_fd)
    return rc, buf


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot_legacy(files: list[Path], unit: str) -> dict:
    state = {}
    for p in files:
        st = p.stat()
        state[str(p)] = (sha256_file(p), st.st_mtime_ns)
    pid = int(run(["systemctl", "show", "-p", "MainPID", "--value", unit]).stdout.strip())
    active = run(["systemctl", "is-active", unit]).stdout.strip()
    assert active == "active" and pid > 0, f"legacy unit {unit} not active (state={active}, pid={pid})"
    return {"files": state, "pid": pid}


def assert_legacy_unchanged(before: dict, files: list[Path], unit: str):
    pid = int(run(["systemctl", "show", "-p", "MainPID", "--value", unit]).stdout.strip())
    active = run(["systemctl", "is-active", unit]).stdout.strip()
    assert active == "active", f"legacy unit {unit} changed state to {active}"
    assert pid == before["pid"], f"legacy unit {unit} restarted: PID {before['pid']} -> {pid}"
    for p in files:
        st = p.stat()
        got = (sha256_file(p), st.st_mtime_ns)
        assert got == before["files"][str(p)], f"legacy file {p} changed: {before['files'][str(p)]} -> {got}"


def http_req(method: str, path: str, body=None, headers=None):
    conn = http.client.HTTPConnection(ADMIN_HOST, ADMIN_PORT, timeout=30)
    try:
        req_headers = {"Host": ADMIN_BIND, **(headers or {})}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        conn.request(method, path, payload, req_headers)
        resp = conn.getresponse()
        raw = resp.read()
        data = json.loads(raw.decode("utf-8")) if raw and resp.getheader("Content-Type", "").startswith("application/json") else raw
        return resp.status, data, resp.headers
    finally:
        conn.close()


def login_admin():
    status, _, hdrs = http_req("POST", "/api/login", {"password": ADMIN_PASSWORD}, {"Origin": f"http://{ADMIN_BIND}"})
    assert status == 204, f"login failed: {status}"
    cookie = hdrs["Set-Cookie"].split(";", 1)[0]
    status, view, _ = http_req("GET", "/api/agent-team", headers={"Cookie": cookie})
    assert status == 200 and view.get("configured") is True, f"agent-team view failed: {status} {view}"
    return {
        "Cookie": cookie,
        "Origin": f"http://{ADMIN_BIND}",
        "X-CSRF-Token": view["csrf_token"],
    }, view


def wait_for_admin_and_bots(timeout=30.0):
    deadline = time.monotonic() + timeout
    last_view = None
    while time.monotonic() < deadline:
        try:
            headers, view = login_admin()
            last_view = view
            sup = view.get("bo_chay") or {}
            bots = sup.get("bot") or {}
            needed = ("listener", "ba", "dev", "qa", "giao", "dieu-phoi", "cong-may")
            if sup.get("chay") and all(bots.get(b, {}).get("trang_thai") == "dang-chay" for b in needed):
                return headers, view
        except Exception:
            pass
        time.sleep(0.5)
    raise AssertionError(f"Admin or bots not ready in time. Last view: {last_view}")


def assert_not_created():
    for p in (
        Path("/opt/agent-team"),
        Path("/etc/agent-team"),
        Path("/data/agent-team"),
        Path("/etc/systemd/system/agent-team.service"),
        Path("/etc/systemd/system/agent-team-admin.service"),
        Path("/etc/tmpfiles.d/agent-team.conf"),
    ):
        assert not p.exists(), f"failed install must not write {p}"


def test_missing_prerequisites():
    print("==> [1] Failure case: missing prerequisites must fail without writing anything")
    res = run(["bash", str(INSTALLER), "install", "--dia-chi", "127.0.0.1", "--cong-admin", str(ADMIN_PORT)], check=False)
    assert res.returncode != 0, "expected install to fail when prerequisites are missing"
    for needle in ("tglistener", "codexapp", "/opt/microbig-tools", "/opt/agentfleet/gd2", "agentfleet_common", "telethon, pyaes, rsa, pyasn1"):
        assert needle in res.stderr, f"expected {needle!r} in missing-prerequisites stderr:\n{res.stderr}"
    assert_not_created()


def provision_host():
    print("==> [2] Provisioning CI host prerequisites and fake legacy stack")
    run(["ip", "addr", "add", f"{ADMIN_HOST}/32", "dev", "lo"])
    if run(["getent", "group", "tglistener"], check=False).returncode != 0:
        run(["groupadd", "--system", "tglistener"])
    if run(["getent", "group", "codexapp"], check=False).returncode != 0:
        run(["groupadd", "--system", "codexapp"])
    if run(["id", "-u", "tglistener"], check=False).returncode != 0:
        run(["useradd", "--system", "--gid", "tglistener", "--groups", "codexapp",
             "--no-create-home", "--shell", "/usr/sbin/nologin", "tglistener"])

    # Copy Node 24 into /opt/microbig-tools and expose /opt/agentfleet/gd2/node.
    node_path = Path(shutil.which("node") or "")
    assert node_path.is_file(), "node 24 not found on PATH"
    node_prefix = node_path.resolve().parent.parent
    tools_dir = Path("/opt/microbig-tools")
    if tools_dir.exists():
        shutil.rmtree(tools_dir)
    shutil.copytree(node_prefix, tools_dir, symlinks=True)
    run(["chown", "-R", "root:root", str(tools_dir)])
    run(["chmod", "-R", "u=rwX,go=rX", str(tools_dir)])

    gd2_dir = Path("/opt/agentfleet/gd2")
    gd2_dir.mkdir(parents=True, exist_ok=True)
    gd2_node = gd2_dir / "node"
    if gd2_node.exists() or gd2_node.is_symlink():
        gd2_node.unlink()
    gd2_node.symlink_to(tools_dir / "bin" / "node")

    # Install Playwright + Chromium inside /opt/agentfleet/gd2 for the sandbox self-test.
    env = dict(os.environ)
    env["PATH"] = f"{tools_dir / 'bin'}:{env.get('PATH', '')}"
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(gd2_dir / "browsers")
    run([str(tools_dir / "bin" / "npm"), "--prefix", str(gd2_dir), "install", "--no-save", "playwright"], env=env)
    run([str(gd2_dir / "node_modules" / ".bin" / "playwright"), "install", "chromium"], env=env)
    run(["chmod", "-R", "a+rX", str(gd2_dir)])

    # Minimal self-written fake agentfleet_common inside fake .venv.
    py_ver = run(["/usr/bin/python3", "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"]).stdout.strip()
    af_dir = Path(f"/opt/agentfleet/listener/.venv/lib/python{py_ver}/site-packages/agentfleet_common")
    af_dir.mkdir(parents=True, exist_ok=True)
    (af_dir / "__init__.py").write_text(FAKE_COMMON_INIT, encoding="utf-8")
    (af_dir / "ai_transport.py").write_text(FAKE_AI_TRANSPORT, encoding="utf-8")
    (af_dir / "model_lock.py").write_text(FAKE_MODEL_LOCK, encoding="utf-8")
    # Empty stand-ins for Telethon: this test checks the package, bots/test checks the program.
    for name, version in (("telethon", "1.46.0"), ("pyaes", "1.6.1"), ("rsa", "4.9.1"), ("pyasn1", "0.6.1")):
        (af_dir.parent / name).mkdir(exist_ok=True)
        (af_dir.parent / name / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
        info = af_dir.parent / f"{name}-{version}.dist-info"
        info.mkdir(exist_ok=True)
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")
    run(["chmod", "-R", "a+rX", "/opt/agentfleet/listener"])

    # Shared read-only files the five-bot runner genuinely reads.
    models_dir = Path("/var/lib/microbig-review/decisions")
    models_dir.mkdir(parents=True, exist_ok=True)
    models_file = models_dir / "microbig-models.json"
    models_file.write_text(
        json.dumps({"selected": {"analysis": {"model": "gpt-6.3-astra", "effort": "medium"},
                                 "execution": {"model": "gpt-6.3-astra", "effort": "high"}}}) + "\n",
        encoding="utf-8",
    )
    os.chmod(models_file, 0o644)

    for qdir, payload in (
        (Path("/run/tg-codex-quota"), {"accounts": {"main": {"state": "ok", "at": int(time.time()), "windows": []}}}),
        (Path("/run/tg-vendor-quota"), {"providers": {}}),
    ):
        qdir.mkdir(parents=True, exist_ok=True)
        qf = qdir / "quota.json"
        qf.write_text(json.dumps(payload) + "\n", encoding="utf-8")
        os.chmod(qf, 0o644)

    codex_dir = Path("/run/tg-gd2-codex")
    codex_dir.mkdir(parents=True, exist_ok=True)
    auth_file = codex_dir / "auth.json"
    auth_file.write_text('{"tokens":{"access_token":"ci-stub"}}\n', encoding="utf-8")
    run(["chown", "root:codexapp", str(codex_dir), str(auth_file)])
    os.chmod(codex_dir, 0o750)
    os.chmod(auth_file, 0o640)

    vendors_dir = Path("/data/agent-vendors")
    vendors_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(vendors_dir, 0o755)

    # Fake legacy sensitive files (must remain untouched AND hidden from agent-team.service).
    legacy_specs = [
        (Path("/var/lib/agentfleet/tg/gateway.session"), "LEGACY_TG_SESSION_SECRET", "tglistener:tglistener", 0o600),
        (Path("/var/lib/agentfleet/tg/project-routes.json"), '{"projects":[]}\n', "root:tglistener", 0o640),
        (Path("/etc/tg-triage/secrets/gh-token"), "LEGACY_GH_TOKEN_SECRET\n", "root:tglistener", 0o640),
        (Path("/etc/agentfleet/tg-triage.env"), "TG_TRIAGE_MODE=live\n", "root:tglistener", 0o640),
        (Path("/var/lib/microbig-delivery/sentinel.txt"), "LEGACY_DELIVERY\n", "root:tglistener", 0o640),
        (Path("/var/lib/tg-triage-secretd/sentinel.txt"), "LEGACY_SECRETD\n", "root:tglistener", 0o640),
        (Path("/run/tg-triage-secretd/sentinel.txt"), "LEGACY_SECRETD_RUN\n", "root:tglistener", 0o640),
        (Path("/run/tg-gd2/writer.json"), '{"cookies":[]}\n', "root:tglistener", 0o640),
        (Path("/data/agentfleet/gd2/sentinel.txt"), "LEGACY_GD2_DATA\n", "tglistener:tglistener", 0o600),
        (Path("/var/lib/microbig-review/jobs/sentinel.txt"), "LEGACY_REVIEW_JOB\n", "tglistener:tglistener", 0o600),
    ]
    legacy_files = []
    for path, content, owner, mode in legacy_specs:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        run(["chown", owner, str(path)])
        os.chmod(path, mode)
        legacy_files.append(path)

    # Fake running legacy service.
    legacy_unit = Path("/etc/systemd/system/tg-triage.service")
    legacy_unit.write_text(
        "[Unit]\nDescription=Fake Legacy Listener for CI\n\n"
        "[Service]\nUser=tglistener\nGroup=tglistener\n"
        "ExecStart=/usr/bin/python3 -c 'import time; time.sleep(3600)'\n\n"
        "[Install]\nWantedBy=multi-user.target\n",
        encoding="utf-8",
    )
    run(["systemctl", "daemon-reload"])
    run(["systemctl", "start", "tg-triage.service"])
    legacy_files.append(legacy_unit)
    return legacy_files


def test_busy_port_and_flock():
    print("==> [3] Failure cases: busy port and concurrent flock")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((ADMIN_HOST, ADMIN_PORT))
    sock.listen(1)
    try:
        res = run(["bash", str(INSTALLER), "install", "--dia-chi", ADMIN_HOST, "--cong-admin", str(ADMIN_PORT)], check=False)
        assert res.returncode != 0, "expected install to fail when admin port is busy"
        assert str(ADMIN_PORT) in res.stderr, f"expected busy port error, got:\n{res.stderr}"
        assert_not_created()
    finally:
        sock.close()

    with open("/run/agent-team-install.lock", "w", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            res = run(["bash", str(INSTALLER), "install", "--dia-chi", ADMIN_HOST, "--cong-admin", str(ADMIN_PORT)], check=False)
            assert res.returncode != 0, "expected concurrent install to fail on flock"
            assert "chạy cùng lúc" in res.stderr or "flock" in res.stderr.lower(), f"unexpected lock stderr:\n{res.stderr}"
            assert_not_created()
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)


def verify_permissions():
    def mode_of(path: Path) -> int:
        return stat.S_IMODE(path.stat().st_mode)

    assert mode_of(Path("/data/agent-team")) == 0o700
    assert mode_of(Path("/etc/agent-team")) == 0o750
    assert mode_of(Path("/etc/agent-team/secrets")) == 0o750
    assert mode_of(Path("/etc/agent-team/settings.json")) == 0o640
    assert mode_of(Path("/etc/agent-team/admin.toml")) == 0o640
    assert mode_of(Path("/etc/agent-team/secrets/admin-password")) == 0o640
    assert not Path("/data/agent-team/settings.json").exists(), "settings.json must not live inside /data/agent-team"


def verify_mount_namespace_isolation():
    print("==> [5] Checking live mount namespace isolation of agent-team.service and agent-team-admin.service")
    bot_pid = int(run(["systemctl", "show", "-p", "MainPID", "--value", "agent-team.service"]).stdout.strip())
    assert bot_pid > 0

    hidden_from_bot = [
        "/var/lib/agentfleet/tg/gateway.session",
        "/var/lib/agentfleet/tg/project-routes.json",
        "/etc/tg-triage/secrets/gh-token",
        "/etc/agentfleet/tg-triage.env",
        "/etc/agent-team/secrets/admin-password",
        "/var/lib/microbig-delivery/sentinel.txt",
        "/var/lib/tg-triage-secretd/sentinel.txt",
        "/run/tg-triage-secretd/sentinel.txt",
        "/run/tg-gd2/writer.json",
        "/data/agentfleet/gd2/sentinel.txt",
        "/var/lib/microbig-review/jobs/sentinel.txt",
    ]
    visible_to_bot = [
        "/var/lib/microbig-review/decisions/microbig-models.json",
        "/run/tg-codex-quota/quota.json",
        "/run/tg-vendor-quota/quota.json",
        "/run/tg-gd2-codex/auth.json",
        "/data/agent-vendors",
    ]
    probe = """
import os, sys
hidden = sys.argv[1].split(",")
visible = sys.argv[2].split(",")
for p in hidden:
    try:
        with open(p, "rb") as fh:
            data = fh.read(64)
        if data:
            print(f"LEAKED:{p}", file=sys.stderr)
            raise SystemExit(1)
    except OSError:
        pass
for p in visible:
    if os.path.isdir(p):
        os.listdir(p)
    else:
        with open(p, "rb") as fh:
            assert fh.read(1), f"empty {p}"
print("ISOLATION_OK")
"""
    res = run([
        "nsenter", "-t", str(bot_pid), "-m", "--",
        "runuser", "-u", "tglistener", "-g", "tglistener", "-G", "codexapp", "--",
        "/usr/bin/python3", "-c", probe, ",".join(hidden_from_bot), ",".join(visible_to_bot),
    ])
    assert "ISOLATION_OK" in res.stdout

    admin_pid = int(run(["systemctl", "show", "-p", "MainPID", "--value", "agent-team-admin.service"]).stdout.strip())
    assert admin_pid > 0
    hidden_from_admin = [
        "/var/lib/agentfleet/tg/gateway.session",
        "/etc/tg-triage/secrets/gh-token",
        "/var/lib/microbig-review/decisions/microbig-models.json",
        "/run/tg-gd2-codex/auth.json",
    ]
    res_admin = run([
        "nsenter", "-t", str(admin_pid), "-m", "--",
        "runuser", "-u", "tglistener", "-g", "tglistener", "--",
        "/usr/bin/python3", "-c", probe, ",".join(hidden_from_admin), "/etc/agent-team/secrets/admin-password",
    ])
    assert "ISOLATION_OK" in res_admin.stdout


def main():
    test_missing_prerequisites()
    legacy_files = provision_host()
    legacy_before = snapshot_legacy(legacy_files, "tg-triage.service")

    test_busy_port_and_flock()

    # Fake Telegram server on 127.0.0.1 (rejects bad tokens with 401; never touches real Telegram).
    tg_hits = []

    class FakeTelegram(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length:
                self.rfile.read(length)
            tg_hits.append(self.path)
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":false,"error_code":401,"description":"Unauthorized"}')

    tg_srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeTelegram)
    tg_thread = threading.Thread(target=tg_srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    tg_thread.start()

    dropin_dir = Path("/etc/systemd/system/agent-team.service.d")
    dropin_file = dropin_dir / "99-ci-fake-telegram.conf"
    try:
        print("==> [4] First install (release 1) with PTY password")
        rc, out = run_with_pty(
            ["bash", str(INSTALLER), "install", "--dia-chi", ADMIN_HOST, "--cong-admin", str(ADMIN_PORT)],
            [ADMIN_PASSWORD, ADMIN_PASSWORD],
        )
        assert rc == 0, f"install release 1 failed ({rc}):\n{out}"
        assert not Path("/opt/agent-team/current").exists(), "install must not switch current"
        assert run(["systemctl", "is-active", "agent-team.service"], check=False).returncode != 0
        verify_permissions()

        # Point supervisor's Telegram API to 127.0.0.1 via systemd drop-in (no package flag needed).
        dropin_dir.mkdir(parents=True, exist_ok=True)
        dropin_file.write_text(
            f"[Service]\nEnvironment=AGENT_TEAM_TELEGRAM_API=http://127.0.0.1:{tg_srv.server_address[1]}\n",
            encoding="utf-8",
        )

        print("==> [4b] Enable release 1")
        en1 = run(["bash", str(INSTALLER), "enable"])
        assert f"http://{ADMIN_BIND}/" in en1.stdout, en1.stdout
        rel1 = os.path.realpath("/opt/agent-team/current")
        assert Path(rel1).is_dir()

        headers, view = wait_for_admin_and_bots()
        assert view["bo_chay"]["co_models"] is True
        # Real Telegram accounts: the library comes with the release, and nothing runs for them before one is connected.
        assert "telegram" not in view["bo_chay"]["bot"], view["bo_chay"]["bot"]
        loaded = run(["runuser", "-u", "tglistener", "--", "/usr/bin/env", f"PYTHONPATH={rel1}/lib", "/usr/bin/python3", "-B", "-c",
                      "import telethon, pyaes, rsa, pyasn1; print(telethon.__file__)"]).stdout.strip()
        assert loaded == f"{rel1}/lib/telethon/__init__.py", loaded
        for name in ("telethon", "pyaes", "rsa", "pyasn1"):
            assert list(Path(rel1, "lib").glob(f"{name}-*.dist-info")), f"no .dist-info of {name} in the release"
        assert Path(rel1, "agent-team/bots/channels/telegram_user.py").is_file()
        assert run(["pgrep", "-f", "telegram_user.py"], check=False).returncode != 0, "no account, no program"

        # Verify only_agent_team allowlist on real Admin service.
        st_me, me_data, _ = http_req("GET", "/api/me", headers={"Cookie": headers["Cookie"]})
        assert st_me == 200 and me_data.get("agent_team_only") is True, (st_me, me_data)
        for old_path in ("/api/batches", "/api/runs", "/api/costs", "/api/secrets", "/api/delivery", "/api/agent-reports"):
            st_old, _, _ = http_req("GET", old_path, headers={"Cookie": headers["Cookie"]})
            assert st_old == 404, f"expected 404 on {old_path}, got {st_old}"

        # Send a request through supervisor: bad Telegram token -> refused cleanly by fake 127.0.0.1 server.
        print("==> [4c] Sending bad Telegram token through Admin -> supervisor -> fake Telegram")
        st_cmd, resp_cmd, _ = http_req(
            "POST",
            "/api/agent-team/commands",
            {
                "action": "ket-noi-them",
                "id": None,
                "seen": None,
                "data": {"ten": "tg-thu", "token": BAD_TG_TOKEN},
                "confirm_password": ADMIN_PASSWORD,
            },
            headers,
        )
        assert st_cmd == 409 and resp_cmd.get("error") == "refused", (st_cmd, resp_cmd)
        assert "Token Telegram không đúng" in resp_cmd.get("message", ""), resp_cmd
        assert BAD_TG_TOKEN not in json.dumps(resp_cmd)
        assert len(tg_hits) >= 1, "expected supervisor to query local fake Telegram server"

        # Status check must succeed and not leak secrets.
        st_out = run(["bash", str(INSTALLER), "status"]).stdout
        assert os.path.basename(rel1) in st_out
        assert ADMIN_PASSWORD not in st_out and BAD_TG_TOKEN not in st_out

        verify_mount_namespace_isolation()

        print("==> [6] Failure case: broken release fails enable and auto-rolls back to release 1")
        with tempfile.TemporaryDirectory(prefix="agent-team-bad-src-") as bad_tmp:
            bad_repo = Path(bad_tmp) / "repo"
            shutil.copytree(ROOT, bad_repo, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            (bad_repo / "agent-team" / "bots" / "run.mjs").write_text(
                "console.error('CI intentional broken release'); process.exit(42);\n",
                encoding="utf-8",
            )
            bad_installer = bad_repo / "deploy" / "agent-team" / "install-agent-team.sh"
            pid_before = run(["systemctl", "show", "-p", "MainPID", "--value", "agent-team.service"]).stdout.strip()
            run(["bash", str(bad_installer), "install", "--dia-chi", ADMIN_HOST, "--cong-admin", str(ADMIN_PORT)])
            assert os.path.realpath("/opt/agent-team/current") == rel1, "install of broken release must not change current"
            assert run(["systemctl", "show", "-p", "MainPID", "--value", "agent-team.service"]).stdout.strip() == pid_before

            en_bad = run(["bash", str(bad_installer), "enable"], check=False)
            assert en_bad.returncode != 0, "enable of broken release must fail"
            assert "quay về bản trước" in en_bad.stderr, en_bad.stderr
            assert os.path.realpath("/opt/agent-team/current") == rel1, "auto-rollback must restore release 1"
            assert not Path("/opt/agent-team/previous").is_symlink(), "there was no release before release 1"
            assert not Path("/opt/agent-team/staged").is_symlink(), "a broken release must not wait for the next enable"
            wait_for_admin_and_bots()

        print("==> [7] Install release 2 -> enable -> rollback -> restart")
        run(["bash", str(INSTALLER), "install", "--dia-chi", ADMIN_HOST, "--cong-admin", str(ADMIN_PORT)])
        assert os.path.realpath("/opt/agent-team/current") == rel1
        run(["bash", str(INSTALLER), "enable"])
        rel2 = os.path.realpath("/opt/agent-team/current")
        assert rel2 != rel1 and os.path.realpath("/opt/agent-team/previous") == rel1
        wait_for_admin_and_bots()
        left = {str(p.resolve()) for p in Path("/opt/agent-team/releases").iterdir()}
        assert left == {rel1, rel2}, f"the broken release must be cleaned up: {left}"

        print("==> [7b] An enable cut off after the switch still knows the way back")
        with tempfile.TemporaryDirectory(prefix="agent-team-bad-src-") as bad_tmp:
            bad_repo = Path(bad_tmp) / "repo"
            shutil.copytree(ROOT, bad_repo, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            (bad_repo / "agent-team" / "bots" / "run.mjs").write_text("process.exit(42);\n", encoding="utf-8")
            run(["bash", str(bad_repo / "deploy" / "agent-team" / "install-agent-team.sh"), "install"])
            cut = os.path.realpath("/opt/agent-team/staged")
            run(["ln", "-sfn", rel2, "/opt/agent-team/previous"])
            run(["ln", "-sfn", cut, "/opt/agent-team/current"])
            assert run(["bash", str(INSTALLER), "enable"], check=False).returncode != 0
            assert os.path.realpath("/opt/agent-team/current") == rel2
            run(["ln", "-sfn", rel1, "/opt/agent-team/previous"])
            wait_for_admin_and_bots()

        backups = sorted(Path("/data/agent-team/backups").glob("team-*.sqlite"))
        assert len(backups) >= 1, "expected SQLite backup on enable"
        conn = sqlite3.connect(backups[-1])
        try:
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            conn.close()

        run(["bash", str(INSTALLER), "rollback"])
        assert os.path.realpath("/opt/agent-team/current") == rel1
        wait_for_admin_and_bots()

        run(["systemctl", "restart", "agent-team.service", "agent-team-admin.service"])
        wait_for_admin_and_bots()

        print("==> [8] Checking journal contains neither password nor token")
        journal = run(["journalctl", "-u", "agent-team.service", "-u", "agent-team-admin.service", "--no-pager"]).stdout
        assert ADMIN_PASSWORD not in journal, "Admin password leaked in journal!"
        assert BAD_TG_TOKEN not in journal, "Telegram token leaked in journal!"

        print("==> [9] Disable and remove (keeping data and config)")
        run(["bash", str(INSTALLER), "disable"])
        assert run(["systemctl", "is-active", "agent-team.service"], check=False).returncode != 0
        assert run(["systemctl", "is-active", "agent-team-admin.service"], check=False).returncode != 0

        rem = run(["bash", str(INSTALLER), "remove"])
        assert "/data/agent-team" in rem.stdout and "/etc/agent-team" in rem.stdout
        assert not Path("/opt/agent-team").exists()
        assert not Path("/etc/systemd/system/agent-team.service").exists()
        assert not Path("/etc/systemd/system/agent-team-admin.service").exists()
        assert not Path("/etc/tmpfiles.d/agent-team.conf").exists()
        assert Path("/data/agent-team/team.sqlite").is_file(), "remove must keep team.sqlite"
        assert Path("/etc/agent-team/settings.json").is_file(), "remove must keep settings.json"
        assert Path("/etc/agent-team/admin.toml").is_file(), "remove must keep admin.toml"
        assert Path("/etc/agent-team/secrets/admin-password").is_file(), "remove must keep admin-password"

        print("==> [10] Verifying legacy service and files remained completely untouched")
        assert_legacy_unchanged(legacy_before, legacy_files, "tg-triage.service")
        print("LINUX_INSTALL_E2E_PASS")
    finally:
        if dropin_file.exists():
            dropin_file.unlink()
        if dropin_dir.exists() and not any(dropin_dir.iterdir()):
            dropin_dir.rmdir()
        tg_srv.shutdown()
        tg_srv.server_close()
        tg_thread.join(timeout=5)


if __name__ == "__main__":
    main()
