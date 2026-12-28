"""Lets Admin connect another Agent CLI (a vendor) for Microbig's GĐ2 and GĐ3: open a link, paste its code, done.

listener/gd2-native/add-vendor.sh does the work. Admin cannot run it: Admin has no Internet and no right to install a
program. So systemd starts this helper as root when Admin calls its socket. The helper runs the loader, tells Admin
where the sign-in stands and passes on what the person answers, then leaves when it is not needed.
Links, codes and keys stay in memory: they reach no file and no log, and only the sign-in link goes back to Admin.
"""

import codecs
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import sys
import time
import uuid

from .secret_ipc import ADMIN_GROUP, Peer, RemoteError, harden_process, peer_credentials, read_frame, send_frame

SOCKET = Path("/run/microbig-vendors/vendors.sock")
LOADER = Path("/opt/agentfleet/gd2/microbig/add-vendor.sh")
VENDORS = Path("/data/agent-vendors")
BOT_KEY = Path("/etc/tg-triage/secrets/model-key.json")
IDLE, OPEN, SIGN_IN, QUIET, KILL = 60, 60, 600, 2, 15  # seconds
OUTPUT, REPLY = 256 * 1024, 128 * 1024

_NAME = re.compile(r"[a-z][a-z0-9-]{0,30}")
_ACTOR = re.compile(r"admin-ui\.[0-9a-f]{12}")
_ARGS = {"status": {}, "connect": dict(vendor=str, way=str, key=str, actor=str), "remove": dict(vendor=str, actor=str),
         "answer": dict(job=str, turn=int, text=str), "cancel": dict(job=str)}
_SIGN_IN = re.compile(r"^2/2 Đăng nhập[^\n]*\n", re.M)  # add-vendor.sh has the program and starts to sign in
_CHOICE = re.compile(r"^[ \t]*(\d{1,2})[.)][ \t]+(\S[^\n]*?)[ \t]*$", re.M)
_USER_CODE = re.compile(r"\b[A-Z0-9]{4,5}-[A-Z0-9]{4,5}\b")
_ERROR = re.compile(r"\berror: ?([^\n]+)", re.I)
# Complete, and with nothing after the host that would lead a browser somewhere else.
_LINK = re.compile(r"https://([\w.-]+)(?=[/?#\s])[^\s\"'<>]*(?=\s)")


def request(op, args=None, *, path=None):
    """The side of Admin. Only a root process may answer."""
    start = time.monotonic()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(3)
            conn.connect(os.fspath(path or SOCKET))
            if peer_credentials(conn)[1] != 0:
                raise RemoteError("helper_incompatible")
            send_frame(conn, {"op": op, "args": args or {}}, start + 3)
            reply = read_frame(conn, start + 10, REPLY)  # the first call also starts the helper
    except (AttributeError, OSError):
        raise RemoteError("helper_unavailable") from None
    if "error" in reply:
        raise RemoteError(reply["error"])
    return reply


def _plain(raw):
    """The text a person would read. Some CLIs draw on a terminal: they move the cursor instead of printing spaces."""
    text = re.sub(r"\x1b\[(\d*)C", lambda move: " " * min(int(move[1] or 1), 80), raw)
    text = re.sub(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)", "", text)
    text = re.sub(r"\x1b\[\d*G", " ", text)
    text = re.sub(r"\x1b\[[0-9;]*[ABDFHJKSTdf]|\r\n?", "\n", text)
    return re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|[()][A-Z0-9]|[=>78])|[\x00-\x08\x0b-\x1f\x7f]", "", text)


def _public(text):
    """Without the account and anything as long as a key."""
    text = re.sub(r"([\w.+-])[\w.+-]*@([\w.-]+)", r"\1***@\2", text)
    return re.sub(r"[\w./+=~-]{24,}", "…", text).strip()[:300]


