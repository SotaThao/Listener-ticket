"""Run under gd2play or gd2store. One ticket per connection. No model or GitHub access."""
import base64
import json
import os
from pathlib import Path
import re
from select import select
import socket
import subprocess
import sys
import time

from .gd2_transport import _pairs, peer, read_frame, send_frame


POLICY = Path("/etc/tg-gd2/capture.json")
ROOT = Path("/opt/agentfleet/gd2")
STATE = Path("/run/tg-gd2")
DATA = Path("/data/agentfleet/gd2-evidence/worker")
VAULT = DATA / "pairs"
UIDS = {"gd2play": 966, "gd2store": 967}
LIMIT = 1 << 20
UPLOAD_READ_SECONDS = 30
CLAIMS = Path("/var/lib/gd2play/claims")


def need(ok):
    if not ok:
        raise ValueError("bug_actor_denied")


def digest(value):
    import hashlib
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def socket_path(name):
    return STATE / name / "actor.sock"


def exchange(service, packet):
    end = time.monotonic() + (90 if service == "gd2play" else 10)
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(3)
        sock.connect(str(socket_path(service)))
        need(peer(sock)[1] == UIDS[service])
        send_frame(sock, packet, LIMIT, deadline=end)
        result = read_frame(sock, LIMIT, deadline=end)
        need(result.get("request") == digest(packet))
        return result


def _live_end(ticket):
    remaining = min(240, ticket["deadline"] - time.time())
    need(remaining > 0)
    return time.monotonic() + remaining


class LiveBrowser:
    """One authenticated actor connection per ticket. EOF abandons the browser."""

    def __init__(self, ticket):
        self.ticket = ticket
        self.end = _live_end(ticket)
        self.sock = None

    def _call(self, packet):
        need(self.sock is not None)
        try:
            send_frame(self.sock, packet, LIMIT, deadline=self.end)
            result = read_frame(self.sock, LIMIT, deadline=self.end)
            need(result.pop("request") == digest(packet))
            return result
        except Exception:
            self.close()
            raise

    def start(self):
        need(self.sock is None)
        self.sock = socket.socket(socket.AF_UNIX)
        try:
            self.sock.settimeout(3)
            self.sock.connect(str(socket_path("gd2play")))
            need(peer(self.sock)[1] == UIDS["gd2play"])
            return self._call(dict(op="open", ticket=self.ticket))
        except Exception:
            self.close()
            raise

    def step(self, command):
        return self._call(dict(op="step", command=command))

    def commit(self, ticket):
        try:
            return self._call(dict(op="commit", ticket=ticket))
        finally:
            self.close()

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None


def checked(policy, ticket):
    need(set(ticket) == {"approval", "policy", "job", "run", "action", "kind", "deadline"})
    need(ticket["policy"] == digest(policy) and ticket["approval"] == policy["approval"])
    need(re.fullmatch(r"[0-9a-f]{32}", ticket["approval"]) and ticket["kind"] in ("issue", "append", "gd2"))
    need(re.fullmatch(r"[0-9a-f]{32}", ticket["run"]) and re.fullmatch(r"[0-9a-f]{64}", ticket["job"]))
    need(type(ticket["deadline"]) is int and policy["start"] <= time.time() < ticket["deadline"] <= policy["end"])
    action = ticket["action"]
    if action.get("action") == "scenario":
        from .gd2_scenario import view as scenario_view
        need(ticket["kind"] == "gd2")
        return scenario_view(policy["dynamic"], action)
    need(set(action) == {"action", "target_ref", "subject_ref", "control_ref"} and
         action["action"] in ("select_tab", "filter_local"))
    view, = [v for v in policy["views"] if v["action"] == action]
    return view


def upload_read(policy, capture, now):
    """Renew only the read deadline, pinning the original single-use capture claim."""
    need(capture["kind"] == "gd2" and capture["approval"] == policy["approval"]
         and capture["policy"] == digest(policy) and policy["start"] <= now < policy["end"])
    ticket = dict(capture, deadline=min(int(now) + UPLOAD_READ_SECONDS, policy["end"]))
    return dict(op="read", ticket=ticket, capture_sha=digest(capture))


def _claim_path(folder, ticket):
    return folder / (ticket["approval"] + "-" + ticket["kind"] + "-" + ticket["job"])


