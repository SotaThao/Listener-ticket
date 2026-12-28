"""Coordinate opt-in routes on the existing Telegram session's event loop."""

import asyncio
import logging
import sqlite3
import time
from collections import deque

from . import main_project, main_routes, manual_commands, project_ipc
from .project_worker import ProjectWorker, build_pipeline, project_config
from .projects import ProjectError, ProjectRegistry, check_repository, group_ids, project_chats
from .store import Store

LOG = logging.getLogger(__name__)


class ProjectRouter:
    def __init__(self, config, parent, client, events, react):
        self.registry = ProjectRegistry(config)
        self.config, self.parent, self.client = config, parent, client
        self.events, self.react = events, react
        self.server = self.control_server = self.main_plan = None
        self.manual_recovery = None
        self.workers = {}
        self.switching = {}
        self.groups = {}
        self.scanned = None
        self.main_guard_until = 0
        self.lock = asyncio.Lock()
        self.closing = False
        self.subscribed = False
        self.ready = asyncio.Event()
        self.legacy = self.registry.legacy
        if self.registry.broken or (config.telegram.listen_all_groups and self.legacy == set()):
            # Never turn an unreadable routing policy back into wildcard writes.
            LOG.error("Project registry unavailable or legacy scope changed")
            self.registry.broken = True
            if config.telegram.listen_all_groups:
                # History includes completed conversations transferred out of this scope.
                recovery = self.registry.recovery_groups()
                self.legacy = recovery & self.legacy if self.legacy else recovery
        self.reserved = {c for p in self.registry.state["projects"] for c in project_chats(p)}

    def _history(self):
        store = self.parent.store
        with store._lock:
            return {row[0] for row in store.connection.execute("SELECT DISTINCT chat_id FROM messages")
                    if row[0] < 0 and row[0] != self.config.telegram.ops_chat_id}

    def _transferable(self):
        """Only a frozen wildcard scope can release an idle, ticket-free group."""
        if not self.config.telegram.listen_all_groups or not self.legacy or len(self.legacy) < 2:
            return set()
        eligible = self.legacy - self.reserved - set(self.config.telegram.chat_ids)
        eligible.discard(self.config.telegram.ops_chat_id)
        store = self.parent.store
        with store._lock:
            db = store.connection
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for query in (
                """SELECT DISTINCT chat_id FROM messages WHERE decision NOT IN ('chat','noise')
                   OR github_called_at IS NOT NULL OR issue_number IS NOT NULL OR issue_url IS NOT NULL""",
                "SELECT DISTINCT chat_id FROM collection_batches WHERE status != 'finished'",
            ):
                eligible.difference_update(r[0] for r in db.execute(query))
            for table in ("cases", "groups"):
                eligible.difference_update(r[0] for r in db.execute(f"""
                    SELECT DISTINCT chat_id FROM {table} WHERE closed_at IS NULL
                    OR status NOT IN ('chat','noise') OR decision IS NULL OR decision != status
                    OR github_called_at IS NOT NULL OR issue_number IS NOT NULL OR issue_url IS NOT NULL
                """))
            if "rules_topics" in tables:
                eligible.difference_update(r[0] for r in db.execute(
                    "SELECT DISTINCT source_chat_id FROM rules_topics WHERE status != 'CLOSED'"))
            if "rules_creation_intents" in tables:
                eligible.difference_update(r[0] for r in db.execute(
                    "SELECT DISTINCT source_chat_id FROM rules_creation_intents"))
        return eligible

    def is_legacy(self, chat_id):
        if chat_id == self.config.telegram.ops_chat_id:
            return True
        return chat_id not in self.reserved and (self.legacy is None or chat_id in self.legacy)

    def subscribe(self):
        if not self.subscribed and self.reserved:
            # Keep the original Telethon filter intact, including its catch-up behavior.
            self.client.add_event_handler(self.receive, self.events.NewMessage())
            self.subscribed = True

    async def receive(self, event):
        ops = event.chat_id == self.config.telegram.ops_chat_id
        if not (event.chat_id in self.reserved or ops) or self.closing:
            return
        await self.ready.wait()
        for row in self.registry.state["projects"]:
            destination = row.get("ops_chat_id") or self.config.telegram.ops_chat_id
            if event.chat_id == destination or event.chat_id in row["groups"]:
                if row["id"] in self.switching:
                    self.switching[row["id"]].append(event)
                else:
                    await self._deliver(row["id"], event)

    async def _deliver(self, key, event):
        worker = self.workers.get(key)
        if worker:
            try:
                await worker.receive(event)
            except Exception as exc:
                LOG.error("Project event failed exception=%s", type(exc).__name__)

    async def start_control(self):
        if self.control_server is None and project_ipc.CONTROL.parent.is_dir():
            self.control_server = await project_ipc.serve(
                self.config.db_path, lambda op, args: main_routes.control(self, op, args), control=True)

    async def start(self):
        try:
            if not self.registry.broken:
                for row in self.registry.state["projects"]:
                    if row["mode"] != "paused":
                        try:
                            self._activate(row, await self._prepare(row))
                        except Exception as exc:
                            LOG.error("Project unavailable exception=%s", type(exc).__name__)
            self.server = await project_ipc.serve(self.config.db_path, self.command)
            self.manual_recovery = asyncio.create_task(self._recover_manual())
            await self.start_control()
        except Exception as exc:
            LOG.error("Project Admin unavailable exception=%s", type(exc).__name__)
        finally:
            self.ready.set()

    async def close(self):
        self.closing = True
        self.ready.set()
        if self.manual_recovery:
            self.manual_recovery.cancel()
            await asyncio.gather(self.manual_recovery, return_exceptions=True)
        if self.control_server:
            self.control_server.close()
            await self.control_server.wait_closed()
        if self.server:
            self.server.close()
            await self.server.wait_closed()
            project_ipc.socket_path(self.config.db_path).unlink(missing_ok=True)
        if self.subscribed:
            self.client.remove_event_handler(self.receive)
        async with self.lock:
            await asyncio.gather(*(worker.close() for worker in self.workers.values()), return_exceptions=True)
            self.workers.clear()

    async def _prepare(self, row, *, transferring=frozenset()):
        chats = project_chats(row)
        if (not self.legacy or chats.intersection(self.legacy) != transferring
                or self.config.telegram.ops_chat_id in chats
                or main_project.destination(self.config).casefold() == row["repo"].casefold()):
            raise ProjectError("group_taken")
        config = project_config(self.config, row, self.registry.path.parent)
        pipeline = await asyncio.to_thread(build_pipeline, self.parent, config, row["id"])
        return ProjectWorker(self.client, row, pipeline, self.react)

    def _activate(self, row, worker):
        self.workers[row["id"]] = worker
        worker.start()

    def _main_titles(self, chats):
        """Resolve only the configured groups, without starting a Telegram scan."""
        state = getattr(self.config, "main_project", None)
        titles = dict(state["choice"]["titles"]) if state else {}
        titles.update({str(chat): self.groups[chat] for chat in chats if chat in self.groups})
        store = self.parent.store
        try:
            with store._lock:
                for chat in chats:
                    if str(chat) in titles:
                        continue
                    row = store.connection.execute("""
                        SELECT chat_title, chat_username FROM messages
                        WHERE chat_id = ? ORDER BY message_id DESC LIMIT 1
                    """, (chat,)).fetchone()
                    if row and (row[0] or row[1]):
                        titles[str(chat)] = (row[0] or row[1])[:128]
        except sqlite3.Error:
            # A missing display name must not mask the result of a save.
            LOG.warning("Project group names unavailable")
        return titles

    async def _status(self):
        rows = []
        for row in self.registry.state["projects"]:
            worker = self.workers.get(row["id"])
            item = {k: row[k] for k in ("id", "repo", "name", "groups", "titles", "mode")}
            item.update(ops_chat_id=row.get("ops_chat_id"), ops_title=row.get("ops_title", ""))
            item.update(custom=bool(row["token"]), running=bool(worker and worker.task and not worker.task.done()))
            rows.append(item)
        groups = sorted(self.legacy or ())
        ops = self.config.telegram.ops_chat_id
        titles = await asyncio.to_thread(self._main_titles, groups + ([ops] if ops else []))
        return dict(revision=self.registry.state["revision"], legacy_repo=main_project.destination(self.config),
                    main=main_routes.description(self) if hasattr(self.config, "main_project") else None,
                    legacy_groups=groups, legacy_titles=titles, legacy_ops_chat_id=ops, wildcard=self.legacy is None,
                    live_allowed=self.config.mode == "live", projects=rows)

    async def _scan(self):
        groups = {}
        async with asyncio.timeout(30):
            async for dialog in self.client.iter_dialogs():
                if (dialog.is_group and type(dialog.id) is int and dialog.id < 0
                        and dialog.id != self.config.telegram.ops_chat_id):
                    groups[dialog.id] = str(dialog.title or dialog.id)[:128]
                    if len(groups) > 1024:
                        raise ProjectError("limit")
        history = self._history()
        transferable = self._transferable()
        self.groups, self.scanned = groups, time.monotonic()
        return {"groups": [dict(id=c, title=t, locked=c in history or c in (self.legacy or ()),
                                transferable=c in transferable)
                           for c, t in groups.items()]}

    def _drafts(self, row):
        if not row or row["mode"] != "shadow":
            raise ProjectError("shadow_only")
        config = project_config(self.config, row, self.registry.path.parent)
        store = Store(config.db_path, read_only=True)
        try:
            rows = store.connection.execute("""
                SELECT chat_id, message_id, processed_at, type, title, summary FROM messages
                WHERE decision = 'dry_run_issue' ORDER BY processed_at DESC LIMIT 25
            """)
            return {"drafts": [dict(item) for item in rows]}
        finally:
            store.close()

    async def _recover_manual(self):
        # An interrupted publish leaves a confirmed request in SQLite. Replay only local work.
        while not self.closing:
            await asyncio.sleep(60)
            if self.registry.broken or self.lock.locked() or self.closing:
                continue
            async with self.lock:
                try:
                    config = manual_commands.active(self)
                    await asyncio.to_thread(manual_commands.drain, config)
                except ProjectError:
                    pass  # No active route or the Owner paused GĐ2.
                except Exception as exc:
                    LOG.warning("Admin ticket handoff unavailable exception=%s", type(exc).__name__)

    async def command(self, op, args):
        if self.closing:
            raise ProjectError("busy")
        if op == "manual-capability":
            if self.registry.broken:
                raise ProjectError("invalid_state")
            return await asyncio.to_thread(manual_commands.command, self, op, args)
        if self.lock.locked():
            raise ProjectError("busy")
        async with self.lock:
            if self.registry.broken:
                raise ProjectError("invalid_state")
            if op in project_ipc.TICKET_OPERATIONS:
                return await asyncio.to_thread(manual_commands.command, self, op, args)
            if op == "list":
                return await self._status()
            if op == "scan":
                return await self._scan()
            if op == "drafts":
                return await asyncio.to_thread(self._drafts, self.registry.find(args.get("id")))
            if op in ("freeze", "save", "main-preview"):
                state = getattr(self.config, "main_project", None)
                if (time.monotonic() < self.main_guard_until or
                        (hasattr(self.config, "secrets") and main_project.load(self.config.secrets.dir) != state)):
                    raise ProjectError("busy")
            if args.get("revision") != self.registry.state["revision"]:
                raise ProjectError("stale")
            recent = self.scanned is not None and time.monotonic() - self.scanned < 600
            if op == "main-preview":
                return await main_routes.preview(self, args, recent)
            if op == "freeze":
                ids = set(group_ids(args.get("groups")))
                if self.legacy is not None or not recent or not ids.issubset(self.groups):
                    raise ProjectError("invalid_groups")
                # A previously handled group can never be removed by the discovery UI.
                self.registry.persist(legacy=sorted(ids | self._history()))
                self.legacy = self.registry.legacy
                return await self._status()
            if op not in ("check", "save"):
                raise ProjectError("bad_request")
            repo, token, old = self.registry.resolve(args)
            if op == "save" and old and args.get("mode") == "paused":
                # Pausing must remain available even after credential expiry or a GitHub outage.
                row = dict(old, mode="paused")
            else:
                repo_id = await asyncio.to_thread(check_repository, repo, token or self.config.gh_token)
                if old and repo_id != old["id"]:
                    raise ProjectError("repo_mismatch")
                if op == "check":
                    return {"readable": True, "issues": True}
                recent = self.scanned is not None and time.monotonic() - self.scanned < 600
                row = self.registry.project(args, self.groups if recent else {}, self._history(), repo_id,
                                            self._transferable() if not old else set())
            await self._install(row)
            return await self._status()

    async def _install(self, row):
        # Telegram emits sequential updates. Buffer only the affected project while its
        # consumer is replaced, including rollback. Never block unrelated source groups.
        key = row["id"]
        buffered = self.switching[key] = deque()
        try:
            await self._replace(row)
        finally:
            try:
                while buffered:
                    await self._deliver(key, buffered.popleft())
            finally:
                del self.switching[key]

    async def _replace(self, row):
        chats = project_chats(row)
        moved = chats.intersection(self.legacy or ())
        old = self.workers.get(row["id"])
        if old:
            if not await old.idle():
                raise ProjectError("busy")
            await old.close()
            del self.workers[row["id"]]
        worker = None
        try:
            if row["mode"] != "paused":
                worker = await self._prepare(row, transferring=moved) if moved else await self._prepare(row)
                previous = self.registry.find(row["id"]) if old else None
                if not previous or previous["generation"] != row["generation"]:
                    row["since"] = worker.since = int(time.time()) + 1
            # Telegram continued using the old routing while we prepared the worker.
            # Recheck without yielding between the final eligibility check and cutover.
            if moved:
                if not moved <= self._transferable() or time.monotonic() - self.scanned >= 600:
                    raise ProjectError("group_taken")
                self.registry.persist(project=row, legacy=sorted(self.legacy - moved))
                self.legacy = self.registry.legacy
            else:
                self.registry.persist(project=row)
        except Exception:
            if worker:
                await worker.close()
            # The old mapping is still authoritative if persistence/preparation failed.
            if old:
                previous = self.registry.find(row["id"])
                self._activate(previous, await self._prepare(previous))
            raise
        self.reserved = {c for p in self.registry.state["projects"] for c in project_chats(p)}
        self.subscribe()
        if worker:
            self._activate(row, worker)
        LOG.info("Owner configured project id=%s mode=%s", row["id"], row["mode"])