def _read(path):
    try:
        value = json.loads(path.read_bytes())
    except (OSError, ValueError, RecursionError):
        return None
    return value if type(value) is dict else None


def _described(name):
    """The description installed with the loader wins, as in add-vendor.sh."""
    return _read(LOADER.parent / "vendors" / f"{name}.json") or _read(VENDORS / name / "vendor.json")


def _login(name):
    login = (_described(name) or {}).get("login")
    return login if type(login) is dict else {}


def _row(name, about, loaded=None):
    login = about.get("login", {})
    keys = list(login.get("keys", {}).values())
    # Some need no login: the loader then only installs them.
    return dict(name=name, label=about.get("label") or name.capitalize(), connected=loaded is not None, hint=login.get("hint"),
                models=len((loaded or {}).get("models", {})), prefixes=keys,
                ways=[way for way, there in (("link", login.get("command")), ("key", keys)) if there] or ["none"])


_BOT_DEEPSEEK_SCOPE = re.compile(r"^deepseek\|https://api\.deepseek\.com(?:/|$)")


def _bot_has_key():
    """The bot may already call DeepSeek with a key of its own. add-vendor.sh reads it, this helper only looks whose it is."""
    return bool(_BOT_DEEPSEEK_SCOPE.match(str((_read(BOT_KEY) or {}).get("scope", ""))))


def listing():
    """`vendors` have a description of their own, are connected, or can be with a key the bot has. `providers` need
    nothing but a key, see providers.json."""
    names = {file.stem for file in LOADER.parent.glob("vendors/*.json")} | {file.parent.name for file in VENDORS.glob("*/vendor.json")}
    rows = []
    for name in sorted(names):
        try:
            if _NAME.fullmatch(name):
                rows.append(_row(name, _described(name), _read(VENDORS / name / "vendor.json")))
        except (AttributeError, TypeError):
            pass  # One broken description must not hide the other vendors.
    providers = (_read(LOADER.parent / "providers.json") or {}).get("providers", {})
    if "deepseek" in providers and _bot_has_key():
        row = next((row for row in rows if row["name"] == "deepseek"), None)
        if row is None and "deepseek" not in names:
            names.add("deepseek")
            row = _row("deepseek", dict(label=providers["deepseek"][0], login=dict(keys=dict(key=""))))
            rows.append(row)
        if row is not None:
            row["ways"] = ["bot", *row["ways"]]
    return dict(vendors=rows, providers=[[name, label] for name, (label, _) in providers.items() if name not in names])


