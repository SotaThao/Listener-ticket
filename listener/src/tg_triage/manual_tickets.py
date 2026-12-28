"""Verified Admin sources for Microbig. A GitHub marker alone never authorizes work."""

import hashlib
import json
import re
from datetime import datetime, timezone

from .code_redact import contains_secret
from .delivery_profiles import MICROBIG
from .issue_format import Issue, sanitize
from .projects import ProjectError

RID, REPO, GROUP, ACTOR = int(MICROBIG), "PersonalProjectJob/microbig", -1005964032909, 265256106
GEN = "ac9e9f70348e4c04bd11cca287804e3b"
API = "https://api.github.com/repos/" + REPO
WEB = "https://github.com/" + REPO
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
KINDS = ("bug", "task", "feedback")
_FIELDS = {"project_id", "generation", "request_id", "title", "details", "kind", "status"}
_INVALID = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")
_START, _END = "<!-- gd2-native-result:start -->", "<!-- gd2-native-result:end -->"


def validate(args, *, confirm=False):
    """Reject extra fields, including destination, labels, credentials or approval flags."""
    fields = {"project_id", "generation", "revision"} if confirm else _FIELDS
    if (type(args) is not dict or args.keys() != fields or any(type(v) is not str for v in args.values())
            or args["project_id"] != MICROBIG or args["generation"] != GEN):
        raise ProjectError("invalid")
    if confirm:
        if not re.fullmatch("[a-f0-9]{64}", args["revision"]):
            raise ProjectError("invalid")
        return args
    title = args["title"].strip()
    details = args["details"].replace("\r\n", "\n").strip()
    if (not UUID.fullmatch(args["request_id"]) or args["kind"] not in KINDS
            or args["status"] not in ("mine", "confirm") or not 1 <= len(title) <= 150
            or not 1 <= len(details) <= 4000 or "\n" in title or _INVALID.search(title + details)
            or not title.isprintable() or "<!--" in title):
        raise ProjectError("invalid")
    try:
        if contains_secret(title) or contains_secret(details):
            raise ProjectError("invalid")
    except ValueError:
        raise ProjectError("invalid") from None
    return dict(args, title=title, details=details)


def marker(request_id):
    return f"<!-- admin:{request_id} -->"


def issue_for(data):
    # The original text remains in the trusted source. Quote it on GitHub using the same
    # neutralization as Telegram, so inline mentions or a pasted marker cannot act as instructions.
    lines = "\n".join("> " + line for line in sanitize(data["details"]).splitlines())
    return Issue(data["title"], f'{marker(data["request_id"])}\n\n**Yêu cầu từ Admin**\n\n{lines}',
                 ("triage", data["kind"]))


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def primary(body):
    """Only the native publisher's single terminal section may follow the stored request."""
    body = body.replace("\r\n", "\n").rstrip()
    if _START not in body and _END not in body:
        return body
    if body.count(_START) != 1 or body.count(_END) != 1 or not body.endswith(_END):
        raise ValueError("invalid section")
    return body.partition(_START)[0].rstrip()


def check_issue(row, issue, *, allow_closed=False):
    try:
        labels = {label["name"] for label in issue["labels"]}
        return (type(issue["number"]) is int and issue["number"] == row["number"]
                and type(issue["id"]) is int and issue["id"] == row["issue_id"] > 0
                and issue["html_url"] == row["url"] == f'{WEB}/issues/{row["number"]}'
                and issue["repository_url"] == API and "pull_request" not in issue
                and type(issue["user"]["id"]) is int and issue["user"]["id"] == ACTOR
                and (issue["state"] == "open" or allow_closed and issue["state"] == "closed")
                and row["kind"] in KINDS and {row["kind"], "triage"} <= labels
                and not labels.intersection({"source:telegram", "needs-human", *KINDS} - {row["kind"]})
                and issue["title"] == row["title"] and UUID.fullmatch(row["request_id"]) is not None
                and row["marker"] == marker(row["request_id"])
                and issue["body"].startswith(row["marker"] + "\n")
                and sha(primary(issue["body"])) == row["body_sha"])
    except (AttributeError, TypeError, KeyError, ValueError):
        return False


def revision(row, status):
    # Stable after confirmation. Handoff retries cannot invalidate an Agent's source.
    return sha(json.dumps([row["request_id"], row["generation"], row["issue_id"], row["number"],
                           row["title"], row["kind"], row["body_sha"], status], ensure_ascii=False))


def source(data, number, issue_id, created_at, status):
    if (type(number) is not int or not 0 < number < 10**10 or type(issue_id) is not int or issue_id <= 0
            or status not in ("mine", "confirm") or data["status"] == "confirm" and status != "confirm"
            or datetime.fromisoformat(created_at).tzinfo != timezone.utc):
        raise ValueError("invalid Admin source")
    row = dict(data, status=status, number=number, issue_id=issue_id, created_at=created_at,
               marker=marker(data["request_id"]), url=f"{WEB}/issues/{number}",
               body_sha=sha(issue_for(data).body.rstrip()))
    return dict(row, revision=revision(row, status))


def rows(conn, *, confirmed_only=True, number=None):
    """Also used by read-only consumers on pre-feature stores. Never synthesize a Telegram row."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admin_tickets'").fetchone():
        return []
    result = []
    query = """SELECT request_id, payload, number, issue_id, created_at, status, revision
               FROM admin_tickets a WHERE number IS NOT NULL
               AND NOT EXISTS (SELECT 1 FROM followup_roots f WHERE f.issue_number=a.number)"""
    if confirmed_only:
        query += " AND status='confirm'"
    if number is not None:
        query += " AND number=?"
    for key, payload, num, issue_id, created, status, saved in conn.execute(query, () if number is None else (number,)):
        try:
            data = json.loads(payload)
            if data.keys() != _FIELDS or data["request_id"] != key or data["generation"] != GEN or (
                    data["project_id"] != MICROBIG or not UUID.fullmatch(key) or data["kind"] not in KINDS
                    or data["status"] not in ("mine", "confirm")):
                continue
            row = source(data, num, issue_id, created, status)
            if row["revision"] == saved:
                result.append(row)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
    return result
