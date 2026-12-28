"""Owner requests received over the private Admin socket. Only the Listener holds the write grant."""

import json
import logging
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from . import gd2_intake, manual_handoff, manual_tickets as tickets, microbig_models
from .delivery_profiles import MICROBIG, profile
from .github_issues import GitHubError, GitHubNotSent
from .projects import ProjectError, ProjectGitHub, repository_id

LOG = logging.getLogger(__name__)
REPORTS = profile(MICROBIG).reports
_SCHEMA = """CREATE TABLE IF NOT EXISTS admin_tickets (
    request_id TEXT PRIMARY KEY NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL,
    number INTEGER UNIQUE, issue_id INTEGER UNIQUE, status TEXT CHECK(status IN ('mine','confirm')),
    revision TEXT, enqueued INTEGER NOT NULL DEFAULT 0 CHECK(enqueued IN (0,1)),
    CHECK((number IS NULL AND issue_id IS NULL AND status IS NULL AND revision IS NULL)
          OR (number > 0 AND issue_id > 0 AND status IS NOT NULL AND revision IS NOT NULL)),
    CHECK(enqueued=0 OR status='confirm')
)"""


def enabled():
    """Use the same activation and stage switch as review, even for a delayed confirmation."""
    try:
        root = gd2_intake._HOME / "projects" / MICROBIG
        if not gd2_intake.project_folders(tickets.RID) or not os.access(root, os.W_OK):
            return False
        for folder in (root.parent.parent, root.parent, root, REPORTS / "decisions"):
            gd2_intake._private(folder)
        start = microbig_models._read(REPORTS / "start.json", limit=4096)
        return (start["repo"] == tickets.RID and start["group"] == tickets.GROUP
                and start["generation"] == tickets.GEN and type(start["floor"]) is int
                and start["floor"] >= 33 and microbig_models.switches(REPORTS)[MICROBIG]["gd2"])
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        return False


def active(router):
    """Called with the route lock held. A stale, paused or missing worker cannot create issues."""
    route = next((p for p in router.registry.state["projects"] if p["id"] == tickets.RID), None)
    worker = router.workers.get(tickets.RID)
    if (not route or route["mode"] != "live" or route["generation"] != tickets.GEN
            or route["repo"] != tickets.REPO or route["groups"] != [tickets.GROUP] or not route["token"]
            or not worker or not worker.task or worker.task.done() or worker.stop.is_set()
            or worker.config.mode != "live" or worker.config.gh_repo != tickets.REPO
            or worker.config.gh_token != route["token"]
            or Path(worker.config.db_path) != router.registry.path.parent / "projects" / tickets.GEN / "triage.sqlite3"
            or not enabled()):
        raise ProjectError("unavailable")
    return worker.config


def _get(github, path):
    return github._readback_get(path)[0]


def _find(github, data, creator):
    """A timeout is never evidence of a failed POST. Reconcile by marker, never by title."""
    found = []
    for page in range(1, 5):
        batch = _get(github, f"issues?state=all&creator={creator}&per_page=20&page={page}")
        if type(batch) is not list:
            raise ProjectError("ambiguous")
        found.extend(i for i in batch if isinstance(i, dict) and "pull_request" not in i
                     and (i.get("body") or "").startswith(tickets.marker(data["request_id"]) + "\n"))
        if len(batch) < 20:
            break
    if len(found) != 1:
        raise ProjectError("ambiguous")
    return found[0]["number"]


def _create(conn, github, data, creator):
    key = data["request_id"]
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
    # Commit the intent before sending anything. Never hold the SQLite writer across a network call.
    with conn:
        conn.execute(_SCHEMA)
        first = conn.execute("""INSERT INTO admin_tickets(request_id,payload,created_at)
            VALUES (?,?,?) ON CONFLICT(request_id) DO NOTHING""",
            (key, payload, datetime.now(timezone.utc).isoformat())).rowcount
        saved, number, created = conn.execute(
            "SELECT payload,number,created_at FROM admin_tickets WHERE request_id=?", (key,)).fetchone()
    if saved != payload:
        raise ProjectError("conflict")
    if number is not None:
        return number
    try:
        if first:
            number, url = github.create_issue(tickets.issue_for(data))
            if url != f"{tickets.WEB}/issues/{number}":
                raise ProjectError("ambiguous")
        else:
            number = _find(github, data, creator)
        if type(number) is not int or not 0 < number < 10**10:
            raise ProjectError("ambiguous")
        issue = _get(github, f"issues/{number}")
        row = tickets.source(data, number, issue["id"], created, data["status"])
        if not tickets.check_issue(row, issue) or issue["body"].rstrip() != tickets.issue_for(data).body.rstrip():
            raise ProjectError("ambiguous")
        with conn:
            conn.execute("""UPDATE admin_tickets SET number=?,issue_id=?,status=?,revision=?
                            WHERE request_id=? AND number IS NULL""",
                         (number, row["issue_id"], row["status"], row["revision"], key))
        return number
    except GitHubNotSent:
        # The immutable-repo preflight positively knows the POST never left this process.
        if first:
            with conn:
                conn.execute("DELETE FROM admin_tickets WHERE request_id=? AND number IS NULL", (key,))
        raise ProjectError("github") from None
    except (GitHubError, OSError, KeyError, TypeError, ValueError, sqlite3.IntegrityError):
        raise ProjectError("ambiguous") from None


