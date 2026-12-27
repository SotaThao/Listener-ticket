"""Main project adapter for secretd's writer, rotation, audit commit and job recovery."""

import json
from uuid import UUID

from . import main_project as main, project_ipc, secret_rotation as rotation, secrets_store
from .secret_ipc import RemoteError


def take(config, params):
    """Consume an exact preview. Admin can submit a reference, never a config file."""
    try:
        plan = project_ipc.control_request("take", {"ref": params["ref"], "public": params["public"]})
        state = config.main_project
        if (plan.get("error") or plan["revision"] != (state["revision"] if state else None)
                or plan["kind"] != params["kind"] or plan["ledger"] != (state["ledger"] if state else config.gh_repo)):
            raise RemoteError("previous_changed")
        before, after = plan["previous"], plan["choice"]
        main.check_choice(before)
        main.check_choice(after)
        if (state and before != state["choice"] or before["id"] != after["id"]
                or config.telegram.ops_chat_id in after["groups"] or after["public"] and not params["public"]
                or params["kind"] == "groups" and any(after[k] != before[k] for k in ("repo", "public"))
                or params["kind"] == "repo" and (before["groups"], before["decide"]) != (after["groups"], after["decide"])
                or params["kind"] == "rollback" and (not state or any(
                    after[k] != state["previous"][k] for k in ("groups", "decide", "repo", "id", "public")))):
            raise RemoteError("previous_changed")
        if not state:
            if before["repo"] != config.gh_repo or (not config.telegram.listen_all_groups
                                                   and set(before["groups"]) != set(config.telegram.chat_ids)):
                raise RemoteError("previous_changed")
        return plan
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        raise RemoteError("write_not_ready") from None


def _journal(server):
    return server.jobs.path.parent / "main-project-recovery.json"


def _backup(server, key):
    """A crash may split the two replaces (including during automatic rollback)."""
    store = server.store
    def snapshot(previous):
        rev = store._revision(main.NAME, previous)
        return None if rev is None else [rev.data.decode(), rev.metadata]

    record = dict(key=key, current=snapshot(False), previous=snapshot(True))
    store._atomic(_journal(server), json.dumps(record).encode(), private=True)


def _restart(server, revision, **kwargs):
    try:
        health = server.restart(rotation.BOT_UNIT, **kwargs)
    except OSError:
        return rotation.Health("unhealthy")
    if not health.pid:
        return health
    try:
        result = project_ipc.control_request("ready", {}, pid=health.pid)
        if result == dict(revision=revision, ready=True):
            return health
    except (RemoteError, OSError):
        pass
    return rotation.Health("unhealthy", observed=health.observed)


def activate(server, key):
    """Audit is the commit record. Repeating activation after power loss is safe."""
    store = server.store
    choice = main.load(store.paths.dir)
    if choice is None or choice["revision"] != UUID(key).hex:
        raise OSError("main project revision changed")
    if choice["pending"]:
        store._atomic(store.path(main.NAME), main.encode(dict(choice, pending=False)), private=False)


def run(server, fd, key, action, actor, plan, config, env, guard, progress):
    previous = plan["revision"]
    now = int(server.jobs.clock())
    after = plan["choice"]
    # Telegram dates have one-second granularity. Never admit the partial second
    # before the Owner's confirmation, including when undoing a removal.
    for chat in set(after["groups"]) - set(plan["previous"]["groups"]):
        after["since"][str(chat)] = now + 1
    state = dict(version=1, revision=UUID(key).hex, previous=plan["previous"], choice=after,
                 ledger=plan["ledger"], updated_at=now, updated_by=actor, pending=True)
    main.validate(state)
    raw = main.encode(state)

    def candidate(update):
        if len(raw) >= main.LIMIT or main.load(server.store.paths.dir) != config.main_project:
            raise RemoteError("previous_changed")
        _backup(server, key)
        return rotation.Prepared(secrets_store.SecretValue(raw, len(raw)), None, "verified")

    def restart(unit, **kwargs):
        rollback = kwargs.get("expected") is None
        result = _restart(server, previous if rollback else state["revision"], **kwargs)
        # For the candidate, loss of the process (including exit 2) must also
        # bring back the old process. restart_unit still refuses a pending unit job.
        if not rollback and result.reason in ("blocked", "halt"):
            return rotation.Health("unhealthy", observed=result.observed)
        return result

    result = rotation.rotate(
        server.store, fd, action=action, name=main.NAME, actor=actor, source="ui",
        restart=True, validate=lambda: server.check_config(env), run_restart=restart,
        check_guard=guard, make_candidate=candidate, progress=progress, event_id=key,
        replace_previous=True)
    if result.stored:
        activate(server, key)
    return result


def recover(server, fd, job):
    """Called under the same store writer after ruling out a committed audit line."""
    key = job["id"]
    code = "interrupted_no_change"
    if job["may_have_changed"]:
        record = json.loads(_journal(server).read_bytes())
        if record["key"] != key:
            raise OSError("wrong main project journal")

        def revision(value):
            return None if value is None else secrets_store._Revision(value[0].encode(), value[1])

        server.jobs.progress(key, "restoring")
        server.store.restore(main.NAME, secrets_store.Snapshot(revision(record["current"]), revision(record["previous"])))
        old = main.load(server.store.paths.dir)
        health = _restart(server, old["revision"] if old else None,
                          phase=lambda step: server.jobs.progress(key, "rollback_" + step))
        code = "restart_failed_rolled_back" if health.pid else "rollback_restart_failed"
    server.store.audit(fd, action=job["action"], name=main.NAME, actor=job["actor"], source="ui",
                       restart_result=code, outcome=code, event_id=key)
    server.jobs.finish(key, rotation.Outcome(code))
