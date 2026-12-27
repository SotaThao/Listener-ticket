"""GĐ3 sender: a separate task inside the Listener that reuses its Telegram client.

It reads the source message for the worker and, only for a permit that is still
authorised under the gate lock, sends exactly the approved sentence once.  It
never joins the Listener's critical tasks, runs disk work on its own thread and
does not import Telethon at module level.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import logging
import os
from pathlib import Path
import sqlite3
import time

from . import delivery_files as files
from . import delivery_flow as flow
from . import delivery_gate as gate
from .delivery_github import read_version
from .delivery_profiles import MICROBIG, NEXORA, profile as lookup
from .delivery_intake import LEGACY_ROOT, read_route

LOG = logging.getLogger(__name__)
INTERVAL = 5
SEND_TIMEOUT = 20
READ_TIMEOUT = 15
SEND_SPACING = 30
CALL_WINDOW = 5
INBOX_MAX_AGE = 180
_PERMIT_KEYS = ("schema", "id", "kind", "ticket", "store_id", "generation", "chat_id", "message_id",
                "topic_id", "text", "draft_revision", "draft_sha", "source_sha", "final_sha", "origin",
                "approval_id", "inbox_at", "vector", "created_at", "expires_at")
# Telegram refused the request before delivering anything.
_REFUSED = {"ChatWriteForbiddenError": "forbidden", "ChatRestrictedError": "forbidden",
            "UserBannedInChannelError": "forbidden", "ChatAdminRequiredError": "forbidden",
            "ChannelPrivateError": "forbidden", "TopicClosedError": "forbidden",
            "ChatSendPlainForbiddenError": "forbidden",
            "MsgIdInvalidError": "source_missing", "MessageIdInvalidError": "source_missing",
            "ReplyMessageIdInvalidError": "source_missing", "TopicDeletedError": "source_missing"}
_FLOOD = ("FloodWaitError", "SlowModeWaitError", "FloodPremiumWaitError")

JOURNAL = """
CREATE TABLE IF NOT EXISTS sends(generation TEXT NOT NULL, ticket INTEGER NOT NULL, outbox_id TEXT NOT NULL UNIQUE,
  draft_sha TEXT NOT NULL, source_sha TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN('reserved','sent','not_sent','unknown')),
  message_id INTEGER, at TEXT NOT NULL, PRIMARY KEY(generation,ticket));
