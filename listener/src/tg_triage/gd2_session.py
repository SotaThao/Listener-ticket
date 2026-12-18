"""Grant-bound session launcher and private evidence transport for direct Playwright.

The worker talks directly to the sandbox over a one-session socket. The supervisor
confirms the role, URL scope and terminal receipt, and owns the secret mounts.
Only the agent supplies actions and the observation reported by conclude.
"""
import base64
import json
import os
from pathlib import Path
import re
from select import select
from types import SimpleNamespace
import socket
import subprocess
import sys
import unicodedata
import time

from .gd2_transport import _pairs, peer, read_frame, send_frame


POLICY = Path("/etc/tg-gd2/capture.json")
ROOT = Path("/opt/agentfleet/gd2")
STATE = Path("/run/tg-gd2")
DATA = Path("/data/agentfleet/gd2-evidence/worker")
VAULT = DATA / "pairs"
UIDS = {"gd2play": 966, "gd2store": 967}
CONTROL_LIMIT = 1 << 20
# Two 6 MiB PNGs expand to 16 MiB in base64. No additional command budget.
LIMIT = CONTROL_LIMIT + (16 << 20)
UPLOAD_READ_SECONDS = 30
CLAIMS = Path("/var/lib/gd2play/claims")


def need(ok):
    if not ok:
        raise ValueError("browser_denied")


def digest(value):
    import hashlib
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


LIVE_SCOPE = {"action", "module", "live", "route", "params", "write", "previous"}
FIELDS = {"route", "params", "steps", "check", "write", "previous"}
CATEGORY = "/api/v1/merchant/categories"
TAGS = "/api/v1/merchant/transaction-categories"
# AppRouter redirects. Resolve only when this module also owns the destination.
_REDIRECTS = {"/dashboard/pos/services": "/dashboard/pos/settings/services",
              "/dashboard/pos/categories": "/dashboard/pos/settings/services?servicesTab=categories"}
_SETUP = {CATEGORY: _REDIRECTS["/dashboard/pos/categories"], TAGS: "/dashboard/category-management"}
QA = re.compile(r"GD2 QA [A-Za-z0-9][A-Za-z0-9 -]{0,38}")
LABEL = re.compile(r"[\w ,.'’()…&%+\-–—?]{1,80}")
UNSAFE = re.compile(r"\b(?:delete|remove|send|pay|refund|transfer|checkout|submit|publish|save|confirm|"
                    r"invite|password|otp|secret|impersonate|token|export|download|permission|logout|"
                    r"xoa|gui|thanh toan|chuyen tien|xac nhan|luu|mat khau|phan quyen)\b")


def folded(value):
    return "".join(c for c in unicodedata.normalize("NFD", value.casefold().replace("đ", "d"))
                   if not unicodedata.combining(c))


def label(value):
    need(type(value) is str and value == " ".join(value.split()) and LABEL.fullmatch(value)
         and not re.search(r"\w\.\w|\d{6,}|\w{32,}|https?|www\.", value, re.I))
    return value


def is_staff_module(name):
    # Public invite pages are opened outside the authenticated Staff dashboard.
    return name == "taxiq-staff" or name.startswith("staff-") and name != "staff-registration-invite"


def _paths(module, staff):
    """Only grant-owned URLs. Session-bound IDs are expanded inside Chromium."""
    if is_staff_module(module["id"]) != staff:
        return {}
    result = {}
    for index, template in enumerate(module["routes"], 1):
        path = _REDIRECTS.get(template, template)
        if path != template and path.partition("?")[0] not in module["routes"]:
            continue
        if path == "/staff/work-orders/:salonId?/:ticketId?":
            path = "/staff/work-orders"
        if path in ("/dashboard/*", "/staff/*"):
            path = path[:-2]
        if not re.fullmatch(r"/(?:@)?[a-zA-Z0-9_/:~-]*(?:\?[a-zA-Z]+=[\w-]+)?", path) or "//" in path:
            continue
        if bool(re.match(r"^/staff(?:/|\?|$)", path)) != staff or re.match(r"^/a(?:/|\?|$)", path):
            continue
        keys = re.findall(r":(\w+)", path)
        allowed = () if staff else ("tab", "settingsTab", "reportTab", "businessId", "businessSlug", "salonSlug", "handle")
        if any(key not in allowed for key in keys) or path.count(":") != len(keys):
            continue
        result[index] = path
    return result


