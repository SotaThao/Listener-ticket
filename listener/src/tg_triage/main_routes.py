"""Read-only planning in the Listener, the only process with the session and the ledger."""

import asyncio
import json
import time
from uuid import uuid4

from . import main_project as main
from .config import ConfigError
from .github_issues import GitHubError, GitHubIssues
from .projects import ProjectError, access_token, group_ids, repo_name, repository_metadata


def inspect_repo(repo, token):
    """No write probe. Neither a redirect nor a similarly named fork proves identity."""
    try:
        github = GitHubIssues(repo, access_token(token))
        data = repository_metadata(github)
        issues, _ = github._readback_get("issues?per_page=1")
        private = data.get("private")
        if (not isinstance(issues, list) or type(private) is not bool or data.get("archived") is not False
                or data.get("visibility") != ("private" if private else "public")
                or data["id"] >= 2**53):
            raise ProjectError("repo_access")
        return dict(repo=data["full_name"], id=data["id"], public=not private)
    except GitHubError:
        raise ProjectError("repo_access") from None


# Each query yields only a source group and local reference. In particular an Ops
# reply belongs to the topic's source, not the chat that received the notice.
_WORK = {
    "collection_batches": ("Lô tin", "chat_id,batch_id FROM collection_batches WHERE status NOT IN ('finished','interrupted')"),
    "cases": ("Hồ sơ", "chat_id,case_key FROM cases WHERE closed_at IS NULL"),
    "groups": ("Nhóm tin", "chat_id,group_key FROM groups WHERE closed_at IS NULL"),
    "messages": ("Tin chờ xử lý", "chat_id,message_id FROM messages WHERE decision IN ('queued','in_case','pending','classifying')"),
    "followup_jobs": ("Phản hồi", "chat_id,id FROM followup_jobs WHERE status IN ('queued','planned','ambiguous')"),
    "followup_analysis_retries": ("Sửa phản hồi", "j.chat_id,j.id FROM followup_analysis_retries r "
                                 "JOIN followup_jobs j ON j.id=r.job_id "
                                 "WHERE r.edit_status IN ('planned','reserved','ambiguous')"),
    "autonomous_confirmations": ("Xác nhận", "chat_id,message_id FROM autonomous_confirmations "
                                "WHERE status IN ('reserved','ambiguous')"),
    "group_notices": ("Thông báo", "chat_id,message_id FROM group_notices WHERE status IN ('reserved','ambiguous')"),
    "rules_topics": ("Chủ đề", "source_chat_id,topic_id FROM rules_topics WHERE status='OPEN'"),
    "rules_creation_intents": ("Tạo ticket", "source_chat_id,intent_id FROM rules_creation_intents "
                               "WHERE state NOT IN ('done','escalated')"),
    "rules_creation_deferred": ("Tin chờ tạo", "i.source_chat_id,d.message_id FROM rules_creation_deferred d "
                                "JOIN rules_creation_intents i USING(intent_id) "
                                "WHERE d.state IN ('waiting','released')"),
    "rules_comments": ("Bình luận", "chat_id,message_id FROM rules_comments WHERE status IN ('reserved','ambiguous')"),
    "rules_inflight_topics": ("Lô đang xử lý", "source_chat_id,batch_id FROM rules_inflight_topics JOIN rules_topics USING(topic_id)"),
    "rules_deferred_ops": ("Phản hồi Ops", "source_chat_id,message_id FROM rules_deferred_ops JOIN rules_topics USING(topic_id)"),
    "rules_ops_replies": ("Tin Ops", "source_chat_id,r.message_id FROM rules_ops_replies r JOIN rules_topics USING(topic_id) "
                          "JOIN messages m ON m.chat_id=r.chat_id AND m.message_id=r.message_id "
                          "WHERE m.decision IN ('queued','in_case','pending','classifying')"),
    "rules_notices": ("Thông báo Ops", "source_chat_id,topic_id FROM rules_notices n JOIN rules_topics USING(topic_id) "
                      "WHERE n.status IN ('reserved','ambiguous')"),
}


