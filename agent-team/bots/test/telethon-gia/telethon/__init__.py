"""A Telethon for the tests, without any network. Telegram is the folder `may-chu` beside this package:

  tai-khoan.json   {phone: {id, username, ten, api_id, api_hash, ma, mat_khau}}
  tin.jsonl        what Telegram sends, one for each line: {cua, chat, loai, ten_chat, ma, nguoi, ten_nguoi, bot, noi_dung, tra_loi, anh, ...}
  loi.json         {action: {loai, giay, code, lan}}: that action fails `lan` times
  gui.jsonl        what was sent, and how
  viec.jsonl       every login, logout and opening of a session
  phien/<key>      the logins Telegram knows. Without the file a session is worth nothing.
"""
import asyncio
import base64
import json
import os
import sqlite3
import uuid
from pathlib import Path
from types import SimpleNamespace

from . import events
from .sessions import SQLiteSession  # noqa: F401  (the program takes it from telethon.sessions)

HOST = Path(__file__).resolve().parent.parent / "may-chu"


def read(name, otherwise):
    for _ in range(50):
        try:
            return json.loads((HOST / name).read_text(encoding="utf8"))
        except FileNotFoundError:
            return otherwise
        except (ValueError, PermissionError):  # it is being written
            import time
            time.sleep(0.01)
    return otherwise


def note(name, **line):
    with open(HOST / name, "a", encoding="utf8") as out:
        out.write(json.dumps(line, ensure_ascii=False) + "\n")


def fault(kind, seconds=None, code=None):
    base = ConnectionError if kind == "ConnectionError" else Exception
    error = type(kind, (base,), {})("the text of an error may hold anything: LOI-CO-BI-MAT")
    if seconds is not None:
        error.seconds = seconds
    if code is not None:
        error.code = code
    return error


def may_fail(action):
    given = read("loi.json", {}).get(action)
    if not given:
        return
    used = HOST / f"dung-{action}-{given.get('dot', 0)}"
    count = int(used.read_text()) if used.exists() else 0
    if count < given.get("lan", 1):
        used.write_text(str(count + 1))
        raise fault(given["loai"], given.get("giay"), given.get("code"))


def person(id, name, username=None, bot=False):
    return SimpleNamespace(id=id, first_name=name, last_name=None, username=username, bot=bot, title=None, phone="84900000000")


class MessageMediaWebPage:
    pass


class Message:
    def __init__(self, given):
        self.given, self.id, self.raw_text = given, given["ma"], given.get("noi_dung", "")
        self.chat_id, self.sender_id, self.out = given["chat"], given["nguoi"], given.get("ra", False)
        kind = given.get("loai", "nhom")
        self._sender = person(given["nguoi"], given.get("ten_nguoi"), given.get("username"), given.get("bot", False))
        self._chat = self._sender if kind == "rieng" else SimpleNamespace(
            id=given["chat"], title=given.get("ten_chat"), first_name=None, username=None, megagroup=kind == "nhom", broadcast=kind == "kenh")
        self.sender = None if given.get("thieu") else self._sender
        self.chat = None if given.get("thieu") else self._chat
        picture = given.get("anh")
        self.media = MessageMediaWebPage() if given.get("xem_truoc") else object() if picture else None
        self.photo = object() if picture or given.get("xem_truoc") else None
        self.document = self.sticker = None
        self.file = SimpleNamespace(size=given.get("co"), mime_type="image/jpeg")
        self.reply_to_msg_id = given.get("tra_loi")
        self.reply_to = SimpleNamespace(forum_topic=given.get("chu_de", False), reply_to_top_id=None)

    async def get_sender(self):
        return self._sender

    async def get_chat(self):
        return self._chat


