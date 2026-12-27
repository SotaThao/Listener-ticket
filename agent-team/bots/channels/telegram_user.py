"""Real Telegram accounts for the gate (telegram-gate.mjs), the only program that starts this one.

One JSON object per line. A request on stdin has `id` and `lenh`; its answer on stdout has the same `id`. A line with `su_kien`
is an event. Nothing else is written to stdout, and secrets only ever come in through stdin.

A real account sees every conversation of its owner. Text and pictures are written down for assigned chats only. Of a group that
is not assigned the gate hears the code, the name and the sender. Of any other private chat or broadcast channel nothing is
written, told or logged, not even that it exists.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import sqlite3
import sys
import threading
import time
import warnings
from pathlib import Path

MAX_PICTURE = 10 << 20
MAX_TEXT = 4096
MAX_BATCH = 20
TRIES = 3
SEEN_DAYS = 30
REPEAT_SECONDS = 60       # one group and sender are told again only after this long
PROBE_SECONDS = 120
CHANNEL_BASE = -10 ** 12  # below this a chat number is a channel or supergroup, between it and 0 a small group
OWNER_ROW = 0             # Telethon keeps the number of the account itself in the row of entity 0

OUT = None
LOCK = threading.Lock()


def say(**line):
    data = json.dumps(line, ensure_ascii=False).encode() + b"\n"
    with LOCK:
        OUT.write(data)
        OUT.flush()


def log(text):
    print("[telegram] " + text, file=sys.stderr, flush=True)


class SafeHandler(logging.Handler):
    """Severity and kind of error only. The library puts chat numbers and answers of Telegram in its messages."""

    def emit(self, record):
        if record.levelno >= logging.WARNING:
            kind = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else "-"
            log(f"{record.name} {record.levelname} {kind}")


class Problem(Exception):
    """Something the Owner may read. `more` goes to the caller as it is."""

    def __init__(self, text, **more):
        super().__init__(text)
        self.more = more


def waiting_text(seconds):
    minutes = max(1, -(-int(seconds) // 60))
    return f"Telegram yêu cầu chờ {minutes} phút rồi mới được làm tiếp." if seconds > 90 else f"Telegram yêu cầu chờ {int(seconds)} giây rồi mới được làm tiếp."


# By name: the names are the same in every 1.x, and a class that is missing in one of them must not stop the program.
LOGIN = {
    "PhoneNumberInvalidError": "Số điện thoại không đúng. Nhập cả mã quốc gia, ví dụ +84.",
    "PhoneNumberBannedError": "Số điện thoại này đang bị Telegram khóa.",
    "PhoneNumberUnoccupiedError": "Số điện thoại này chưa có tài khoản Telegram.",
    "PhoneNumberFloodError": "Số điện thoại này đã xin mã quá nhiều lần. Thử lại sau vài giờ.",
    "PhonePasswordFloodError": "Đã đăng nhập sai quá nhiều lần. Thử lại sau vài giờ.",
    "ApiIdInvalidError": "api_id hoặc api_hash không đúng.",
    "ApiIdPublishedFloodError": "api_id này bị Telegram hạn chế. Tạo api_id riêng của bạn.",
    "PhoneCodeInvalidError": "Mã đăng nhập không đúng. Kiểm tra lại rồi nhập lại.",
    "PhoneCodeEmptyError": "Mã đăng nhập không đúng. Kiểm tra lại rồi nhập lại.",
    "PhoneCodeExpiredError": "Mã đăng nhập đã hết hạn. Hãy bắt đầu lại để nhận mã mới.",
    "PasswordHashInvalidError": "Mật khẩu hai lớp không đúng. Nhập lại.",
}
AGAIN = {"PhoneCodeInvalidError", "PhoneCodeEmptyError", "PasswordHashInvalidError"}  # the same step may be tried again
LOST = {"AuthKeyUnregisteredError", "AuthKeyInvalidError", "SessionRevokedError", "SessionExpiredError", "UserDeactivatedError",
        "UserDeactivatedBanError", "AuthKeyDuplicatedError", "AuthKeyPermEmptyError", "UnauthorizedError"}
NETWORK = "Không kết nối được tới Telegram. Kiểm tra mạng trên máy chủ rồi thử lại."
CONNECTING = "Đang kết nối tới Telegram."
LOGGED_OUT = "Phiên Telegram đã bị đăng xuất hoặc thu hồi. Kết nối lại tài khoản này trên trang."


def is_network(error):
    return isinstance(error, (OSError, asyncio.TimeoutError, TimeoutError)) or type(error).__name__ in ("ServerError", "TimedOutError", "RpcCallFailError")


def seconds_of(error):
    seconds = getattr(error, "seconds", None)
    return max(1, seconds) if type(seconds) is int else None


def login_problem(error):
    kind, seconds = type(error).__name__, seconds_of(error)
    if seconds:
        return Problem(waiting_text(seconds), cho=seconds, lai=True)
    if kind in LOGIN:
        return Problem(LOGIN[kind], lai=kind in AGAIN)
    if is_network(error):
        return Problem(NETWORK, ma="network", lai=True)
    return Problem(f"Telegram từ chối bước này ({kind}).")


class Inbox:
    """What has arrived and is not taken yet. A message is in here before Telegram is told that we have it."""

    def __init__(self, path):
        self.db = db = sqlite3.connect(str(path), isolation_level=None, timeout=10)
        db.execute("PRAGMA secure_delete = ON")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS tin (dong INTEGER PRIMARY KEY AUTOINCREMENT, chat INTEGER NOT NULL, ma INTEGER NOT NULL,
              nguoi TEXT NOT NULL, noi_dung TEXT NOT NULL, tra_loi TEXT, xong INTEGER NOT NULL, lan INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS anh (dong INTEGER NOT NULL, du_lieu BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS da_thay (chat INTEGER, ma INTEGER, luc REAL, PRIMARY KEY (chat, ma)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS cho (noi TEXT PRIMARY KEY, den REAL NOT NULL);""")
        # Listener keeps the last number it has done. An inbox made anew must go on above it, or its first messages would be
        # taken for done and be deleted.
        if not db.execute("SELECT 1 FROM sqlite_sequence WHERE name = 'tin'").fetchone():
            db.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('tin', ?)", (int(time.time() * 1000),))
        db.execute("DELETE FROM da_thay WHERE luc < ?", (time.time() - SEEN_DAYS * 86400,))

    def _all(self, body):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            result = body()
            self.db.execute("COMMIT")
            return result
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def add(self, chat, ma, nguoi, noi_dung, tra_loi, ready):
        def body():
            if not self.db.execute("INSERT OR IGNORE INTO da_thay VALUES (?, ?, ?)", (chat, ma, time.time())).rowcount:
                return None
            return self.db.execute("INSERT INTO tin (chat, ma, nguoi, noi_dung, tra_loi, xong) VALUES (?, ?, ?, ?, ?, ?)",
                                   (chat, ma, nguoi, noi_dung, tra_loi, int(ready))).lastrowid
        return self._all(body)

    def unfinished(self):
        return self.db.execute("SELECT dong, chat, ma, lan FROM tin WHERE xong = 0 ORDER BY dong LIMIT 1").fetchone()

    def finish(self, row, pictures=(), missing=""):
        def body():
            for data in pictures:
                self.db.execute("INSERT INTO anh VALUES (?, ?)", (row, data))
            self.db.execute("UPDATE tin SET xong = 1, noi_dung = noi_dung || ? WHERE dong = ?", (missing, row))
        self._all(body)

    def tried(self, row):
        self.db.execute("UPDATE tin SET lan = lan + 1 WHERE dong = ?", (row,))

    def drop(self, row):
        self._all(lambda: [self.db.execute(f"DELETE FROM {table} WHERE dong = ?", (row,)) for table in ("anh", "tin")])

    def done(self, cursor):
        if self.db.execute("SELECT 1 FROM tin WHERE dong <= ? LIMIT 1", (cursor,)).fetchone():
            self._all(lambda: [self.db.execute(f"DELETE FROM {table} WHERE dong <= ?", (cursor,)) for table in ("anh", "tin")])

    def batch(self):
        """The finished messages at the front, and the address of every one behind them. The order never changes."""
        ready, waiting, size = [], [], 0
        for row, chat, ma, nguoi, noi_dung, tra_loi, xong in self.db.execute(
                "SELECT dong, chat, ma, nguoi, noi_dung, tra_loi, xong FROM tin ORDER BY dong LIMIT 500").fetchall():
            if not waiting and xong and len(ready) < MAX_BATCH and size < MAX_PICTURE:
                pictures = [data for data, in self.db.execute("SELECT du_lieu FROM anh WHERE dong = ?", (row,))]
                size += sum(map(len, pictures))
                ready.append(dict(dong=row, chat=chat, ma=str(ma), nguoi=nguoi, noi_dung=noi_dung, tra_loi=tra_loi,
                                  anh=[base64.b64encode(data).decode() for data in pictures]))
            else:
                waiting.append(dict(dong=row, chat=chat, ma=str(ma), nguoi=nguoi))
        return ready, waiting

    def wait_until(self, place, until):
        self.db.execute("INSERT INTO cho VALUES (?, ?) ON CONFLICT (noi) DO UPDATE SET den = max(den, excluded.den)", (place, until))

    def waits(self, *places):
        """How many seconds Telegram still wants us to wait before we send there."""
        row = self.db.execute(f"SELECT max(den) FROM cho WHERE noi IN ({','.join('?' * len(places))})", places).fetchone()
        return max(0, (row[0] or 0) - time.time())

    def close(self):
        self.db.close()