def routes(module):
    return _paths(module, False)


def staff_routes(module):
    return _paths(module, True)


def writable(grant, name):
    path = grant["writes"].get(name, {}).get("path")
    if path not in (CATEGORY, TAGS) or path == TAGS and path not in grant.get("seeded", []):
        return None
    endpoints = grant["modules"][name]["api_endpoints"]
    if all(op + " " + path + suffix in endpoints for op, suffix in
           (("GET", ""), ("POST", ""), ("PUT", "/:id"))):
        return path


def preparation_routes(grant, name, matched):
    allowed = _SETUP.get(writable(grant, name))
    return [index for index, path in matched.items() if path == allowed]


def _receipt(action):
    """The actor records opaque references and operation names, never input values."""
    steps, check = action["steps"], action["check"]
    # The first frame may itself show the symptom. The broker validates the sealed pair.
    need(type(steps) is list and set(check) == {"label", "state"}
         and check["state"] in ("observed", "not_observed", "visible", "absent", "cropped"))
    for item in [*steps, check]:
        need(re.fullmatch(r"[a-zA-Z][a-zA-Z _-]{0,36}( [0-9]{1,6})?", label(item["label"])))
    for step in steps:
        need(set(step) == {"op", "label", "value"} and re.fullmatch(r"[a-z][a-z0-9_]{0,31}", step["op"])
             and step["value"] == "")


def _write_scope(action, grant, path):
    # A separate, explicitly granted QA record operation. No script may follow it.
    name, previous = action["module"], action["previous"]
    first, read = action["steps"]
    need(not is_staff_module(name) and path == _SETUP.get(writable(grant, name)))
    need(action["write"] in ("create", "edit") and QA.fullmatch(label(first["value"])))
    need(first == dict(op="prepare", label="QA", value=first["value"])
         and read == dict(op="read", label=label(read["label"]), value="")
         and action["check"] == dict(label=label(action["check"]["label"]), state="visible"))
    need((action["write"] == "edit" and QA.fullmatch(label(previous)) and previous != first["value"])
         or (action["write"] == "create" and previous == ""))


