"""Trusted Listener boundary for the attachment editor. No ambient credentials or fallback."""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import signal
import selectors
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace

from . import editor_receipts as e
from .scenario_plans import _ref, latest_plan


def checked(value):
    e.need(type(value) is dict and value.get("ok") is True)
    return value


def stage(result, images, documents):
    """Take ownership before temporary files are removed. Persist no path or bytes."""
    seen = {asset.source for asset, _ in result.staged}
    for group, is_image in ((images, True), (documents, False)):
        for message, path in group:
            source = ("telegram", str(message.chat_id), message.message_id)
            e.need(source not in seen)
            seen.add(source)
            data = path.read_bytes()
            asset = e.Asset(source, path.suffix[1:], len(data), e.sha(data))
            e.verify_bytes(asset, data)
            tag = "{{file:%d}}" % len(result.staged)
            result.staged.append((asset, data))
            if is_image:
                result.images.append(("Ảnh %s" % (len(result.images) + 1), tag))
            else:
                result.documents.append((message.document_name, tag))


def staged(media):
    return bool(getattr(media, "staged", None))


class Process:
    """A process per ticket. Only the trusted supervisor supplies argv and environment."""

    def __init__(self, argv, *, env, timeout=120):
        e.need(type(argv) in (list, tuple) and argv and os.path.isabs(argv[0]))
        self.end = time.monotonic() + timeout
        self.child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, bufsize=0, env=env, shell=False,
                                     start_new_session=True)

    def call(self, op, **packet):
        child = self.child
        src = memoryview((e.compact(dict(packet, op=op)) + "\n").encode())
        output = bytearray()
        with selectors.DefaultSelector() as ready:
            ready.register(child.stdin, selectors.EVENT_WRITE)
            while src:
                e.need(time.monotonic() < self.end)
                e.need(ready.select(max(0, self.end - time.monotonic())))
                e.need(time.monotonic() < self.end)
                n = os.write(child.stdin.fileno(), src[:4096])
                e.need(n)
                src = src[n:]
            ready.unregister(child.stdin)
            ready.register(child.stdout, selectors.EVENT_READ)
            while not output.endswith(b"\n"):
                e.need(ready.select(max(0, self.end - time.monotonic())))
                chunk = os.read(child.stdout.fileno(), 65536)
                e.need(chunk and len(output) < 2**20)
                output.extend(chunk)
        e.need(output.count(b"\n") == 1)
        return checked(json.loads(output))

    def close(self):
        try:
            self.call("close")
            self.child.wait(timeout=8)
        except Exception:
            try:
                if self.child.poll() is None:
                    os.killpg(self.child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.child.wait(timeout=8)
        finally:
            self.child.stdin.close()
            self.child.stdout.close()
        try:
            os.killpg(self.child.pid, 0)
        except ProcessLookupError:
            return self.child.poll() is not None
        return False


@dataclass(frozen=True)
class Result:
    issue: int
    comment: int | None
    url: str
    body: str
    links: tuple


def _result(p, draft, s):
    e.need(s["phase"] == "done" and s["media"] == ("verified" if s["order"] else "none"))
    body = e.render(p, draft, s["files"])
    e.need(e.sha(body) == s["body"])
    link = s["permalink"]
    match = re.fullmatch("https://github.com/" + re.escape(p.repo) +
                         r"/issues/([1-9][0-9]*)(?:#issuecomment-([1-9][0-9]*))?", link)
    e.need(match)
    number, cid = match.groups()
    e.need((p.issue is None and not cid) or
           (p.issue == int(number) and bool(cid) == (p.kind != "refresh")))
    return Result(int(number), int(cid) if cid else None, link, body, tuple(f["url"] for f in s["files"]))


@contextmanager
def _outside(pipeline):
    # Release only this thread's ownership. Per-turn image caches are thread-local.
    lock = getattr(pipeline, "_lock", None)
    held = lock and lock._is_owned()
    if held:
        lock.release()
    try:
        yield
    finally:
        if held:
            lock.acquire()


def _table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def _binding(db, topic, lead):
    if lead:
        return _ref("append", *lead)
    if topic and _table(db, "rules_scenario_plans"):
        plan = latest_plan(db, topic)
        if plan:
            return _ref("chain", topic, plan["revision"], plan["binding_digest"])
    return None


def history_for(db, topic, revision, digest):
    """Bounded projection. Join only by exact plan or the proven APPEND receipt."""
    if not _table(db, "editor_routes"):
        return []
    row = db.execute("""SELECT event_ref,proof,payload FROM rules_scenario_plans
                      WHERE topic_id=? AND revision=?""", (topic, revision)).fetchone()
    e.need(row and json.loads(row["payload"])["binding_digest"] == digest)
    binding = _ref("chain", topic, revision, digest)
    proof = json.loads(row["proof"]) if row["proof"] else None
    event = row["event_ref"] if proof else binding
    entries = []
    for job in db.execute("""SELECT j.* FROM editor_routes r JOIN editor_jobs j USING(intent)
            WHERE r.binding IN (?,?) ORDER BY j.seq DESC LIMIT 9""", (event, binding)):
        e.need(job["seal"] == e.Ledger._seal(job))
        s = json.loads(job["data"])
        e.need(s["binding"] in (binding, event))
        verified = s["phase"] == "done"
        issue = comment_id = None
        if verified:
            permalink = s["permalink"]
            link = db.execute("SELECT intent,request FROM editor_links WHERE url=?", (permalink,)).fetchone()
            if s["target"]["kind"] != "refresh":
                e.need(link and tuple(link) == (job["intent"], s["post_request"]))
            url, _, cid = permalink.partition("#issuecomment-")
            issue, comment_id = int(url.rsplit("/", 1)[-1]), int(cid) if cid else None
            if not proof and s["route"] in ("issue", "feedback"):
                # The editor may have proved the post while QA could not verify the media.
                # Show the proved target in this projection only. Preserve the unresolved
                # source decision, never complete a write or infer a URL from the source.
                pending_media = s["media"] == "unverified" and s["target"]["kind"] == "issue"
                e.need(not cid and url == f"https://github.com/{s['target']['repo']}/issues/{issue}")
                source = db.execute("""SELECT m.chat_id,m.message_id FROM messages m JOIN rules_sources r
                     USING(chat_id,message_id) WHERE r.topic_id=? AND m.github_called_at IS NOT NULL
                     AND ((m.decision='issue' AND m.issue_number=? AND m.issue_url=? COLLATE NOCASE)
                       OR (? AND m.decision='error' AND m.issue_number IS NULL AND m.issue_url IS NULL))
                     LIMIT 2""", (topic, issue, url, pending_media)).fetchall()
                e.need(any(e.sha(e.compact([s["target"]["repo_id"],f"<!-- tg:{c}:{m} -->"])) == job["marker"]
                           for c,m in source))
            if proof and s["binding"] == event:
                e.need(s["target"]["issue"] == issue and comment_id is not None)
                record = db.execute("""SELECT * FROM rules_comments
                    WHERE chat_id=? AND message_id=?""", proof[:2]).fetchone()
                e.need(record and record["issue_number"] == issue and record["status"] == "done" and record["result"] == comment_id
                       and record["repo"] == s["target"]["repo"])
        files = [dict(origin=f["source"][0], state=f["state"], reason=f["reason"]) for f in s["files"]]
        entries.append(dict(rehearsal=s["rehearsal"], kind=s["route"], phase=s["phase"], media=s["media"], verified=verified,
                            issue=issue, comment=comment_id, files=files))
        if s["rehearsal"] and "checkpoint" in s:
            entries[-1]["trial"] = (s["checkpoint"], s.get("runtime_observation"))
    return entries


class EditorHost:
    """Explicit per-installation grant. The queue and its receipts belong to this Store."""

    def __init__(self, store, *, repo, repo_id, actor, factory, approved, max_files=12,
                 max_bytes=24*1024**2, ttl=300, clock=time.time, rehearsal=False):
        self.rehearsal = rehearsal is True
        self.repo, self.repo_id, self.actor = repo, repo_id, actor
        self.store, self.factory, self.approved = store, factory, approved
        self.ledger, self.ttl = e.Ledger(store, clock), ttl
        self.limits = max_files, max_bytes
        with store.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS editor_routes(
                intent TEXT PRIMARY KEY REFERENCES editor_jobs(intent), binding TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS editor_by_binding ON editor_routes(binding)")

    def _policy(self, pipeline, p, check):
        e.need(pipeline.store is self.store and pipeline.config.gh_repo == p.repo
               and pipeline.config.mode == "live" and self.approved(p) is True)
        with _outside(pipeline):
            e.need(pipeline.github.authenticated_comment_author() == p.actor)
            e.need(pipeline.github.private_creation_destination_verified() is True)
        if check:
            e.need(check() is True)

    def _plan(self, pipeline, draft, pairs, *, key, topic, lead, route, issue, marker, labels, check, runtime, text_allowed, expires=None):
        intent = e.sha(e.compact([self.repo_id, key]))
        with self.store.read_snapshot() as db:
            old = db.execute("SELECT deadline FROM editor_jobs WHERE intent=?", (intent,)).fetchone()
            binding = _binding(db, topic, lead)
        deadline = old[0] if old else int(self.ledger.clock()) + self.ttl
        if expires is not None:
            e.need(not old or deadline <= expires)
            deadline = min(deadline, expires)
        kind = "issue" if issue is None else route
        p = e.Intent(intent, self.repo, self.repo_id, self.actor, "private", kind, issue, marker,
                     labels, tuple(a for a, _ in pairs), deadline, *self.limits, e.fingerprint(draft),
                     telegram_allowed=True, text_allowed=text_allowed,
                     evidence_limit=pipeline.config.code_repro.evidence_max_bytes)
        e.validate(p)
        for a, data in pairs:
            e.verify_bytes(a, data)
        self._policy(pipeline, p, check)
        self.ledger.plan(p, draft)
        with self.ledger._edit(p) as (db, _, s):
            if "route" in s:
                e.need(s["binding"] == binding and s["route"] == route and s["rehearsal"] == self.rehearsal)
                if runtime:
                    e.need((s.get("checkpoint"),s.get("runtime_observation")) == runtime)
            else:
                db.execute("INSERT INTO editor_routes VALUES(?,?)", (intent, binding))
                s.update(route=route, binding=binding, rehearsal=self.rehearsal)
                if runtime:
                    s.update(checkpoint=runtime[0],runtime_observation=runtime[1])
        return p

    def _claim(self, p):
        return self.ledger.claim(p)

    def _release(self, p, lease, confirmed):
        self.ledger.stopped(p, lease.epoch, confirmed=confirmed)

    def _reconcile(self, pipeline, p, observe):
        self.ledger.reconcile(p, observe=observe)

    def reconcile(self, pipeline, p, *, number, draft=None):
        """Supervisor-provided candidate. A fresh QA page can only observe, never submit."""
        e.need(p.repo == self.repo and p.repo_id == self.repo_id and p.actor == self.actor)
        e.need(e.positive(number) and p.issue in (None, number))
        if p.kind == "refresh":
            e.need(type(draft) is e.Draft and e.fingerprint(draft) == p.content_hash)
        prior = draft.historical if p.kind == "refresh" else ()
        self._policy(pipeline, p, None)
        def observe(request, preopened=None):
            with _outside(pipeline):
                qa = preopened if preopened is not None else self.factory(p)
                try:
                    v = checked(qa.call("observe", request=request, repo=p.repo, repo_id=p.repo_id,
                        actor=p.actor, visibility=p.visibility, kind=p.kind, issue=p.issue,
                        labels=p.labels, marker=p.marker, number=number, rehearsal=self.rehearsal))
                    e.need(v["issue"] == number)
                    return e.Readback(v["request"], secrets.token_hex(16), v["repo"], v["repo_id"],
                        v["visibility"], v["actor"], p.kind, v["issue"], v["comment"], v["matches"],
                        v["title"], v["body"], tuple(tuple(m) for m in v["media"] if m[0] not in prior))
                finally:
                    if preopened is None:
                        e.need(qa.close() is True)
        s = self.ledger.status(p)
        e.need(s["action"] and s["action"]["file"] is None and s["rehearsal"] == self.rehearsal)
        self._reconcile(pipeline, p, observe)
        return self.ledger.status(p)

    def send(self, pipeline, draft, pairs, *, key, topic, marker, labels=(), route="issue",
             issue=None, lead=None, check=None, before=None, runtime=None, text_allowed=False):
        # A last-second read cannot guarantee a conditional edit on GitHub.
        # Exercise the editor on our offline simulator only, before selecting files.
        expires = None
        e.need(route != "refresh" or self.rehearsal)
        if any(a.source[0] == "runtime" for a,_ in pairs):
            e.need(runtime and check and before and not text_allowed)
            if not self.rehearsal:
                from .editor_live import LiveEditor
                from .bug_live import LiveEvidence
                e.need(type(self) is LiveEditor and type(runtime) is LiveEvidence and runtime.host is self.host
                       and runtime.pairs == pairs and runtime.current())
                expires = min(runtime.deadline, self.host.grant["end"])
                runtime = (runtime.checkpoint, runtime.verdict)
            e.need(all(a.required for a,_ in pairs if a.source[0] == "runtime"))
        from .thinking import CURRENT
        turn = CURRENT.get()
        p = self._plan(pipeline, draft, pairs, key=key, topic=topic, lead=lead,
                       route=route, issue=issue, marker=marker, labels=labels, check=check, runtime=runtime,
                       text_allowed=text_allowed, expires=expires)
        ledger = self.ledger
        s = ledger.status(p)
        if s["phase"] == "done":
            return _result(p, draft, s)
        lease = self._claim(p)
        session = None
        proof = None
        writer = secrets.token_hex(16)

        def call(op, **kwargs):
            with _outside(pipeline):
                if op in ("attach", "press"):
                    e.need(ledger.clock() < p.deadline)
                return checked(session.call(op, **kwargs))

        def policy():
            e.need(not turn or not turn.is_set())
            e.need(ledger.clock() < p.deadline)
            self._policy(pipeline, p, check)
            with self.store.read_snapshot() as db:
                e.need(_binding(db, topic, lead) == s["binding"])
            e.need(ledger.clock() < p.deadline and (not turn or not turn.is_set()))

        def inspect():
            nonlocal guard
            policy()
            v = call("inspect")
            guard = e.Guard(e.fingerprint(p), v["repo"], v["repo_id"], v["actor"], p.actor,
                            v["visibility"], p.kind, v["issue"], v["opened"], tuple(v["labels"]),
                            True, writer, e.sha(e.compact([v["title"], v["body"]])))
            return guard

        def choose(request, data):
            policy()
            result = call("attach", request=request, ext=asset.ext,
                          data=base64.b64encode(data).decode("ascii"))
            return e.Upload(result["request"], guard, result["url"], result["digest"], result["size"], True)

        def press(request):
            policy()
            call("press", request=request)

        guard = None
        try:
            policy()
            ledger.preflight(p, lease, hourly=pipeline.config.attachments.max_per_hour)
            s = ledger.status(p)
            with _outside(pipeline):
                session = self.factory(p)
            call("open", repo=p.repo, repo_id=p.repo_id, actor=p.actor, visibility=p.visibility,
                 kind=p.kind, issue=issue, labels=labels, marker=p.marker,
                 expected=draft.expected, historical=draft.historical, expectedTitle=draft.title,
                 rehearsal=self.rehearsal, deadline=p.deadline, restored=[[item["url"], item["sha"], item["size"]]
                    for item in s["files"] if item["state"] == "verified"])
            for i, (asset, data) in enumerate(pairs):
                if s["files"][i]["state"] in ("verified", "skipped"):
                    continue
                ledger.attach(p, lease, i, data, inspect=inspect, choose=choose,
                              hourly=pipeline.config.attachments.max_per_hour)
            files = ledger.status(p)["files"]
            body = e.render(p, draft, files)
            call("fill", title=draft.title, body=body)
            policy()
            if before:
                e.need(before(body, tuple(f["url"] for f in files)) is True)
            ledger.submit(p, lease, draft, inspect=inspect, press=press)
            request = ledger.status(p)["post_request"]
            v = call("readback", request=request)
            proof = e.Readback(v["request"], secrets.token_hex(16), v["repo"], v["repo_id"],
                v["visibility"], v["actor"], p.kind, v["issue"], v["comment"], v["matches"],
                v["title"], v["body"], tuple(tuple(m) for m in v["media"] if m[0] not in draft.historical))
        except Exception:
            raise e.Hold() from None
        finally:
            with _outside(pipeline):
                confirmed = session is None or session.close() is True
                self._release(p, lease, confirmed)
        ledger.reconcile(p, observe=lambda _: proof)
        return _result(p, draft, ledger.status(p))


def replace_links(media, links):
    mapping = {"{{file:%d}}" % i: link for i, link in enumerate(links)}
    for group in (media.images, media.documents):
        group[:] = [(name, mapping.get(url, url)) for name, url in group if mapping.get(url, url)]
    media.staged.clear()


def create(pipeline, media, issue, topic, *, route="issue", key=None, before=None, check=None):
    if not staged(media):
        # Nothing staged: any "{{file:" here is user text, not an unreplaced placeholder.
        number, url = pipeline.github.create_issue(issue)
        return number, url, issue
    marker = issue.body.partition("\n")[0]
    draft = e.Draft(issue.title, issue.body)
    def reserve(body, links):
        return before is None or before(replace(issue, body=body), links)
    result = pipeline.editor.send(pipeline, draft, media.staged, key=key or marker, topic=topic,
                                  marker=marker, labels=tuple(issue.labels), route=route,
                                  check=check, before=reserve)
    replace_links(media, result.links)
    return result.issue, result.url, replace(issue, body=result.body)


def comment(pipeline, media, number, body, topic, source, *, check=None, before=None):
    if not staged(media):
        return pipeline.github.add_comment(number, body)
    lead = (source.chat_id, source.message_id)
    key = e.sha(e.compact(["append", *lead, number]))
    marker = "<!-- tg-append:" + key + " -->"
    draft = e.Draft("", body + "\n\n" + marker)
    result = pipeline.editor.send(pipeline, draft, media.staged, key=key, topic=topic, lead=lead,
                                  marker=marker, issue=number, route="append", check=check, before=before)
    replace_links(media, result.links)
    return result.comment


def audit_connection(db):
    """Startup verification is read-only, including when called on a raw connection."""
    import sqlite3
    from .rules_pending_store import RulesHalt
    factory = db.row_factory
    try:
        db.row_factory = sqlite3.Row
        if not _table(db, "editor_jobs") and not _table(db, "editor_routes"):
            return
        e.Ledger.audit(db)
        if not _table(db, "editor_routes"):
            return
        for row in db.execute("SELECT * FROM editor_jobs"):
            data = json.loads(row["data"])
            route = db.execute("SELECT binding FROM editor_routes WHERE intent=?", (row["intent"],)).fetchone()
            e.need(bool(route) == ("route" in data))
            if not route:
                continue
            e.need(route[0] == data["binding"])
            for f in data["files"]:
                if f["state"] == "verified":
                    asset = e.Asset(tuple(f["source"]), f["ext"], f["size"], f["sha"])
                    e.need(e.url_ok(f["url"], asset))
        e.need(not db.execute("""SELECT 1 FROM editor_routes r LEFT JOIN editor_jobs j USING(intent)
                                  WHERE j.intent IS NULL LIMIT 1""").fetchone())
    except Exception:
        raise RulesHalt("Editor receipt integrity check failed") from None
    finally:
        db.row_factory = factory


def previous_media(db, root, messages, repo):
    """Never derive a new editor URL from a filename, path, or another case."""
    images, documents = [], []
    if not _table(db, "editor_routes"):
        return images, documents
    keys = {(str(m.chat_id), m.message_id):m for m in messages}
    issue = root["issue_number"]
    e.need(e.positive(issue))
    target = f"https://github.com/{repo}/issues/{issue}"
    for row in db.execute("""SELECT j.* FROM editor_jobs j JOIN editor_routes r USING(intent)
            WHERE j.state='done' AND json_extract(j.data,'$.target.repo')=?
              AND (json_extract(j.data,'$.permalink')=? OR
                   instr(json_extract(j.data,'$.permalink'),?)=1) ORDER BY j.seq""",
            (repo, target, target+"#issuecomment-")):
        e.need(e.Ledger._seal(row) == row["seal"])
        s = json.loads(row["data"])
        if s.get("rehearsal") or s["media"] != "verified":
            continue
        for f in s["files"]:
            source = f["source"]
            if f["state"] == "skipped" or source[0] != "telegram" or tuple(source[1:]) not in keys:
                continue
            m = keys[tuple(source[1:])]
            link = db.execute("SELECT * FROM editor_links WHERE url=? AND intent=? AND request=?",
                              (f["url"],row["intent"],f["request"])).fetchone()
            e.need(link and f["state"] == "verified")
            if m.has_image and f["ext"] in e._IMAGES:
                images.append(("Ảnh", f["url"]))
            if m.has_document and f["ext"] in e.DOCUMENT_EXTENSIONS:
                documents.append((m.document_name, f["url"]))
    return images, documents


@dataclass(frozen=True)
class FollowupBinding:
    repo: str
    sources: tuple
    root: tuple


def bind_followup(repo, root, media):
    return FollowupBinding(repo, tuple(a.source for a, _ in media.staged),
                           tuple(root[k] for k in ("source_message_id","case_key","group_key","issue_number")))


def check_followup(db, job, op, binding, status):
    """Revalidate the same operation, root and source ownership at each side-effect boundary."""
    payload = json.loads(op["payload"])
    row = db.execute("""SELECT j.chat_id,j.message_id,j.root_key,r.chat_id,
           r.source_message_id,r.case_key,r.group_key,r.issue_number,o.kind,o.payload,o.status
        FROM followup_jobs j JOIN followup_roots r USING(root_key)
        JOIN followup_operations o ON o.job_id=j.id
        WHERE j.id=? AND j.status='planned' AND o.ordinal=?""", (job["id"],op["ordinal"])).fetchone()
    chat = job["chat_id"]
    e.need(row and tuple(row) == (chat,job["message_id"],job["root_key"],chat,*binding.root,
                                  op["kind"],op["payload"],status))
    related = op["kind"] == "related_create"
    target = payload["parent_number" if related else "number"]
    e.need(e.positive(target) and target == binding.root[-1])
    ids = set()
    for kind, origin, mid in binding.sources:
        e.need(kind == "telegram" and origin == str(chat))
        ids.add(mid)
        member = db.execute("SELECT job_id FROM followup_job_sources WHERE chat_id=? AND message_id=?",
                            (chat,mid)).fetchone()
        # Single-message jobs use the anchor directly, without a membership row.
        if member is None:
            e.need(mid == job["message_id"] and not db.execute(
                "SELECT 1 FROM followup_job_sources WHERE job_id=?", (job["id"],)).fetchone())
        else:
            e.need(member[0] == job["id"])
    if related:
        episode = f"episode:{chat}:{job['message_id']}"
        e.need(not db.execute("SELECT 1 FROM followup_roots WHERE root_key=?", (episode,)).fetchone())
        e.need(not db.execute("""SELECT 1 FROM followup_episodes
            WHERE job_id=? OR root_key=? OR (chat_id=? AND anchor_message_id=?)""",
            (job["id"],episode,chat,min(payload["source_ids"]))).fetchone())
        e.need(ids <= set(payload["source_ids"]) and len(payload["source_ids"]) == len(set(payload["source_ids"])))
        ids.update(payload["source_ids"])
    for mid in ids:
        e.need(not db.execute("SELECT 1 FROM followup_episode_sources WHERE chat_id=? AND message_id=?",
                              (chat,mid)).fetchone())
    for mid in ids | {binding.root[0]}:
        e.need(db.execute("""SELECT 1 FROM messages WHERE chat_id=? AND message_id=?
            AND issue_number=? AND issue_url=? COLLATE NOCASE""",
            (chat,mid,target,f"https://github.com/{binding.repo}/issues/{target}")).fetchone())


def commit_followup_media(store, job, op, number, sources):
    """Join the exact QA receipt to this operation inside the existing finish transaction."""
    db = store.connection
    e.need(db.in_transaction and sources and op["kind"] in ("comment", "related_create"))
    payload = json.loads(op["payload"])
    related = op["kind"] == "related_create"
    root_key = f"episode:{job['chat_id']}:{job['message_id']}" if related else job["root_key"]
    root = db.execute("SELECT * FROM followup_roots WHERE root_key=?", (root_key,)).fetchone()
    target = number if related else payload["number"]
    e.need(root and root["chat_id"] == job["chat_id"] and root["issue_number"] == target)
    repo = sources.repo
    if related:
        ids = payload["source_ids"]
        ep = db.execute("""SELECT parent_root_key,chat_id,anchor_message_id,issue_number,repo,source_ids
                           FROM followup_episodes WHERE job_id=? AND root_key=?""", (job["id"],root_key)).fetchone()
        e.need(op.get("readback_verified") is True and ep and tuple(ep[:5]) ==
               (job["root_key"],job["chat_id"],min(ids),number,repo) and json.loads(ep[5]) == ids)
        mapped = db.execute("""SELECT s.chat_id,s.message_id,m.issue_number,m.issue_url
            FROM followup_episode_sources s LEFT JOIN messages m USING(chat_id,message_id)
            WHERE s.root_key=?""", (root_key,)).fetchall()
        e.need({tuple(row) for row in mapped} == {(job["chat_id"],mid,number,
                f"https://github.com/{repo}/issues/{number}") for mid in ids})
    url = f"https://github.com/{repo}/issues/{target}"
    if not related:
        url += f"#issuecomment-{number}"
    e.Ledger.audit(db)
    row = db.execute("""SELECT j.data FROM editor_links l JOIN editor_jobs j USING(intent)
                        WHERE l.url=? AND j.state='done'""", (url,)).fetchone()
    e.need(row)
    receipt = json.loads(row[0])
    e.need(receipt["permalink"] == url and receipt["body"] == e.sha(payload["body"])
           and receipt["target"]["repo"] == repo and receipt["rehearsal"] is False
           and receipt["route"] == ("n9" if related else "append") and receipt["media"] == "verified")
    messages = {(str(m.chat_id), m.message_id):m for m in store.followup_job_messages(job)}
    state = json.loads(root["context_state"])
    evidence = state.setdefault("media_evidence", {})
    e.need(tuple(tuple(f["source"]) for f in receipt["files"]) == sources.sources)
    for f in receipt["files"]:
        kind, chat, mid = f["source"]
        e.need(kind == "telegram" and chat == str(job["chat_id"]) and (chat, mid) in messages)
        e.need(not related or mid in payload["source_ids"])
        e.need(f["state"] == "verified" and payload["body"].count(f["url"]) == 1)
        m = messages[chat, mid]
        image = f["ext"] in e._IMAGES
        e.need(m.has_image if image else m.has_document and f["ext"] in e.DOCUMENT_EXTENSIONS)
        item = dict(images=[], documents=[], available=True)
        item["images" if image else "documents"].append(["Ảnh" if image else m.document_name, f["url"]])
        old = evidence.get(str(mid))
        e.need(not old or not old.get("available") or old == item)
        evidence[str(mid)] = item
    db.execute("UPDATE followup_roots SET context_state=? WHERE root_key=?",
               (json.dumps(state, ensure_ascii=False), root_key))


def combine(media, found):
    offset = len(media.staged)
    def reindex(group):
        return [(name, "{{file:%d}}" % (offset + int(url[7:-2]))) for name, url in group]
    images, docs = reindex(found.images), reindex(found.documents)
    media.staged.extend(found.staged)
    media.images.extend(images)
    media.documents.extend(docs)
    return images, docs


def followup_send(pipeline, job, root, reply, op, payload, media, binding):
    """Reserve the original operation only with the exact final body. Never retry via REST."""
    from .issue_format import Issue
    store = pipeline.store
    kind = op["kind"]
    e.need(kind in ("related_create", "comment", "refresh"))
    topic = root["group_key"] or root["case_key"]

    reserved = False

    def check():
        e.need(pipeline.config.gh_repo == binding.repo)
        if kind == "related_create":
            number = payload["parent_number"]
            current = pipeline.github.lifecycle_snapshot(number)
            e.need(current["number"] == number and current["repo"] == pipeline.config.gh_repo
                    and current["state"] == "closed" and current["observed_at"] is not None
                    and bool(current.get("updated_at"))
                    and current["updated_at"] == payload["lifecycle_state"]["updated_at"])
        if kind == "refresh":
            store.managed_refresh_evidence(job, payload, pipeline.config.gh_repo)
        with store.read_snapshot() as db:
            check_followup(db, job, op, binding, "reserved" if reserved else "planned")
        return True

    def reserve(body, links):
        nonlocal reserved
        update = json.loads(json.dumps(payload))
        update["body"] = body
        snapshot = update.get("new_snapshot")
        if snapshot:
            snapshot["body_sha"] = e.sha(body)
            for k in ("images", "documents"):
                for entry in snapshot[k]:
                    if entry[1].startswith("{{file:"):
                        entry[1] = links[int(entry[1][7:-2])]
        if kind == "refresh":
            store.managed_refresh_evidence(job, update, pipeline.config.gh_repo, check_candidate=True)
        # CAS payload and reserve in a single transaction. Never store an unsent final
        # body as a planned operation that could fall through to the REST path.
        with store.transaction() as db:
            check_followup(db, job, op, binding, "planned")
            if kind == "related_create":
                e.need(store.count_recent_issues() < pipeline.config.max_issues_per_hour)
            final = json.dumps(update, ensure_ascii=False)
            changed = db.execute("""UPDATE followup_operations SET status='reserved',reserved_at=?,payload=?
                WHERE job_id=? AND ordinal=? AND status='planned' AND payload=?""",
                (store.clock().isoformat(), final, job["id"], op["ordinal"], op["payload"]))
            e.need(changed.rowcount == 1)
            op["payload"] = final
        reserved = True
        return True

    if kind == "related_create":
        issue = Issue(payload["title"], payload["body"], tuple(payload["labels"]))
        number, _, final = create(pipeline, media, issue, topic, route="n9", check=check,
                                  before=lambda i, urls: reserve(i.body, urls))
        e.need(pipeline.github.verify_created_issue(number, final) == number)
        return number
    if kind == "comment":
        return comment(pipeline, media, payload["number"], payload["body"], topic, reply,
                       check=check, before=reserve)
    return refresh(pipeline, job, topic, payload, media, check, reserve)


def refresh(pipeline, job, topic, payload, media, check, reserve):
    """Only a guarded single body edit. Title or label changes need operator review."""
    _, snapshot, _ = pipeline.store.managed_refresh_evidence(job, payload, pipeline.config.gh_repo)
    number = payload["number"]
    e.need(payload["title"] == snapshot["title"] and
           set(payload["labels"]) == set(snapshot["owned_labels"]))
    key = e.sha(e.compact(["refresh", job["id"], number, payload["expected_sha"]]))
    marker = "<!-- tg-refresh:" + key + " -->"
    anchor, sep, rest = payload["body"].partition("\n")
    e.need(sep and anchor == payload["marker"])
    body = "\n".join((anchor, marker, rest))
    historical = tuple(re.findall(r"https://github\.com/user-attachments/[A-Za-z0-9_./-]+", body))
    draft = e.Draft(payload["title"], body, expected=payload["expected_sha"], historical=historical)
    result = pipeline.editor.send(pipeline, draft, media.staged, key=key, topic=topic,
        marker=marker, labels=tuple(payload["labels"]), route="refresh",
        issue=number, check=check, before=reserve)
    return result.issue
