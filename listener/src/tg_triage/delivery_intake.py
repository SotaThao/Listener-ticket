"""Read-only bridge from the legacy Agent, GĐ1 and the project route to GĐ3.

Runs as the legacy service account without network. It copies bounded facts
into inbox/ and never writes to any legacy location.
"""
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from . import delivery_files as files
from . import manual_tickets
from .code_redact import redact_text
from .delivery_flow import ASSET, CANCEL_STATES, GROUP, MIDDLE_LIMIT, REPO, RID, SHA1, SHA256

REVIEW_STATE = Path("/var/lib/microbig-review")
LEGACY_ROOT = Path("/var/lib/agentfleet/tg")
WEB = "https://github.com/" + REPO
RECENT = 200
# Same link rules as tools/microbig_review/review.py; a test compares both on one database.
SQL = """
SELECT f.issue_number, f.source_message_id, f.root_key, m.text, m.github_called_at, m.received_at
FROM followup_roots f
JOIN messages m ON m.chat_id=f.chat_id AND m.message_id=f.source_message_id
 AND m.issue_number=f.issue_number AND m.case_key=f.case_key AND m.group_key=f.group_key
JOIN cases c ON c.chat_id=f.chat_id AND c.case_key=f.case_key
JOIN groups g ON g.chat_id=f.chat_id AND g.case_key=f.case_key AND g.group_key=f.group_key
 AND g.issue_number=f.issue_number
WHERE f.chat_id=? AND f.issue_number>? AND f.source_message_id>0
 AND g.status='done' AND c.status='done'
 AND m.decision='issue' AND g.decision='issue'
 AND m.github_called_at IS NOT NULL AND g.github_called_at IS NOT NULL
 AND m.issue_url=(?||'/issues/'||f.issue_number) AND m.issue_url=g.issue_url
 AND EXISTS (SELECT 1 FROM groups first_group WHERE first_group.case_key=c.case_key
     AND first_group.chat_id=c.chat_id AND first_group.issue_number=c.issue_number
     AND first_group.issue_url=c.issue_url AND first_group.status='done')
 AND NOT EXISTS (SELECT 1 FROM followup_roots z WHERE z.issue_number=f.issue_number AND z.root_key!=f.root_key)
ORDER BY f.issue_number
"""
_REPORT_STATES = ("waiting-model", "model-blocked", "waiting-gd2", "gd2-unclear", "running", "awaiting-approval", "retry",
                  "held", "closed", "needs-human", "new", "executing", "rejected", "stale",
                  "execution-failed", "review-ready", *CANCEL_STATES)


def _agent_file(folder, name, limit):
    """The Agent's private files: regular, single link, owned by this account."""
    data = files.read_bytes(folder / name, limit, owner=False)
    if os.name == "posix":
        meta = os.stat(folder / name, follow_symlinks=False)
        if meta.st_uid != os.geteuid() or meta.st_mode & 0o077:
            raise files.DeliveryFileError("permissions")
    return data


def read_route(path):
    """The Microbig route without its token."""
    records = json.loads(files.read_bytes(path, 1 << 20, owner=False))
    items = [p for p in records["projects"] if p["id"] == RID]
    if len(items) != 1:
        return None
    item = items[0]
    if not re.fullmatch("[0-9a-f]{32}", str(item.get("generation"))):
        return None
    ops = item.get("ops_chat_id")
    return dict(live=item.get("mode") == "live" and item.get("repo") == REPO and item.get("groups") == [GROUP]
                and bool(item.get("token")),
                group=GROUP, ops_group=ops if type(ops) is int and ops < 0 and ops != GROUP else None,
                generation=item["generation"])


def source_rows(database, floor, *, generation=None):
    db = sqlite3.connect(Path(database).as_uri() + "?mode=ro", uri=True, timeout=.4)
    try:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute(SQL, (GROUP, floor, WEB)).fetchall()
        found = {}
        for number, message, root_key, text, created, received in rows:
            open_jobs = db.execute("SELECT COUNT(*) FROM followup_jobs WHERE root_key=? AND status!='done'",
                                   (root_key,)).fetchone()[0]
            found[number] = dict(message_id=message, text=str(text or "")[:2000], created_at=created,
                                 received_at=received,
                                 followups_open=open_jobs)
        if generation is not None:
            # rows() excludes collisions with Telegram. Neither source can authorize such an issue.
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admin_tickets'").fetchone():
                for (number,) in db.execute("SELECT number FROM admin_tickets WHERE number>?", (floor,)):
                    found.pop(number, None)
            for row in manual_tickets.rows(db):
                number = row["number"]
                if (number <= floor or row["generation"] != generation or row["project_id"] != str(RID)
                        or row["status"] != "confirm"):
                    continue
                facts = {key: row[key] for key in ("number", "issue_id", "title", "body_sha", "marker", "url",
                                                   "kind", "request_id")}
                found[number] = dict(admin=facts, created_at=row["created_at"], followups_open=0)
        return found
    finally:
        db.close()