def make_session(path, keeps):
    """A session file that holds the login and nothing about people. Telethon would keep the name, username and phone number of
    everybody the account ever sees. `keeps(chat)`: only of these the access key is kept, without a name."""
    from telethon.sessions import SQLiteSession

    class Session(SQLiteSession):
        def _entities_to_rows(self, tlo):
            rows = [(row[0], row[1], None, None, None) for row in super()._entities_to_rows(tlo)]
            return [row for row in rows if row[0] == OWNER_ROW or keeps(row[0])]

        def set_update_state(self, entity_id, state):
            if entity_id == OWNER_ROW or keeps(CHANNEL_BASE - entity_id):
                super().set_update_state(entity_id, state)

    return Session(str(path))


def make_client(path, api_id, api_hash, keeps=lambda chat: False, **options):
    from telethon import TelegramClient
    # flood_sleep_threshold 0: the library never waits by itself, so the Owner always hears of it.
    return TelegramClient(make_session(path, keeps), api_id, api_hash, flood_sleep_threshold=0, **options)


async def quietly(action, seconds=10):
    try:
        return await asyncio.wait_for(action, seconds)
    except Exception:  # closing or asking once more: the caller goes on without it
        return None


def name_of(entity):
    names = [getattr(entity, "first_name", None), getattr(entity, "last_name", None)]
    return " ".join(filter(None, names)).strip() or getattr(entity, "title", None) or getattr(entity, "username", None) or ""