CREATE TABLE IF NOT EXISTS ops(outbox_id TEXT PRIMARY KEY, status TEXT NOT NULL, at TEXT NOT NULL);
"""


def source_facts(message):
    """(source_sha, topic_id) of a message as Telegram holds it now."""
    edited = getattr(message, "edit_date", None)
    media = getattr(message, "photo", None) or getattr(message, "document", None)
    text = getattr(message, "raw_text", None)
    if text is None:
        text = getattr(message, "message", None)
    value = dict(text=text or "", edit_date=None if edited is None else edited.isoformat(),
                 media=getattr(media, "id", None))
    reply = getattr(message, "reply_to", None)
    topic = None
    if reply is not None and getattr(reply, "forum_topic", False):
        topic = getattr(reply, "reply_to_top_id", None) or getattr(reply, "reply_to_msg_id", None)
    return files.digest(value), topic


def is_group(entity):
    return type(entity).__name__ == "Chat" or bool(getattr(entity, "megagroup", False))


class Refusal(Exception):
    def __init__(self, code, status="not_sent"):
        super().__init__(code)
        self.code = code
        self.status = status


class Sender:
    permit_keys = _PERMIT_KEYS

    def identity(self, permit):
        return permit["generation"], permit["ticket"]

    async def _version(self, permit):
        version = await self._disk(self.version_reader)
        if version is None:
            raise Refusal("transport")
        if version != permit["final_sha"]:
            raise Refusal("version_changed")

    def __init__(self, client, *, paths, journal, routes=LEGACY_ROOT / "project-routes.json",
                 send_enabled=False, version_reader=read_version, clock=time.time, monotonic=time.monotonic):
        self.client = client
        self.paths = paths
        self.journal_path = Path(journal)
        self.routes = Path(routes)
        self.send_enabled = send_enabled is True
        self.version_reader = version_reader
        self.clock = clock
        self.monotonic = monotonic
        self.frames = files.frames()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tg-delivery")
        self.db = None
        self.spacing = asyncio.Lock()
        self.last_send = None
        self.paused_until = 0.0

    async def _disk(self, function, *args):
        return await asyncio.get_running_loop().run_in_executor(self.executor, function, *args)

    # --- journal (executor thread only) -----------------------------------------

    def _open(self):
        if self.db is not None:
            return
        fresh = not self.journal_path.exists()
        db = sqlite3.connect(self.journal_path, timeout=2.0, isolation_level=None)
        db.execute("PRAGMA synchronous=FULL")
        db.executescript(JOURNAL)
        if fresh and os.name == "posix":
            os.chmod(self.journal_path, 0o600)
        # A reservation left by a restart may already have been delivered.
        db.execute("UPDATE sends SET status='unknown' WHERE status='reserved'")
        db.execute("UPDATE ops SET status='unknown' WHERE status='reserved'")
        self.db = db
        for name in files.names(self.paths.receipts):
            if not name.endswith(".claim.json"):
                continue
            outbox_id = name[:-11]
            if not (self.paths.receipts / f"{outbox_id}.json").exists():
                self._receipt(outbox_id, "unknown", "transport")

    def _pending(self):
        """Unexpired permits that have neither a claim nor a receipt, oldest first."""
        self._open()
        result = []
        for name in files.names(self.paths.outbox):
            outbox_id = name[:-5]
            if ((self.paths.receipts / f"{outbox_id}.json").exists()
                    or (self.paths.receipts / f"{outbox_id}.claim.json").exists()):
                continue
            try:
                permit = files.read_json(self.paths.outbox / name, 16384, keys=self.permit_keys)
                if (permit["id"] != outbox_id or permit["kind"] not in ("verify", "send", "ops")
                        or type(permit["ticket"]) is not int or type(permit["chat_id"]) is not int
                        or type(permit["expires_at"]) is not int or type(permit["inbox_at"]) is not int
                        or not isinstance(permit["generation"], str)):
                    continue
            except (OSError, ValueError, TypeError, KeyError):
                continue
            if self.clock() <= permit["expires_at"]:
                result.append(permit)
        return result

    def _receipt(self, outbox_id, status, code, *, message_id=None, topic_id=None, source_sha=None,
                 draft_sha=None):
        value = dict(schema=1, id=outbox_id, status=status, code=code, message_id=message_id, topic_id=topic_id,
                     source_sha=source_sha, draft_sha=draft_sha, at=int(self.clock()))
        try:
            files.write_json(self.paths.receipts / f"{outbox_id}.json", value, exclusive=True)
        except FileExistsError:
            pass

    def _text_allowed(self, permit):
        text = permit["text"]
        if not isinstance(text, str) or files.digest(text) != permit["draft_sha"]:
            return False
        if permit["kind"] == "send":
            frame = self.frames["completion"]
            return flow.check_text(frame, text) is None and not flow.needs_description(frame, text)
        head = self.frames["ops"].split("{number}")[0]
        return text.startswith(head) and len(text) <= 200

    def _check_before_network(self, permit):
        """Everything that can be refused without asking Telegram."""
        if permit["kind"] != "verify":
            if not self.send_enabled:
                raise Refusal("send_disabled")
            if not self._text_allowed(permit):
                raise Refusal("revoked")
        self._check_route(permit)
        if permit["kind"] == "send":
            row = self.db.execute("SELECT status FROM sends WHERE generation=? AND ticket=?",
                                  self.identity(permit)).fetchone()
            if row and row[0] != "not_sent":
                raise Refusal("duplicate")

    def _check_route(self, permit):
        """Local reads only, so the claim can repeat them after every network wait."""
        # Older Ops permits carry only the group switch in their vector.
        if gate.cancelled(self.paths, permit["ticket"]):
            raise Refusal("revoked")
        try:
            route = read_route(self.routes)
        except (OSError, ValueError, KeyError, TypeError):
            route = None
        if route is None or not route["live"] or route["generation"] != permit["generation"]:
            raise Refusal("route_changed")
        expected = route["ops_group"] if permit["kind"] == "ops" else flow.GROUP
        if expected is None or permit["chat_id"] != expected:
            raise Refusal("route_changed")
        if not 0 <= self.clock() - permit["inbox_at"] <= INBOX_MAX_AGE:
            raise Refusal("stale_intake")

    def _claim(self, permit):
        """Reserve the one delivery under the gate lock; the claim makes it irrevocable."""
        claim = self.paths.receipts / f"{permit['id']}.claim.json"
        try:
            with gate.lock(self.paths):
                if claim.exists():
                    raise Refusal("duplicate")
                if self.clock() > permit["expires_at"]:
                    raise Refusal("expired")
                code = gate.check(self.paths, permit["vector"])
                if code:
                    raise Refusal(code)
                if permit["kind"] == "send" and permit["origin"] == "auto" and permit["vector"]["auto_send_off"] is None:
                    raise Refusal("revoked")
                self._check_route(permit)
                state = gate.read_state(self.paths)
                if state["store_id"] != permit["store_id"] or state["generation"] != permit["generation"]:
                    raise Refusal("revoked")
                stamp = str(int(self.clock()))
                if permit["kind"] == "send":
                    self.db.execute("BEGIN IMMEDIATE")
                    try:
                        row = self.db.execute("SELECT status FROM sends WHERE generation=? AND ticket=?",
                                              self.identity(permit)).fetchone()
                        if row and row[0] != "not_sent":
                            raise Refusal("duplicate")
                        self.db.execute("INSERT OR REPLACE INTO sends VALUES(?,?,?,?,?,'reserved',NULL,?)",
                                        (*self.identity(permit), permit["id"],
                                         permit["draft_sha"], permit["source_sha"], stamp))
                        self.db.execute("COMMIT")
                    except BaseException:
                        self.db.execute("ROLLBACK")
                        raise
                else:
                    self.db.execute("INSERT INTO ops VALUES(?,'reserved',?)", (permit["id"], stamp))
                files.write_json(claim, dict(schema=1, id=permit["id"], kind=permit["kind"],
                                             ticket=permit["ticket"], at=int(self.clock())), exclusive=True)
        except gate.LockBusy:
            raise Refusal("lock_busy") from None
        return self.monotonic()

    def _settle(self, permit, status, code, message_id=None):
        if permit["kind"] == "send":
            self.db.execute("UPDATE sends SET status=?, message_id=? WHERE outbox_id=?",
                            (status, message_id, permit["id"]))
        else:
            self.db.execute("UPDATE ops SET status=? WHERE outbox_id=?", (status, permit["id"]))
        self._receipt(permit["id"], status, code, message_id=message_id, topic_id=permit["topic_id"],
                      source_sha=permit["source_sha"], draft_sha=permit["draft_sha"])

    def _blocked(self, permit):
        return gate.blocked_by(gate.markers(self.paths), permit["vector"])

    # --- Telegram ----------------------------------------------------------------

    async def _read_source(self, permit):
        entity = await asyncio.wait_for(self.client.get_entity(permit["chat_id"]), READ_TIMEOUT)
        if not is_group(entity):
            raise Refusal("not_group")
        message = await asyncio.wait_for(
            self.client.get_messages(entity, ids=permit["message_id"]), READ_TIMEOUT)
        if message is None or type(message).__name__ == "MessageEmpty":
            raise Refusal("source_missing")
        return entity, source_facts(message)

    async def _verify(self, permit):
        try:
            await self._disk(self._check_before_network, permit)
            _, (source_sha, topic_id) = await self._read_source(permit)
        except Refusal as refusal:
            return await self._disk(self._receipt, permit["id"], "not_sent", refusal.code)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            code = self._classify(error)[1]
            return await self._disk(self._receipt, permit["id"], "not_sent", code)
        await self._disk(lambda: self._receipt(permit["id"], "verified", "ok", topic_id=topic_id,
                                               source_sha=source_sha))

    def _classify(self, error):
        """(status, code) for a failure; anything not clearly refused stays unknown."""
        name = type(error).__name__
        if name in _FLOOD:
            self.paused_until = self.monotonic() + max(1, int(getattr(error, "seconds", 60) or 60))
            return "not_sent", "flood_wait"
        if name in _REFUSED:
            return "not_sent", _REFUSED[name]
        if isinstance(error, (TimeoutError, asyncio.TimeoutError)):
            return "unknown", "timeout"
        return "unknown", "transport"

    async def _deliver(self, permit):
        try:
            await self._disk(self._check_before_network, permit)
            if permit["kind"] == "send":
                entity, (source_sha, topic_id) = await self._read_source(permit)
                if topic_id != permit["topic_id"]:
                    raise Refusal("topic_changed")
                if source_sha != permit["source_sha"]:
                    raise Refusal("source_changed")
                await self._version(permit)
            else:
                entity = await asyncio.wait_for(self.client.get_entity(permit["chat_id"]), READ_TIMEOUT)
                if not is_group(entity):
                    raise Refusal("not_group")
            claimed = await self._disk(self._claim, permit)
        except Refusal as refusal:
            return await self._disk(self._receipt, permit["id"], refusal.status, refusal.code)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            # Nothing was claimed, so nothing was sent.
            code = self._classify(error)[1]
            return await self._disk(self._receipt, permit["id"], "not_sent", code)
        if self.monotonic() - claimed > CALL_WINDOW:
            return await self._disk(self._settle, permit, "not_sent", "delayed")
        if await self._disk(self._blocked, permit):
            return await self._disk(self._settle, permit, "not_sent", "revoked")
        self.last_send = self.monotonic()
        reply_to = permit["message_id"] if permit["kind"] == "send" else None
        try:
            sent = await asyncio.wait_for(
                self.client.send_message(entity, permit["text"], reply_to=reply_to, parse_mode=None,
                                         link_preview=False), SEND_TIMEOUT)
        except asyncio.CancelledError:
            await asyncio.shield(self._disk(self._settle, permit, "unknown", "timeout"))
            raise
        except Exception as error:
            status, code = self._classify(error)
            return await self._disk(self._settle, permit, status, code)
        message_id = getattr(sent, "id", None)
        if type(message_id) is not int:
            return await self._disk(self._settle, permit, "unknown", "transport")
        code = "ok"
        if reply_to is not None:
            header = getattr(sent, "reply_to", None)
            topic = getattr(header, "reply_to_top_id", None)
            if (getattr(header, "reply_to_msg_id", None) != reply_to
                    or type(topic) is int and topic != permit["topic_id"]):
                code = "reply_mismatch"
        await self._disk(self._settle, permit, "sent", code, message_id)

    # --- loop ----------------------------------------------------------------------

    async def tick(self):
        permits = await self._disk(self._pending)
        reads = 0
        for permit in permits:
            if self.monotonic() < self.paused_until:
                return
            if permit["kind"] == "verify":
                if reads < 5:
                    reads += 1
                    await self._verify(permit)
                continue
            if self.last_send is not None and self.monotonic() - self.last_send < SEND_SPACING:
                continue
            if self.spacing.locked() or self.monotonic() < getattr(self.spacing, "next_send", 0):
                continue
            async with self.spacing:
                await self._deliver(permit)
                if self.last_send is not None:
                    self.spacing.next_send = max(self.paused_until, self.last_send + SEND_SPACING)

    async def run(self):
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                LOG.warning("Delivery sender tick failed exception=%s", type(error).__name__)
            await asyncio.sleep(INTERVAL)

    def close(self):
        def closing():
            if self.db is not None:
                self.db.close()
                self.db = None

        try:
            self.executor.submit(closing).result(timeout=5)
        except Exception as error:
            LOG.warning("Delivery sender close failed exception=%s", type(error).__name__)
        self.executor.shutdown(wait=False, cancel_futures=True)


def start(client, config, *, profile=MICROBIG):
    """Create the Listener task, or None when GĐ3 cannot start. Never raises."""
    try:
        selected = lookup(getattr(profile, "project", profile))
        if selected.project == NEXORA:
            if getattr(config, "delivery_nexora_enabled", False) is not True:
                return None
            from .nexora_send import NexoraSender
            sender = NexoraSender(client, paths=files.Paths(selected.delivery), source_db=Path(config.db_path),
                                  journal=Path(config.db_path).parent / "nexora-delivery-send.sqlite3",
                                  send_enabled=config.delivery_nexora_telegram_send)
            return sender, asyncio.get_running_loop().create_task(sender.run())
        data = Path(config.db_path).parent
        sender = Sender(client, paths=files.Paths(), journal=data / "delivery-send.sqlite3",
                        routes=data / "project-routes.json", send_enabled=config.delivery_telegram_send)
        return sender, asyncio.get_running_loop().create_task(sender.run())
    except Exception as error:
        LOG.warning("Delivery sender not started exception=%s", type(error).__name__)
        return None