def _report(folder, number):
    raw = _agent_file(folder, f"issue-{number}.json", 131072)
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("number") != number or data.get("state") not in _REPORT_STATES:
        raise ValueError("report")
    if data["state"] != "cancelled" and (folder / "decisions" / f"{number}.cancel.json").exists():
        data["state"] = "cancelling"
    title = data.get("title") if isinstance(data.get("title"), str) else ""
    report = dict(state=data["state"], revision=files.digest(raw), main=None, patch_sha=None, changed=[],
                  title=redact_text(title[:240]), rework_command=None, decision=None, scope=[], reply=None, agent=None)
    rework = data.get("rework")
    if isinstance(rework, dict) and SHA256.fullmatch(str(rework.get("command_id"))):
        report["rework_command"] = rework["command_id"]
    patch = None
    if data["state"] == "review-ready":
        changed = data.get("changed")
        if (not SHA1.fullmatch(str(data.get("main"))) or not SHA256.fullmatch(str(data.get("patch_sha")))
                or not isinstance(changed, list) or not 0 < len(changed) <= 8
                or not all(isinstance(p, str) and 0 < len(p) <= 250 for p in changed)):
            raise ValueError("review-ready")
        patch = _agent_file(folder, f"issue-{number}.patch", 65536)
        if files.digest(patch) != data["patch_sha"]:
            raise ValueError("patch")
        report.update(main=data["main"], patch_sha=data["patch_sha"], changed=sorted(changed))
        decision = data.get("decision")
        if (isinstance(decision, dict) and decision.get("action") == "approve"
                and SHA256.fullmatch(str(decision.get("revision")))):
            # The proposal the Owner approved, and the only files that approval covers.
            findings = (data.get("plan") or {}).get("findings") or []
            report.update(decision=decision["revision"],
                          scope=sorted({f["path"] for f in findings if isinstance(f.get("path"), str)})[:20])
        if isinstance(data.get("reply"), str):
            report["reply"] = redact_text(data["reply"][:MIDDLE_LIMIT + 1])
        if "agent" in data:
            agent = data["agent"]
            images = {k: v for k, v in agent["images"].items()
                      if k in ("before.png", "after.png") and isinstance(v, str) and ASSET.fullmatch(v)}
            report["agent"] = dict(
                cause=redact_text(str(agent["cause"])[:1200]), change=redact_text(str(agent["change"])[:1200]),
                page=redact_text(str(agent["page"])[:200]), images=images,
                checks=[dict(name=redact_text(str(c["name"])[:40]), ok=c["ok"] is True, seconds=int(c["seconds"]))
                        for c in agent["checks"][:8]])
    return data, report, patch


def _export_fix(paths, folder, number, now):
    """What the Agent answered to a request to repair CI. The report itself never changes."""
    try:
        data = json.loads(_agent_file(folder, f"fix-{number}.json", 65536))
    except FileNotFoundError:
        return
    if data.get("number") != number or not re.fullmatch("[0-9a-f]{32}", str(data.get("request_id"))):
        raise ValueError("fix")
    value = dict(schema=1, number=number, request_id=data["request_id"], state=data.get("state"),
                 code=str(data.get("code") or "")[:40], patch_sha=None, changed=[], at=now)
    if value["state"] == "done":
        changed, patch_sha = data.get("changed"), data.get("patch_sha")
        if (not SHA256.fullmatch(str(patch_sha)) or not isinstance(changed, list) or not 0 < len(changed) <= 8
                or not all(isinstance(p, str) and 0 < len(p) <= 250 for p in changed)):
            raise ValueError("fix")
        patch = _agent_file(folder, f"fix-{number}-{patch_sha}.patch", 65536)
        if files.digest(patch) != patch_sha:
            raise ValueError("fix patch")
        files.write_bytes(paths.inbox / f"issue-{number}-{patch_sha}.patch", patch)
        value.update(patch_sha=patch_sha, changed=sorted(changed))
    files.write_json(paths.inbox / f"fix-{number}.json", value)