def account_of(me):
    return dict(id=me.id, username=getattr(me, "username", None) or "", ten=name_of(me))


def picture_of(message):
    """(there is one, its size when Telegram says so). A sticker or the preview of a link is not a picture somebody sent."""
    if getattr(message, "sticker", None) or type(getattr(message, "media", None)).__name__ == "MessageMediaWebPage":
        return False, None
    file = getattr(message, "file", None)
    there = getattr(message, "photo", None) or (
        getattr(message, "document", None) and getattr(file, "mime_type", None) in ("image/png", "image/jpeg", "image/webp"))
    return bool(there), getattr(file, "size", None)


def reply_of(message):
    """The message it answers. The root of a forum topic is no answer."""
    target, header = getattr(message, "reply_to_msg_id", None), getattr(message, "reply_to", None)
    if type(target) is not int or (getattr(header, "forum_topic", False) and not getattr(header, "reply_to_top_id", None)):
        return None
    return str(target)


def is_group(chat, entity):
    """True, False, or None when Telegram did not say."""
    if CHANNEL_BASE < chat < 0:
        return True
    if chat > 0:
        return False
    return None if entity is None else getattr(entity, "megagroup", False) is True


class Connection:
    """One account: the only one that has its session open."""

    def __init__(self, name, given):
        self.name, self.folder = name, Path(given["thu_muc"])
        self.api, self.account = (given["api_id"], given["api_hash"]), given["tai_khoan"]
        self.inbox = Inbox(self.folder / "hop-thu.sqlite")
        self.client, self.problem, self.told = None, CONNECTING, {}
        self.news, self.work, self.nudge, self.reader = asyncio.Event(), asyncio.Event(), asyncio.Event(), 0
        self.side = set()
        self.update(given)
        self.tasks = [asyncio.ensure_future(self.run()), asyncio.ensure_future(self.finish_messages())]

    def update(self, given):
        self.chats, self.report, self.code = set(given["kenh"]), given["nhan"], given["ma_cho"]
        self.keep = self.chats | {self.account} | ({self.report} if self.report is not None else set())

    def state(self, problem, again=False):
        """What the page shows. `again`: only the time Telegram wants us to wait has changed."""
        if problem != self.problem or again:
            self.problem, seconds = problem, self.inbox.waits("")
            say(su_kien="tinh-trang", ten=self.name, loi=problem, cho_den=int((time.time() + seconds) * 1000) if seconds else None)
        self.news.set()

    # --- the connection ---------------------------------------------------------------------------------------------------

    async def run(self):
        from telethon import events
        pause = 5
        while True:
            self.nudge.clear()
            try:
                # Without `catch_up` everything written while the program was not running would be lost.
                self.client = make_client(self.folder / "phien", *self.api, keeps=lambda chat: chat in self.keep, catch_up=True,
                                          sequential_updates=True, connection_retries=-1, retry_delay=5, auto_reconnect=True)
                self.client.add_event_handler(self.arrived, events.NewMessage())
                late = asyncio.get_running_loop().call_later(30, lambda: self.state(NETWORK))
                try:
                    await self.client.connect()
                    me = await self.client.get_me()
                finally:
                    late.cancel()
                if me is None or me.id != self.account:
                    raise Problem(LOGGED_OUT if me is None else "Tệp phiên không thuộc tài khoản đã kết nối.")
                self.state(None)
                pause = 5
                self.work.set()
                probe = asyncio.ensure_future(self.probe())
                try:
                    await self.client.run_until_disconnected()
                finally:
                    probe.cancel()
                self.state(NETWORK)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                lost = type(error).__name__ in LOST
                if seconds_of(error):
                    pause = max(pause, seconds_of(error))
                self.state(str(error) if isinstance(error, Problem) else LOGGED_OUT if lost
                           else waiting_text(seconds_of(error)) if seconds_of(error)
                           else NETWORK if is_network(error) else f"Kết nối Telegram bị lỗi ({type(error).__name__}).")
                if lost or isinstance(error, Problem):
                    pause = 600
            finally:
                client, self.client = self.client, None
                if client:
                    await quietly(client.disconnect(), 5)
            try:
                await asyncio.wait_for(self.nudge.wait(), pause)
            except asyncio.TimeoutError:
                pass
            pause = min(pause * 2, 300) if pause < 300 else pause

    async def probe(self):
        """The library connects again by itself and says nothing about it. The Owner should know."""
        while True:
            await asyncio.sleep(15 if self.problem else PROBE_SECONDS)
            there = await quietly(self.client.get_me(), 20)
            self.state(None if there else NETWORK)
            if there:
                self.work.set()

    def alive(self):
        if not self.client or self.problem:
            raise Problem(self.problem or NETWORK, sent=False, **({"ma": "mat-phien"} if self.problem == LOGGED_OUT else {}))
        return self.client

    async def close(self):
        # Before Python 3.12 `wait_for` loses a cancel that comes just when what it waits for is done, so once is not enough.
        left = {*self.tasks, *self.side}
        while left:
            for task in left:
                task.cancel()
            left = (await asyncio.wait(left, timeout=1))[1]
        self.reader += 1
        self.news.set()
        self.inbox.close()

    # --- what arrives -----------------------------------------------------------------------------------------------------

    async def arrived(self, event):
        """Never waits for anything. Telethon only saves how far it got while a handler waits, so what is saved as done has
        always been written down here before."""
        try:
            self.take(event)
        except Exception as error:
            # The library would go on, and the message would be lost. Without saving, Telegram gives it to the next start again.
            log(f"Không ghi được tin mới ({type(error).__name__}).")
            os._exit(4)

    def take(self, event):
        message, chat, nguoi = event.message, event.chat_id, event.sender_id
        if event.out or nguoi == self.account:
            return
        entity, sender = event.chat, event.sender
        if getattr(sender, "bot", False) or getattr(entity, "broadcast", False):
            return
        if chat not in self.chats:
            if chat > 0:
                self.compare(chat, sender, message)
            elif is_group(chat, entity) and entity is not None:
                self.unassigned(chat, entity, nguoi, sender)
            elif self.untold(("?", chat)):
                task = asyncio.ensure_future(self.look_up(event, chat, nguoi))
                self.side.add(task)
                task.add_done_callback(self.side.discard)
            return
        text, (picture, _) = message.raw_text or "", picture_of(message)
        if not text.strip() and not picture:
            return
        # When Telegram did not say who wrote it, it may be a bot. That is looked up before anybody gets the message.
        ready = not picture and sender is not None
        if self.inbox.add(chat, message.id, str(nguoi if nguoi is not None else ""), text, reply_of(message), ready):
            (self.news if ready else self.work).set()
            self.news.set()

    def compare(self, chat, sender, message):
        """A private chat is only read to compare it with a code that is waiting. Anything else is dropped right here."""
        text = (message.raw_text or "").strip()
        if not self.code or time.time() * 1000 >= self.code["het_han"] or not 16 <= len(text) <= 64:
            return
        if hmac.compare_digest(hashlib.sha256(text.encode()).hexdigest(), self.code["bam"]):
            self.keep.add(chat)  # the answer has to find this chat, also after a restart
            if sender is not None:
                self.client.session.process_entities([sender])
            say(su_kien="ma", ten=self.name, chat=str(chat), ten_chat=name_of(sender), ma=text)

    def untold(self, key):
        now = time.monotonic()
        if key in self.told and now - self.told[key] < REPEAT_SECONDS:
            return False
        if len(self.told) > 1000:
            self.told.clear()
        self.told[key] = now
        return True

    def unassigned(self, chat, entity, nguoi, sender):
        if not self.untold((chat, nguoi)):
            return
        say(su_kien="la", ten=self.name, chat=str(chat), ten_chat=name_of(entity),
            nguoi=str(nguoi if nguoi is not None else ""), ten_nguoi=name_of(sender))

    async def look_up(self, event, chat, nguoi):
        entity, sender = await quietly(event.get_chat()), await quietly(event.get_sender())
        if entity is not None and is_group(chat, entity) and not getattr(sender, "bot", False) and chat not in self.chats:
            self.unassigned(chat, entity, nguoi, sender)

    async def finish_messages(self):
        """Fetch the pictures, one message after the other, also those of before a restart."""
        while True:
            await self.work.wait()
            row = self.inbox.unfinished()
            if not row or not self.client or self.problem:
                self.work.clear()
                if row:
                    self.work_later()
                continue
            number, chat, ma, tried = row
            try:
                message = await asyncio.wait_for(self.client.get_messages(chat, ids=ma), 30)
                sender = message and await asyncio.wait_for(message.get_sender(), 30)
                if getattr(sender, "bot", False) or getattr(message and message.chat, "broadcast", False):
                    self.inbox.drop(number)
                elif message is None:
                    self.inbox.finish(number, missing="\n(Tin đã bị xóa trước khi tải được ảnh)")
                else:
                    picture, size = picture_of(message)
                    data = None
                    if picture and (size or 0) <= MAX_PICTURE:
                        data = await asyncio.wait_for(self.client.download_media(message, file=bytes), 60)
                        if not data:
                            raise OSError("empty")
                    if data and len(data) <= MAX_PICTURE:
                        self.inbox.finish(number, [data])
                    else:
                        self.inbox.finish(number, missing="\n(Thiếu ảnh: Ảnh không hợp lệ)" if picture else "")
            except asyncio.CancelledError:
                raise
            except Exception as error:
                seconds = seconds_of(error)
                if seconds:
                    await asyncio.sleep(seconds)
                    continue
                if is_network(error) and not await quietly(self.client.get_me(), 15):
                    self.state(NETWORK)  # nothing is wrong with the picture
                    continue
                self.inbox.tried(number)
                if tried + 1 >= TRIES:
                    self.inbox.finish(number, missing="\n(Thiếu ảnh: Không tải được ảnh)")
                else:
                    await asyncio.sleep(2 * (tried + 1))
            self.news.set()

    def work_later(self):
        """`run` rings when Telegram is there again. This is for a fault that passes without a new connection."""
        asyncio.get_running_loop().call_later(10, self.work.set)

    async def receive(self, cursor, known, seconds):
        """Wait for messages after `cursor`. The caller has seen the addresses up to `known` already."""
        self.reader += 1
        mine = self.reader
        self.news.set()  # a reader of before ends: there is only one
        if cursor is not None:
            self.inbox.done(cursor)
        end = time.monotonic() + seconds
        while True:
            self.news.clear()
            if mine != self.reader:
                return dict(tin=[], cho=[])
            ready, waiting = self.inbox.batch()
            left = end - time.monotonic()
            if ready or (waiting and waiting[-1]["dong"] > (known or 0)) or left <= 0:
                return dict(tin=ready, cho=waiting, loi=None if self.problem == CONNECTING else self.problem)
            try:
                await asyncio.wait_for(self.news.wait(), left)
            except asyncio.TimeoutError:
                pass

    # --- what goes out ----------------------------------------------------------------------------------------------------

    async def send(self, chat, text, reply):
        """`sent: False`: surely not there. `never`: another try is no use. Neither: nobody knows, and it is not tried again."""
        client, seconds = self.alive(), self.inbox.waits("", str(chat))
        if seconds:
            raise Problem(waiting_text(seconds), sent=False, cho=int(seconds) + 1)
        try:
            # A dead line shows here, where it is still sure that nothing was sent.
            if not await asyncio.wait_for(client.get_me(), 15):
                raise Problem(LOGGED_OUT, sent=False)
            peer = await self.peer(client, chat)
        except Problem:
            raise
        except Exception as error:
            raise self.refused(error, chat) if seconds_of(error) else Problem(NETWORK, sent=False)
        if peer is None:
            raise Problem("Tài khoản không còn thấy cuộc trò chuyện này.", sent=False, never=True)
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT - 1] + "…"
        for target in dict.fromkeys((reply, None)):
            try:
                sent = await asyncio.wait_for(client.send_message(peer, text, reply_to=target, parse_mode=None, link_preview=False), 60)
                return dict(ma=str(sent.id))
            except Exception as error:
                if target is None or type(error).__name__ not in ("MessageIdInvalidError", "MsgIdInvalidError", "ReplyMessageIdInvalidError"):
                    raise self.refused(error, chat)

    async def peer(self, client, chat):
        """A chat the account is already in. Never a name or a phone number, so nothing new is ever opened."""
        for look in (False, True):
            if look:
                await asyncio.wait_for(client.get_dialogs(), 60)
            try:
                return await asyncio.wait_for(client.get_input_entity(chat), 30)
            except ValueError:
                pass
        return None

    def refused(self, error, chat):
        kind, seconds, code = type(error).__name__, seconds_of(error), getattr(error, "code", None)
        if seconds:
            until = time.time() + seconds
            slow = kind == "SlowModeWaitError"  # a rule of that one group
            self.inbox.wait_until(str(chat) if slow else "", until)
            if not slow:
                self.state(self.problem, again=True)
            return Problem(waiting_text(seconds), sent=False, cho=seconds)
        if kind in LOST or code == 401:
            self.state(LOGGED_OUT)
            return Problem(LOGGED_OUT, sent=False)
        if kind == "PeerFloodError":
            return Problem("Telegram đang hạn chế tài khoản này gửi tin.", sent=False, never=True)
        if code in (400, 403, 406):
            return Problem(f"Telegram không cho gửi tin vào đây ({kind}).", sent=False, never=True)
        return Problem("Chưa rõ tin đã tới hay chưa: Telegram không trả lời.")

    async def check(self):
        if self.problem:
            self.nudge.set()
        for _ in range(40):
            if self.client and not self.problem:
                break
            await asyncio.sleep(0.25)
        client = self.alive()
        try:
            me = await asyncio.wait_for(client.get_me(), 15)
        except Exception as error:
            raise login_problem(error)
        if not me:
            self.state(LOGGED_OUT)
            raise Problem(LOGGED_OUT, ma="mat-phien")
        return account_of(me)

    async def dialogs(self, limit=100):
        """Groups and supergroups this account is in. Never private chats, broadcast channels, or message text."""
        client = self.alive()
        try:
            found = await asyncio.wait_for(client.get_dialogs(limit=limit), 30)
        except Exception as error:
            raise login_problem(error)
        out, seen = [], set()
        for dialog in found or ():
            chat = getattr(dialog, "id", None)
            entity = getattr(dialog, "entity", None)
            if type(chat) is not int or chat in seen or getattr(entity, "broadcast", False):
                continue
            if is_group(chat, entity) is True:
                seen.add(chat)
                title = getattr(dialog, "name", None) or name_of(entity) or str(chat)
                out.append(dict(chat=str(chat), ten=str(title).replace("\r", " ").replace("\n", " ").strip()[:120]))
        return dict(nhom=out)

    async def log_out(self):
        client = self.client
        return bool(client and not self.problem and await quietly(client.log_out(), 10))


