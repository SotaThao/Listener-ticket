"""Run under gd2play or gd2store. One request per connection. No model or GitHub access."""
import base64
import json
import os
from pathlib import Path
import re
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


def browser(ticket, view):
    slot = view.get("slot")
    if slot is not None:
        action = ticket.get("action") or {}
        need(slot == "staff" and ticket.get("kind") == "gd2"
             and isinstance(action, dict) and action.get("action") == "scenario"
             and action.get("write") == "none"
             and isinstance(action.get("check"), dict) and action["check"].get("state") == "visible"
             and isinstance(action.get("steps"), list) and len(action["steps"]) >= 1
             and all(isinstance(s, dict) and s.get("op") == "read" for s in action["steps"])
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
    payload = json.dumps(dict(deadline=ticket["deadline"], view=view)).encode()
    result = subprocess.run(argv + ["/node", "/kit/capture.mjs"], env={"PATH": "/usr/bin:/bin"},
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


def handle(name, uid, packet, policy):
    ticket = packet["ticket"]
    view = checked(policy, ticket)
    op = packet["op"]
    if name == "gd2play":
        need(uid == 994 and ticket["kind"] == "gd2" and op == "capture" and set(packet) == {"ticket", "op"})
        claims = Path("/var/lib/gd2play/claims")
        claim(claims, ticket, policy)
        capture = _run_browser(claims, ticket, view)
        checked(policy, ticket)
        need(set(capture) == {"sample", "files", "frames"})
        result = exchange("gd2store", dict(op="put", ticket=ticket, capture=capture))
        need(result["files"] == capture["files"])
        return dict(status="CAPTURED", files=result["files"], sample=capture["sample"])

    from . import bug_vault as vault
    need(name == "gd2store")
    run = ticket["run"]
    if op == "put":
        need(uid == 966 and set(packet) == {"ticket", "op", "capture"})
        capture = packet["capture"]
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
                        props = POLICY.lstat()
                        need(props.st_uid == 0 and not props.st_mode & 0o022 and POLICY.is_file()
                             and not POLICY.is_symlink() and props.st_size <= 1 << 20)
                        policy = json.loads(POLICY.read_bytes(), object_pairs_hook=_pairs)
                        result = handle(name, uid, request, policy)
                        send_frame(conn, dict(result, request=digest(request)), LIMIT, deadline=time.monotonic() + 3)
                    except Exception:
                        print("bug_actor_hold", file=sys.stderr, flush=True)
        finally:
            address.unlink(missing_ok=True)


if __name__ == "__main__":
    main(sys.argv[1])