def validate(action, grant):
    """Resolve a capability. The browser opens before any action log or conclusion exists."""
    need(action["action"] == "scenario")
    live = action.get("live") is True
    if live:
        need(set(action) in (LIVE_SCOPE, LIVE_SCOPE | {"steps", "check"})
             and action["write"] == "none" and action["previous"] == "")
    else:
        need(set(action) == FIELDS | {"action", "module"})
    name, index = action["module"], action["route"]
    need(type(name) is str and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", name) and type(index) is int)
    module = grant["modules"][name]
    need(module["id"] == name)
    staff = is_staff_module(name)
    if staff:
        need(isinstance(grant.get("staff"), dict)
             and set(grant["staff"]) == {"userprofile/me", "staff/profile"})
    path = _paths(module, staff)[index]
    params = action["params"]
    need(type(params) is dict and set(params) == set(re.findall(r":(tab|settingsTab|reportTab)\b", path)))
    for key, value in params.items():
        need(type(value) is str and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,35}", value))
        path = path.replace(":" + key, value)
    if live:
        if "steps" in action:
            _receipt(action)
    elif action["write"] != "none":
        _write_scope(action, grant, path)
    else:
        # Legacy snapshots can be read back but are never accepted by the launcher.
        need(not any(step["op"] == "prepare" for step in action["steps"]))
    return path


def auto_name(case_ref):
    # Letters avoid strings that resemble phone numbers or account numbers.
    return "GD2 QA " + "".join(chr(65 + int(c, 16)) for c in digest(case_ref)[:10])


def original_request(conn, topic_id, revision, action, case_ref):
    """A positive extraction from a negative or conditional Telegram message is not consent."""
    from .scenario_plans import _ref
    data, proof = conn.execute("""SELECT payload,proof FROM rules_scenario_plans
        WHERE topic_id=? AND revision=?""", (topic_id, revision)).fetchone()
    plan = json.loads(data)
    append = plan["state"] == "APPEND"
    facts = [f for f in plan["facts"] if not append or f["name"] == "append"]
    source_topic = json.loads(proof)[2] if append else topic_id
    messages = conn.execute("""SELECT m.chat_id,m.message_id,m.text FROM rules_sources s
        JOIN messages m USING(chat_id,message_id) WHERE s.topic_id=? LIMIT 2""", (source_topic,)).fetchall()
    need(len(messages) == 1)
    chat, mid, text = messages[0]
    need(text and all(f["basis_refs"] == [_ref("source", chat, mid)] for f in facts))
    requested(action, facts, case_ref)
    requested(action, [("work", text)], case_ref)


def requested(action, facts, case_ref):
    """Authorize from the verified revision, never the model packet or deduplicated report."""
    if action["write"] == "none":
        return
    rows = [(f["name"], f["text"]) if isinstance(f, dict) else f for f in facts]
    additions = [text for key, text in rows if key == "append"]
    # The current APPEND contains only the original and this revision's facts.
    # A repeated amendment never grants permission from an earlier command.
    parts = additions or [v for k, v in rows if k != "object"]
    full = " ".join(v for _, v in rows)
    norm = folded(full)
    need(not re.search(r"\b(?:khong|dung|chua|cam|neu|chi xem|never|not|no|avoid|if|without|don.t|unless)\b", norm)
         and not UNSAFE.search(norm) and not re.search(r"(?:@|://|www\.|\?)", norm))
    name = action["steps"][0]["value"]
    auto = auto_name(case_ref)
    # Allow only imperative requests, with no arbitrary tail after a name.
    prefix = (r"(?:(?:/task|/bug|/feedback|/feature) )?"
              r"(?:(?:vui long|nho|de nghi|hay|please|can|can ban) )?")
    subject = r" (?:mot |a |new )?(?:qa )?(?:danh muc|category)(?: qa)?(?: ten| named)?"
    if action["write"] == "create":
        command = r"(?:tao(?: moi)?|them|create|add)" + subject
        if name == auto and "gd2 qa " not in norm:
            need(re.search(r"\bqa\b", folded(" ".join(parts))))
        else:
            command += " " + re.escape(folded(name))
    else:
        previous = action["previous"]
        command = (r"(?:sua|doi ten|cap nhat|edit|rename|update)" + subject +
                   " " + re.escape(folded(previous)) + r" (?:thanh|sang|to) " + re.escape(folded(name)))
    need(len(parts) == 1 and re.fullmatch(prefix + command + r"[.!]?", folded(" ".join(parts[0].split()))))
    if name != auto:
        need(name in parts[0] and action["previous"] in parts[0])


def view(grant, action):
    path = validate(action, grant)
    name = action["module"]
    module = grant["modules"][name]
    reads = [v[4:] for v in module["api_endpoints"] if v.startswith("GET /api/v1/")]
    if TAGS not in grant.get("seeded", []):
        reads = [p for p in reads if not p.startswith(TAGS)]
    staff = is_staff_module(name)
    payload = dict(
        captureMode="scenario",
        action=action,
        scenario_sha=digest(action),
        path=path,
        reads=reads,
        endpoint=None if staff else (writable(grant, name) if action["write"] != "none" else None),
        identities=grant["staff"] if staff else grant["identities"],
        documentSha=grant["documentSha"],
        static=grant["static"],
    )
    if staff:
        payload["slot"] = "staff"
        if "staff_business" in grant:
            pin = grant["staff_business"]
            need(pin == grant["identities"]["merchant/business"])
            payload["staffBusiness"] = pin["digest"]
    return payload


def measure(action, sample):
    expected_role = "staff" if is_staff_module(action["module"]) else "owner"
    need(set(sample) == {"role", "action", "safe", "scenario_sha", "before", "after", "steps", "write"}
         and sample["role"] == expected_role and sample["action"] == "scenario" and sample["safe"] is True
         and sample["scenario_sha"] == digest(action) and sample["write"] == action["write"]
         and sample["steps"] == [s["op"] for s in action["steps"]])
    if action.get("live") is True:
        need(action["write"] == "none")
        _receipt(action)
    for frame in ("before", "after"):
        state = sample[frame]
        need(set(state) == {"ready", "subject"} and state["ready"] is True and type(state["subject"]) is bool)
    state = action["check"]["state"]
    if state in ("observed", "not_observed"):
        # Integrity only. The agent chose this outcome via conclude.
        need(action.get("live") is True and sample["after"]["subject"] == (state == "observed"))
        return state.upper()
    # Readback of historical measurements and explicit QA record preparation.
    return "OBSERVED" if sample["after"]["subject"] else "NOT_OBSERVED"


def bug_verdict(action, measured):
    """A Bug checks the reported symptom. Task/Feedback keep raw visibility."""
    if action["action"] == "scenario" and action["check"]["state"] == "absent":
        return "NOT_OBSERVED" if measured == "OBSERVED" else "OBSERVED"
    return measured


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


def _direct_socket(control, end):
    # socket.recv_fds in the installed Python ignores its flags parameter.
    # Request close-on-exec atomically even if another thread is starting a tool.
    from array import array
    descriptors = array("i")
    control.settimeout(_remaining(end))
    data, records, flags, _ = control.recvmsg(1, socket.CMSG_SPACE(descriptors.itemsize),
                                              socket.MSG_CMSG_CLOEXEC)
    try:
        for level, kind, raw in records:
            if (level, kind) == (socket.SOL_SOCKET, socket.SCM_RIGHTS):
                descriptors.frombytes(raw[:len(raw) - len(raw) % descriptors.itemsize])
        need(data == b"D" and not flags & (socket.MSG_CTRUNC | socket.MSG_TRUNC)
             and len(records) == len(descriptors) == 1)
        channel = socket.fromfd(descriptors[0], socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            need(channel.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) == socket.SOCK_STREAM
                 and peer(channel) == peer(control))
            return channel
        except Exception:
            channel.close()
            raise
    finally:
        for fd in descriptors:
            os.close(fd)


class LiveBrowser:
    """Per-run tool channel to Node. The supervisor only opens and seals a session."""

    def __init__(self, ticket):
        self.ticket = ticket
        self.end = _live_end(ticket)
        self.sock = self.direct = self.sealed = None

    def _reply(self, command):
        try:
            reply = _receive_line(self.direct, self.end)
        except _SandboxError as exc:
            # The direct fd can close before Node's private stdout. Distinguish
            # this case from an intentional worker close without waiting on it.
            if exc.code == "actor_eof":
                try:
                    self.sock.setblocking(False)
                    self.sock.send(b"E")
                except OSError:
                    pass
            raise
        checked(_policy(), self.ticket)
        if "proposal" in reply:
            need(command.get("op") == "conclude" and set(reply) == {"proposal"})
            self.sealed = _seal(self.ticket, reply["proposal"])
            need(reply["proposal"]["check"]["state"] == command.get("outcome"))
        else:
            need(set(reply) in ({"snapshot"}, {"error"}, {"snapshot", "error"},
                                {"snapshot", "screenshot"}, {"error", "snapshot", "screenshot"}))
            if "screenshot" in reply:
                from .bug_vault import MAX_PNG, viewport_png
                image = reply["screenshot"]
                need(type(image) is str and len(image) <= 4 * (MAX_PNG // 3))
                viewport_png(base64.b64decode(image, validate=True))
            if "error" in reply:
                need(type(reply["error"]) is str and re.fullmatch(r"[a-z_]{1,48}", reply["error"]))
        return reply

    def start(self):
        need(self.sock is None and self.sealed is None)
        self.sock = socket.socket(socket.AF_UNIX)
        try:
            self.sock.settimeout(3)
            self.sock.connect(str(socket_path("gd2play")))
            need(peer(self.sock)[1] == UIDS["gd2play"])
            send_frame(self.sock, dict(op="open", ticket=self.ticket), CONTROL_LIMIT, deadline=self.end)
            self.direct = _direct_socket(self.sock, self.end)
            return self._reply({})
        except Exception:
            self.close()
            raise

    def step(self, command):
        try:
            need(self.direct is not None and self.sealed is None and type(command) is dict
                 and type(command.get("op")) is str and command["op"] != "commit")
            _send_line(self.direct, command, self.end)
            return self._reply(command)
        except Exception:
            self.close()
            raise

    def commit(self, ticket):
        try:
            need(self.sock is not None and self.sealed is not None and self.sealed == digest(ticket))
            packet = dict(op="commit", ticket=ticket)
            send_frame(self.sock, packet, CONTROL_LIMIT, deadline=self.end)
            result = read_frame(self.sock, LIMIT, deadline=self.end)
            need(result.pop("request") == digest(packet))
            return result
        finally:
            self.close()

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None
        if self.direct is not None:
            self.direct.close()
            self.direct = None


def checked(policy, ticket):
    need(set(ticket) == {"approval", "policy", "job", "run", "action", "kind", "deadline"})
    need(ticket["policy"] == digest(policy) and ticket["approval"] == policy["approval"])
    need(re.fullmatch(r"[0-9a-f]{32}", ticket["approval"]) and ticket["kind"] in ("issue", "append", "gd2"))
    need(re.fullmatch(r"[0-9a-f]{32}", ticket["run"]) and re.fullmatch(r"[0-9a-f]{64}", ticket["job"]))
    need(type(ticket["deadline"]) is int and policy["start"] <= time.time() < ticket["deadline"] <= policy["end"])
    action = ticket["action"]
    if action.get("action") == "scenario":
        need(ticket["kind"] == "gd2")
        return view(policy["dynamic"], action)
    need(set(action) == {"action", "target_ref", "subject_ref", "control_ref"} and
         action["action"] in ("select_tab", "filter_local"))
    legacy, = [v for v in policy["views"] if v["action"] == action]
    return legacy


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
             and live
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
    for name in ("node", "node_modules", "browsers", "kit/browser.mjs"):
        argv += ["--ro-bind", str(ROOT / name), "/" + name]
    argv += ["--ro-bind", str(STATE / "nexora.sock"), "/nexora.sock"]
    argv += ["--ro-bind", str(STATE / auth_state), "/nexora.json"]
    return argv + ["/node", "/kit/browser.mjs"] + (["--interactive"] if live else [])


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
         and not POLICY.is_symlink() and props.st_size <= CONTROL_LIMIT)
    return json.loads(POLICY.read_bytes(), object_pairs_hook=_pairs)


def _remaining(end):
    remaining = end - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


def _send_line(channel, payload, end):
    data = json.dumps(payload, allow_nan=False, separators=(",", ":")).encode()
    need(len(data) <= CONTROL_LIMIT)
    channel.settimeout(_remaining(end))
    channel.sendall(data + b"\n")


class _PeerClosed(Exception):
    """The worker dropped an uncommitted session."""


class _SandboxError(OSError):
    """Only these diagnostics may cross the process boundary."""

    def __init__(self, code):
        need(code in ("launch_failed", "session_invalid", "navigation_failed", "asset_mismatch",
                      "blocked_request", "page_not_ready", "snapshot_failed", "action_failed",
                      "capture_failed", "transport_failed", "browser_failed", "actor_eof"))
        super().__init__(code)
        self.code = code


def _receive_line(channel, end, *, watch=None, limit=LIMIT):
    reply = bytearray()
    while len(reply) < limit:
        if watch is not None:
            ready, _, _ = select([channel, watch], [], [], _remaining(end))
            if not ready:
                raise TimeoutError
            if watch in ready and channel not in ready:
                marker = watch.recv(1, socket.MSG_PEEK)
                if marker == b"E":
                    raise _SandboxError("actor_eof")
                if not reply and not marker:
                    raise _PeerClosed
                raise ValueError("unexpected control frame")
        channel.settimeout(_remaining(end))
        chunk = channel.recv(min(65536, limit - len(reply)))
        if not chunk:
            raise _SandboxError("actor_eof")
        reply.extend(chunk)
        if b"\n" in chunk:
            need(chunk.endswith(b"\n") and chunk.count(b"\n") == 1)
            try:
                result = json.loads(reply.decode(), object_pairs_hook=_pairs)
            except RecursionError as exc:
                raise ValueError("invalid sandbox frame") from exc
            need(type(result) is dict)
            if set(result) == {"failure"}:
                raise _SandboxError(result["failure"])
            return result
    raise ValueError("oversize sandbox frame")


def _failure_code(exc):
    if isinstance(exc, _SandboxError):
        return exc.code
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, ConnectionError):
        return "disconnected"
    if isinstance(exc, OSError):
        return "io"
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return "invalid"
    return "internal"


def _seal(ticket, action):
    """Both peers must see the same proposal, bound to the original grant and session."""
    need(type(action) is dict and action["check"]["state"] in ("observed", "not_observed"))
    sealed = dict(ticket, action=action)
    checked(_policy(), sealed)
    need(digest(action) == digest(dict(ticket["action"], steps=action["steps"], check=action["check"])))
    return digest(sealed)


def _authorize(conn, control, ticket, end, trace):
    """Authorize steps without seeing their arguments, pixels or results."""
    while True:
        item = _receive_line(control, end, watch=conn, limit=CONTROL_LIMIT)
        if set(item) == {"closed"} and item["closed"] is True:
            raise _PeerClosed
        if set(item) == {"proposal"}:
            break
        need(set(item) == {"check"} and item["check"] is True)
        checked(_policy(), ticket)
        _send_line(control, dict(ok=True), end)
        trace.stage = "browser_step"

    trace.stage = "proposal"
    expected = _seal(ticket, item["proposal"])
    _send_line(control, dict(ok=True), end)
    trace.stage = "commit_request"
    packet = read_frame(conn, CONTROL_LIMIT, deadline=end)
    need(set(packet) == {"op", "ticket"} and packet["op"] == "commit" and digest(packet["ticket"]) == expected)
    sealed = packet["ticket"]
    checked(_policy(), sealed)
    trace.stage = "browser_commit"
    _send_line(control, dict(op="commit", scenario_sha=digest(sealed["action"])), end)
    capture = _receive_line(control, end)
    checked(_policy(), sealed)
    measure(sealed["action"], capture["sample"])
    trace.stage = "vault_commit"
    return packet, _store(sealed, capture)


def _interactive(conn, uid, packet, policy, trace=None):
    if trace is None:
        trace = SimpleNamespace()
    need(uid == 994 and set(packet) == {"ticket", "op"} and packet["op"] == "open")
    ticket = packet["ticket"]
    view = checked(policy, ticket)
    need(ticket["action"].get("live") is True and "steps" not in ticket["action"])
    end = _live_end(ticket)
    argv = _browser_argv(ticket, view, live=True)
    claim(CLAIMS, ticket, policy)
    # Give Node an independent command socket. Only the authenticated worker
    # receives the other end. Child stdio remains private for authorization.
    agent, node = socket.socketpair()
    with agent, node:
        control, child = socket.socketpair()
        fd = node.fileno()
        with control, child, subprocess.Popen(argv, stdin=child, stdout=child, pass_fds=(fd,),
                                              stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin"}) as proc:
            try:
                child.close()
                node.close()
                conn.settimeout(_remaining(end))
                need(socket.send_fds(conn, [b"D"], [agent.fileno()]) == 1)
                agent.close()
                trace.stage = "browser_open"
                _send_line(control, dict(deadline=ticket["deadline"], view=view, directFd=fd), end)
                return _authorize(conn, control, ticket, end, trace)
            finally:
                # EOF, rejection and expiry all tear down the sandbox PID namespace.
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
        # A read-only receipt can never launch a browser or trigger a second capture.
        need(ticket["action"].get("write") in ("create", "edit") and not ticket["action"].get("live"))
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
                    trace = SimpleNamespace(stage="peer")
                    try:
                        uid = peer(conn)[1]
                        need(uid in ((994,) if name == "gd2play" else (994, 966)))
                        limit = LIMIT if name == "gd2store" and uid == 966 else CONTROL_LIMIT
                        trace.stage = "request"
                        request = read_frame(conn, limit, deadline=time.monotonic() + 3)
                        trace.stage = "policy"
                        policy = _policy()
                        if name == "gd2play" and request["op"] == "open":
                            trace.stage = "launch"
                            request, result = _interactive(conn, uid, request, policy, trace)
                        else:
                            trace.stage = "vault" if name == "gd2store" else "capture"
                            result = handle(name, uid, request, policy)
                        trace.stage = "response"
                        send_frame(conn, dict(result, request=digest(request)), LIMIT, deadline=time.monotonic() + 3)
                    except _PeerClosed:
                        print("browser_closed stage=listener_command code=peer_eof", file=sys.stderr, flush=True)
                    except Exception as exc:
                        print(f"browser_hold stage={trace.stage} code={_failure_code(exc)}",
                              file=sys.stderr, flush=True)
        finally:
            address.unlink(missing_ok=True)


if __name__ == "__main__":
    main(sys.argv[1])