def claim(folder, ticket, policy):
    # Immutable single-use receipt per (approval, kind, job), including when interrupted before a
    # response. Budgets are per (approval, kind): the Listener's "issue" and "append" kinds stay at one
    # use each (a legacy "{approval}-{kind}" receipt is one use); only the separate "gd2" kind may
    # serve up to policy["max_jobs"] jobs, so it never touches the Listener's budgets.
    limit = 1
    if ticket["kind"] == "gd2":
        limit = policy.get("max_jobs", 1)
        need(limit == "unlimited" or (type(limit) is int and 1 <= limit <= 100000))
    if limit != "unlimited":
        stem = ticket["approval"] + "-" + ticket["kind"]
        used = sum(1 for item in folder.iterdir() if item.name == stem or item.name.startswith(stem + "-"))
        need(used < limit)
    # Unlimited campaigns still reserve each job once, including across restarts.
    with _claim_path(folder, ticket).open("xb") as out:
        out.write(digest(ticket).encode())
        out.flush()
        os.fsync(out.fileno())
    sync(folder)


def sync(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _browser_argv(ticket, view, *, live=False):
    need(bool((ticket.get("action") or {}).get("live")) == live)
    slot = view.get("slot")
    if slot is not None:
        action = ticket.get("action") or {}
        need(slot == "staff" and ticket.get("kind") == "gd2"
             and isinstance(action, dict) and action.get("action") == "scenario"
             and action.get("write") == "none"
             and (live or (isinstance(action.get("check"), dict) and action["check"].get("state") == "visible"
                           and isinstance(action.get("steps"), list) and len(action["steps"]) >= 1
                           and all(isinstance(s, dict) and s.get("op") == "read" for s in action["steps"])))
             and view.get("captureMode") == "scenario" and view.get("endpoint") is None
             and isinstance(view.get("identities"), dict)
             and set(view["identities"]) == {"userprofile/me", "staff/profile"})
        auth_state = "staff.json"
    else:
        if view.get("captureMode") == "scenario":
            need(isinstance(view.get("identities"), dict)
                 and set(view["identities"]) == {"userprofile/me", "merchant/business"})
        auth_state = "nexora.json"
    argv = ["/opt/agentfleet/gd2/bin/bwrap", "--cap-drop", "ALL",
            "--unshare-user", "--disable-userns", "--uid", str(UIDS["gd2play"]),
            "--unshare-net", "--unshare-pid", "--unshare-ipc", "--clearenv",
            "--new-session", "--die-with-parent", "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/dev/shm",
            "--perms", "0700", "--dir", "/tmp/home", "--setenv", "HOME", "/tmp/home",
            "--setenv", "LANG", "C.UTF-8", "--setenv", "PATH", "/usr/bin:/bin",
            "--setenv", "PLAYWRIGHT_BROWSERS_PATH", "/browsers", "--chdir", "/tmp/home"]
    for path in ("/etc/fonts", "/etc/ssl/certs", "/etc/ld.so.cache"):
        argv += ["--ro-bind", path, path]
    for name in ("node", "node_modules", "browsers", "kit/capture.mjs"):
        argv += ["--ro-bind", str(ROOT / name), "/" + name]
    argv += ["--ro-bind", str(STATE / "nexora.sock"), "/nexora.sock"]
    argv += ["--ro-bind", str(STATE / auth_state), "/nexora.json"]
    return argv + ["/node", "/kit/capture.mjs"] + (["--interactive"] if live else [])


def browser(ticket, view):
    payload = json.dumps(dict(deadline=ticket["deadline"], view=view)).encode()
    result = subprocess.run(_browser_argv(ticket, view), env={"PATH": "/usr/bin:/bin"},
                            input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            check=True, timeout=72)
    need(len(result.stdout) <= LIMIT)
    return json.loads(result.stdout, object_pairs_hook=_pairs)


def _qa_receipt(folder, view, name):
    # Existing private claim directory. No business IDs, record names or tokens on disk.
    return folder / ("qa-" + digest([view["identities"], view["endpoint"], name]))


def _run_browser(folder, ticket, view):
    action = ticket["action"]
    if action.get("write", "none") == "none":
        return browser(ticket, view)
    if action["write"] == "edit":
        from .bug_vault import regular
        previous = regular(_qa_receipt(folder, view, action["previous"])).decode("ascii")
        need(re.fullmatch(r"[a-f0-9]{64}", previous))
        view = dict(view, previous_sha=previous)
    path = _qa_receipt(folder, view, action["steps"][0]["value"])
    need(not os.path.lexists(path))
    capture = browser(ticket, view)
    record = capture.pop("record_sha")
    need(re.fullmatch(r"[a-f0-9]{64}", record) and record == view.get("previous_sha", record))
    with path.open("xb") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(record.encode("ascii"))
        out.flush()
        os.fsync(out.fileno())
    sync(folder)
    return capture


def _policy():
    props = POLICY.lstat()
    need(props.st_uid == 0 and not props.st_mode & 0o022 and POLICY.is_file()
         and not POLICY.is_symlink() and props.st_size <= LIMIT)
    return json.loads(POLICY.read_bytes(), object_pairs_hook=_pairs)


def _line(channel, payload, end, *, watch=None):
    """The sandbox receives only an actor-built view and one command per turn."""
    data = json.dumps(payload, allow_nan=False, separators=(",", ":")).encode()
    need(len(data) <= LIMIT)
    remaining = end - time.monotonic()
    need(remaining > 0)
    channel.settimeout(remaining)
    channel.sendall(data + b"\n")
    reply = bytearray()
    while len(reply) <= LIMIT:
        remaining = end - time.monotonic()
        need(remaining > 0)
        if watch is not None:
            # A disconnected Listener cannot drive another step. Don't keep
            # Chromium alive until the deadline if it is still loading.
            ready, _, _ = select([channel, watch], [], [], remaining)
            need(channel in ready and watch not in ready)
        channel.settimeout(remaining)
        chunk = channel.recv(65536)
        need(chunk)
        reply.extend(chunk)
        if b"\n" in chunk:
            need(len(reply) <= LIMIT and reply.endswith(b"\n") and reply.count(b"\n") == 1)
            result = json.loads(reply.decode(), object_pairs_hook=_pairs)
            need(type(result) is dict)
            return result
    raise ValueError("bug_actor_denied")


def _dialog(conn, channel, packet, policy, view, end):
    from . import gd2_scenario as qa
    ticket = packet["ticket"]
    scope = ticket["action"]
    payload = dict(deadline=ticket["deadline"], view=view)
    allowed = qa.STAFF_LIVE_OPS if view.get("slot") == "staff" else qa.LIVE_OPS
    for _ in range(48):
        reply = (_line(channel, payload, end, watch=conn) if payload is not None
                 else dict(error="denied_action"))
        need(time.time() < ticket["deadline"] and digest(_policy()) == ticket["policy"])
        if "proposal" in reply:
            need(set(reply) == {"proposal"} and payload.get("op") == "check")
            action = reply["proposal"]
            sealed = dict(ticket, action=action)
            checked(policy, sealed)
            need(digest(action) == digest(dict(scope, steps=action["steps"], check=action["check"])))
        else:
            need(set(reply) in ({"snapshot"}, {"error"}, {"snapshot", "error"}))
            if "error" in reply:
                need(re.fullmatch(r"[a-z_]{1,48}", reply["error"]))
        send_frame(conn, dict(reply, request=digest(packet)), LIMIT, deadline=end)
        packet = read_frame(conn, LIMIT, deadline=end)
        need(time.time() < ticket["deadline"] and digest(_policy()) == ticket["policy"])
        if "proposal" in reply:
            need(digest(packet) == digest(dict(op="commit", ticket=sealed)))
            capture = _line(channel, dict(op="commit", scenario_sha=digest(action)), end)
            checked(_policy(), sealed)
            qa.measure(action, capture["sample"])
            return packet, _store(sealed, capture)
        need(set(packet) == {"op", "command"} and packet["op"] == "step")
        payload = packet["command"]
        if type(payload) is not dict or payload.get("op") not in (*allowed, "snapshot", "check"):
            payload = None  # recoverable, never forward an unauthorized op to Node
    raise ValueError("bug_actor_denied")


def _interactive(conn, uid, packet, policy):
    need(uid == 994 and set(packet) == {"ticket", "op"} and packet["op"] == "open")
    ticket = packet["ticket"]
    view = checked(policy, ticket)
    need(ticket["action"].get("live") is True and "steps" not in ticket["action"])
    end = _live_end(ticket)
    argv = _browser_argv(ticket, view, live=True)
    claim(CLAIMS, ticket, policy)
    channel, child = socket.socketpair()
    with channel, child, subprocess.Popen(argv, stdin=child, stdout=child, stderr=subprocess.DEVNULL,
                                          env={"PATH": "/usr/bin:/bin"}) as proc:
        child.close()
        try:
            return _dialog(conn, channel, packet, policy, view, end)
        finally:
            # Tear down bwrap's PID namespace even if the model leaves a turn unfinished.
            if proc.poll() is None:
                proc.kill()


def _store(ticket, capture):
    need(set(capture) == {"sample", "files", "frames"})
    result = exchange("gd2store", dict(op="put", ticket=ticket, capture=capture))
    need(result["files"] == capture["files"])
    return dict(status="CAPTURED", files=result["files"], sample=capture["sample"])


def handle(name, uid, packet, policy):
    ticket = packet["ticket"]
    view = checked(policy, ticket)
    op = packet["op"]
    if name == "gd2play":
        need(uid == 994 and ticket["kind"] == "gd2" and op == "capture" and set(packet) == {"ticket", "op"})
        need(not ticket["action"].get("live"))  # A log is never an executable script.
        claim(CLAIMS, ticket, policy)
        capture = _run_browser(CLAIMS, ticket, view)
        checked(policy, ticket)
        return _store(ticket, capture)

    from . import bug_vault as vault
    need(name == "gd2store")
    run = ticket["run"]
    if op == "put":
        need(uid == 966 and set(packet) == {"ticket", "op", "capture"})
        capture = packet["capture"]
        if ticket["action"].get("live"):
            from .gd2_scenario import measure
            measure(ticket["action"], capture["sample"])
        meta = capture["files"]
        raw = {k: base64.b64decode(v, validate=True) for k, v in capture["frames"].items()}
        vault.validate(raw, meta)
        claim(DATA / "claims", ticket, policy)
        vault.save(VAULT, run, raw, meta, vault.POLICIES[0])
        sync(VAULT / run)
        sync(VAULT)
        record = dict(ticket=ticket, files=meta, sample=capture["sample"])
        with (DATA / "receipts" / run).open("xb") as out:
            out.write(json.dumps(record, separators=(",", ":")).encode())
            out.flush()
            os.fsync(out.fileno())
        sync(DATA / "receipts")
        return dict(files=meta)
    need(uid == 994 and op == "read" and set(packet) in ({"ticket", "op"}, {"ticket", "op", "capture_sha"}))
    record = json.loads(vault.regular(DATA / "receipts" / run), object_pairs_hook=_pairs)
    if "capture_sha" in packet:
        # checked() validated the live policy and fresh deadline. Bind every other
        # field to the stored receipt and its original claim, without claiming again.
        need(ticket["kind"] == "gd2" and ticket["deadline"] <= time.time() + UPLOAD_READ_SECONDS
             and ticket == dict(record["ticket"], deadline=ticket["deadline"])
             and packet["capture_sha"] == digest(record["ticket"])
             and vault.regular(_claim_path(DATA / "claims", ticket)) == packet["capture_sha"].encode())
    else:
        need(record["ticket"] == ticket)
    raw = vault.export(VAULT, run, record["files"])
    vault.validate(raw, record["files"])
    return dict(files=record["files"], sample=record["sample"],
                frames={k: base64.b64encode(v).decode() for k, v in raw.items()})


def main(name):
    os.umask(0o077)
    need(os.getuid() == UIDS[name] and socket.gethostname().split(".")[0] == "gw-01")
    address = socket_path(name)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(address))
        address.chmod(0o666)  # Access also requires directory traversal and exact Linux peer identity.
        server.listen(4)
        try:
            while True:
                conn, _ = server.accept()
                with conn:
                    try:
                        uid = peer(conn)[1]
                        need(uid in ((994,) if name == "gd2play" else (994, 966)))
                        request = read_frame(conn, LIMIT, deadline=time.monotonic() + 3)
                        policy = _policy()
                        if name == "gd2play" and request["op"] == "open":
                            request, result = _interactive(conn, uid, request, policy)
                        else:
                            result = handle(name, uid, request, policy)
                        send_frame(conn, dict(result, request=digest(request)), LIMIT, deadline=time.monotonic() + 3)
                    except Exception:
                        print("bug_actor_hold", file=sys.stderr, flush=True)
        finally:
            address.unlink(missing_ok=True)


if __name__ == "__main__":
    main(sys.argv[1])