def open_work(store, removed):
    if not removed:
        return []
    result = []
    with store._lock:
        db = store.connection
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, (kind, query) in _WORK.items():
            if table in tables:
                for chat, ref in db.execute("SELECT " + query):
                    if chat in removed:
                        result.append(dict(chat=chat, kind=kind, ref=str(ref)[:96]))
        if "rules_batch_groups" in tables:
            for batch, raw in db.execute("""SELECT batch_id,plan FROM rules_batch_groups
                                           WHERE status NOT IN ('DONE','BLOCKED')"""):
                plan = json.loads(raw)
                if "source_keys" in plan:
                    sources = {key[0] for key in plan["source_keys"]}
                else:
                    # A source-followup confirmation is a HOLD checkpoint with only a topic.
                    sources = {row[0] for row in db.execute(
                        "SELECT source_chat_id FROM rules_topics WHERE topic_id=?", (plan["topic"],))}
                for chat in removed.intersection(sources):
                    result.append(dict(chat=chat, kind="Lô chờ quyết định", ref=batch[:96]))
        if "code_repro_jobs" in tables:
            where = ["j.status!='done'"]
            for table in ("code_repro_board_ops", "code_repro_comment_ops"):
                if table in tables:
                    where.append(f"EXISTS (SELECT 1 FROM {table} o WHERE o.job_id=j.job_id "
                                 "AND o.status IN ('queued','reserved','ambiguous'))")
            if {"code_repro_runs", "code_repro_comment_ops"} <= tables:
                where.append("""EXISTS (SELECT 1 FROM code_repro_runs r WHERE r.job_id=j.job_id
                    AND j.kind='followup' AND j.worker_epoch=r.worker_epoch
                    AND r.repo=j.repo COLLATE NOCASE AND r.issue_number=j.issue_number
                    AND r.outcome='ok' AND r.delta IS NOT NULL AND r.evidence IS NOT NULL
                    AND r.published_at IS NULL AND NOT EXISTS (
                        SELECT 1 FROM code_repro_comment_ops c WHERE c.job_id=j.job_id))""")
            for job, append, refs in db.execute(
                    "SELECT job_id,append_chat_id,source_refs FROM code_repro_jobs j WHERE " + " OR ".join(where)):
                for chat in removed.intersection({append, *(key[0] for key in json.loads(refs))}):
                    result.append(dict(chat=chat, kind="Code Repro", ref=job[:96]))
    return result


def identity(config):
    if config.main_project:
        return config.main_project["choice"]["id"]
    if config.gh_repo.casefold() == main.APPROVED:
        return main.APPROVED_ID
    gd2 = config.gd2_raw
    if gd2.get("repo") == config.gh_repo and type(gd2.get("repo_id")) is int:
        return gd2["repo_id"]
    return None


def description(router):
    config = router.config
    state = config.main_project
    return dict(revision=state["revision"] if state else None, repo_id=identity(config),
                updated_at=state["updated_at"] if state else None,
                updated_by=state["updated_by"] if state else None,
                public=state["choice"]["public"] if state else None,
                can_decide=config.assistant.authority == "decide", rollback=bool(state))


def _scope(router, groups):
    tg = router.config.telegram
    if tg.ops_chat_id in groups or router.reserved.intersection(groups):
        raise ProjectError("group_taken")


def _conflict(router, repo):
    return any(p["id"] == repo["id"] or p["repo"].casefold() == repo["repo"].casefold()
               for p in router.registry.state["projects"])


