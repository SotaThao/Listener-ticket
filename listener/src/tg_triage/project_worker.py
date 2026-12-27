"""One immutable repo, queue and SQLite store per project activation."""

import asyncio
import logging
from dataclasses import replace

from . import telegram_io
from .attachments import AttachmentProcessor
from .config import CodeReproConfig, Gd2Config
from .pipeline import Pipeline
from .projects import ProjectGitHub
from .provider import build_provider
from .rules_pending_store import check_before_recovery
from .store import Store
from .usage import UsageRecorder

LOG = logging.getLogger(__name__)


def project_config(base, project, directory):
    ids = tuple(project["groups"])
    repo = project["repo"]
    token = project["token"] or base.gh_token
    live = project["mode"] == "live"
    if project["mode"] not in ("shadow", "live") or live and base.mode != "live":
        raise ValueError("Inactive project")
    db = directory / "projects" / project["generation"] / "triage.sqlite3"
    return replace(base, mode="live" if live else "dry-run", db_path=str(db), gh_repo=repo, main_project=None,
                   gh_token=token if live else "", source_path=None,
                   telegram=replace(base.telegram, chat_ids=ids, listen_all_groups=False,
                                    ops_chat_id=project.get("ops_chat_id") or base.telegram.ops_chat_id),
                   assistant=replace(base.assistant, github_repos=(repo,), github_token=token,
                                     github_token_file="", decide_chat_ids=ids),
                   code_repro=CodeReproConfig(app_server=base.code_repro.app_server,
                                              transport=base.code_repro.transport),
                   gd2=Gd2Config(), gd2_raw={},
                   # The assistant also checks max_per_case when admitting an image batch.
                   attachments=replace(base.attachments, max_documents_per_case=0))


class _ProjectAttachments(AttachmentProcessor):
    """Allow private vision input without inheriting the original repo's publication grant."""

    def __init__(self, vision):
        # Publication can reuse prepared pixels even without a downloader. Keep its
        # budget at zero and expose no downloader to document readers.
        super().__init__(replace(vision.settings, max_per_case=0), vision.store,
                         repo=vision.repo, strict_uploads=vision.strict_uploads)
        self.vision = vision

    def prepare_images(self, case_key, messages):
        return self.vision.prepare_images(case_key, messages)


def build_pipeline(parent, config, repo_id):
    check_before_recovery(config.db_path, rules_mode=config.decision_rules_enabled)
    store = Store(config.db_path)
    try:
        store.assistant_pack_fingerprint = getattr(parent.store, "assistant_pack_fingerprint", None)
        if config.topic_memory_enabled or config.autonomous_enabled:
            store.enable_topic_registry()
        classifier = build_provider(config, usage=UsageRecorder(store, config))
        github = ProjectGitHub(config.gh_repo, config.gh_token, repo_id) if config.mode == "live" else None
        # Use the same READY/APPEND journal as the primary listener. The project
        # worker consumes verified tickets directly, never legacy Code Repro jobs.
        direct = github is not None and config.decision_rules_enabled
        pipeline = Pipeline(config, store, classifier, github, rules_snapshot=parent.rules_snapshot,
                            assistant_pack=parent.assistant_pack, scenario_plans=direct)
        if direct:
            pipeline.rules_pending.project_id = repo_id
            pipeline.rules_pending.gd2_repro = True
        pipeline.attachments = _ProjectAttachments(pipeline.attachments)
        runtime = pipeline.assistant_runtime
        if runtime is not None:
            runtime.limiter = parent.assistant_runtime.limiter
            runtime.cap = parent.assistant_runtime.cap
            runtime.deepseek_cap = parent.assistant_runtime.deepseek_cap
        return pipeline
    except Exception:
        store.close()
        raise


class ProjectWorker:
    def __init__(self, client, project, pipeline, react):
        self.pipeline = pipeline
        self.config = pipeline.config
        self.since = project["since"]
        self.stop = asyncio.Event()
        self.queue = asyncio.Queue()
        self.receiving = 0
        self.task = None
        self.react = react if self.config.mode == "live" else None
        self.client = client

    def _owns_source(self, chat_id, message_id):
        pipeline, tg = self.pipeline, self.config.telegram
        return (chat_id in tg.chat_ids or
                (chat_id == tg.ops_chat_id and pipeline.rules_pending is not None and
                 pipeline.rules_pending.is_bound_ops_reply(chat_id, message_id)))

    def start(self):
        pipeline = self.pipeline
        download = telegram_io.make_media_downloader(
            self.client, asyncio.get_running_loop(), image_max_bytes=self.config.attachments.max_bytes)

        def download_image(chat_id, message_id, directory):
            if self._owns_source(chat_id, message_id):
                return download(chat_id, message_id, directory)
            return None

        pipeline.attachments.vision.downloader = download_image
        for message in pipeline.store.queued_messages():
            if self._owns_source(message.chat_id, message.message_id):
                self.queue.put_nowait(message)
        effects = {}
        if self.config.mode == "live":
            effects["notice_send"] = telegram_io.make_group_notice_sender(self.client, pipeline.store)
            effects["notice_edit"] = telegram_io.make_group_notice_editor(self.client, pipeline.store)
        self.task = asyncio.create_task(telegram_io.worker(self.queue, pipeline, self.stop,
                                                          react=self.react, **effects))
        self.task.add_done_callback(self._finished)

    def _finished(self, task):
        if not task.cancelled() and task.exception() is not None:
            LOG.error("Project worker stopped exception=%s", type(task.exception()).__name__)

    async def receive(self, event):
        if (self.stop.is_set() or self.task.done() or not getattr(event, "is_group", False)
                or event.date is None or event.date.timestamp() < self.since):
            return
        tg, pipeline = self.config.telegram, self.pipeline
        if event.chat_id not in tg.chat_ids and not (
                self.config.mode == "live" and pipeline.rules_pending is not None
                and event.chat_id == tg.ops_chat_id and telegram_io._reply_target(event)):
            return
        self.receiving += 1
        try:
            # In the shared operations group the existing rules store admits only a
            # reply to an exact question that this particular project sent.
            await telegram_io.enqueue_event(
                event, self.queue, tg.chat_ids, pipeline.store, stop=self.stop, react=self.react,
                ignored_command_prefixes=tg.ignored_command_prefixes, ops_chat_id=tg.ops_chat_id,
                rules_pending=pipeline.rules_pending,
                pending_expiry_days=(pipeline.rules_snapshot.limits["pending_expiry_days"]
                                     if pipeline.rules_snapshot is not None else None))
        finally:
            self.receiving -= 1

    async def idle(self):
        if self.receiving:
            return False
        if self.task is None or self.task.done():
            return True
        try:
            await asyncio.wait_for(self.queue.join(), timeout=0.1)
        except TimeoutError:
            return False
        return not self.receiving and self.queue.empty()

    async def close(self):
        self.stop.set()
        if self.task is not None:
            await asyncio.gather(self.task, return_exceptions=True)
        while self.receiving:
            await asyncio.sleep(0.05)
        if self.pipeline.assistant_runtime is not None:
            await telegram_io._in_thread(self.pipeline.assistant_runtime.close)
        self.pipeline.store.close()