def _confirm(conn, github, row, revision):
    if tickets.revision(row, "mine") != revision:
        raise ProjectError("conflict")
    if row["status"] == "confirm":
        return row  # A repeat of the same command after a lost response.
    issue = _get(github, f'issues/{row["number"]}')
    if not tickets.check_issue(row, issue) or issue["body"].rstrip() != tickets.issue_for(row).body.rstrip():
        raise ProjectError("conflict")
    if not enabled():
        raise ProjectError("unavailable")
    updated = tickets.revision(row, "confirm")
    with conn:
        if not conn.execute("""UPDATE admin_tickets SET status='confirm',revision=?
                WHERE number=? AND status='mine' AND revision=?""", (updated, row["number"], revision)).rowcount:
            raise ProjectError("conflict")
    return dict(row, status="confirm", revision=updated)


def _handoff(conn, row):
    if row["status"] != "confirm" or conn.execute(
            "SELECT enqueued FROM admin_tickets WHERE request_id=?", (row["request_id"],)).fetchone()[0]:
        return
    if not enabled():
        raise ProjectError("unavailable")
    manual_handoff.enqueue(row)
    with conn:
        conn.execute("UPDATE admin_tickets SET enqueued=1 WHERE revision=?", (row["revision"],))


def _database(config):
    return closing(sqlite3.connect(Path(config.db_path).as_uri() + "?mode=rw", uri=True, timeout=2))


def command(router, op, args):
    config = active(router)
    if op == "manual-capability":
        return {"generation": tickets.GEN}
    confirm = op == "confirm-analysis"
    number = args.get("number")
    if confirm and (type(number) is not int or not 0 < number < 10**10):
        raise ProjectError("invalid")
    if not confirm and op != "create-ticket":
        raise ProjectError("invalid")
    data = tickets.validate({k: v for k, v in args.items() if not confirm or k != "number"}, confirm=confirm)
    github = ProjectGitHub(tickets.REPO, config.gh_token, tickets.RID)
    try:
        with _database(config) as conn:
            if repository_id(github) != tickets.RID:
                raise ProjectError("conflict")
            actor = github._readback_get("", viewer=True)[0]
            if not isinstance(actor, dict) or actor.get("id") != tickets.ACTOR:
                raise ProjectError("forbidden")
            login = actor.get("login")
            if not isinstance(login, str) or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", login):
                raise ProjectError("forbidden")
            if not confirm:
                number = _create(conn, github, data, login)
            found = tickets.rows(conn, confirmed_only=False, number=number)
            if len(found) != 1 or not confirm and found[0]["request_id"] != data["request_id"]:
                raise ProjectError("conflict")
            row = _confirm(conn, github, found[0], data["revision"]) if confirm else found[0]
            _handoff(conn, row)
            return {"project_id": MICROBIG, "number": number, "status": row["status"]}
    except GitHubError:
        raise ProjectError("github") from None


def drain(config):
    """Recover a crash between durable confirmation and publication of the private folder."""
    with _database(config) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admin_tickets'").fetchone():
            return
        pending = conn.execute(
            "SELECT number FROM admin_tickets WHERE status='confirm' AND enqueued=0 ORDER BY number LIMIT 20").fetchall()
        for number, in pending:
            for row in tickets.rows(conn, number=number):
                try:
                    _handoff(conn, row)
                except ProjectError:
                    raise
                except (OSError, ValueError, sqlite3.Error) as exc:
                    LOG.warning("Admin ticket handoff deferred number=%s exception=%s", number, type(exc).__name__)