def _export_live(paths, folder, number, now):
    """What the Agent saw on the real website after the deployment."""
    try:
        data = json.loads(_agent_file(folder, f"live-{number}.json", 16384))
    except FileNotFoundError:
        return
    if (data.get("number") != number or not re.fullmatch("[0-9a-f]{32}", str(data.get("request_id")))
            or data.get("state") not in ("running", "done", "failed")
            or data["state"] == "done" and data.get("verdict") not in ("fixed", "still", "unsure")):
        raise ValueError("live")
    files.write_json(paths.inbox / f"live-{number}.json", dict(
        schema=1, number=number, request_id=data["request_id"], state=data["state"], verdict=data.get("verdict"),
        note=redact_text(str(data.get("note") or "")[:400]), at=now))


def run(paths, *, review_state=REVIEW_STATE, source_db=None, routes=LEGACY_ROOT / "project-routes.json",
        now=None):
    """One export. Returns the numbers written; a damaged ticket never blocks the others."""
    now = int(now or time.time())
    review_state = Path(review_state)
    route = read_route(routes)
    if route is None:
        return []
    start = json.loads(_agent_file(review_state, "start.json", 4096))
    if (start.get("repo"), start.get("group")) != (RID, GROUP) or type(start.get("floor")) is not int:
        raise ValueError("agent baseline")
    if start.get("generation") != route["generation"]:
        route["live"] = False
    files.write_json(paths.inbox / "route.json", dict(schema=1, agent_floor=start["floor"], at=now, **route))
    if not route["live"]:
        return []
    database = Path(source_db or LEGACY_ROOT / "projects" / route["generation"] / "triage.sqlite3")
    rows = source_rows(database, start["floor"], generation=route["generation"])
    numbers = sorted((n for n in rows if (review_state / f"issue-{n}.json").exists()), reverse=True)[:RECENT]
    written = []
    for number in numbers:
        row = rows[number]
        try:
            data, report, patch = _report(review_state, number)
            if type(data.get("issue_id")) is not int:
                continue
            if "admin" in row:
                facts = row["admin"]
                if data.get("message") != facts["request_id"] or data["issue_id"] != facts["issue_id"]:
                    continue
                source = dict(admin=facts, received_at=row["created_at"])
                report["reply"] = None
            else:
                if type(data.get("message")) is not int or data["message"] != row["message_id"]:
                    continue
                source = dict(chat_id=GROUP, message_id=row["message_id"], text=row["text"],
                              received_at=row["received_at"])
            digest = data.get("ticket_digest")
            if not SHA256.fullmatch(str(digest)):
                if report["state"] in ("awaiting-approval", "executing", "review-ready"):
                    continue
                digest = ""
            if patch is not None:
                files.write_bytes(paths.inbox / f"issue-{number}-{report['patch_sha']}.patch", patch)
            files.write_json(paths.inbox / f"issue-{number}.json", dict(
                schema=1, number=number, generation=route["generation"], issue_id=data["issue_id"],
                ticket_digest=digest, gd1_created_at=row["created_at"],
                source=source,
                followups_open=row["followups_open"], report=report, at=now))
            written.append(number)
            if report["state"] not in CANCEL_STATES:
                _export_fix(paths, review_state, number, now)
                _export_live(paths, review_state, number, now)
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
            print("delivery intake", number, "skipped", type(error).__name__)
    cleanup(paths, set(written), now)
    return written


def cleanup(paths, keep, now):
    """Inbox entries not refreshed for seven days are removed by their writer."""
    for name in files.names(paths.inbox, suffix=""):
        match = re.match(r"(?:issue|fix|live)-(\d+)", name)
        if match and int(match[1]) not in keep:
            path = paths.inbox / name
            try:
                # A withdrawn or damaged Admin source must not keep authorizing an earlier report.
                if (now - path.stat().st_mtime > 7 * 86400
                        or name == f"issue-{match[1]}.json" and "admin" in files.read_json(path)["source"]):
                    path.unlink()
            except (OSError, ValueError, KeyError, TypeError):
                pass