class Login:
    """A new login that is not finished. It has a folder of its own, which the gate deletes."""

    def __init__(self, given):
        self.phone, self.hash, self.me, self.until = given["so"], None, None, 0
        # No updates: nothing of any conversation is asked for before the account is connected.
        self.client = make_client(Path(given["thu_muc"]) / "phien", given["api_id"], given["api_hash"], receive_updates=False, connection_retries=2)

    async def step(self, action):
        if self.until > time.time():
            raise Problem(waiting_text(self.until - time.time()), lai=True)
        try:
            return await asyncio.wait_for(action(), 60)
        except Problem:
            raise
        except Exception as error:
            if seconds_of(error):
                self.until = time.time() + seconds_of(error)
            raise login_problem(error)

    async def start(self):
        async def action():
            await self.client.connect()
            self.hash = (await self.client.send_code_request(self.phone)).phone_code_hash
        await self.step(action)
        return dict(buoc="ma")

    async def code(self, code):
        async def action():
            try:
                self.me = await self.client.sign_in(phone=self.phone, code=code, phone_code_hash=self.hash)
            except Exception as error:
                if type(error).__name__ != "SessionPasswordNeededError":
                    raise
        await self.step(action)
        return self.done() if self.me else dict(buoc="mat-khau")

    async def password(self, password):
        async def action():
            self.me = await self.client.sign_in(password=password)
        await self.step(action)
        return self.done()

    def done(self):
        return dict(buoc="xong", tai_khoan=dict(account_of(self.me), so_cuoi="".join(filter(str.isdigit, self.phone))[-2:]))

    async def close(self, log_out):
        out = bool(log_out and self.me and await quietly(self.client.log_out(), 10))
        await quietly(self.client.disconnect(), 5)
        return out


