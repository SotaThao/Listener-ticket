"""Opt-in T4.A ledger. Only a trusted host may supply grants and sandbox receipts.

No HTTP, cookies, release operations or Pipeline lock here. Store.transaction
covers the CAS only. The T4.B adapter owns supervision, renderer and live policy.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
import hashlib
import json
import re
import secrets
import sqlite3
import time

from .attachments import DOCUMENT_EXTENSIONS, creation_source_evidence_allowed
from .evidence_format import EVIDENCE_MAX_BYTES


class Hold(ValueError):
    def __init__(self):
        super().__init__("Editor proof unavailable")


def need(ok):
    if not ok:
        raise Hold()


def compact(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(data: bytes | str) -> str:
    return hashlib.sha256(data.encode("utf-8") if type(data) is str else data).hexdigest()


def positive(value):
    return type(value) is int and 0 < value < 2**53


@dataclass(frozen=True, repr=False)
class Asset:
    source: tuple
    ext: str
    size: int
    digest: str
    required: bool = True


@dataclass(frozen=True, repr=False)
class Intent:
    intent: str
    repo: str
    repo_id: int
    actor: str
    visibility: str
    kind: str
    issue: int | None
    marker: str
    labels: tuple[str, ...]
    assets: tuple[Asset, ...]
    deadline: int
    max_files: int
    max_bytes: int
    content_hash: str
    public_runtime: bool = False
    telegram_allowed: bool = False
    text_allowed: bool = False
    evidence_limit: int = EVIDENCE_MAX_BYTES


@dataclass(frozen=True, repr=False)
class Guard:
    intent_hash: str
    repo: str
    repo_id: int
    actor: str
    reader: str
    visibility: str
    kind: str
    issue: int | None
    opened: bool
    labels: tuple[str, ...]
    approved: bool
    session: str
    editor_hash: str | None = None


_IMAGES = frozenset(("png", "jpg", "webp"))
_ID = r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,255}"
_LOGIN = r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*"


def _matches(pattern, value):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def _safe(value):
    return type(value) is str and bool(value.strip()) and value.isprintable()


def validate(intent):
    need(type(intent) is Intent and _matches(_ID, intent.intent))
    need(_matches(_LOGIN + r"/[A-Za-z0-9_.-]+", intent.repo))
    need(intent.repo.split("/")[1] not in (".", ".."))
    need(_matches(_LOGIN + r"(?:\[bot\])?", intent.actor))
    need(intent.visibility in ("private", "public") and type(intent.visibility) is str)
    need(type(intent.kind) is str and intent.kind in ("issue", "append", "feedback", "n9", "evidence", "refresh"))
    need(intent.kind != "evidence" or intent.visibility == "private")
    need(all(positive(v) for v in (intent.repo_id, intent.deadline, intent.evidence_limit)))
    need(intent.evidence_limit <= min(16384, EVIDENCE_MAX_BYTES))
    need(all(type(v) is int and 0 <= v < 2**53 for v in (intent.max_files, intent.max_bytes)))
    need(all(type(v) is bool for v in (intent.public_runtime, intent.telegram_allowed, intent.text_allowed)))
    need(_matches(r"[a-f0-9]{64}", intent.content_hash))
    need(_matches(r"<!-- *[A-Za-z0-9_][A-Za-z0-9_.:/= -]{0,255}-->", intent.marker))
    need("--" not in intent.marker[4:-3] and not intent.marker[4:-3].endswith("-"))
    need(type(intent.labels) is tuple and all(_safe(label) for label in intent.labels))
    need(len({label.casefold() for label in intent.labels}) == len(intent.labels))
    if intent.kind == "issue":
        need(intent.issue is None and bool(intent.labels))
    else:
        need(positive(intent.issue) and bool(intent.labels) == (intent.kind == "refresh"))
    need(type(intent.assets) is tuple and (intent.assets or intent.text_allowed))
    seen = set()
    runtime = set()
    for asset in intent.assets:
        need(type(asset) is Asset and type(asset.required) is bool)
        need(positive(asset.size) and _matches(r"[0-9a-f]{64}", asset.digest))
        need(_matches(r"[a-z0-9]+", asset.ext))
        source = asset.source
        need(type(source) is tuple and bool(source) and type(source[0]) is str)
        if source[0] == "runtime":
            need(len(source) == 5 and asset.ext == "png")
            need(all(_matches(_ID, source[i]) for i in (1, 2, 4)))
            need(type(source[3]) is int and source[3] >= 0)
            runtime.add(source[1:3])
        else:
            need(source[0] == "telegram" and len(source) == 3)
            need(_matches(r"-?[1-9][0-9]*", source[1]) and positive(source[2]))
            need(asset.ext in _IMAGES or asset.ext in DOCUMENT_EXTENSIONS)
        need(source not in seen)
        seen.add(source)
    need(len(runtime) <= 1)


def fingerprint(intent):
    fields = asdict(intent)
    if type(intent) is Draft and not intent.expected and not intent.historical:
        fields.pop("expected")
        fields.pop("historical")
    return sha(compact(fields))


def _check_guard(intent, guard):
    need(type(guard) is Guard and guard.approved is True)
    need(guard.intent_hash == fingerprint(intent))
    need(guard.repo == intent.repo and positive(guard.repo_id) and guard.repo_id == intent.repo_id)
    need(guard.actor == guard.reader == intent.actor and guard.visibility == intent.visibility)
    need(guard.kind == intent.kind and type(guard.issue) is type(intent.issue) and guard.issue == intent.issue)
    need(type(guard.opened) is bool and (intent.issue is None or guard.opened))
    need(type(guard.labels) is tuple and guard.labels == intent.labels)
    need(_matches(_ID, guard.session))


def authorize(intent, guard, now):
    _check_guard(intent, guard)
    need(type(now) in (int, float) and 0 <= now < intent.deadline)


def media_allowed(intent, asset):
    if asset.source[0] == "runtime":
        return intent.visibility == "private" or intent.public_runtime
    if intent.kind == "issue":
        return (intent.telegram_allowed and creation_source_evidence_allowed(intent.repo)
                and intent.repo_id == 1411467012)
    return intent.telegram_allowed


def verify_bytes(asset, data: bytes):
    need(type(data) is bytes and len(data) == asset.size and sha(data) == asset.digest)
    if asset.ext == "png":
        need(data.startswith(b"\x89PNG\r\n\x1a\n"))
    elif asset.ext == "jpg":
        need(data.startswith(b"\xff\xd8\xff"))
    elif asset.ext == "webp":
        need(data.startswith(b"RIFF") and data[8:12] == b"WEBP")
    else:
        need(asset.source[0] == "telegram" and asset.ext in DOCUMENT_EXTENSIONS)


def url_ok(url, asset):
    prefix = r"https://github\.com/user-attachments/"
    if asset.ext in _IMAGES:
        return _matches(prefix + r"assets/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", url)
    return asset.ext in DOCUMENT_EXTENSIONS and _matches(
        prefix + r"files/[1-9][0-9]*/[A-Za-z0-9][A-Za-z0-9_-]*\." + re.escape(asset.ext), url)


def runtime_files(store, key, *, read):
    """Read a T3.C pair without granting publication or altering the checkpoint.

    The runtime step is the capture ordinal within this single-action trial.
    Keep the source run and the runtime instance distinct. The caller must
    compare this result with the reviewed intent again before selecting bytes.
    """
    from .runtime_handoff import preview

    result = preview(store, key, read=read)
    need(result and not result.publication and result.decision.verdict != "BLOCKED")
    need(result.job_id == key.job_id and result.v1_run_id == key.run_id
         and result.runtime_id == key.runtime_id and result.repo == key.repo)
    need((result.issue_number, result.intent_id) == (key.issue_number, key.intent_id))
    need(tuple(img.name for img in result.images) == ("01-before.png", "02-after.png"))
    pairs = []
    for ordinal, img in enumerate(result.images, 1):
        source = ("runtime", result.job_id, result.runtime_id, ordinal, img.name)
        asset = Asset(source, "png", len(img.data), img.sha256)
        verify_bytes(asset, img.data)
        pairs.append((asset, img.data))
    return result.checkpoint, tuple(pairs)


def _files(intent):
    # Reserve quota for mandatory items before offering optional ones.
    result = [None] * len(intent.assets)
    count = size = 0
    for i, asset in sorted(enumerate(intent.assets), key=lambda pair: not pair[1].required):
        limit = 10 * 1024**2  # T2 editor ceiling, including documents.
        reason = None
        if not media_allowed(intent, asset):
            reason = "policy"
        elif count >= intent.max_files or size + asset.size > intent.max_bytes or asset.size > limit:
            reason = "quota"
        if reason:
            need(not asset.required)
        else:
            count += 1
            size += asset.size
        result[i] = dict(source=asset.source, ext=asset.ext, size=asset.size, sha=asset.digest,
                         state="skipped" if reason else "planned", reason=reason, url=None)
    need(count or intent.text_allowed)
    return result


@dataclass(frozen=True, repr=False)
class Draft:
    """Sanitized upstream content. Only {{file:N}} can introduce an editor URL."""
    title: str
    prefix: str
    evidence: str = ""
    suffix: str = ""
    expected: str = ""
    historical: tuple = ()


def render(intent, draft, files):
    need(type(draft) is Draft and fingerprint(draft) == intent.content_hash)
    need(all(type(getattr(draft,k)) is str for k in ("title","prefix","evidence","suffix","expected")))
    need(type(draft.historical) is tuple)
    if intent.kind == "refresh":
        need(_matches(r"[a-f0-9]{64}", draft.expected))
    else:
        need(not draft.expected and not draft.historical)
    need(_safe(draft.title) if intent.kind in ("issue", "refresh") else draft.title == "")
    need(intent.kind != "evidence" or intent.marker in draft.evidence)
    parts = [draft.prefix, draft.evidence, draft.suffix]
    raw = "".join(parts)
    pending = raw
    for old in draft.historical:
        need(_matches(r"https://github\.com/user-attachments/[A-Za-z0-9_./-]+",old))
        need(pending.count(old) == 1)
        pending = pending.replace(old, "")
    need(raw.count(intent.marker) == 1 and "/user-attachments/" not in pending.lower())
    need(len(raw) <= 65536)
    for i, item in enumerate(files):
        tag = "{{file:" + str(i) + "}}"
        need(sum(part.count(tag) for part in parts) == 1)
        need(item["state"] in ("verified", "skipped"))
        link = item["url"] or "[Tệp đã giữ lại]"
        parts = [part.replace(tag, link) for part in parts]
    body = "".join(parts)
    need("{{file:" not in body and len(body) <= 65536)
    block = body if intent.kind == "evidence" else parts[1]
    need(len(block.encode()) <= intent.evidence_limit)
    return body


@dataclass(frozen=True, repr=False)
class Upload:
    """Trusted sandbox proof, including the bytes read back from the actual URL."""
    request: str
    guard: Guard
    url: str
    digest: str
    size: int
    confirmed: bool


@dataclass(frozen=True, repr=False)
class Readback:
    request: str
    session: str
    repo: str
    repo_id: int
    visibility: str
    actor: str
    kind: str
    issue: int
    comment: int | None
    matches: int
    title: str
    body: str = field(repr=False)
    media: tuple = ()  # (URL, SHA-256, byte count) in attachment order


@dataclass(frozen=True, repr=False)
class Lease:
    epoch: int
    token: str


class Ledger:
    """One active sandbox. Never auto-expire a worker or repeat an uncertain step."""

    def __init__(self, store, clock=time.time):
        self.store, self.clock = store, clock
        with store.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS editor_jobs(
                seq INTEGER PRIMARY KEY AUTOINCREMENT, intent TEXT NOT NULL UNIQUE, plan TEXT NOT NULL,
                target TEXT NOT NULL, marker TEXT NOT NULL UNIQUE, deadline INTEGER NOT NULL,
                state TEXT NOT NULL, slot INTEGER UNIQUE CHECK(slot=1), data TEXT NOT NULL,
                seal TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS editor_links(
                url TEXT PRIMARY KEY NOT NULL, intent TEXT NOT NULL REFERENCES editor_jobs(intent),
                request TEXT NOT NULL UNIQUE)""")

    @staticmethod
    def _target(p):
        return compact([p.repo_id, p.issue if p.issue is not None else p.intent])

    @staticmethod
    def _seal(row):
        return sha(compact({k: row[k] for k in row.keys() if k != "seal"}))

    @classmethod
    def audit(cls, db):
        # Bounded rehearsal ledger. Check the entire allocation domain, not just
        # this target: slot, FIFO and URL uniqueness depend on other intents.
        links = set()
        count = 0
        for row in db.execute("SELECT * FROM editor_jobs ORDER BY seq"):
            count += 1
            need(row["seq"] == count and row["seal"] == cls._seal(row))
            state = json.loads(row["data"])
            need(row["state"] == state["phase"] and bool(row["slot"]) == bool(state["token"]))
            for item in state["files"]:
                if item["url"]:
                    links.add((item["url"], row["intent"], item["request"]))
            if state["permalink"] and state["target"]["kind"] != "refresh":
                links.add((state["permalink"], row["intent"], state["post_request"]))
        last = db.execute("SELECT seq FROM sqlite_sequence WHERE name='editor_jobs'").fetchone()
        need(count == (last[0] if last else 0))
        need(links == {tuple(r) for r in db.execute("SELECT url,intent,request FROM editor_links")})

    @contextmanager
    def _edit(self, p, *, create=False, readonly=False):
        validate(p)
        try:
            with (self.store.read_snapshot() if readonly else self.store.transaction()) as db:
                self.audit(db)
                plan = fingerprint(p)
                cur = db.execute("SELECT * FROM editor_jobs WHERE intent=?", (p.intent,)).fetchone()
                if not cur:
                    need(create and self.clock() < p.deadline)
                    state = dict(epoch=0, revision=0, writers=[], token=None, action=None, phase="planned", files=_files(p),
                                 body=None, title=None, permalink=None, media="pending", session=None)
                    state.update(target=dict(repo=p.repo, repo_id=p.repo_id, issue=p.issue,
                                             kind=p.kind, actor=p.actor, visibility=p.visibility),
                                 content_hash=p.content_hash, deadline=p.deadline)
                    seq = db.execute("""INSERT INTO editor_jobs
                        (intent,plan,target,marker,deadline,state,data,seal)
                        VALUES(?,?,?,?,?,'planned','','')""",
                        (p.intent, plan, self._target(p), sha(compact([p.repo_id, p.marker])), p.deadline)
                    ).lastrowid
                else:
                    need(cur["plan"] == plan and cur["seal"] == self._seal(cur))
                    state = json.loads(cur["data"])
                    seq = cur["seq"]
                yield db, seq, state
                if not readonly:
                    db.execute("UPDATE editor_jobs SET state=?,slot=?,data=? WHERE seq=?",
                               (state["phase"], 1 if state["token"] else None, compact(state), seq))
                    row = db.execute("SELECT * FROM editor_jobs WHERE seq=?", (seq,)).fetchone()
                    db.execute("UPDATE editor_jobs SET seal=? WHERE seq=?", (self._seal(row), seq))
        except sqlite3.IntegrityError:
            raise Hold() from None

    def plan(self, p, draft):
        validate(p)
        render(p, draft, [dict(state="verified", url="[file:%s]" % i)
                          for i in range(len(p.assets))])
        with self._edit(p, create=True):
            pass

    def status(self, p):
        with self._edit(p, readonly=True) as (_, _, s):
            return {k: v for k, v in s.items() if k not in ("token", "session", "monitor")}

    @staticmethod
    def _lease(s, monitor):
        lease = Lease(s["epoch"] + 1, secrets.token_hex(24))
        if monitor is None:
            need("monitor" not in s)
        else:
            need(monitor["epoch"] == lease.epoch and monitor["invocation"] is None)
            s["monitor"] = monitor
        s.update(epoch=lease.epoch, token=sha(lease.token), session=None)
        return lease

    def claim_reader(self, p, monitor):
        """A supervised observation may only look up an existing post request."""
        with self._edit(p) as (_, _, s):
            need(monitor and monitor["reader"] is True)
            need(not s["token"] and s["phase"] in ("ambiguous", "done"))
            need(s["action"] and s["action"]["file"] is None)
            return self._lease(s, monitor)

    def claim(self, p, *, monitor=None):
        with self._edit(p) as (db, seq, s):
            now = self.clock()
            need(not s["token"] and s["phase"] == "planned" and now < p.deadline)
            # An unresolved predecessor blocks only its target, even after restart.
            first = db.execute("""SELECT j.seq FROM editor_jobs j
                WHERE j.state='planned' AND j.deadline>? AND NOT EXISTS
                    (SELECT 1 FROM editor_jobs b
                     WHERE (b.target=j.target OR (
                        json_extract(b.data,'$.target.issue') IS NULL
                        AND json_extract(b.data,'$.target.repo_id')=json_extract(j.data,'$.target.repo_id')
                        AND json_extract(b.data,'$.permalink')=
                            'https://github.com/'||json_extract(j.data,'$.target.repo')||
                            '/issues/'||json_extract(j.data,'$.target.issue') COLLATE NOCASE))
                     AND b.seq<j.seq AND (b.state!='done' OR json_extract(b.data,'$.media')='unverified')
                     AND NOT (b.state='planned' AND b.deadline<=? AND b.slot IS NULL
                       AND json_array_length(b.data,'$.writers')=0))
                ORDER BY j.seq LIMIT 1""", (now, now)).fetchone()
            need(first and first[0] == seq)
            need(monitor is None or monitor["reader"] is False)
            return self._lease(s, monitor)

    @staticmethod
    def _owns(s, lease):
        need(type(lease) is Lease and lease.epoch == s["epoch"] and sha(lease.token) == s["token"])

    def stopped(self, p, epoch, *, confirmed, monitor=None):
        """Supervisor only, after proving that the specific old process has exited."""
        with self._edit(p) as (_, _, s):
            need(confirmed is True and positive(epoch) and epoch == s["epoch"] and s["token"])
            need(monitor == s.get("monitor"))
            if s["phase"] == "reserved":
                self._ambiguous(s)
            s["token"] = None

    @staticmethod
    def _ambiguous(s):
        s["phase"] = "ambiguous"
        if s["action"]["file"] is not None:
            s["files"][s["action"]["file"]]["state"] = "ambiguous"

    def _lost(self, p, lease, action):
        with self._edit(p) as (_, _, s):
            self._owns(s, lease)
            need(s["action"] == action)
            self._ambiguous(s)

    def _remaining(self, db, hourly):
        need(positive(hourly))
        cutoff = self.clock() - 3600
        used = self.store.count_recent_attachments()
        for data, in db.execute("SELECT data FROM editor_jobs"):
            used += sum("reserved_at" in f and f["reserved_at"] >= cutoff
                        for f in json.loads(data)["files"])
        return hourly - used

    def preflight(self, p, lease, *, hourly):
        """Avoid a partial mandatory set. Also check quota again on each reservation."""
        with self._edit(p) as (db, _, s):
            self._owns(s, lease)
            need(s["phase"] == "planned")
            remaining = self._remaining(db, hourly)
            for index in sorted(range(len(p.assets)), key=lambda i: not p.assets[i].required):
                item = s["files"][index]
                if item["state"] != "planned":
                    continue
                if remaining <= 0:
                    need(not p.assets[index].required)
                    item.update(state="skipped", reason="quota")
                else:
                    remaining -= 1
            need(p.text_allowed or any(f["state"] != "skipped" for f in s["files"]))

    def _reserve(self, p, lease, guard, *, index=None, draft=None, hourly=None):
        with self._edit(p) as (db, _, s):
            self._owns(s, lease)
            need(s["phase"] == "planned")
            authorize(p, guard, self.clock())
            session = sha(guard.session)
            need(s["session"] in (None, session))
            req = secrets.token_hex(24)
            action = dict(file=index, request=req, guard=fingerprint(guard), epoch=lease.epoch)
            if index is None:
                body = render(p, draft, s["files"])
                need(guard.editor_hash == sha(compact([draft.title, body])))
                order = sorted((i for i, item in enumerate(s["files"]) if item["url"]),
                               key=lambda i: body.index(s["files"][i]["url"]))
                s.update(body=sha(body), title=sha(draft.title), post_request=req, order=order)
            else:
                item = s["files"][index]
                need(item["state"] == "planned" and media_allowed(p, p.assets[index]))
                if hourly is not None:
                    need(self._remaining(db, hourly) > 0)
                    item.update(reserved_at=self.clock())
                item.update(state="reserved", request=req, epoch=lease.epoch)
            if session not in s["writers"]:
                s["writers"].append(session)
            s.update(phase="reserved", session=session, action=action)
            return action

    @staticmethod
    def _link(db, p, s, receipt):
        a = s["action"]
        item = s["files"][a["file"]]
        asset = p.assets[a["file"]]
        need(type(receipt) is Upload and type(receipt.guard) is Guard)
        need(receipt.request == a["request"] and receipt.confirmed is True)
        _check_guard(p, receipt.guard)  # Original authorization, never a new write.
        need(fingerprint(receipt.guard) == a["guard"] and url_ok(receipt.url, asset))
        need(positive(receipt.size) and receipt.size == asset.size and receipt.digest == asset.digest)
        db.execute("INSERT INTO editor_links VALUES(?,?,?)", (receipt.url, p.intent, receipt.request))
        item.update(state="verified", url=receipt.url, guard=a["guard"])
        s.update(phase="planned", action=None)

    @staticmethod
    def _read(fn, *args):
        try:
            return fn(*args)
        except Exception:
            raise Hold() from None

    def _inspect(self, p, lease, inspect, index=None):
        with self._edit(p, readonly=True) as (_, _, s):
            self._owns(s, lease)
            need(s["phase"] == "planned" and self.clock() < p.deadline)
            if index is not None:
                need(s["files"][index]["state"] == "planned")
        return self._read(inspect)

    def attach(self, p, lease, index, data, *, inspect, choose, hourly=None):
        """No path-based handoff. The chooser receives exactly the bytes checked here."""
        validate(p)
        need(type(index) is int and 0 <= index < len(p.assets))
        verify_bytes(p.assets[index], data)
        action = self._reserve(p, lease, self._inspect(p, lease, inspect, index), index=index, hourly=hourly)
        try:
            receipt = choose(action["request"], data)
            with self._edit(p) as (db, _, s):
                self._owns(s, lease)
                need(s["phase"] == "reserved" and s["action"] == action and self.clock() < p.deadline)
                self._link(db, p, s, receipt)
        except Exception:
            self._lost(p, lease, action)
            raise Hold() from None

    def submit(self, p, lease, draft, *, inspect, press):
        """Press the already checked editor once. Only independent readback can finish."""
        action = self._reserve(p, lease, self._inspect(p, lease, inspect), draft=draft)
        try:
            press(action["request"])
        except Exception:
            raise Hold() from None
        finally:
            self._lost(p, lease, action)

    def reconcile(self, p, *, observe, reader=None):
        """Read only, even after expiry. No lock held while QA reads the editor or post."""
        with self._edit(p, readonly=True) as (_, _, s):
            if reader is not None:
                self._owns(s, reader)
                need(s["monitor"]["reader"] is True)
            else:
                need(not s["token"])
            need(s["phase"] in ("ambiguous", "done"))
            action = s["action"]
            snapshot = sha(compact(s))
        proof = self._read(observe, action["request"])
        with self._edit(p) as (db, _, s):
            need(sha(compact(s)) == snapshot)
            s["revision"] += 1
            if action["file"] is not None:
                self._link(db, p, s, proof)
                return
            self._post(db, p, s, proof)

    @staticmethod
    def _post(db, p, s, proof):
        need(type(proof) is Readback and proof.request == s["post_request"])
        need(_matches(_ID, proof.session) and sha(proof.session) not in s["writers"])
        need(positive(proof.matches) and proof.matches == 1 and proof.actor == p.actor)
        need(proof.repo == p.repo and positive(proof.repo_id) and proof.repo_id == p.repo_id)
        need(proof.visibility == p.visibility and proof.kind == p.kind and positive(proof.issue))
        need(type(proof.body) is str and p.marker in proof.body and sha(proof.body) == s["body"])
        need(type(proof.title) is str and sha(proof.title) == s["title"])
        link = f"https://github.com/{p.repo}/issues/{proof.issue}"
        if p.issue is None or p.kind == "refresh":
            need(proof.comment is None and (p.issue is None or p.issue == proof.issue))
        else:
            need(proof.issue == p.issue and positive(proof.comment))
            link += f"#issuecomment-{proof.comment}"
        if s["permalink"]:
            need(link == s["permalink"])
        elif p.kind != "refresh":
            db.execute("INSERT INTO editor_links VALUES(?,?,?)", (link, p.intent, proof.request))
        ordered = (s["files"][i] for i in s["order"])
        expected = tuple((f["url"], f["sha"], f["size"]) for f in ordered)
        media = "none" if proof.media == () else "unverified"
        if expected:
            good = type(proof.media) is tuple and proof.media == expected and all(
                type(row) is tuple and positive(row[2]) for row in proof.media)
            media = "verified" if good else "unverified"
        s.update(permalink=link, phase="done", media=media)