class Job:
    """One run of add-vendor.sh, read the way the person in front of Admin has to see it."""

    def __init__(self, vendor, arguments, first="", step="program"):
        self.id, self.vendor, self.label, self.step = str(uuid.uuid4()), vendor["name"], vendor["label"], step
        login = _login(self.vendor)
        self.host, self.terminal, self.opens = login.get("host"), login.get("terminal") is True, first == "m"
        self.raw, self.link, self.account, self.turn, self.stopped, self.result = "", None, None, 0, None, None
        self.secrets = []
        self.changed = self.since = time.monotonic()
        self.decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        self.process = subprocess.Popen(
            ["/bin/bash", os.fspath(LOADER), *arguments], bufsize=0, start_new_session=True, cwd="/",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LANG": "C.UTF-8"})
        self.output = self.process.stdout.fileno()
        try:
            self._write(first, "\n")
        except RemoteError:
            pass  # the loader has already ended, and its output says why

    def _write(self, text, end):
        if len(text) > 5 and text not in self.secrets:
            self.secrets.append(text)
        try:
            os.write(self.process.stdin.fileno(), (text + end).encode())
        except OSError:
            raise RemoteError("job_expired") from None

    def _scrub(self, text):
        for secret in sorted(self.secrets, key=len, reverse=True):
            text = text.replace(secret, "…")
        return text

    def read(self):
        data = os.read(self.output, 65536)
        self.changed = time.monotonic()
        if not data:
            return self._finish()
        self.raw = (self.raw + self.decode(data))[-OUTPUT:]
        if self.step == "program" and (mark := _SIGN_IN.search(self.raw)):
            self.step, self.since, self.raw = "login", self.changed, self.raw[mark.end():]
        if self.step == "login":
            text = _plain(self.raw)
            if self.link is None:
                self.link = next((found[0] for found in _LINK.finditer(text) if self.host in (None, found[1])), None)
            if account := re.search(r"[\w.+-]+@[\w-]+\.[\w.-]*\w", text):
                self.account = _public(account[0])

    def tick(self):
        """What no output tells."""
        now = time.monotonic()
        quiet, waited, look = now - self.changed, now - self.since, self.look()
        if self.stopped is not None:
            if quiet > KILL:
                self._signal(signal.SIGKILL)
        elif self.step == "login":
            if self.opens and not self.turn and not self.link and waited > OPEN:
                self.stop(f"{self.label} chưa đưa ra đường dẫn đăng nhập. Hãy thử lại sau.")
            elif waited > SIGN_IN:
                self.stop("Quá 10 phút chưa đăng nhập xong nên đã dừng.")
            elif self.terminal and self.turn and quiet > QUIET and _ERROR.search(_plain(self.raw)):
                self.stop(f"{self.label} chưa nhận đăng nhập này. Hãy kết nối lại để lấy mã mới.")  # it offers another try and waits
            elif look["phase"] == "choosing" and len(look["choices"]) == 1 and quiet > QUIET / 4:
                self.answer(self.turn, look["choices"][0]["value"])
        if self.process.poll() is not None and quiet > KILL:
            self._finish()

    def _signal(self, number):
        try:
            os.killpg(self.process.pid, number)
        except ProcessLookupError:
            pass

    def stop(self, message):
        """An empty message: the person stopped it."""
        self.stopped, self.changed = message, time.monotonic()
        self._signal(signal.SIGTERM)

    def answer(self, turn, text):
        text = text.strip()
        look = self.look()
        if turn != self.turn or look["phase"] not in ("waiting", "choosing"):
            raise RemoteError("job_expired")  # another tab was faster
        offered = [row["value"] for row in look.get("choices", [])] or [text]
        if text not in offered or not 0 < len(text) <= 4096 or not text.isprintable():
            raise RemoteError("bad_format")
        self.raw, self.link, self.changed = "", None, time.monotonic()
        self.turn += 1
        self._write(text, "\r" if self.terminal else "\n")

    def look(self):
        if self.result:
            return self.result
        if self.stopped is not None:
            return dict(phase="stopping")
        text = _plain(self.raw)
        if self.step != "login":
            percent = re.findall(r"(\d{1,3})\.\d%", text)
            return dict(phase="removing" if self.step == "remove" else "starting", percent=int(percent[-1]) if percent else None)
        seconds = max(0, int(SIGN_IN - (time.monotonic() - self.since)))
        if self.link:
            code = _USER_CODE.search(text.replace(self.link, ""))
            return dict(phase="waiting", url=self.link, code=code and code[0], seconds=seconds)
        before, _, prompt = text.rpartition("\n")
        rows = [] if self.terminal or not prompt.strip() else list(_CHOICE.finditer(before + "\n"))
        if rows:
            return dict(phase="choosing", question=_public(before[:rows[0].start()].strip().rpartition("\n")[2]), seconds=seconds,
                        choices=[dict(value=row[1], label=_public(row[2])) for row in rows])
        return dict(phase="starting" if self.opens and not self.turn else "checking")

    def _finish(self):
        code = self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()
        text = _plain(self.raw).strip()
        last = _public(text.rpartition("\n")[2])
        if code == 0:
            self.result = dict(phase="done", message=last)  # also when it was too late to cancel
        elif self.stopped == "":
            self.result = dict(phase="cancelled")
        else:  # 10: the loader wrote its last line for the person
            self.result = dict(phase="failed", message=self.stopped or (last if code == 10 else f"Máy chủ chưa kết nối được {self.label}. Hãy thử lại sau."))
        said = _ERROR.search(self._scrub(text))
        self.secrets.clear()
        print(f"vendor {self.vendor} {self.result['phase']} step={self.step} code={code}", _public(said[0]) if said and code else "",
              file=sys.stderr, flush=True)
        self.raw = ""

    def view(self):
        return dict(self.look(), id=self.id, vendor=self.vendor, label=self.label, turn=self.turn, account=self.account)


class Helper:
    def __init__(self):
        self.job = None

    @property
    def running(self):
        return self.job is not None and self.job.result is None

    def handle(self, op, args):
        fields = _ARGS.get(op)
        if fields is None or type(args) is not dict or {key: type(value) for key, value in args.items()} != fields:
            raise RemoteError("bad_request")
        if op in ("connect", "remove"):
            self._start(op, **args)
        elif op != "status":
            if not self.running or args["job"] != self.job.id:
                raise RemoteError("job_not_found")
            if op == "answer":
                self.job.answer(args["turn"], args["text"])
            elif self.job.stopped is None:
                self.job.stop("")
        return dict(listing(), job=self.job and self.job.view())

    def _start(self, op, vendor, actor, way=None, key=""):
        if self.running:
            raise RemoteError("busy")
        offered = listing()
        rows = offered["vendors"] + [_row(name, dict(label=label, login=dict(keys=dict(key="")))) for name, label in offered["providers"] if name == vendor]
        known, key = next((row for row in rows if row["name"] == vendor), None), key.strip()
        if known is None or not _ACTOR.fullmatch(actor) or op == "connect" and (way not in known["ways"] or (way == "key") != bool(key)):
            raise RemoteError("bad_request")
        if len(key) > 4096 or not key.isprintable() or key and not key.startswith(tuple(known["prefixes"])):
            raise RemoteError("bad_format")
        print(f"vendor {vendor} {op} way={way} by {actor}", file=sys.stderr, flush=True)
        if op == "remove":
            self.job = Job(known, ["remove", vendor], step="remove")
        else:
            self.job = Job(known, [vendor], {"link": "m", "bot": "bot"}.get(way, key))


def _answer(helper, conn, permit):
    start = time.monotonic()
    try:
        with permit(conn) as peer:
            frame = read_frame(conn, start + 2)
            peer.check()
            try:
                if frame.keys() != {"op", "args"} or type(frame["op"]) is not str:
                    raise RemoteError("bad_request")
                reply = helper.handle(frame["op"], frame["args"])
            except RemoteError as error:
                reply = dict(error=error.code)
            send_frame(conn, reply, start + 5, REPLY)
    except (OSError, RemoteError):
        pass  # not Admin, or it went away


def serve(listener, permit, *, idle=IDLE):
    """One thread: a request is short, and the run of the loader is only watched."""
    helper, seen = Helper(), time.monotonic()
    while helper.running or time.monotonic() - seen < idle:
        ready = select.select([listener] + ([helper.job.output] if helper.running else []), [], [], 0.5)[0]
        if helper.running:
            if helper.job.output in ready:
                helper.job.read()
            if helper.running:
                helper.job.tick()
        if listener in ready:
            conn, _ = listener.accept()
            seen = time.monotonic()
            with conn:
                _answer(helper, conn, permit)


def main():
    import grp
    import pwd
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        raise SystemExit("vendor_connect: systemd starts this through microbig-vendors.socket")
    harden_process()
    admin = dict(uid=pwd.getpwnam("tglistener").pw_uid, gid=grp.getgrnam(ADMIN_GROUP).gr_gid)
    with socket.socket(fileno=3) as listener:
        serve(listener, lambda conn: Peer.connect(conn, **admin))


if __name__ == "__main__":
    main()