class Program:
    def __init__(self):
        self.connections, self.logins = {}, {}
        self.changing = asyncio.Lock()

    def connection(self, name):
        found = self.connections.get(name)
        if not found:
            raise Problem("Kết nối này chưa mở.", sent=False)
        return found

    def login(self, session):
        found = self.logins.get(session)
        if not found:
            raise Problem("Lượt đăng nhập này đã hết hạn. Hãy bắt đầu lại.")
        return found

    async def cau_hinh(self, ket_noi):
        """The connections there should be. A change of the assigned chats counts at once and closes nothing."""
        async with self.changing:
            for name in [name for name in self.connections if name not in ket_noi]:
                await self.connections.pop(name).close()
            for name, given in ket_noi.items():
                if name in self.connections:
                    self.connections[name].update(given)
                    continue
                try:
                    self.connections[name] = Connection(name, given)
                except (OSError, sqlite3.Error) as error:  # holds up no other connection
                    say(su_kien="tinh-trang", ten=name, loi=f"Không mở được hộp thư của kết nối này ({type(error).__name__}).", cho_den=None)

    async def dong(self, ten, dang_xuat):
        async with self.changing:
            connection = self.connections.pop(ten, None)
            if not connection:
                return dict(da_dang_xuat=False)
            out = dang_xuat and await connection.log_out()
            await connection.close()
            return dict(da_dang_xuat=out)

    async def nhan(self, ten, cursor, biet, giay):
        return await self.connection(ten).receive(cursor, biet, giay)

    async def gui(self, ten, den, noi_dung, tra_loi):
        return await self.connection(ten).send(den, noi_dung, tra_loi)

    async def kiem(self, ten):
        return await self.connection(ten).check()

    async def nhom(self, ten):
        return await self.connection(ten).dialogs()

    async def dang_nhap(self, phien, **given):
        login = self.logins[phien] = Login(given)
        try:
            return await login.start()
        except BaseException:
            self.logins.pop(phien, None)
            await login.close(False)
            raise

    async def ma(self, phien, ma):
        return await self.login(phien).code(ma)

    async def mat_khau(self, phien, mat_khau):
        return await self.login(phien).password(mat_khau)

    async def bo_dang_nhap(self, phien, dang_xuat):
        login = self.logins.pop(phien, None)
        return dict(da_dang_xuat=bool(login and await login.close(dang_xuat)))

    ORDERS = ("cau_hinh", "dong", "nhan", "gui", "kiem", "nhom", "dang_nhap", "ma", "mat_khau", "bo_dang_nhap")

    async def answer(self, request):
        number, order = request.pop("id", None), str(request.pop("lenh", "")).replace("-", "_")
        try:
            if order not in self.ORDERS:
                raise Problem("Không có lệnh này.")
            say(id=number, ok=True, ket_qua=await getattr(self, order)(**request))
        except Problem as problem:
            say(id=number, ok=False, loi=str(problem), **problem.more)
        except Exception as error:  # its text may hold what was asked for
            log(f"{order} {type(error).__name__}")
            say(id=number, ok=False, loi=f"Chương trình Telegram gặp lỗi ({type(error).__name__}).")

    async def close(self):
        await asyncio.gather(*(login.close(False) for login in self.logins.values()),
                             *(connection.close() for connection in self.connections.values()), return_exceptions=True)