async def preview(router, args, recent):
    config = router.config
    state = config.main_project
    if not router.legacy:
        raise ProjectError("freeze_first")
    if args.get("main_revision") != description(router)["revision"]:
        raise ProjectError("stale")
    old = sorted(router.legacy)
    assistant = config.assistant
    decide = [c for c in old if assistant.authority == "decide"
              and (not assistant.decide_chat_ids or c in assistant.decide_chat_ids)]
    repo = main.destination(config)
    kind = args.get("kind")
    fields = {"kind", "revision", "main_revision"}
    selected = set()
    groups = old
    if kind == "groups" and args.keys() == fields | {"groups", "decide"}:
        groups = group_ids(args["groups"])
        selected = set(group_ids(args["decide"])) if args["decide"] != [] else set()
        if (not selected <= set(groups) - set(old) or (selected and assistant.authority != "decide")
                or groups == old):
            raise ProjectError("invalid_groups")
    elif kind == "repo" and args.keys() == fields | {"repo"}:
        repo = repo_name(args["repo"])
    elif kind == "rollback" and state and args.keys() == fields:
        previous = state["previous"]
        repo, groups = previous["repo"], previous["groups"]
        selected = set(previous["decide"]) - set(old)
        if selected and assistant.authority != "decide":
            raise ProjectError("stale")
    else:
        raise ProjectError("bad_request")
    _scope(router, groups)
    added, removed = set(groups) - set(old), set(old) - set(groups)
    if added and kind == "rollback":
        await router._scan()
        recent = True
    if added and (not recent or not added <= router.groups.keys()):
        raise ProjectError("invalid_groups")
    work = await asyncio.to_thread(open_work, router.parent.store, removed)
    if work:
        return dict(blockers=work)
    checked = await asyncio.to_thread(inspect_repo, repo, config.gh_token)
    if _conflict(router, checked):
        raise ProjectError("repo_taken")
    known = identity(config)
    if known is None:
        known = (checked if repo.casefold() == config.gh_repo.casefold() else
                 await asyncio.to_thread(inspect_repo, config.gh_repo, config.gh_token))["id"]
    if checked["id"] != known:
        return dict(different=True, checked=checked, current_id=known)
    if kind == "groups":
        if state and state["choice"]["public"] != checked["public"]:
            raise ProjectError("visibility_changed")
        if main.destination(config).casefold() != checked["repo"].casefold():
            raise ProjectError("repo_mismatch")
        checked = dict(checked, repo=main.destination(config))
    labels = await asyncio.to_thread(router._main_titles, sorted(set(old) | set(groups)))
    def titles(ids):
        return {str(c): labels.get(str(c)) or str(c) for c in ids}

    before = state["choice"] if state else dict(groups=old, titles=titles(old), since={}, decide=decide,
                                               repo=config.gh_repo, id=known, public=checked["public"])
    after = dict(checked, groups=groups, titles=titles(groups),
                 since={k: v for k, v in before["since"].items() if int(k) in groups},
                 decide=sorted((set(decide) & set(groups)) | selected))
    if kind == "repo" and state and all(before[k] == after[k] for k in ("repo", "public")):
        raise ProjectError("unchanged")
    if kind == "rollback" and state["previous"]["public"] != after["public"]:
        raise ProjectError("repo_mismatch")
    key = uuid4().hex
    router.main_plan = (key, time.monotonic(), args["revision"], kind, before, after)
    return dict(ref=key, before=before, after=after, kind=kind,
                can_decide=assistant.authority == "decide", blockers=[])


async def control(router, op, args):
    """Only the root helper can take a plan or check a trial process."""
    if router.registry.broken or router.closing or router.lock.locked():
        raise ProjectError("busy")
    async with router.lock:
        state = router.config.main_project
        if op == "ready":
            return dict(revision=state["revision"] if state else None, ready=router.client.is_connected())
        plan = router.main_plan
        if op != "take" or not plan or args.get("ref") != plan[0]:
            raise ProjectError("stale")
        _, created, revision, kind, before, after = plan
        if (time.monotonic() - created > 300 or revision != router.registry.state["revision"]
                or (after["public"] and args.get("public") is not True)):
            raise ProjectError("stale")
        _scope(router, after["groups"])
        if _conflict(router, after):
            raise ProjectError("repo_taken")
        if open_work(router.parent.store, set(before["groups"]) - set(after["groups"])):
            raise ProjectError("open_work")
        router.main_plan = None
        router.main_guard_until = time.monotonic() + 5
        return dict(kind=kind, choice=after, previous=before, ledger=router.config.gh_repo,
                    revision=state["revision"] if state else None)


async def trial(router, stop):
    """No processing or side effects before the helper commits the verified restart."""
    config = router.config
    state = config.main_project
    if not state:
        return
    choice = state["choice"]
    if router.registry.broken or _conflict(router, choice):
        raise ConfigError("main-project.json: conflicting project")
    _scope(router, choice["groups"])
    if not state["pending"]:
        return
    removed = set(state["previous"]["groups"]) - set(choice["groups"])
    if open_work(router.parent.store, removed):
        raise ConfigError("main-project.json: unfinished work")
    async with asyncio.timeout(25):
        from telethon.tl import types
        verified = await asyncio.to_thread(inspect_repo, choice["repo"], config.gh_token)
        if any(verified[key] != choice[key] for key in ("id", "repo", "public")):
            raise ConfigError("main-project.json: repository changed")
        for chat in choice["groups"]:
            entity = await router.client.get_entity(chat)
            if (not (isinstance(entity, types.Chat) or getattr(entity, "megagroup", False) is True)
                    or getattr(entity, "left", False) or getattr(entity, "deactivated", False)):
                raise ConfigError("main-project.json: group inaccessible")
            await router.client.get_messages(entity, limit=1)
    await router.start_control()
    while not stop.is_set():
        current = main.load(config.secrets.dir)
        if current == dict(state, pending=False):
            config.main_project["pending"] = False
            return
        if current != state:
            raise ConfigError("main-project.json: activation withdrawn")
        await asyncio.sleep(0.25)