class TelegramClient:
    def __init__(self, session, api_id, api_hash, *, flood_sleep_threshold=60, receive_updates=True, catch_up=False, sequential_updates=False,
                 connection_retries=5, retry_delay=1, auto_reconnect=True):
        assert flood_sleep_threshold == 0, "the library must not wait by itself"
        self.session, self.api, self.updates, self.catch_up = session, (api_id, api_hash), receive_updates, catch_up
        self.handlers, self.tasks, self.lock, self.pts, self.seen, self.gone = [], [], None, 0, set(), None

    def account(self):
        key = self.session and self.session.auth_key
        return key and read(f"phien/{key}", None)

    def user(self, account):
        return person(account["id"], account["ten"], account.get("username"))

    def add_event_handler(self, handler, _):
        self.handlers.append(handler)

    async def connect(self):
        may_fail("connect")
        self.gone = asyncio.get_running_loop().create_future()
        key = self.session.auth_key
        if key:
            # Telegram ends a session that is used twice at once. Here it is written down, and the test looks for it.
            self.lock = sqlite3.connect(HOST / f"mo-{key}", isolation_level=None, timeout=0)
            try:
                self.lock.execute("BEGIN EXCLUSIVE")
            except sqlite3.OperationalError:
                note("viec.jsonl", viec="HAI-CHU")
            note("viec.jsonl", viec="mo", tien_trinh=os.getpid())
        if self.updates and self.account():
            state = self.session.get_update_state(0)
            self.pts = state.pts if state and self.catch_up else len(self.lines())
            self.tasks = [asyncio.ensure_future(self.deliver()), asyncio.ensure_future(self.keep())]

    def lines(self):
        try:
            return (HOST / "tin.jsonl").read_text(encoding="utf8").splitlines()
        except FileNotFoundError:
            return []

    async def deliver(self):
        while True:
            lines = self.lines()
            while self.pts < len(lines):
                given = json.loads(lines[self.pts])
                self.pts += 1
                if given["cua"] != self.account()["id"]:
                    continue
                message = Message(given)
                self.seen.add(message.chat_id)
                self.session.process_entities([message._sender] + ([] if message._chat is message._sender else [message._chat]))
                if message.chat_id < -10 ** 12:
                    self.session.set_update_state(-10 ** 12 - message.chat_id, SimpleNamespace(pts=1))
                for handler in self.handlers:
                    try:
                        await handler(events.NewMessage.Event(message))
                    except Exception as error:  # like the library: the message is lost for the program
                        note("viec.jsonl", viec="handler " + type(error).__name__)
            if not self.account():
                self.end()
                return
            await asyncio.sleep(0.03)

    async def keep(self):
        while True:
            await asyncio.sleep(1)
            self.save()

    def save(self):
        self.session.set_update_state(0, SimpleNamespace(pts=self.pts))
        self.session.save()

    def end(self):
        if self.gone and not self.gone.done():
            self.gone.set_result(None)

    async def run_until_disconnected(self):
        await self.gone

    async def disconnect(self):
        for task in self.tasks:
            task.cancel()
        self.end()
        if self.session:
            if self.tasks:
                self.save()
            self.session.close()
        self.tasks = []
        if self.lock:
            self.lock.close()
            self.lock = None

    async def get_me(self):
        may_fail("get_me")
        account = self.account()
        return self.user(account) if account else None

    async def send_code_request(self, phone):
        may_fail("send_code")
        known = read("tai-khoan.json", {})
        if phone not in known:
            raise fault("PhoneNumberInvalidError")
        if self.api != (known[phone]["api_id"], known[phone]["api_hash"]):
            raise fault("ApiIdInvalidError")
        note("viec.jsonl", viec="ma")
        return SimpleNamespace(phone_code_hash="bam-" + phone[-2:])

    async def sign_in(self, phone=None, code=None, *, password=None, phone_code_hash=None):
        may_fail("sign_in")
        known = read("tai-khoan.json", {})
        if password is None:
            assert phone_code_hash == "bam-" + phone[-2:]
            if code != known[phone]["ma"]:
                raise fault("PhoneCodeInvalidError")
            self.phone = phone
            if known[phone].get("mat_khau"):
                raise fault("SessionPasswordNeededError")
        elif password != known[self.phone]["mat_khau"]:
            raise fault("PasswordHashInvalidError")
        account, key = known[self.phone], uuid.uuid4().hex
        (HOST / "phien").mkdir(exist_ok=True)
        (HOST / "phien" / key).write_text(json.dumps(dict(id=account["id"], ten=account["ten"], username=account.get("username"))), encoding="utf8")
        self.session.auth_key = key
        self.session.set_update_state(0, SimpleNamespace(pts=len(self.lines())))
        self.session.process_entities([self.user(account)])
        self.session.save()
        note("viec.jsonl", viec="dang-nhap")
        return self.user(account)

    async def log_out(self):
        may_fail("log_out")
        (HOST / "phien" / self.session.auth_key).unlink()
        note("viec.jsonl", viec="dang-xuat")
        session = self.session
        await self.disconnect()
        session.delete()
        self.session = None
        return True

    async def get_dialogs(self, limit=None):
        may_fail("get_dialogs")
        me = self.account()
        out, seen_ids = [], set()
        for entry in read("nhom.json", []):
            if me and entry.get("cua") not in (None, me["id"]):
                continue
            chat = entry["chat"]
            self.seen.add(chat)
            if chat in seen_ids:
                continue
            seen_ids.add(chat)
            kind = entry.get("loai", "nhom")
            if kind == "rieng":
                entity = person(chat, entry.get("ten", "Rieng"), entry.get("username"))
            else:
                entity = SimpleNamespace(
                    id=chat,
                    title=entry.get("ten", str(chat)),
                    first_name=None,
                    username=None,
                    megagroup=kind == "nhom",
                    broadcast=kind == "kenh",
                )
            out.append(SimpleNamespace(id=chat, name=entry.get("ten", str(chat)), entity=entity))
        for line in self.lines():
            given = json.loads(line)
            self.seen.add(given["chat"])
            if me and given.get("cua") != me["id"]:
                continue
            if given["chat"] in seen_ids:
                continue
            seen_ids.add(given["chat"])
            msg = Message(given)
            out.append(SimpleNamespace(id=given["chat"], name=given.get("ten_chat") or given.get("ten_nguoi") or str(given["chat"]), entity=msg._chat))
        return out[:limit] if limit is not None else out

    async def get_input_entity(self, chat):
        if chat in self.seen or self.session.knows(chat):
            return SimpleNamespace(chat=chat)
        raise ValueError("Could not find the input entity")

    async def send_message(self, peer, text, *, reply_to=None, parse_mode="md", link_preview=True):
        may_fail("send")
        note("gui.jsonl", chat=peer.chat, noi_dung=text, tra_loi=reply_to, parse_mode=parse_mode, link_preview=link_preview)
        may_fail("sau_gui")
        return SimpleNamespace(id=9000 + len((HOST / "gui.jsonl").read_text(encoding="utf8").splitlines()))

    async def get_messages(self, chat, *, ids):
        may_fail("get_messages")
        for line in self.lines():
            given = json.loads(line)
            if given["chat"] == chat and given["ma"] == ids:
                return Message(given)
        return None

    async def download_media(self, message, *, file):
        assert file is bytes
        while (HOST / "giu-anh").exists():
            await asyncio.sleep(0.03)
        may_fail("download")
        return base64.b64decode(message.given["anh"])