async def main(lock_file):
    # One program for each data folder. One before that was cut off may still be saying goodbye to Telegram.
    lock = sqlite3.connect(lock_file, isolation_level=None, timeout=15)
    try:
        lock.execute("BEGIN EXCLUSIVE")
    except sqlite3.OperationalError:
        log("Một chương trình Telegram khác đang giữ các phiên.")
        return 5
    loop, lines = asyncio.get_running_loop(), asyncio.Queue()
    loop.set_exception_handler(lambda _, context: log(f"asyncio {type(context.get('exception')).__name__}"))

    def read():
        # Also when the gate was cut off: the pipe closes, and this program must not go on alone.
        for line in sys.stdin.buffer:
            loop.call_soon_threadsafe(lines.put_nowait, line)
        loop.call_soon_threadsafe(lines.put_nowait, None)
    threading.Thread(target=read, daemon=True).start()
    program, running = Program(), set()
    say(su_kien="san-sang")
    while True:
        line = await lines.get()
        if line is None:
            break
        task = asyncio.ensure_future(program.answer(json.loads(line)))
        running.add(task)
        task.add_done_callback(running.discard)
    await quietly(program.close(), 8)
    lock.close()
    return 0


if __name__ == "__main__":
    os.umask(0o077)  # every file of a session, also those SQLite makes beside it
    OUT, sys.stdout = sys.stdout.buffer, sys.stderr
    warnings.simplefilter("ignore")
    logging.basicConfig(handlers=[SafeHandler()], level=logging.WARNING, force=True)
    sys.excepthook = lambda kind, *_: log(kind.__name__)
    try:
        import telethon  # noqa: F401
    except ImportError:
        log("Thiếu thư viện Telethon trên máy chủ. Cài lại bản phát hành.")
        sys.exit(3)
    code = asyncio.run(main(sys.argv[1]))
    sys.stderr.flush()
    os._exit(code)  # the thread that reads stdin would hold a normal end
