"""Lazy Telegram transport, one processing worker and interactive login."""

import asyncio
import getpass
import inspect
import logging
import os
import re
import shutil
import signal
import sqlite3
import tempfile
import time
from dataclasses import replace
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from uuid import uuid4

from . import group_notices, reactions, rules, secret_notices
from .models import IncomingMessage
from .config import ConfigError

LOG = logging.getLogger(__name__)

SWEEP_SECONDS = 15  # how often the worker closes cases whose window expired
DOWNLOAD_TIMEOUT_SECONDS = 60
METADATA_LOOKUP_TIMEOUT_SECONDS = 3.0
SHUTDOWN_SECONDS = 120
COLLECTION_OBSERVER_BACKLOG = 4096


class SafeTransportHandler(logging.Handler):
    """Forward severity and exception identity without formatting library data."""

    def __init__(self):
        super().__init__(logging.WARNING)

    def emit(self, record):
        if record.levelno < logging.WARNING:
            return
        exception = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else "none"
        LOG.log(record.levelno, "transport logger=%s level=%s exception=%s",
                record.name, record.levelname, exception)


def make_client(config):
    from telethon import TelegramClient, connection

    # Confirm support in the installed release as well as the upstream reference:
    # https://docs.telethon.dev/en/stable/modules/client.html
    # Negative connection_retries means unlimited reconnect attempts in v1.
    required = {"connection_retries", "auto_reconnect", "catch_up", "sequential_updates"}
    if not required <= set(inspect.signature(TelegramClient).parameters):
        raise RuntimeError("Installed Telegram client does not support required reconnect options")
    path = Path(config.telegram.session_path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Child loggers reach this handler, but their original data never reach stdout.
    transport_log = logging.getLogger("tg_triage.transport")
    transport_log.handlers = [SafeTransportHandler()]
    transport_log.setLevel(logging.WARNING)
    transport_log.propagate = False
    library_log = logging.getLogger("telethon")
    library_log.handlers = [SafeTransportHandler()]
    library_log.setLevel(logging.WARNING)
    library_log.propagate = False
    options = dict(connection_retries=-1, auto_reconnect=True, catch_up=True,
                   sequential_updates=True, base_logger=transport_log)
    proxy = config.telegram.proxy
    if proxy.host:
        options.update(connection=connection.ConnectionTcpMTProxyRandomizedIntermediate,
                       proxy=(proxy.host, proxy.port, proxy.secret))
    return TelegramClient(str(path), config.api_id, config.api_hash, **options)


async def login(config):
    client = make_client(config)
    try:
        await client.start(
            phone=lambda: getpass.getpass("Phone number: "),
            code_callback=lambda: getpass.getpass("Telegram login code: "),
            password=lambda: getpass.getpass("Telegram 2FA password: "))
    finally:
        try:
            await client.disconnect()
        finally:
            path = Path(config.telegram.session_path)
            if path.suffix != ".session":
                path = Path(str(path) + ".session")
            if path.exists():
                path.chmod(0o600)


def make_reaction_sender(client):
    """Bản triển khai Telethon của `send(chat_id, message_id, emoji)` cho reactions.py."""
    async def send(chat_id, message_id, emoji):
        from telethon.tl import functions, types

        await client(functions.messages.SendReactionRequest(
            peer=chat_id, msg_id=message_id,
            reaction=[types.ReactionEmoji(emoticon=emoji)]))

    return send


def make_public_profile_address_resolver(client, *, timeout=2.0, ttl=300.0, max_entries=256):
    """Bounded transient address cache; never stores/logs bio, photos or contact fields."""
    cache={}
    async def resolve(sender_id):
        default=group_notices.ADDRESS_DEFAULT
        if type(sender_id) is not int or sender_id<=0:
            resolve.last_status="unknown"
            return default
        now=asyncio.get_running_loop().time()
        if sender_id in cache and cache[sender_id][1]>now:
            resolve.last_status='cached_explicit' if cache[sender_id][0]!=default else 'cached_unknown'
            return cache[sender_id][0]
        async def read():
            from telethon.tl.functions.users import GetFullUserRequest
            entity=await client.get_input_entity(sender_id)
            result=await client(GetFullUserRequest(entity))
            full=getattr(result,'full_user',None)
            if (full is None or getattr(full,'blocked',False) or
                    any(getattr(user,'deleted',False) or getattr(user,'restricted',False)
                        for user in getattr(result,'users',()))):
                return default
            return group_notices.address_from_public_bio(getattr(full,'about',None))
        try:
            address=await asyncio.wait_for(read(),timeout)
            resolve.last_status="explicit" if address!=default else "unknown"
        except Exception:
            resolve.last_status="unavailable"
            address=default
        for key in list(cache):
            if cache[key][1]<=now: cache.pop(key,None)
        if len(cache)>=max_entries: cache.pop(next(iter(cache)))
        cache[sender_id]=(address,now+ttl)
        return address
    return resolve


def _notice_sender_id(store,chat_id,message_id,editing=False):
    if store is None or message_id is None:
        return None
    if editing:
        message_id=store.group_notice_reply_target(chat_id,message_id)
    row=store.get(chat_id,message_id)
    return row['sender_id'] if row is not None else None


def make_group_notice_sender(client, store=None, *, config=None):
    """Use the existing client only, and refuse private chats and broadcast channels."""
    resolve=make_public_profile_address_resolver(client)
    async def send(chat_id, message_id, text):
        from telethon.tl import types

        entity = await client.get_entity(chat_id)
        if not (isinstance(entity, types.Chat) or getattr(entity, "megagroup", False) is True):
            return False
        address=await resolve(_notice_sender_id(store,chat_id,message_id))
        LOG.info("Notice profile address source=stored_sender status=%s",resolve.last_status)
        from .main_project import public_link
        text=group_notices.personalize_notice(public_link(config, text),address)
        sent = await client.send_message(entity, text, reply_to=message_id, parse_mode=None,
                                         link_preview=False)
        notice_id = getattr(sent, "id", None)
        return notice_id if type(notice_id) is int and notice_id > 0 else None

    return send


def make_group_notice_editor(client, store=None, *, config=None):
    """Edit only the existing notice using the same group-only Telegram client."""
    resolve=make_public_profile_address_resolver(client)
    async def edit(chat_id, message_id, text):
        from telethon.tl import types
        entity=await client.get_entity(chat_id)
        if not (isinstance(entity,types.Chat) or getattr(entity,"megagroup",False) is True):
            return False
        address=await resolve(_notice_sender_id(store,chat_id,message_id,editing=True))
        LOG.info("Notice profile address source=stored_sender status=%s",resolve.last_status)
        from .main_project import public_link
        text=group_notices.personalize_notice(public_link(config, text),address)
        result=await client.edit_message(entity,message_id,text,parse_mode=None,link_preview=False)
        return getattr(result,"id",None)==message_id
    return edit


def make_notice_sender(send, loop, *, timeout=group_notices.TIMEOUT_SECONDS):
    """Run a bounded send on Telethon's loop from the pipeline worker thread, once."""
    def sender(chat_id, message_id, text):
        future = asyncio.run_coroutine_threadsafe(
            asyncio.wait_for(send(chat_id, message_id, text), timeout), loop)
        try:
            return future.result(timeout + 2)
        except Exception as error:
            future.cancel()
            LOG.warning("Group notice transport failed chat_id=%s message_id=%s exception=%s",
                        chat_id, message_id, type(error).__name__)
            return False

    return sender


def _reply_target(event):
    """Message id this event replies to, ignoring the implicit forum-topic root."""
    target = getattr(event, "reply_to_msg_id", None)
    if type(target) is not int:
        return None
    reply_to = getattr(event, "reply_to", None)
    if getattr(reply_to, "forum_topic", False) and not getattr(reply_to, "reply_to_top_id", None):
        return None
    return target


def _mentions_listener(event) -> bool:
    """True when Telegram itself flags the message as tagging this account (12.11).

    Telethon sets `Message.mentioned` from the server's flag, so no username is ever guessed from
    the text. Only a real `True` counts: a missing attribute or a truthy stand-in is not a call.
    """
    return getattr(getattr(event, "message", None), "mentioned", False) is True


def _is_link_preview(event) -> bool:
    """True when the media is Telegram's own preview of a link in the text (MessageMediaWebPage).

    Telethon's `photo`/`document` also expose a preview's thumbnail or file, but the sender attached
    nothing: the pixels are the linked page's, never evidence from the sender (readiness.md · link_only).
    """
    media = getattr(getattr(event, "message", None), "media", None)
    return type(media).__name__ == "MessageMediaWebPage"


def _image_info(event):
    """(has_image, declared size, mime) for a photo or an image document; stickers and link previews excluded."""
    if getattr(event, "sticker", None) or _is_link_preview(event):
        return False, None, None
    file = getattr(event, "file", None)
    size = getattr(file, "size", None)
    size = size if type(size) is int else None
    if getattr(event, "photo", None):
        return True, size, None
    mime = getattr(file, "mime_type", None)
    if getattr(event, "document", None) and isinstance(mime, str) and mime.startswith("image/"):
        return True, size, mime
    return False, None, None


def _document_info(event):
    """(has_document, declared size, mime, file name) for a file the sender attached (12.14).

    Photos, image files (the image path), stickers and audio/video/voice/GIF media are not documents.
    Only declared metadata is read: the file is neither opened nor inspected here.
    """
    if not getattr(event, "document", None) or _is_link_preview(event):
        return False, None, None, None
    if getattr(event, "photo", None):
        return False, None, None, None
    for kind in ("sticker", "voice", "audio", "video", "video_note", "gif"):
        if getattr(event, kind, None):
            return False, None, None, None
    file = getattr(event, "file", None)
    mime = getattr(file, "mime_type", None)
    mime = mime if isinstance(mime, str) else None
    if mime is not None and mime.lower().startswith("image/"):
        return False, None, None, None   # an image file is handled by `_image_info`
    size = getattr(file, "size", None)
    name = getattr(file, "name", None)
    return (True, size if type(size) is int else None, mime,
            name if isinstance(name, str) else None)


def make_media_downloader(client, loop, *, timeout=DOWNLOAD_TIMEOUT_SECONDS, image_max_bytes=None):
    """Synchronous `download(chat_id, message_id, directory)` for the pipeline thread.

    Telethon is bound to the event loop, so the coroutine runs there while the worker
    thread waits. Returns the saved path (Telethon picks the name inside `directory`)
    or None when Telegram answered but the file is no longer usable; the reason is logged.
    A network failure raises instead. With image_max_bytes, recheck the current
    message before downloading since an attachment can change after enqueue.
    """
    def gone(message_id, reason):
        LOG.warning("Telegram media unavailable message_id=%s reason=%s", message_id, reason)

    def download(chat_id, message_id, directory, *, cancel=None):
        async def fetch():
            target = await client.get_messages(chat_id, ids=message_id)
            if target is None:
                return gone(message_id, "message_missing")
            if not getattr(target, "media", None):
                return gone(message_id, "no_media")
            if image_max_bytes is not None:
                from .attachments import ALLOWED_MIME
                # get_messages returns a Message, not a NewMessage event.
                if ((target.chat_id, target.id) != (chat_id, message_id)
                        or type(target.media).__name__ == "MessageMediaWebPage"):
                    return gone(message_id, "not_the_image")
                image, size, mime = _image_info(target)
                if (not image or (size is not None and size > image_max_bytes)
                        or (mime is not None and mime not in ALLOWED_MIME)):
                    return gone(message_id, "image_not_allowed")
            path = await client.download_media(target, file=str(directory))
            return path or gone(message_id, "empty_download")

        future = asyncio.run_coroutine_threadsafe(fetch(), loop)
        try:
            from .thinking import CURRENT
            turn=CURRENT.get()
            maximum = min(timeout, turn.remaining()) if turn else timeout
            if cancel is None:
                path = future.result(maximum)
            else:
                deadline = time.monotonic() + maximum
                while True:
                    if cancel.is_set():
                        raise InterruptedError("Repro download cancelled")
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Repro download timed out")
                    try:
                        path = future.result(min(0.1, remaining))
                        break
                    except TimeoutError:
                        if future.done():
                            path = future.result()
                            break
        except BaseException:
            future.cancel()
            raise
        return Path(path) if path else None

    return download


def _entity_display_name(entity) -> str:
    """Best human-readable display name for a Telegram user, chat, or channel entity."""
    if entity is None:
        return ""
    name = " ".join(
        value.strip()
        for value in (getattr(entity, "first_name", None), getattr(entity, "last_name", None))
        if isinstance(value, str) and value.strip()
    )
    if name:
        return name
    title = getattr(entity, "title", None)
    if isinstance(title, str) and title.strip():
        return title.strip()
    username = getattr(entity, "username", None)
    if isinstance(username, str) and username.strip():
        return "@" + username.strip().lstrip("@")
    return ""


async def _lookup_with_timeout(coro, *, label: str, timeout: float = METADATA_LOOKUP_TIMEOUT_SECONDS):
    try:
        return await asyncio.wait_for(coro, timeout=timeout)
    except Exception as error:
        LOG.warning("%s lookup failed exception=%s", label, type(error).__name__)
        return None


async def _resolve_forwarded_sender_name(event, *, timeout: float = METADATA_LOOKUP_TIMEOUT_SECONDS) -> str:
    """Resolve the original author name of a forwarded message (e.g. Brian Nguyen)."""
    fwd = getattr(event, "fwd_from", None)
    if fwd is None:
        return ""
    from_name = getattr(fwd, "from_name", None)
    if isinstance(from_name, str) and from_name.strip():
        return from_name.strip()
    forward = getattr(event, "forward", None)
    if forward is not None:
        fwd_custom_name = getattr(forward, "from_name", None)
        if isinstance(fwd_custom_name, str) and fwd_custom_name.strip():
            return fwd_custom_name.strip()
        for method_name in ("get_sender", "get_chat"):
            getter = getattr(forward, method_name, None)
            if callable(getter):
                entity = await _lookup_with_timeout(getter(), label=f"Forwarded {method_name}", timeout=timeout)
                name = _entity_display_name(entity)
                if name:
                    return name
    from_id = getattr(fwd, "from_id", None)
    client = getattr(event, "client", None)
    if from_id is not None and client is not None and callable(getattr(client, "get_entity", None)):
        entity = await _lookup_with_timeout(client.get_entity(from_id), label="Forwarded entity", timeout=timeout)
        name = _entity_display_name(entity)
        if name:
            return name
    post_author = getattr(fwd, "post_author", None)
    if isinstance(post_author, str) and post_author.strip():
        return post_author.strip()
    return ""


async def enqueue_event(event, queue, chat_ids, store, *, stop=None, react=None,
                        listen_all_groups=False, ignored_command_prefixes=(),
                        ops_chat_id=None, rules_pending=None, pending_expiry_days=None):
    if event.out or event.is_private:
        return
    is_ops = rules_pending is not None and event.chat_id == ops_chat_id
    if is_ops:
        if not event.is_group:
            return
    elif listen_all_groups:
        # is_group: basic group và supergroup; kênh broadcast thì False/None.
        if not event.is_group:
            return
    elif event.chat_id not in chat_ids:
        return
    text = getattr(event, "raw_text", "") or ""
    if not is_ops and isinstance(text, str) and any(
            re.match(r"^\s*" + re.escape(prefix) + r"(?:@[A-Za-z0-9_]+)?(?=\s|$)", text, re.I)
            for prefix in ignored_command_prefixes):
        LOG.info("decision=ignored_prefix chat_id=%s message_id=%s", event.chat_id, event.id)
        return
    # Persist content before metadata lookups, which may await network responses.
    has_image, image_size, image_mime = _image_info(event)
    has_document, document_size, document_mime, document_name = _document_info(event)
    sender_id = getattr(event, "sender_id", None)
    reply_to_id = _reply_target(event)
    if reply_to_id is not None and not is_ops:
        reply_to_id = store.group_notice_reply_target(event.chat_id, reply_to_id)
    message = IncomingMessage(event.chat_id, event.id, event.date or datetime.now(timezone.utc),
                              "không rõ người gửi", event.raw_text or "",
                              sender_id=sender_id if type(sender_id) is int else None,
                              reply_to_id=reply_to_id,
                              is_forward=getattr(event, "fwd_from", None) is not None,
                              has_image=has_image, image_size=image_size, image_mime=image_mime,
                              has_document=has_document, document_size=document_size,
                              document_mime=document_mime, document_name=document_name,
                              mentions_listener=_mentions_listener(event))
    parked = False
    if rules_pending is not None and reply_to_id is not None and reply_to_id < message.message_id:
        binding = (rules_pending.parked_ops_reply(message.chat_id, reply_to_id) if is_ops else
                   rules_pending.parked_source_reply(message.chat_id, reply_to_id))
        parked = binding is not None and rules_pending.defer_creation_message(message, binding, enqueue=True)
    accepted = parked or (rules_pending.accept_ops_message(message, pending_expiry_days)
                          if is_ops else store.enqueue(message))
    if not accepted:
        return
    if stop is not None and stop.is_set():
        return  # Preserve catch-up updates during shutdown without metadata waits.
    if rules_pending is None and react is not None and rules.is_command(message.text) and rules.command_type(message.text) != "question":
        # 12.13: /question is never a ticket, so it gets no heart. Chỉ tin mới (enqueue True); lỗi reaction đã được react() nuốt và log.
        if await reactions.react(react, message.chat_id, message.message_id, reactions.RECEIVED):
            _mark(store, message.chat_id, message.message_id, "received")
    fwd_name = await _resolve_forwarded_sender_name(event) if message.is_forward else ""
    sender = None
    if not fwd_name:
        sender = await _lookup_with_timeout(event.get_sender(), label="Sender")
    chat = await _lookup_with_timeout(event.get_chat(), label="Chat")
    name = fwd_name or _entity_display_name(sender) or "không rõ người gửi"
    message = replace(message, sender_name=name, chat_username=getattr(chat, "username", None),
                      chat_title=getattr(chat, "title", None))
    store.update_metadata(message)
    if parked or (stop is not None and stop.is_set()):
        return  # Durable queued data will be replayed next time.
    await queue.put(message)
    if queue.qsize() > 20:
        LOG.warning("Queue backlog queue_length=%s", queue.qsize())


_TICK = object()


async def _next_message(queue, stop, timeout=None, *, sweep_wake=None):
    """Next message, None on stop, or idle tick; cancellation releases retrieved ownership."""
    getter=asyncio.create_task(queue.get())
    stopper=asyncio.create_task(stop.wait()) if stop is not None else None
    waker = asyncio.create_task(sweep_wake.wait()) if sweep_wake is not None else None
    tasks = tuple(task for task in (getter, stopper, waker) if task is not None)
    released=False
    try:
        try:
            await asyncio.wait(tasks,timeout=timeout,return_when=asyncio.FIRST_COMPLETED)
            if stop is not None and stop.is_set():
                if getter.done() and not getter.cancelled():
                    queue.task_done(); released=True
                return None
            if not getter.done():
                return _TICK
            return getter.result()
        finally:
            for task in tasks:
                if not task.done(): task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    except asyncio.CancelledError:
        # Also covers cancellation during cleanup after queue.get completed but before return.
        if getter.done() and not getter.cancelled() and not released:
            queue.task_done()
        raise


async def _in_thread(function, *arguments):
    """Run blocking pipeline work in a thread and always let it finish (F13)."""
    task = asyncio.create_task(asyncio.to_thread(function, *arguments))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # Finish the active thread before callers close SQLite on shutdown.
        await task
        raise


def _mark(store, chat_id, message_id, kind):
    """Remember a placed reaction; a storage failure must never reach the caller."""
    try:
        store.mark_reaction(chat_id, message_id, kind)
    except Exception as error:
        LOG.warning("Reaction state failed chat_id=%s message_id=%s exception=%s",
                    chat_id, message_id, type(error).__name__)


def _already(store, chat_id, message_id, kind):
    check = getattr(store, "reaction_done", None)
    if check is None:
        return False
    try:
        return bool(check(chat_id, message_id, kind))
    except Exception as error:
        LOG.warning("Reaction state failed chat_id=%s message_id=%s exception=%s",
                    chat_id, message_id, type(error).__name__)
        return False


def make_reactor(send, loop, *, timeout=reactions.TIMEOUT_SECONDS + 5):
    """Blocking `reactor(chat_id, message_id, emoji) -> bool` for the pipeline thread.

    Telethon is bound to the event loop, so the reaction runs there while the worker thread
    waits (bounded). Failures are logged by `reactions.react`; here only the wait can fail.
    """
    def reactor(chat_id, message_id, emoji):
        future = asyncio.run_coroutine_threadsafe(
            reactions.react(send, chat_id, message_id, emoji), loop)
        try:
            return bool(future.result(timeout))
        except Exception as error:
            future.cancel()
            LOG.warning("Reaction wait failed chat_id=%s message_id=%s exception=%s",
                        chat_id, message_id, type(error).__name__)
            return False

    return reactor


async def _react_issue_created(pipeline, react, decision, chat_id, message_id):
    """OK hand on the first message of every group this call created an issue for, only live.

    A closed window can create several issues (12.9); `reaction_message_ids` lists each group's
    first message. Older single-issue decisions fall back to `reaction_message_id`.
    """
    if (react is not None and pipeline.config.mode == "live"
            and getattr(decision, "issue_number", None) is not None):
        default_chat = getattr(decision, 'reaction_chat_id', None) or chat_id
        composite = tuple(getattr(decision, 'reaction_targets', None) or ())
        targets = tuple(getattr(decision, "reaction_message_ids", None) or ()) or (
            getattr(decision, "reaction_message_id", None) or message_id,)
        pairs = composite or tuple((default_chat,target) for target in targets)
        store = getattr(pipeline, "store", None)
        for target_chat,target in dict.fromkeys(pairs):
            if _already(store, target_chat, target, "ok"):
                continue   # one OK hand per message, also across restarts (12.10)
            if await reactions.react(react, target_chat, target, reactions.ISSUE_CREATED):
                _mark(store, target_chat, target, "ok")


def _reaction_source_chat(decision):
    pairs = getattr(decision,'reaction_targets',None) or ()
    if pairs: return pairs[0][0]
    explicit = getattr(decision,'reaction_chat_id',None)
    if type(explicit) is int: return explicit
    key = getattr(decision,'case_key',None)
    try: return int(key.rsplit(':',1)[0]) if key else None
    except (ValueError, AttributeError): return None


async def worker(queue, pipeline, stop=None, *, react=None, notice_send=None, notice_edit=None,
                 sweep_wake=None, _clock=time.monotonic, _receive=None):
    close_due = getattr(pipeline, "close_due_cases", None)
    interval = SWEEP_SECONDS if close_due is not None else None
    attach = getattr(pipeline, "set_reactor", None)
    if attach is not None and react is not None:
        # 12.10: the pipeline thread asks the event loop for the heart that precedes each issue.
        attach(make_reactor(react, asyncio.get_running_loop()))
    attach_notice = getattr(pipeline, "set_notice_sender", None)
    if attach_notice is not None and notice_send is not None:
        attach_notice(make_notice_sender(notice_send, asyncio.get_running_loop()))
    attach_editor=getattr(pipeline,"set_notice_editor",None)
    if attach_editor is not None and notice_edit is not None:
        attach_editor(make_notice_sender(notice_edit,asyncio.get_running_loop()))
    try:
        if getattr(getattr(pipeline,'config',None),'autonomous_enabled',False):
            await _paced_work(queue, pipeline, stop, react, interval, clock=_clock, receive=_receive,
                              sweep_wake=sweep_wake)
        else:
            await _work(queue, pipeline, stop, react, interval, sweep_wake=sweep_wake)
    finally:
        if attach_editor is not None and notice_edit is not None:
            attach_editor(None)
        if attach_notice is not None and notice_send is not None:
            attach_notice(None)
        if attach is not None and react is not None:
            attach(None)


def _release_messages(queue,messages):
    for _ in messages:
        queue.task_done()


async def _paced_work(queue, pipeline, stop, react, interval, *, clock=time.monotonic, receive=None,
                      sweep_wake=None):
    """Collect independently of the single processing thread; never wait on Telegram's loop."""
    from . import collection_log
    from .pacing import ChatCollector,RELEASED_SOURCES,BUSY_CHATS
    from .store import Store

    collector=ChatCollector(pipeline.config.context_quiet_seconds,pipeline.config.context_max_wait_seconds)
    ready=asyncio.Queue()
    receive=receive or _next_message
    sweep_pending=False
    sweep_dirty = False
    ready_chats={}
    arbiter = getattr(pipeline, 'repro_arbiter', None)
    foreground_processing = False
    store = getattr(pipeline, 'store', None)
    observe = getattr(pipeline.config, 'mode', None) == 'live' and isinstance(store, Store)
    events = asyncio.Queue() if observe else None
    collecting_ids = {}
    observer_stopping = False

    def refresh_foreground():
        if arbiter is not None:
            arbiter.foreground_pending(bool(foreground_processing or collector.pending
                                            or ready_chats or not queue.empty()))

    def record_status(batch_id, status):
        if batch_id is not None:
            events.put_nowait((batch_id, status, None))

    def admit(message, now):
        if events is not None:
            chat_id = message.chat_id
            if events.qsize() >= COLLECTION_OBSERVER_BACKLOG:
                previous = collecting_ids.get(chat_id, (None, None))
                if chat_id not in collecting_ids or previous[0] is not None:
                    LOG.debug("Collection accounting dropped a batch because its backlog was full")
                record_status(previous[0], 'discard')
                collecting_ids[chat_id] = (None, None)
            elif chat_id not in collecting_ids:
                collecting_ids[chat_id] = (uuid4().hex, store.clock().timestamp())
            batch_id, started_at = collecting_ids[chat_id]
            if batch_id is not None:
                label = message.chat_title or message.chat_username or None
                pending = collector.pending.get(chat_id)
                ordinal = len(pending.messages) if pending is not None else 0
                events.put_nowait((batch_id, 'collecting', (chat_id, label, started_at, message.message_id, ordinal)))
        collector.add(message, now)
        refresh_foreground()

    async def record_events():
        # The collector and processor keep their timing even while SQLite is busy.
        while True:
            event = await events.get()
            if event is None:
                return
            chunk = [event]
            while len(chunk) < 256 and not events.empty():
                event = events.get_nowait()
                if event is None:
                    break
                chunk.append(event)
            shutdown_retries = 2
            delay = 0.05
            while not await _in_thread(collection_log.persist, store, chunk):
                if observer_stopping:
                    if not shutdown_retries:
                        LOG.warning("Collection accounting unavailable during shutdown")
                        return
                    shutdown_retries -= 1
                await asyncio.sleep(delay)
                delay = min(delay * 2, 0.5)
            if event is None:
                return

    def release_batch(batch):
        chat_id=batch[0].chat_id
        ready_chats[chat_id]=ready_chats.get(chat_id,0)+1
        batch_id, _ = collecting_ids.pop(chat_id, (None, None))
        record_status(batch_id, 'queued')
        ready.put_nowait((batch_id, batch))
        refresh_foreground()

    def schedule_sweep(*, dirty=False):
        nonlocal sweep_pending, sweep_dirty
        if sweep_pending:
            sweep_dirty = sweep_dirty or dirty
            return
        ready.put_nowait(_TICK)
        sweep_pending = True

    async def wait_for_repro():
        while stop is None or not stop.is_set():
            await sweep_wake.wait()
            sweep_wake.clear()
            schedule_sweep(dirty=True)

    async def collect():
        next_sweep=clock()+interval if interval is not None else None
        try:
            while stop is None or not stop.is_set():
                now=clock()
                for batch in collector.release_due(now):
                    release_batch(batch)
                if next_sweep is not None and now>=next_sweep:
                    # Recovery owns prior durable plans; unrelated collecting chats cannot starve it.
                    schedule_sweep()
                    next_sweep=now+interval
                deadlines=[d for d in (collector.next_timeout(now),
                    max(0,next_sweep-now) if next_sweep is not None else None) if d is not None]
                incoming=await receive(queue,stop,min(deadlines) if deadlines else None)
                if incoming is None:
                    return
                if incoming is _TICK:
                    continue
                now=clock()
                # An arrival at the hard boundary starts the next batch; it cannot extend the cap.
                for batch in collector.release_due(now):
                    release_batch(batch)
                admit(incoming, now)
        finally:
            for batch in collector.release_all():
                batch_id, _ = collecting_ids.pop(batch[0].chat_id, (None, None))
                record_status(batch_id, 'interrupted')
                _release_messages(queue,batch)

    async def process():
        nonlocal sweep_pending, sweep_dirty, foreground_processing
        while stop is None or not stop.is_set():
            item=await ready.get()
            try:
                if item is _TICK:
                    token=RELEASED_SOURCES.set(frozenset())
                    try:
                        excluded=frozenset(collector.pending)|frozenset(ready_chats)
                        for decision in await _in_thread(_sweep_cases,pipeline,excluded):
                            if decision.reaction_message_id is not None and decision.case_key:
                                chat_id=_reaction_source_chat(decision)
                                if chat_id is not None:
                                    await _react_issue_created(pipeline,react,decision,chat_id,decision.reaction_message_id)
                    finally:
                        RELEASED_SOURCES.reset(token)
                        sweep_pending=False
                        if sweep_dirty and (stop is None or not stop.is_set()):
                            sweep_dirty = False
                            schedule_sweep()
                    continue
                batch_id, batch = item
                foreground_processing = True
                chat_id=batch[0].chat_id
                ready_chats[chat_id]-=1
                if not ready_chats[chat_id]:
                    del ready_chats[chat_id]
                refresh_foreground()
                token=RELEASED_SOURCES.set(frozenset((m.chat_id,m.message_id) for m in batch))
                busy_token=BUSY_CHATS.set((frozenset(collector.pending)|frozenset(ready_chats))-{chat_id})
                status = 'interrupted'
                record_status(batch_id, 'processing')
                try:
                    for incoming in batch:
                        if stop is not None and stop.is_set():
                            break
                        decision=await _in_thread(_process_message,pipeline,incoming)
                        await _react_issue_created(pipeline,react,decision,incoming.chat_id,incoming.message_id)
                    else:
                        status = 'finished'
                finally:
                    record_status(batch_id, status)
                    RELEASED_SOURCES.reset(token)
                    BUSY_CHATS.reset(busy_token)
                if status == 'finished' and (stop is None or not stop.is_set()):
                    await _resume_aged_after_intake(pipeline, react, frozenset(collector.pending) | frozenset(ready_chats))
            finally:
                if item is not _TICK:
                    foreground_processing = False
                    refresh_foreground()
                    _release_messages(queue,item[1])
                ready.task_done()

    observer = asyncio.create_task(record_events()) if events is not None else None
    tasks=[asyncio.create_task(collect()),asyncio.create_task(process())]
    if sweep_wake is not None:
        tasks.append(asyncio.create_task(wait_for_repro()))
    try:
        done,_=await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        while not ready.empty():
            item=ready.get_nowait()
            if item is not _TICK:
                batch_id, batch = item
                record_status(batch_id, 'interrupted')
                _release_messages(queue,batch)
            ready.task_done()
        if observer is not None:
            observer_stopping = True
            events.put_nowait(None)
            await observer
        while not queue.empty():
            queue.get_nowait()
            queue.task_done()  # Shutdown release only; every row is still durable in SQLite.
        refresh_foreground()


async def _work(queue, pipeline, stop, react, interval, *, sweep_wake=None):
    arbiter = getattr(pipeline, 'repro_arbiter', None)
    while stop is None or not stop.is_set():
        if sweep_wake is None:
            message = await _next_message(queue, stop, interval)
        elif sweep_wake.is_set():
            message = _TICK
        else:
            message = await _next_message(queue, stop, interval, sweep_wake=sweep_wake)
        if message is None:
            return
        if message is _TICK:
            extra = ()
            if sweep_wake is not None:
                sweep_wake.clear()
                queued = getattr(queue, '_queue', ())
                extra = (frozenset(item.chat_id for item in queued if isinstance(item, IncomingMessage)),)
            for decision in await _in_thread(_sweep_cases, pipeline, *extra):
                if decision.reaction_message_id is not None and decision.case_key:
                    chat_id = _reaction_source_chat(decision)
                    if chat_id is not None:
                        await _react_issue_created(pipeline, react, decision, chat_id,
                                                   decision.reaction_message_id)
            continue
        try:
            if arbiter is not None:
                arbiter.foreground_pending(True)
            decision = await _in_thread(_process_message, pipeline, message)
            # Reaction chạy ở event loop (không gọi Telethon từ thread phụ), sau khi
            # pipeline đã ghi kết quả; dry-run không bao giờ có 👌.
            await _react_issue_created(pipeline, react, decision, message.chat_id,
                                       message.message_id)
        finally:
            if arbiter is not None:
                arbiter.foreground_pending(not queue.empty())
            queue.task_done()
        if (stop is None or not stop.is_set()) and not queue.empty():
            # asyncio.Queue has no public snapshot API. Inspect on its event loop,
            # without consuming or reordering the dequeued worker's next messages.
            queued = getattr(queue, '_queue', ())
            busy = frozenset(item.chat_id for item in queued if isinstance(item, IncomingMessage))
            await _resume_aged_after_intake(pipeline, react, busy)


async def _resume_aged_after_intake(pipeline, react, busy_chat_ids):
    settings = getattr(pipeline, 'config', None)
    if (not busy_chat_ids or getattr(settings, 'mode', None) != 'live'
            or not getattr(getattr(settings, 'code_repro', None), 'enabled', False)):
        return
    resume = getattr(pipeline, 'resume_aged_creation', None)
    if resume is None:
        return
    try:
        decision = await _in_thread(resume, busy_chat_ids)
    except Exception as error:
        from .rules_pending_store import RulesHalt
        if isinstance(error, RulesHalt):
            raise
        pending = getattr(pipeline, 'rules_pending', None)
        if pending is not None and pending.unresolved_ambiguity():
            raise RulesHalt('unresolved ambiguous operation; Owner inspection required') from None
        LOG.error("Aged creation sweep failed exception=%s", type(error).__name__)
        return
    chat_id = _reaction_source_chat(decision)
    if chat_id is not None and getattr(decision, 'reaction_message_id', None) is not None:
        await _react_issue_created(pipeline, react, decision, chat_id, decision.reaction_message_id)


def _sweep_cases(pipeline,exclude_chat_ids=()):
    """Close expired cases; a failure here must never stop the worker."""
    try:
        result = pipeline.close_due_cases(exclude_chat_ids=exclude_chat_ids) if exclude_chat_ids else pipeline.close_due_cases()
        pending=getattr(pipeline,'rules_pending',None)
        if pending is not None and pending.unresolved_ambiguity():
            from .rules_pending_store import RulesHalt
            raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
        return result
    except Exception as error:
        from .rules_pending_store import RulesHalt
        if isinstance(error, RulesHalt): raise
        pending=getattr(pipeline,'rules_pending',None)
        if pending is not None and pending.unresolved_ambiguity():
            raise RulesHalt('unresolved ambiguous operation; Owner inspection required') from None
        LOG.error("Case sweep failed exception=%s", type(error).__name__)
        return []


def _process_message(pipeline, message):
    """Contain every per-message failure, including rules and final persistence.

    Trả Decision (hoặc None nếu trùng/lỗi) để worker async quyết định reaction.
    """
    try:
        result=pipeline.process(message)
        pending=getattr(pipeline,'rules_pending',None)
        if pending is not None and pending.unresolved_ambiguity():
            from .rules_pending_store import RulesHalt
            raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
        repro = getattr(pipeline, 'repro_worker', None)
        if repro is not None:
            repro.wake()
        return result
    except Exception as error:
        from .rules_pending_store import RulesHalt
        if isinstance(error, RulesHalt): raise
        pending=getattr(pipeline,'rules_pending',None)
        if pending is not None and pending.unresolved_ambiguity():
            raise RulesHalt('unresolved ambiguous operation; Owner inspection required') from None
        LOG.error("Message failed chat_id=%s message_id=%s exception=%s",
                  message.chat_id, message.message_id, type(error).__name__)
        try:
            pipeline.store.fail_message(message, type(error).__name__)
        except Exception as storage_error:
            # A broken disk may prevent quarantine. Recovery's attempt cap still
            # bounds replay; one row must not terminate the processing worker.
            LOG.error("Message quarantine failed exception=%s", type(storage_error).__name__)
        return None


async def heartbeat(queue, interval=600):
    while True:
        await asyncio.sleep(interval)
        LOG.info("alive queue_length=%s", queue.qsize())


def install_signal_handlers(stop, *, loop=None):
    loop = asyncio.get_running_loop() if loop is None else loop
    installed = []
    for signum in (signal.SIGTERM, signal.SIGINT):
        original = signal.getsignal(signum)
        try:
            loop.add_signal_handler(signum, stop.set)
            via_loop = True
        except (NotImplementedError, RuntimeError):
            signal.signal(signum, lambda *_: loop.call_soon_threadsafe(stop.set))
            via_loop = False
        installed.append((signum, original, via_loop))

    def cleanup():
        for signum, original, via_loop in installed:
            if via_loop:
                loop.remove_signal_handler(signum)
            signal.signal(signum, original)

    return cleanup


async def graceful_shutdown(client, worker_task, *, timeout=SHUTDOWN_SECONDS, force_exit=None):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    timed_out = False
    try:
        if worker_task is not None:
            await asyncio.wait_for(asyncio.shield(worker_task), timeout=timeout)
    except TimeoutError:
        timed_out = True
        LOG.error("Shutdown deadline exceeded exception=TimeoutError")
    finally:
        try:
            disconnect = asyncio.ensure_future(client.disconnect())
            done, _ = await asyncio.wait((disconnect,), timeout=max(0, deadline - loop.time()))
            if disconnect in done:
                disconnect.result()
            else:
                timed_out = True
                disconnect.cancel()
        finally:
            if timed_out:
                # Python cannot safely terminate a running thread. A process exit
                # keeps its durable state intact and avoids closing SQLite beneath
                # an active HTTP call or waiting indefinitely in executor shutdown.
                (os._exit if force_exit is None else force_exit)(1)
                raise SystemExit(1)  # Also covers injected test exit functions.


def _make_repro_worker(config, pipeline, client, loop, on_terminal, arbiter, git_home):
    from .assistant_errors import ToolUnavailable
    from .assistant_local import MAX_IMAGE_BYTES
    from .attachments import AttachmentProcessor
    from .code_repro import ReproWorker
    from .code_repro_knowledge import load_knowledge
    from .code_repro_turn import run_turn
    from .github_issues import GitHubError
    from .repro_rpc import bind_repro_chat

    timeout = config.code_repro.tool_call_timeout_s
    image_loader = None
    if config.model.cloud_consent and config.model.cloud_image_consent:
        download = make_media_downloader(client, loop, timeout=min(DOWNLOAD_TIMEOUT_SECONDS, timeout))
        limits = replace(config.attachments, max_bytes=min(config.attachments.max_bytes, MAX_IMAGE_BYTES))

        def image_loader(source, *, cancel):
            processor = AttachmentProcessor(limits, pipeline.store, downloader=partial(download, cancel=cancel))
            prepared = processor.prepare_images("code-repro", [source])
            try:
                path = prepared.for_messages([source]).get(source.message_id)
                if path is None or cancel.is_set():
                    return None
                with path.open("rb") as stream:
                    return stream.read(MAX_IMAGE_BYTES + 1)
            finally:
                prepared.close()

    ticket_loader = None
    github = getattr(pipeline, 'github', None)
    if config.mode == 'live' and config.gh_token and hasattr(github, 'read_repro_ticket'):
        def ticket_loader(repo, number, *, cancel):
            if repo.casefold() != config.gh_repo.casefold():
                raise ToolUnavailable('Unverified repro ticket')
            try:
                return github.read_repro_ticket(number, cancel=cancel, timeout=min(15, timeout))
            except GitHubError:
                raise ToolUnavailable('Repro ticket unavailable') from None

    if config.code_repro.transport == "app_server":
        from .repro_app_server import RouteReader, bind_app_server_turn

        turn = bind_app_server_turn(config, pipeline.store)
        routes = RouteReader(config)
    else:
        turn, routes = partial(run_turn, chat=bind_repro_chat(config, arbiter, pipeline.store)), None
    return ReproWorker(config, pipeline.store, run_turn=turn,
                       knowledge_loader=load_knowledge, git=shutil.which("git") or "", git_home=git_home,
                       on_terminal=on_terminal, image_loader=image_loader, ticket_loader=ticket_loader,
                       start_gate=_repro_start_gate(getattr(pipeline, "assistant_runtime", None), routes=routes),
                       admit_gate=_repro_admit_gate(getattr(pipeline, "assistant_runtime", None), routes=routes))


def _repro_start_gate(assistant_runtime, quota=None, clock=time.monotonic, *, routes=None):
    """Whether Code Repro may start a case on the shared ChatGPT quota (the `app_server` transport only).

    Classification has priority: no new case while a message waits on the App Server or while a usage
    limit cools down. The waiting set is pruned first, so a message that finished or expired (24 h) while
    nobody looked cannot hold the priority.

    A connected provider (`routes`, a `RouteReader`) does not touch that quota: a case it answers starts at any time,
    and one it only backs up starts during the cooldown."""
    from .app_server_quota import QUOTA

    shared = quota or getattr(assistant_runtime, "quota", None) or QUOTA

    def may_start():
        if assistant_runtime is not None:
            assistant_runtime.prune_pending()
        now = clock()
        taker = "codex" if routes is None else routes.next_taker(now, shared.blocked(now))
        return taker is not None and (taker != "codex" or shared.repro_may_start(now))

    return may_start


def _repro_admit_gate(assistant_runtime, quota=None, clock=time.monotonic, *, routes=None):
    """The pure in-transaction admission of Code Repro: one atomic read of the shared quota, nothing else.

    No pruning and no other lock here (it runs while the claim transaction is open); the pre-check
    (`_repro_start_gate`) already pruned just before."""
    from .app_server_quota import QUOTA

    shared = quota or getattr(assistant_runtime, "quota", None) or QUOTA

    def admit():
        now = clock()
        taker = "codex" if routes is None else routes.taker
        return taker == "vendor" or taker == "backup" and shared.blocked(now) or shared.admit_repro(now)

    return admit


async def _supervise_repro(repro, stop):
    while not stop.is_set():
        try:
            await _in_thread(repro.tick)
        except sqlite3.OperationalError:
            LOG.warning("Code repro supervisor could not check the durable queue")
        try:
            await asyncio.wait_for(stop.wait(), timeout=1)
        except TimeoutError:
            pass


def _make_repro_effects(config, pipeline, stop):
    github = getattr(pipeline, 'github', None)
    if (config.mode != 'live' or github is None or not config.gh_token
            or getattr(pipeline, 'rules_pending', None) is None):
        return ()
    from .code_repro_board import BoardWorker
    from .code_repro_comments import CommentWorker
    from .github_projects import GitHubProjects
    from .secret_verify import ProjectsCapabilityProbe

    return (BoardWorker(pipeline.store, github, GitHubProjects(config.gh_token), config,
                        capability=ProjectsCapabilityProbe(config.gh_token), stopped=stop.is_set),
            CommentWorker(pipeline.store, github, config, stopped=stop.is_set))


async def _supervise_repro_effect(effect, stop):
    while not stop.is_set():
        try:
            await _in_thread(effect.tick)
        except Exception as error:
            LOG.warning('Code repro effect worker=%s exception=%s', type(effect).__name__, type(error).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=1)
        except TimeoutError:
            pass


async def run(config, pipeline):
    from telethon import events

    client = make_client(config)
    # TG-13: source_reactions = false turns off every reaction in source groups (Owner, until go-live).
    react = make_reaction_sender(client) if config.telegram.source_reactions else None
    queue = asyncio.Queue()
    stop = asyncio.Event()
    cleanup_signals = lambda: None
    arbiter = None
    projects = None
    if (getattr(pipeline, "config", None) is config and getattr(pipeline, "bug_live", None) is None
            and getattr(pipeline, "bug_trial", None) is None and getattr(pipeline, "editor", None) is None
            and config.db_path != ":memory:"):
        from .project_router import ProjectRouter
        projects = ProjectRouter(config, pipeline, client, events, react)

    from . import main_project, main_routes
    state = getattr(config, "main_project", None)
    if state and projects is None:
        raise ConfigError("main-project.json: incompatible listener mode")

    async def handler(event):
        if not main_project.accepts(config, event):
            return
        if (state and state["pending"] and event.chat_id in state["choice"]["groups"]
                and event.chat_id not in state["previous"]["groups"]):
            # Do not strand queued messages from a group if this trial is withdrawn.
            await projects.ready.wait()
            if state["pending"] or stop.is_set():
                return
        if projects is not None and not projects.is_legacy(event.chat_id):
            return
        canary = getattr(pipeline, "bug_live", None)
        if canary is not None and not canary.accepts(event.chat_id, getattr(event, "sender_id", None), event.date):
            return
        pending = getattr(pipeline, 'rules_pending', None)
        snapshot = getattr(pipeline, 'rules_snapshot', None)
        await enqueue_event(event, queue, config.telegram.chat_ids, pipeline.store, stop=stop,
                            react=None if state and state["pending"] else react,
                            listen_all_groups=config.telegram.listen_all_groups,
                            ignored_command_prefixes=config.telegram.ignored_command_prefixes,
                            ops_chat_id=config.telegram.ops_chat_id if pending is not None else None,
                            rules_pending=pending,
                            pending_expiry_days=snapshot.limits['pending_expiry_days'] if snapshot is not None else None)
        if arbiter is not None and not queue.empty():
            arbiter.foreground_pending(True)

    tasks = []
    worker_task = None
    notice_task = None
    effect_tasks = []
    repro = None
    git_home = None
    sweep_wake = None
    assistant_runtime = getattr(pipeline, 'assistant_runtime', None)
    delivery = nexora_delivery = None

    async def initialize():
        await client.connect()
        me = await client.get_me()
        if me is None:
            raise ConfigError("chưa đăng nhập: chạy lệnh login")
        if getattr(me, "bot", False):
            raise ConfigError("không hỗ trợ tài khoản bot")

    try:
        cleanup_signals = install_signal_handlers(stop)
        for message in pipeline.store.queued_messages():
            if not main_project.accepts(config, message):
                continue
            if projects is not None and not projects.is_legacy(message.chat_id):
                continue
            pending = getattr(pipeline, 'rules_pending', None)
            is_ops = pending is not None and message.chat_id == config.telegram.ops_chat_id
            if (is_ops and pending.is_bound_ops_reply(message.chat_id, message.message_id) or
                    not is_ops and (config.telegram.listen_all_groups or message.chat_id in config.telegram.chat_ids)):
                queue.put_nowait(message)
        # listen_all_groups: không lọc theo chat ở Telethon; enqueue_event lọc is_group.
        subscribed = list(config.telegram.chat_ids)
        if getattr(pipeline, 'rules_pending', None) is not None:
            subscribed.append(config.telegram.ops_chat_id)
        builder = (events.NewMessage() if config.telegram.listen_all_groups
                   else events.NewMessage(chats=subscribed))
        client.add_event_handler(handler, builder)
        if projects is not None:
            projects.subscribe()
        stopper = asyncio.create_task(stop.wait())
        startup = asyncio.create_task(initialize())
        tasks = [stopper, startup]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if stopper in done:
            startup.cancel()
            await asyncio.gather(startup, return_exceptions=True)
            return
        startup.result()
        if state:
            await main_routes.trial(projects, stop)
            if stop.is_set():
                return
        if projects is not None:
            await projects.start()
        if getattr(config, 'delivery_enabled', False) is True and projects is not None:
            # GĐ3 stays outside `tasks`: its failure must never stop the Listener.
            try:
                from . import delivery_send
                delivery = delivery_send.start(client, config)
            except Exception as error:
                LOG.warning("Delivery sender not started exception=%s", type(error).__name__)
        if getattr(config, "delivery_nexora_enabled", False) is True:
            try:
                from . import delivery_send
                from .delivery_profiles import NEXORA
                nexora_delivery = delivery_send.start(client, config, profile=NEXORA)
                if delivery and nexora_delivery:
                    nexora_delivery[0].spacing = delivery[0].spacing
            except Exception as error:
                LOG.warning("Nexora sender not started exception=%s", type(error).__name__)
        attach_downloader = getattr(pipeline, "set_media_downloader", None)
        if attach_downloader is not None:
            attach_downloader(make_media_downloader(client, asyncio.get_running_loop()))
        rules_pending = getattr(pipeline, 'rules_pending', None)
        gd2_repro_active = bool(getattr(rules_pending, 'gd2_repro', False))
        if (getattr(getattr(config, 'code_repro', None), 'enabled', False)
                and rules_pending is not None and not gd2_repro_active):
            from .repro_rpc import ReproRpcArbiter

            loop = asyncio.get_running_loop()
            sweep_wake = asyncio.Event()
            arbiter = ReproRpcArbiter()
            arbiter.foreground_pending(not queue.empty())
            git_home = tempfile.TemporaryDirectory(prefix="tg-triage-repro-git-")
            repro = _make_repro_worker(config, pipeline, client, loop,
                                       partial(loop.call_soon_threadsafe, sweep_wake.set), arbiter, git_home.name)
            pipeline.repro_worker = repro
            pipeline.repro_arbiter = arbiter
            if assistant_runtime is not None:
                assistant_runtime.repro_arbiter = arbiter
            await _in_thread(repro.start)
        notice_send = make_group_notice_sender(client, pipeline.store, config=config)
        ops = config.telegram.ops_chat_id
        if group_notices.is_ops_target(config.telegram, ops):
            async def send_rotation_notice(text):
                return await notice_send(ops, None, text)

            receipts = Path(config.db_path).parent / secret_notices.RECEIPT_NAME
            notice_task = asyncio.create_task(secret_notices.consume(
                receipts, send_rotation_notice, client.is_connected, stop,
                timeout=group_notices.TIMEOUT_SECONDS))
        worker_task = asyncio.create_task(worker(queue, pipeline, stop, react=react,
                                                       notice_send=notice_send,
                                                       notice_edit=make_group_notice_editor(client,pipeline.store, config=config),
                                                       sweep_wake=sweep_wake))
        tasks = [worker_task, asyncio.create_task(heartbeat(queue)),
                 asyncio.create_task(client.run_until_disconnected()), stopper]
        if repro is not None:
            tasks.append(asyncio.create_task(_supervise_repro(repro, stop)))
        if not gd2_repro_active:
            effect_tasks = [asyncio.create_task(_supervise_repro_effect(effect, stop))
                            for effect in _make_repro_effects(config, pipeline, stop)]
            tasks.extend(effect_tasks)
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if stopper in done:
            return
        for task in done:
            task.result()
        raise RuntimeError("Telegram client disconnected or processing worker stopped")
    finally:
        stop.set()
        if repro is not None:
            repro.request_stop()
        try:
            for running in (delivery, nexora_delivery):
                if running is not None:
                    try:
                        sender, delivery_task = running
                        delivery_task.cancel()
                        await asyncio.wait([delivery_task], timeout=5)
                        sender.close()
                    except Exception as error:
                        LOG.warning("Delivery close failed exception=%s", type(error).__name__)
            if notice_task is not None:
                notice_task.cancel()
                await asyncio.gather(notice_task, return_exceptions=True)
            if projects is not None:
                effect_tasks.append(asyncio.create_task(projects.close()))
            if repro is None and not effect_tasks:
                await graceful_shutdown(client, worker_task)
            else:
                draining = list(effect_tasks)
                repro_join = None
                if worker_task is not None:
                    draining.append(worker_task)
                if repro is not None:
                    repro_join = asyncio.create_task(_in_thread(repro.close, SHUTDOWN_SECONDS))
                    draining.append(repro_join)
                await graceful_shutdown(client, asyncio.gather(*draining, return_exceptions=True))
                if repro_join is not None and repro_join.result() is not True:
                    LOG.error("Code repro shutdown deadline exceeded")
                    os._exit(1)
                if worker_task is not None:
                    worker_task.result()
        finally:
            if repro is not None:
                pipeline.repro_worker = pipeline.repro_arbiter = None
                if assistant_runtime is not None:
                    assistant_runtime.repro_arbiter = None
            if git_home is not None:
                git_home.cleanup()
            remove_handler = getattr(client, "remove_event_handler", None)
            if remove_handler:
                remove_handler(handler)
            cleanup_signals()
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
