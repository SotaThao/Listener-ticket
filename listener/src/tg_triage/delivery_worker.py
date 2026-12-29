"""The GĐ3 delivery worker: the only process that grants authority or writes to GitHub.

One tick reads the inbox and Admin commands, advances tickets from GitHub facts
and publishes permits and views.  The gate lock is taken only around local
claims; it is never held across a network call.  Anything uncertain keeps the
ticket where it is.
"""
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import tomllib
import uuid

from . import delivery_files as files
from . import delivery_flow as flow
from . import delivery_gate as gate
from . import delivery_people
from . import manual_tickets
from .code_redact import contains_secret, is_denied, redact_text
from .delivery_github import GitHubError
from .delivery_store import Store
from .gd2_section import split_section

GATES_PATH = Path("/etc/tg-delivery/gates.toml")
INBOX_MAX_AGE = 180
COMMAND_TTL = 900
BUDGET = 90
PERMIT_TTL = 60
CLAIM_WINDOW = 120
CALL_WINDOW = 5
RELEASE_RECHECK = 300
NO_RUN_AFTER = 300
SLOW_RUN_AFTER = 2100
PATCH_LIMIT = 65536
_COMMAND_KEYS = ("schema", "command_id", "action", "ticket", "revision", "payload", "ledger", "actor", "at",
                 "store")
_INBOX_KEYS = ("schema", "number", "generation", "issue_id", "ticket_digest", "gd1_created_at", "source",
               "followups_open", "report", "at")
_ROUTE_KEYS = ("schema", "live", "group", "ops_group", "generation", "agent_floor", "at")
_REPORT_KEYS = ("state", "revision", "main", "patch_sha", "changed", "title", "rework_command", "decision", "scope",
                "reply", "agent")
_LIVE_KEYS = ("schema", "number", "request_id", "state", "verdict", "note", "at")
_FIX_KEYS = ("schema", "number", "request_id", "state", "code", "patch_sha", "changed", "at")
# The Agent may repair one permitted pull request this many times, one request per failing head.
MAX_FIXES = 2
# How long a request may wait for the Agent, and how long the Agent may then work on it.
FIX_TIMEOUT = 1800
WORK_TIMEOUT = 3 * 3600
# GitHub may still name the previous head for a moment after a branch moved.
HEAD_LAG = 600
# Refusals that pass by themselves; any other one hands an automatic step back to the Owner.
TRANSIENT = ("gate_closed", "source_stale", "route_changed", "operation_pending", "revoked", "stopped", "disabled")
# Ticket states whose pull requests still need reading from GitHub.
PR_STATES = ("ci_wait", "pr_blocked", "approval_void", "merge_wait", "merge_queued", "merging",
             "merge_unknown", "merge_hold")
RELEASE_STATES = ("deploy_wait", "content_wait", "reply_wait")
LINK_STATES = tuple(state for state, actions in flow.ACTIONS.items() if "link_pr" in actions)
EDIT_STATES = tuple(state for state, actions in flow.ACTIONS.items() if "edit_draft" in actions)
SOURCE_CODES = ("source_missing", "source_changed", "topic_changed", "not_group", "forbidden")
RETRY_CODES = ("expired", "stale_intake", "lock_busy", "timeout", "transport", "delayed", "route_changed",
               "stopped", "disabled", "revoked", "flood_wait", "send_disabled")

_TEXT = lambda limit: lambda v: isinstance(v, str) and len(v) <= limit
_INT = lambda v: type(v) is int and v >= 0
_SHA1 = lambda v: isinstance(v, str) and bool(flow.SHA1.fullmatch(v))
_SHA256 = lambda v: isinstance(v, str) and bool(flow.SHA256.fullmatch(v))


def _tickets(value):
    return (isinstance(value, list) and 0 < len(value) <= 20 and all(
        isinstance(v, dict) and set(v) == {"number", "revision"} and _INT(v["number"]) and _INT(v["revision"])
        for v in value) and len({v["number"] for v in value}) == len(value))


_MERGE_PAYLOAD = dict(pr=_INT, head_sha=_SHA1, base_sha=_SHA1, tickets=_tickets)
PAYLOADS = {
    "set_policy": dict(key=lambda v: v in ("enabled", "auto_merge", "auto_send", "ops_alert"),
                       value=lambda v: type(v) is bool),
    "emergency_stop": {}, "resume": {},
    "execute": dict(report_revision=_SHA256),
    "approve_patch": dict(report_revision=_SHA256, patch_sha=_SHA256, main=_SHA1),
    "rework": dict(report_revision=_SHA256),
    "reject_patch": {}, "recheck": {}, "stop_ticket": {}, "resume_ticket": {}, "verify_source": {},
    "create_pr": dict(patch_sha=_SHA256),
    "link_pr": dict(pr=_INT),
    "approve_head": _MERGE_PAYLOAD, "merge": _MERGE_PAYLOAD,
    "reconcile": dict(op_key=_TEXT(200), observed=lambda v: v in ("done", "not_seen"),
                      message_id=lambda v: v is None or (_INT(v) and v > 0), note=_TEXT(500)),
    "edit_draft": dict(draft_revision=_INT, text=_TEXT(flow.TEXT_LIMIT)),
    "approve_send": dict(draft_revision=_INT, draft_sha=_SHA256, source_sha=_SHA256),
    "skip": dict(note=_TEXT(500)),
    "self_replied": dict(message_id=lambda v: _INT(v) and v > 0, note=_TEXT(500)),
}
POLICY_ACTIONS = ("set_policy", "emergency_stop", "resume")


def valid_payload(action, payload):
    schema = PAYLOADS.get(action)
    if schema is None or not isinstance(payload, dict):
        return False
    optional = {"message_id"} if action == "reconcile" else set()
    if not set(schema) - optional <= set(payload) <= set(schema):
        return False
    return all(check(payload[key]) for key, check in schema.items() if key in payload)


def narrowing(action, payload):
    """Commands that only remove authority are accepted against an old view."""
    return (action in ("emergency_stop", "stop_ticket")
            or (action == "set_policy" and payload.get("value") is False))


def read_gates(path=GATES_PATH):
    """Operator-owned release gates. Anything unexpected keeps them closed."""
    closed = dict(github_write=False, github_merge=False, workflow_blob=None)
    try:
        # Public settings, but only the owner of /etc/tg-delivery (root) may have written them.
        value = tomllib.loads(files.read_bytes(path, 4096, mode=0o644).decode())
    except (OSError, ValueError):
        return closed
    if set(value) - set(closed):
        return closed
    blob = value.get("workflow_blob")
    return dict(github_write=value.get("github_write") is True,
                github_merge=value.get("github_merge") is True,
                workflow_blob=blob if isinstance(blob, str) and flow.SHA1.fullmatch(blob) else None)


def issue_digest(issue):
    """Same bytes as review.ticket_digest; a test compares both."""
    raw = issue.get("body") or ""
    body = (manual_tickets.primary(raw) if raw.startswith("<!-- admin:")
            else split_section(raw)[0].replace("\r\n", "\n").rstrip())
    content = json.dumps([issue["title"], body], ensure_ascii=False, separators=(",", ":")).encode()
    return files.digest(content)


def _timestamp(text):
    try:
        value = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()


class Refused(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class _Watched:
    """The GitHub client, remembering a refused token so the Owner sees why nothing moves."""

    def __init__(self, client):
        self.client, self.denied, self.answered = client, False, False

    def __getattr__(self, name):
        target = getattr(self.client, name)
        if name not in ("get", "pages", "post", "put", "patch", "job_log"):
            return target

        def call(*args, **kwargs):
            try:
                value = target(*args, **kwargs)
            except GitHubError as error:
                if error.status in (401, 403):
                    self.denied = True
                raise
            self.answered = True
            return value

        return call


class Worker:
    def __init__(self, paths, github, *, gates=read_gates, clock=time.time, monotonic=time.monotonic):
        self.paths = paths
        self.github = None if github is None else _Watched(github)
        self.gates = gates
        self.clock = clock
        self.monotonic = monotonic
        self.frames = files.frames()
        self.store = None
        self.route = None
        self._recheck = set()
        self._claimed = 0.0

    # --- tick ------------------------------------------------------------------

    def tick(self):
        """One pass. False when another worker instance holds the database."""
        lock_path = self.paths.db / "lock"
        if not lock_path.exists():
            lock_path.write_bytes(b"")
        try:
            with gate.file_lock(lock_path):
                self._run()
        except gate.LockBusy:
            return False
        return True

    def _run(self):
        self.store = Store(self.paths.db / "delivery.sqlite3", clock=self.clock)
        self.deadline = self.monotonic() + BUDGET
        self._recheck = set()
        if self.github is not None:
            self.github.denied = self.github.answered = False
        try:
            self._recover()
            for step in (self._read_route, self._sync_state, self._commands, self._sync_state,
                         self._refresh, self._admit, self._receipts, self._unknown_operations, self._proceed,
                         self._pulls, self._fixes, self._merges, self._deployments, self._releases,
                         self._live_checks, self._permits, self._sync_state,
                         self._note_access, self._views):
                try:
                    step()
                except (Refused, gate.LockBusy, GitHubError, OSError) as error:
                    print("delivery", step.__name__.lstrip("_"), "skipped", type(error).__name__)
        finally:
            self.store.close()
            self.store = None

    def _note_access(self):
        if self.github is not None and (self.github.denied or self.github.answered):
            # Not set_policy: this is no decision of the Owner and must not move the revision.
            self.store.run("UPDATE policy SET github_denied=?", int(self.github.denied))

    def _recover(self):
        """A reservation without a result may already be outside: never send it again."""
        self.store.run("UPDATE operations SET status='unknown' WHERE status='reserved'")
        for row in self.store.all("SELECT number FROM tickets WHERE state IN('pr_creating','merging')"):
            state = self.store.ticket(row["number"])["state"]
            self.store.move(row["number"], "pr_unknown" if state == "pr_creating" else "merge_unknown",
                            reason="restarted")
        self._drop_orphan_claims()

    def _drop_orphan_claims(self):
        """A claim file without its operation row was rolled back before any call."""
        store_id = self.store.policy()["store_id"]
        known = {row["claim"] for row in self.store.all("SELECT claim FROM operations")}
        for name in files.names(self.paths.claims):
            claim = name[:-5]
            result = self.paths.claims / f"{claim}.result.json"
            if name.endswith(".result.json") or claim in known or result.exists():
                continue
            try:
                value = files.read_json(self.paths.claims / name, 8192)
            except (OSError, ValueError):
                continue
            # A claim of a lost database may have left the machine: it stays open.
            if value.get("store") == store_id:
                files.write_json(result, dict(schema=1, status="not_sent", at=int(self.clock())))

    def _each(self, numbers, action):
        """One damaged ticket never blocks the others."""
        for number in numbers:
            if self.monotonic() > self.deadline:
                return
            try:
                action(number)
            except (Refused, gate.LockBusy, GitHubError, OSError, ValueError, KeyError, TypeError,
                    subprocess.SubprocessError) as error:
                print("delivery ticket", number, "skipped", type(error).__name__)

    def _numbers(self, *states, paused=False):
        marks = ",".join("?" * len(states))
        sql = f"SELECT number FROM tickets WHERE state IN({marks})"
        if not paused:
            sql += " AND paused=0"
        return [row["number"] for row in self.store.all(sql + " ORDER BY number", *states)]

    # --- inputs ----------------------------------------------------------------

    def _read_route(self):
        self.route = None
        try:
            route = files.read_json(self.paths.inbox / "route.json", 4096, keys=_ROUTE_KEYS)
        except (OSError, ValueError):
            return
        if (route["group"] == flow.GROUP and type(route["at"]) is int
                and 0 <= self.clock() - route["at"] <= INBOX_MAX_AGE):
            self.route = route

    def _inbox(self, number):
        try:
            value = files.read_json(self.paths.inbox / f"issue-{number}.json", 131072, keys=_INBOX_KEYS)
        except (OSError, ValueError):
            return None
        report, source = value["report"], value["source"]
        if (value["number"] != number or not isinstance(report, dict) or set(report) != set(_REPORT_KEYS)
                or not isinstance(source, dict) or type(value["followups_open"]) is not int):
            return None
        if "admin" in source:
            facts = source["admin"]
            if (set(source) != {"admin", "received_at"} or not isinstance(facts, dict)
                    or facts.get("number") != number or facts.get("issue_id") != value["issue_id"]
                    or not isinstance(facts.get("request_id"), str)
                    or not manual_tickets.UUID.fullmatch(facts["request_id"])
                    or facts.get("marker") != manual_tickets.marker(facts["request_id"])
                    or not _SHA256(facts.get("body_sha"))
                    or value["followups_open"] != 0):
                return None
        elif (source.get("chat_id") != flow.GROUP or type(source.get("message_id")) is not int
              or source["message_id"] <= 0):
            return None
        ticket = self.store.ticket(number)
        if ticket and (ticket["issue_id"] != value["issue_id"]
                       or ticket["admin_request_id"] != source.get("admin", {}).get("request_id")
                       or ticket["message_id"] != source.get("message_id")):
            return None
        return value

    def _followups_open(self, number):
        """Unknown counts as open: a reply waits until the intake says there is nothing left."""
        entry = self._inbox(number)
        if entry is None or self.clock() - entry["at"] > INBOX_MAX_AGE:
            return None
        return entry["followups_open"]

    # --- authority -------------------------------------------------------------

    def _state_value(self):
        policy = self.store.policy()
        return dict(schema=1, store_id=policy["store_id"], ledger_id=policy["ledger_id"],
                    generation=policy["generation"], enabled=bool(policy["enabled"]),
                    enabled_disable=policy["enabled_disable"], resumed_stop=policy["resumed_stop"],
                    auto_merge=bool(policy["auto_merge"]), auto_merge_off=policy["auto_merge_off"],
                    auto_send=bool(policy["auto_send"]), auto_send_off=policy["auto_send_off"],
                    ops_alert=bool(policy["ops_alert"]), ops_off=policy["ops_off"])

    def _sync_state(self):
        current = gate.read_state(self.paths)
        policy = self.store.policy()
        seen = None if current is None else files.digest(current)
        # The file must be what this database wrote last, or was writing when it stopped.
        if policy["state_written"] and seen not in (policy["state_written"], policy["state_writing"]):
            self._lose_state()
        elif not policy["state_written"] and current is not None and current["store_id"] != policy["store_id"]:
            # A new database over an earlier one: it starts off, and the Owner is told why.
            self.store.alert(f"store_lost:{policy['store_id']}", None, "store_lost")
        value = self._state_value()
        wanted = files.digest(value)
        if seen == wanted and policy["state_written"] == wanted:
            return
        self.store.run("UPDATE policy SET state_writing=?", wanted)
        files.write_json(self.paths.state, value)
        self.store.run("UPDATE policy SET state_written=?", wanted)

    def _lose_state(self):
        """Nothing granted before the loss counts; only enabling again brings GĐ3 back."""
        with self.store.tx():
            if self.store.policy()["enabled"]:
                self._disable("worker")
                self.store.set_policy()
                self.store.audit("worker", "state_lost")
                self.store.alert(f"state_lost:{self.store.now()}", None, "state_lost")

    def _effective(self):
        return gate.effective(self._state_value(), gate.read_ledger(self.paths))

    def _live(self):
        now = self._effective()
        return (now["enabled"] and not now["stopped"] and self.route is not None and self.route["live"]
                and self.route["generation"] == self.store.policy()["generation"])

    def _allowed(self, vector):
        return gate.check(self.paths, vector) is None

    # --- sources ---------------------------------------------------------------

    def _route_problem(self):
        """Read the route file again: it may have changed since the pass began."""
        self._read_route()
        return None if self._live() else "route_changed"

    def _source_problem(self, number):
        """Why nothing new may be written for this ticket, or None."""
        entry = self._inbox(number)
        if entry is None or not 0 <= self.clock() - entry["at"] <= INBOX_MAX_AGE:
            return "source_stale"
        if entry["report"]["state"] in flow.CANCEL_STATES or gate.cancelled(self.paths, number):
            return "revoked"
        ticket = self.store.ticket(number)
        activation = self.store.one("SELECT generation FROM activations WHERE id=?", ticket["activation_id"])
        if activation["generation"] != self.route["generation"] or entry["generation"] != activation["generation"]:
            return "old_generation"
        if entry["issue_id"] != ticket["issue_id"]:
            return "source_stale"
        # After the merge the Agent's report no longer feeds any write.
        links = self.store.links(number)
        if self._patch(number) is not None and (not links or any(not p["merge_sha"] for p in links)):
            report = entry["report"]
            if report["state"] != "review-ready" or report["revision"] != ticket["report_revision"]:
                return "report_changed"
        return None

    def _require_sources(self, numbers):
        problem = self._route_problem()
        for number in numbers:
            problem = problem or self._source_problem(number)
        if problem:
            raise Refused(problem)

    def _approval_read(self, path):
        """A credential can disappear after admission but before an Owner command runs."""
        if self.github is None:
            raise Refused("token_missing")
        return self.github.get(path)

    def _issue_problem(self, number, *, unchanged):
        """What GitHub says about the ticket now. `unchanged` also requires the approved text."""
        issue = self._approval_read(f"/issues/{number}")
        ticket = self.store.ticket(number)
        labels = {label.get("name") for label in issue.get("labels") or []}
        if issue.get("state") != "open":
            return "issue_closed"
        if "needs-human" in labels:
            return "issue_needs_human"
        if ticket["admin_request_id"]:
            entry = self._inbox(number)
            if not entry or not manual_tickets.check_issue(entry["source"]["admin"], issue):
                return "ticket_changed"
        if (issue.get("id") != ticket["issue_id"] or "pull_request" in issue
                or (issue.get("user") or {}).get("id") != flow.ACTOR
                or unchanged and issue_digest(issue) != ticket["ticket_digest"]):
            return "ticket_changed"
        return None

    # --- commands --------------------------------------------------------------

    def _commands(self):
        for name in files.names(self.paths.commands):
            command_id = name[:-5]
            if not flow.SHA256.fullmatch(command_id):
                continue
            if self.store.one("SELECT 1 FROM commands WHERE command_id=?", command_id):
                continue
            try:
                command = files.read_json(self.paths.commands / name, 16384, keys=_COMMAND_KEYS)
                if (command["command_id"] != command_id or not valid_payload(command["action"], command["payload"])
                        or not gate.valid_vector(dict(command["ledger"], tickets={},
                                                      auto_merge_off=None, auto_send_off=None, ops_off=None))
                        or not isinstance(command["actor"], str) or len(command["actor"]) > 64
                        or not _INT(command["revision"]) or not _INT(command["at"])
                        or not (command["ticket"] is None or _INT(command["ticket"]))
                        or (command["action"] in POLICY_ACTIONS) != (command["ticket"] is None)):
                    raise ValueError("command")
            except (OSError, ValueError, TypeError, KeyError):
                self._record(command_id, "unknown", None, "bad_command", "unknown")
                continue
            self._command(command)

    def _record(self, command_id, action, ticket, code, actor):
        self.store.insert("commands", command_id=command_id, action=action, ticket=ticket,
                          status="rejected" if code else "accepted", code=code, actor=actor, at=self.store.now())

    def _command(self, command):
        action, number, payload = command["action"], command["ticket"], command["payload"]
        self._sync_state()
        code = None
        try:
            self._precheck(command)
            getattr(self, "_do_" + action)(command, payload)
        except Refused as refusal:
            code = refusal.code
        except (gate.LockBusy, delivery_people.Pending):
            # Nothing was claimed; the same command is tried again on the next tick.
            return
        except (GitHubError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            code = "github_error" if isinstance(error, GitHubError) else "failed"
        with self.store.tx():
            self._record(command["command_id"], action, number, code, command["actor"])
            self.store.audit(command["actor"], action, ticket=number,
                             detail=dict(result=code or "accepted"))
            if number is None:
                self.store.set_policy()
            elif self.store.ticket(number):
                if action in ("edit_draft", "link_pr"):
                    self._restamp(number, command)
                self.store.update_ticket(number)

    def _precheck(self, command):
        action, number, payload = command["action"], command["ticket"], command["payload"]
        ticket = None
        if number is None:
            current = self.store.policy()["revision"]
        else:
            ticket = self.store.ticket(number)
            if ticket is None:
                raise Refused("not_found")
            if ticket["admin_request_id"] and action in flow.REPLY_ACTIONS:
                raise Refused("not_allowed")
            if action != "stop_ticket" and (ticket["state"] in flow.CANCEL_STATES or gate.cancelled(self.paths, number)):
                raise Refused("revoked")
            current = ticket["revision"]
        if narrowing(action, payload):
            return
        # Nothing clicked against an earlier database may grant authority in this one.
        if command["store"] != self.store.policy()["store_id"]:
            raise Refused("store_changed")
        if command["revision"] != current:
            raise Refused("revision_changed")
        passive = action in ("recheck", "reconcile")
        if not passive and not 0 <= self.clock() - command["at"] <= COMMAND_TTL:
            raise Refused("expired")
        if ticket is not None:
            now = self._effective()
            if ticket["paused"] and action != "resume_ticket":
                raise Refused("not_allowed")
            if not passive:
                if not now["enabled"]:
                    raise Refused("disabled")
                if now["stopped"]:
                    raise Refused("stopped")

    def _grant(self, command, numbers, *, reply=None):
        """The permit vector of a manual approval: the ledger as Admin accepted it."""
        vector = gate.vector(command["ledger"], numbers, reply=reply)
        if gate.check(self.paths, vector) is not None:
            raise Refused("revoked")
        return vector

    def _need_state(self, number, *states):
        ticket = self.store.ticket(number)
        if ticket["state"] not in states:
            raise Refused("not_allowed")
        return ticket

    def _do_set_policy(self, command, payload):
        key, value = payload["key"], payload["value"]
        if key == "enabled" and value:
            self.store.run("UPDATE alerts SET cleared_at=? WHERE kind IN('state_lost','store_lost') AND cleared_at IS NULL",
                           self.store.now())
        if key == "enabled":
            return self._enable(command) if value else self._disable(command["actor"])
        if value:
            now = self._effective()
            if not now["enabled"] or now["stopped"]:
                raise Refused("disabled" if not now["enabled"] else "stopped")
            counter = gate._OFF[key]
            ledger = gate.read_ledger(self.paths)
            if ledger["ledger_id"] != command["ledger"]["ledger_id"] or ledger[counter] != command["ledger"][counter]:
                raise Refused("revoked")
            self.store.set_policy(**{key: 1, counter: ledger[counter]})
            return None
        self.store.set_policy(**{key: 0})
        if key == "auto_merge":
            self.store.run("UPDATE tickets SET auto_merge_grant=NULL")
        elif key == "auto_send":
            self._drop_auto_sends()

    def _enable(self, command):
        if self._effective()["enabled"]:
            raise Refused("not_allowed")
        snapshot = command["ledger"]
        ledger = gate.read_ledger(self.paths)
        if (ledger is None or ledger["ledger_id"] != snapshot["ledger_id"]
                or ledger["disable"] != snapshot["disable"] or gate.markers(self.paths)):
            raise Refused("revoked")
        if self.route is None or not self.route["live"]:
            raise Refused("route_unavailable")
        if self.github is None:
            raise Refused("token_missing")
        repo = self.github.get("")
        if repo.get("id") != flow.RID or repo.get("full_name") != flow.REPO:
            raise Refused("wrong_repo")
        newest = self.github.get("/issues?state=all&sort=created&direction=desc&per_page=1")
        floor = newest[0]["number"] if newest else 0
        with self.store.tx():
            policy = self.store.policy()
            values = dict(enabled=1, enabled_disable=snapshot["disable"], ledger_id=snapshot["ledger_id"],
                          generation=self.route["generation"], auto_merge=0, auto_send=0, ops_alert=0)
            if policy["ledger_id"] != snapshot["ledger_id"]:
                values["resumed_stop"] = 0
            self.store.run("UPDATE activations SET disabled_at=? WHERE disabled_at IS NULL", self.store.now())
            self.store.insert("activations", generation=self.route["generation"], floor=floor,
                              enabled_at=self.store.now())
            self.store.set_policy(**values)

    def _disable(self, actor):
        with self.store.tx():
            self.store.set_policy(enabled=0, auto_merge=0, auto_send=0, ops_alert=0)
            self.store.run("UPDATE activations SET disabled_at=? WHERE disabled_at IS NULL", self.store.now())
            self._void_waiting(actor)

    def _void_waiting(self, actor, number=None):
        """Drop every grant that has not left the machine yet."""
        where, args = ("", ()) if number is None else (" AND ticket=?", (number,))
        self.store.run("UPDATE approvals SET status='void' WHERE status='active' AND kind!='patch'" + where, *args)
        where, args = ("", ()) if number is None else (" WHERE number=?", (number,))
        self.store.run("UPDATE tickets SET auto_merge_grant=NULL, auto_send_grant=NULL" + where, *args)
        for ticket in self._numbers("merge_queued", "reply_queued", paused=True):
            if number in (None, ticket):
                self._unqueue(ticket, actor)
        self._drop_outbox(number)

    def _unqueue(self, number, actor):
        ticket = self.store.ticket(number)
        if ticket["state"] == "merge_queued":
            self.store.move(number, "merge_wait", actor=actor, action="unqueue")
        elif ticket["state"] == "reply_queued":
            self._drop_outbox(number)
            if not self.store.one("SELECT 1 FROM sends WHERE ticket=? AND status='permitted'", number):
                self.store.move(number, "reply_wait", actor=actor, action="unqueue")

    def _drop_auto_sends(self):
        self.store.run("UPDATE tickets SET auto_send_grant=NULL")
        for row in self.store.all("SELECT ticket FROM sends WHERE origin='auto' AND status='permitted'"):
            self._unqueue(row["ticket"], "worker")

    def _drop_outbox(self, number=None):
        """Remove permits nobody has claimed. The lock keeps a claim from racing the removal."""
        pending = self.store.all("SELECT * FROM sends WHERE status='permitted'")
        removed = []
        with gate.lock(self.paths):
            for row in pending:
                if number not in (None, row["ticket"]):
                    continue
                if (self.paths.receipts / f"{row['outbox_id']}.claim.json").exists():
                    continue
                (self.paths.outbox / f"{row['outbox_id']}.json").unlink(missing_ok=True)
                removed.append(row)
        for row in removed:
            self.store.run("UPDATE sends SET status='not_sent', code='revoked' WHERE ticket=?", row["ticket"])

    def _do_emergency_stop(self, command, payload):
        with self.store.tx():
            self._void_waiting(command["actor"])

    def _do_resume(self, command, payload):
        snapshot = command["ledger"]
        ledger = gate.read_ledger(self.paths)
        if ledger is None or ledger["ledger_id"] != snapshot["ledger_id"] or gate.markers(self.paths):
            raise Refused("revoked")
        if not self._effective()["enabled"]:
            raise Refused("disabled")
        self.store.set_policy(resumed_stop=snapshot["stop"])

    def _do_stop_ticket(self, command, payload):
        number = command["ticket"]
        with self.store.tx():
            self._void_waiting(command["actor"], number)
            self.store.update_ticket(number, paused=1)

    def _do_resume_ticket(self, command, payload):
        number = command["ticket"]
        if not self.store.ticket(number)["paused"]:
            raise Refused("not_allowed")
        self._grant(command, [number])
        self.store.update_ticket(number, paused=0)

    def _patch(self, number):
        return self.store.one("SELECT * FROM approvals WHERE ticket=? AND kind='patch' AND status='active' "
                              "ORDER BY id DESC", number)

    def _approve(self, command, number, kind, binding, vector, **values):
        self.store.insert("approvals", ticket=number, kind=kind, binding_sha=files.digest(binding),
                          vector=json.dumps(vector), command_id=command["command_id"], actor=command["actor"],
                          status="active", at=self.store.now(), **values)

    def _rework_pending(self, ticket):
        """True while review.py may still act on the last rework request."""
        if ticket["reason"] != "rework_requested":
            return False
        row = self.store.one("SELECT command_id FROM commands WHERE ticket=? AND action='rework' "
                             "AND status='accepted' ORDER BY rowid DESC", ticket["number"])
        if row is None:
            return False
        try:
            command = files.read_json(self.paths.commands / f"{row['command_id']}.json", 16384,
                                      keys=_COMMAND_KEYS)
        except (OSError, ValueError):
            return False
        # review.py acts only on the report the request names; a newer report has moved past it.
        if command["payload"].get("report_revision") != ticket["report_revision"]:
            return False
        return gate.check(self.paths, gate.vector(command["ledger"], [ticket["number"]])) is None

    def _require_manual_merge(self, number):
        self.store.update_ticket(number, auto_merge_grant=None)
        self.store.audit("worker", "merge_permission", ticket=number)

    def _limit_auto_merge(self, ticket, command):
        if ticket["auto_merge_grant"]:
            try:
                if not delivery_people.can_merge(self.paths, command):
                    self._require_manual_merge(ticket["number"])
            except delivery_people.Pending:
                # Keep the candidate grant. Both approvals must still pass at merge time.
                pass

    def _do_execute(self, command, payload):
        """Let the Agent work up to the pull request. The project controls automatic replies."""
        number = command["ticket"]
        ticket = self._need_state(number, "tracking")
        if ticket["admin_request_id"]:
            self._require_sources([number])
            if self._issue_problem(number, unchanged=True):
                raise Refused("ticket_changed")
        entry = self._inbox(number)
        report = entry["report"] if entry else {}
        # The Agent may have started, or finished, before this pass.
        if payload["report_revision"] not in (ticket["report_revision"], report.get("revision"),
                                              report.get("decision")):
            raise Refused("report_changed")
        vector = self._grant(command, [number])
        with self.store.tx():
            self.store.void_approvals(number, "execute")
            self._approve(command, number, "execute", [payload["report_revision"]], vector)
            # A proposal never overrides the project switches. An explicit merge remains possible.
            self._limit_auto_merge(ticket, command)

    def _do_approve_patch(self, command, payload):
        number = command["ticket"]
        ticket = self._need_state(number, "patch_pending")
        if self._rework_pending(ticket):
            raise Refused("rework_pending")
        entry = self._inbox(number)
        report = entry["report"] if entry else None
        if (report is None or report["state"] != "review-ready" or report["revision"] != payload["report_revision"]
                or report["patch_sha"] != payload["patch_sha"] or report["main"] != payload["main"]):
            raise Refused("report_changed")
        self._accept_patch(number, entry, self._grant(command, [number]), command)

    def _accept_patch(self, number, entry, vector, command):
        """`command` names who decided: a click on this patch, or the permission it was made under."""
        ticket, report = self.store.ticket(number), entry["report"]
        if ticket["admin_request_id"]:
            self._require_sources([number])
        issue = self._approval_read(f"/issues/{number}")
        labels = {label.get("name") for label in issue.get("labels") or []}
        if (issue.get("state") != "open" or "needs-human" in labels or "pull_request" in issue
                or issue.get("id") != ticket["issue_id"] or issue_digest(issue) != entry["ticket_digest"]
                or ticket["admin_request_id"] and not manual_tickets.check_issue(entry["source"]["admin"], issue)
                or (issue.get("user") or {}).get("id") != flow.ACTOR):
            raise Refused("ticket_changed")
        with self.store.tx():
            self.store.void_approvals(number, "patch")
            self._limit_auto_merge(ticket, command)
            self._approve(command, number, "patch",
                          [report["revision"], report["patch_sha"], report["main"], entry["ticket_digest"]], vector)
            self.store.update_ticket(number, ticket_digest=entry["ticket_digest"], report=json.dumps(report),
                                     report_revision=report["revision"], patch_sha=report["patch_sha"])
            self.store.move(number, "pr_pending", actor=command["actor"], action="approve_patch")
            if ticket["admin_request_id"]:
                return
            draft, text = self.store.draft(number), self._agent_reply(report)
            if draft is None or (text and draft["origin"] != "owner" and draft["text"] != text):
                self._new_draft(number, text or self.frames["completion"], "agent" if text else "template",
                                gate.ticket_counter(gate.read_ledger(self.paths), number, "reply"))

    def _agent_reply(self, report):
        """The Agent's description inside the approved sentence, or None when it breaks a text rule."""
        if not report["reply"]:
            return None
        text = self.frames["completion"].replace(flow.PLACEHOLDER, report["reply"])
        problem = flow.check_text(self.frames["completion"], text)
        return None if problem or flow.needs_description(self.frames["completion"], text) else text

    # --- the one permission --------------------------------------------------------

    def _permit(self, number):
        """The permission the Owner gave for this ticket while nothing has taken it back."""
        permit = self.store.approval(number, "execute")
        if permit is None or self._allowed(json.loads(permit["vector"])):
            return permit
        self.store.void_approvals(number, "execute")
        return None

    def _proceed(self):
        """From a finished patch to its pull request without another click."""
        if self.github is None or not self._live():
            return
        self._each(self._numbers("patch_pending", "pr_pending"), self._proceed_one)

    def _proceed_one(self, number):
        ticket, permit = self.store.ticket(number), self._permit(number)
        # A reason means something already went wrong here: the Owner decides, nothing is tried again.
        if permit is None or ticket["reason"] not in (None, "branch_ready") or not self.gates()["github_write"]:
            return
        try:
            if ticket["state"] == "patch_pending":
                entry = self._inbox(number)
                report = entry["report"] if entry else None
                if (report is None or report["state"] != "review-ready"
                        or permit["binding_sha"] != files.digest([report["decision"]])
                        or not flow.within(report["changed"], report["scope"])):
                    return
                self._require_sources([number])
                self._accept_patch(number, entry, json.loads(permit["vector"]), permit)
            self._create_pr(number, json.loads(permit["vector"]))
            if self.store.ticket(number)["reason"] == "create_not_sent":
                self.store.alert(f"held:{number}:{self.store.now()}", number, "held")
        except (Refused, GitHubError) as problem:
            # GitHub said no: asking again every pass would not change the answer.
            code = "github_error" if isinstance(problem, GitHubError) else problem.code
            if code in TRANSIENT or getattr(problem, "applied_possible", False):
                raise
            state = self.store.ticket(number)["state"]
            if state in ("patch_pending", "pr_pending"):
                self.store.move(number, state, reason=code)
            self.store.alert(f"held:{number}:{self.store.now()}", number, "held")

    # --- repairing CI --------------------------------------------------------------

    def _fixing(self, number):
        return self.store.one("SELECT * FROM fixes WHERE ticket=? AND status IN('requested','sending')", number)

    def _end_fix(self, row, status, code=None):
        self.store.run("UPDATE fixes SET status=?, code=? WHERE request_id=?", status, code, row["request_id"])
        (self.paths.fixes / f"{row['ticket']}.json").unlink(missing_ok=True)
        if status == "failed":
            self.store.alert(f"fix_failed:{row['request_id']}", row["ticket"], "fix_failed")
        ticket = self.store.ticket(row["ticket"])
        if ticket["state"] == "pr_blocked" and ticket["reason"] == "agent_fixing":
            self.store.move(row["ticket"], "pr_blocked", reason="ci_failed")

    def _fixes(self):
        if self.github is None:
            return
        rows = self.store.all("SELECT * FROM fixes WHERE status='requested'")
        self._each([r["ticket"] for r in rows],
                   lambda number: self._fix_result(next(r for r in rows if r["ticket"] == number)))
        if self._live() and self.gates()["github_write"]:
            self._each(self._numbers("pr_blocked"), self._request_fix)

    def _repairable(self, number):
        """(permit, link) when only CI stands between this ticket's own pull request and the Owner's merge."""
        permit, links = self._permit(number), self.store.links(number)
        open_links = [p for p in links if not p["merge_sha"]]
        if permit is None or len(open_links) != 1 or self._patch(number) is None:
            return None
        link = open_links[0]
        reasons = set(json.loads(link["checks"] or "{}").get("reasons", []))
        if (not link["created_by_gd3"] or link["head_sha"] != link["link_head"]
                or len(self.store.linked_tickets(link["number"])) != 1
                or not reasons or not reasons <= flow.CI_FAILURES):
            return None
        return permit, link

    def _request_fix(self, number):
        found = self._repairable(number)
        if found is None or self._fixing(number):
            return
        permit, link = found
        tried = self.store.all("SELECT head, permit FROM fixes WHERE ticket=?", number)
        if link["head_sha"] in {r["head"] for r in tried}:
            return
        if sum(r["permit"] == permit["id"] for r in tried) >= MAX_FIXES:
            self.store.alert(f"fix_exhausted:{number}:{permit['id']}", number, "fix_exhausted")
            return
        checks, report = json.loads(link["checks"]), json.loads(self.store.ticket(number)["report"])
        jobs = self.github.pages(f"/actions/runs/{checks['run_id']}/attempts/{checks['attempt']}/jobs", key="jobs")
        job, step = flow.failed_step(jobs)
        try:
            log = flow.log_excerpt(self.github.job_log(job["id"])) if job else ""
        except GitHubError:
            log = ""
        request_id, vector = uuid.uuid4().hex, json.loads(permit["vector"])
        with self.store.tx():
            self.store.insert("fixes", request_id=request_id, ticket=number, permit=permit["id"], pr=link["number"],
                              head=link["head_sha"], status="requested", at=self.store.now())
            self.store.move(number, "pr_blocked", reason="agent_fixing")
            files.write_json(self.paths.fixes / f"{number}.json", dict(
                schema=1, number=number, request_id=request_id, report_revision=report["revision"],
                patch_sha=report["patch_sha"], changed=report["changed"], step=redact_text(str(step or ""))[:200],
                log=redact_text(log), vector=vector, store_id=self.store.policy()["store_id"], at=int(self.clock())))

    def _answer(self, name, limit, keys, row):
        """What the Agent service wrote about this very request, or None."""
        try:
            value = files.read_json(self.paths.inbox / name, limit, keys=keys)
        except (OSError, ValueError):
            return None
        return value if value["request_id"] == row["request_id"] else None

    def _overdue(self, row, answer):
        limit = FIX_TIMEOUT if answer is None else WORK_TIMEOUT
        return self.clock() - _timestamp(row["at"]) > limit

    def _fix_result(self, row):
        number = row["ticket"]
        found = self._repairable(number)
        if (self.store.ticket(number)["state"] != "pr_blocked" or found is None
                or found[1]["head_sha"] != row["head"] or found[0]["id"] != row["permit"]):
            # Taken back, passed meanwhile, or no longer the head that failed.
            return self._end_fix(row, "void")
        value = self._answer(f"fix-{number}.json", 65536, _FIX_KEYS, row)
        if value is None or value["state"] not in ("done", "failed"):
            return self._end_fix(row, "failed", "timeout") if self._overdue(row, value) else None
        if value["state"] == "failed":
            return self._end_fix(row, "failed", str(value["code"])[:40])
        try:
            return self._push_fix(row, found[1], value, json.loads(found[0]["vector"]))
        except (Refused, GitHubError) as problem:
            code = "github_error" if isinstance(problem, GitHubError) else problem.code
            if code in TRANSIENT or getattr(problem, "applied_possible", False):
                raise
            return self._end_fix(row, "failed", code)

    def _push_fix(self, row, link, value, vector):
        """Commit the Agent's repaired patch on top of the head whose CI failed."""
        number, head = row["ticket"], row["head"]
        report = json.loads(self.store.ticket(number)["report"])
        fixed = dict(report, patch_sha=value["patch_sha"], changed=value["changed"])
        if not flow.within(fixed["changed"], report["scope"]) or fixed["patch_sha"] == report["patch_sha"]:
            raise Refused("patch_paths")
        self._write_gate(vector, [number])
        problem = self._issue_problem(number, unchanged=True)
        if problem:
            raise Refused(problem)
        done = self.store.one("SELECT payload FROM operations WHERE ticket=? AND kind='create_ref' AND status='done' "
                              "ORDER BY rowid DESC", number)
        base = json.loads(done["payload"])["base"]
        _, at_base = self._main_tree(base)
        _, reviewed = self._main_tree(report["main"])
        touched = sorted({*report["changed"], *fixed["changed"]})
        if any((at_base.get(p) or {}).get("sha") != (reviewed.get(p) or {}).get("sha") for p in touched):
            raise Refused("main_changed")
        content = self._patched(number, fixed, at_base)
        head_tree = self.github.get("/git/commits/" + head)["tree"]["sha"]
        entries = []
        for path in touched:
            # A file the repaired patch no longer touches goes back to what main had.
            known = at_base.get(path) or dict(sha=None, mode="100644")
            blob = known["sha"] if path not in content else self.github.post(
                "/git/blobs", {"content": base64.b64encode(content[path]).decode(), "encoding": "base64"})["sha"]
            entries.append({"path": path, "mode": known["mode"], "type": "blob", "sha": blob})
        tree = self.github.post("/git/trees", {"base_tree": head_tree, "tree": entries})["sha"]
        commit = self.github.post("/git/commits", {
            "message": f"Microbig: sửa theo CI cho #{number}\n\nRefs #{number}\nPatch SHA256: {fixed['patch_sha']}",
            "tree": tree, "parents": [head]})["sha"]
        key = f"update_ref:{number}:{head}"
        self._write_gate(vector, [number])
        self._reserve(key, "update_ref", number, link["number"], [number], vector,
                      dict(branch=link["branch"], commit=commit, head=head, request_id=row["request_id"],
                           patch_sha=fixed["patch_sha"], changed=fixed["changed"]))
        self.store.run("UPDATE fixes SET status='sending', new_head=? WHERE request_id=?", commit, row["request_id"])
        # Never forced: GitHub refuses it when anyone else moved the branch.
        status, _ = self._call(key, vector, lambda: self.github.patch(
            "/git/refs/heads/" + link["branch"], {"sha": commit, "force": False}))
        if status == "done":
            self._finish(key, "done")
            self._fix_pushed(number, link["number"], self._operation(key))
        elif status == "not_sent":
            self._end_fix(row, "failed", "not_sent")
        else:
            self.store.alert(f"fix_unknown:{key}", number, "fix_unknown")

    def _operation(self, key):
        return json.loads(self.store.one("SELECT payload FROM operations WHERE op_key=?", key)["payload"])

    def _fix_pushed(self, number, pr, data):
        report = dict(json.loads(self.store.ticket(number)["report"]), patch_sha=data["patch_sha"],
                      changed=data["changed"])
        row = self.store.one("SELECT * FROM fixes WHERE request_id=?", data["request_id"])
        with self.store.tx():
            self.store.run("UPDATE prs SET head_sha=?, files=?, checks='{}' WHERE number=?", data["commit"],
                           json.dumps(data["changed"]), pr)
            self.store.run("UPDATE ticket_prs SET head_sha=?, scope=? WHERE ticket=? AND pr=?", data["commit"],
                           json.dumps(data["changed"]), number, pr)
            self.store.void_approvals(number, "merge", pr)
            self.store.update_ticket(number, report=json.dumps(report), patch_sha=data["patch_sha"])
            self.store.run("UPDATE fixes SET status='applied', at=? WHERE request_id=?", self.store.now(),
                           data["request_id"])
            self.store.clear_alerts(number, "fix_unknown")
            if self.store.ticket(number)["state"] == "pr_blocked":
                self.store.move(number, "ci_wait", action="agent_fix", detail={"pr": pr})
        (self.paths.fixes / f"{row['ticket']}.json").unlink(missing_ok=True)

    def _lagging(self, number, head, link_head):
        """GitHub still shows the head the Agent just moved on from."""
        row = self.store.one("SELECT at FROM fixes WHERE ticket=? AND head=? AND new_head=? AND status='applied'",
                             number, head, link_head)
        return row is not None and self.clock() - _timestamp(row["at"]) <= HEAD_LAG

    def _withdraw(self, number, *, actor="worker", action="state", reason):
        """Back to patch approval: nothing approved for the old patch stays usable."""
        with self.store.tx():
            self.store.run("UPDATE approvals SET status='void' WHERE ticket=? AND status='active'", number)
            for link in self.store.links(number):
                self._forget_clicks(link["number"])
            # An open pull request still carries the old change: its link stays, marked as withdrawn.
            self.store.run("UPDATE ticket_prs SET head_sha='!'||head_sha WHERE ticket=? AND head_sha NOT LIKE '!%'",
                           number)
            self.store.update_ticket(number, auto_merge_grant=None, auto_send_grant=None)
            self.store.move(number, "patch_pending", actor=actor, action=action, reason=reason)

    def _forget_clicks(self, pr):
        """A merge click answers for one set of tickets; once that set changes it is gone for all."""
        for ticket in self.store.linked_tickets(pr):
            self.store.void_approvals(ticket["number"], "merge", pr)

    def _replaced(self, number):
        """The Agent published another finished patch than the one approved."""
        entry, ticket = self._inbox(number), self.store.ticket(number)
        return (entry is not None and entry["report"]["state"] == "review-ready"
                and entry["report"]["revision"] != ticket["report_revision"])

    def _do_rework(self, command, payload):
        number = command["ticket"]
        self._need_state(number, "patch_pending", "pr_blocked", "approval_void")
        self._withdraw(number, actor=command["actor"], action="rework", reason="rework_requested")

    def _do_reject_patch(self, command, payload):
        number = command["ticket"]
        self._need_state(number, "patch_pending")
        with self.store.tx():
            self.store.run("UPDATE approvals SET status='void' WHERE ticket=? AND status='active'", number)
            self.store.move(number, "rejected", actor=command["actor"], action="reject_patch")

    def _do_recheck(self, command, payload):
        number = command["ticket"]
        if "recheck" not in flow.ACTIONS.get(self.store.ticket(number)["state"], ()):
            raise Refused("not_allowed")
        self._recheck.add(number)

    def _do_verify_source(self, command, payload):
        number = command["ticket"]
        self._need_state(number, "reply_held")
        self.store.update_ticket(number, source_sha=None, source_code=None, verify_id=None)
        self.store.move(number, "reply_wait", actor=command["actor"], action="verify_source")

    # --- creating and linking pull requests --------------------------------------

    def _main_tree(self, commit):
        tree = self.github.get("/git/commits/" + commit)["tree"]["sha"]
        value = self.github.get(f"/git/trees/{tree}?recursive=1")
        if value.get("truncated"):
            raise Refused("tree_truncated")
        return tree, {item["path"]: item for item in value["tree"] if item["type"] == "blob"}

    def _head_of_main(self):
        return self.github.get("/git/ref/heads/main")["object"]["sha"]

    def _blob(self, sha):
        value = self.github.get("/git/blobs/" + sha)
        if value.get("encoding") != "base64":
            raise Refused("blob")
        return base64.b64decode(value["content"])

    def _patched(self, number, report, main_files):
        """Apply the approved patch to the current files in an isolated scratch tree."""
        patch = files.read_bytes(self.paths.inbox / f"issue-{number}-{report['patch_sha']}.patch",
                                 PATCH_LIMIT)
        if files.digest(patch) != report["patch_sha"]:
            raise Refused("patch_changed")
        changed = report["changed"]
        for path in changed:
            parts = path.split("/")
            if is_denied(path) or "\\" in path or any(not p or p.startswith(".") for p in parts):
                raise Refused("path_denied")
            if path not in main_files:
                # The one kind of file a patch may add.
                if not flow.NEW_TEST.fullmatch(path):
                    raise Refused("path_denied")
            elif main_files[path]["mode"] not in ("100644", "100755") or (
                    report["scope"] and path not in report["scope"]):
                raise Refused("path_denied")
        for marker in (b"\nrename ", b"\ncopy ", b"new mode ", b"old mode ", b"new file mode",
                       b"deleted file mode", b"GIT binary patch", b"Binary files "):
            if marker in b"\n" + patch:
                raise Refused("patch_shape")
        with tempfile.TemporaryDirectory(prefix="microbig-delivery-") as tmp:
            folder = Path(tmp) / "tree"
            for path in changed:
                target = folder / path
                target.parent.mkdir(parents=True, exist_ok=True)
                if path in main_files:
                    target.write_bytes(self._blob(main_files[path]["sha"]))
            env = {"HOME": tmp, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                   "GIT_CEILING_DIRECTORIES": tmp, "GIT_TERMINAL_PROMPT": "0", "PATH": os.defpath, "LC_ALL": "C"}
            git = "/usr/bin/git"
            if os.name == "nt":
                import shutil

                git = shutil.which("git")
                env.update(SystemRoot=os.environ["SystemRoot"], TEMP=tmp, TMP=tmp)

            def apply(*options):
                return subprocess.run([git, "-c", "core.autocrlf=false", "apply", "--no-index", *options, "-"],
                                      cwd=folder, input=patch, timeout=10, env=env, capture_output=True,
                                      check=True).stdout

            touched = {line.split("\t", 2)[2] for line in apply("--numstat").decode().splitlines()}
            if touched != set(changed):
                raise Refused("patch_paths")
            apply("--whitespace=error", "--check")
            apply("--whitespace=error")
            present = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if not p.is_dir()}
            if present != set(changed):
                raise Refused("patch_paths")
            result = {path: (folder / path).read_bytes() for path in changed}
        for data in result.values():
            if contains_secret(data.decode("utf-8", errors="replace")):
                raise Refused("secret")
        return result

    def _reserve(self, op_key, kind, ticket, pr, tickets, vector, payload, approvals=()):
        """Claim one outward write under the gate lock. Returns the claim id."""
        claim = uuid.uuid4().hex
        with gate.lock(self.paths), self.store.tx():
            if kind == "merge" and not delivery_people.all_can_merge(self.paths, approvals):
                raise Refused("merge_permission")
            if gate.check(self.paths, vector) is not None:
                raise Refused("revoked")
            if not self.gates()["github_merge" if kind == "merge" else "github_write"]:
                raise Refused("gate_closed")
            self._require_sources(tickets)
            row = self.store.one("SELECT * FROM operations WHERE op_key=?", op_key)
            if row and row["status"] not in ("not_sent", "reconciled"):
                raise Refused("operation_pending")
            if row and kind == "merge" and row["status"] == "reconciled":
                raise Refused("operation_pending")
            # A completed claim can precede the next overview. Keep cancellation locked
            # from here until the worker publishes the actual PR or merge outcome.
            for n in tickets:
                path = self.paths.tickets / f"{n}.json"
                if path.exists():
                    view = files.read_json(path, 1 << 20)
                    files.write_json(path, dict(view, cancel_reason="outcome_pending"))
            self.store.replace("operations", op_key=op_key, kind=kind, ticket=ticket, pr=pr,
                               payload=json.dumps(payload), vector=json.dumps(vector), claim=claim,
                               status="reserved", reserved_at=self.store.now())
            files.write_json(self.paths.claims / f"{claim}.json",
                             dict(schema=1, op_key=op_key, kind=kind, tickets=list(tickets),
                                  store=self.store.policy()["store_id"], at=int(self.clock())),
                             exclusive=True)
            self._claimed = self.monotonic()
        return claim

    def _finish(self, op_key, status, result=None):
        row = self.store.one("SELECT claim FROM operations WHERE op_key=?", op_key)
        self.store.run("UPDATE operations SET status=?, finished_at=?, result=? WHERE op_key=?",
                       status, self.store.now(), json.dumps(result), op_key)
        if status != "unknown":
            files.write_json(self.paths.claims / f"{row['claim']}.result.json",
                             dict(schema=1, status=status, at=int(self.clock())))

    def _call(self, op_key, vector, request, *, approvals=()):
        """The one outward call of a claim. Returns (status, value)."""
        if approvals:
            try:
                if not delivery_people.all_can_merge(self.paths, approvals):
                    self._finish(op_key, "not_sent", "merge_permission")
                    return "not_sent", "merge_permission"
            except delivery_people.Pending:
                self._finish(op_key, "not_sent", "admin_unavailable")
                return "not_sent", "admin_unavailable"
        if self.monotonic() - self._claimed > CALL_WINDOW:
            self._finish(op_key, "not_sent", "delayed")
            return "not_sent", None
        if gate.blocked_by(gate.markers(self.paths), vector):
            self._finish(op_key, "not_sent", "revoked")
            return "not_sent", None
        try:
            return "done", request()
        except GitHubError as error:
            status = "unknown" if error.applied_possible else "not_sent"
            self._finish(op_key, status, error.status)
            return status, None
        except (OSError, ValueError, KeyError, TypeError):
            self._finish(op_key, "unknown", "response")
            return "unknown", None

    def _write_gate(self, vector, numbers):
        if not self.gates()["github_write"]:
            raise Refused("gate_closed")
        self._require_sources(numbers)
        if gate.check(self.paths, vector) is not None:
            raise Refused("revoked")

    def _do_create_pr(self, command, payload):
        number = command["ticket"]
        ticket = self._need_state(number, "pr_pending")
        if json.loads(ticket["report"])["patch_sha"] != payload["patch_sha"]:
            raise Refused("not_allowed")
        self._create_pr(number, self._grant(command, [number]))

    def _create_pr(self, number, vector):
        ticket = self._need_state(number, "pr_pending")
        report = json.loads(ticket["report"])
        if self._patch(number) is None:
            raise Refused("not_allowed")
        self._write_gate(vector, [number])
        problem = self._issue_problem(number, unchanged=True)
        if problem:
            raise Refused(problem)
        patch_sha = report["patch_sha"]
        ref_key, pr_key = f"create_ref:{number}:{patch_sha}", f"create_pr:{number}:{patch_sha}"
        branch = f"microbig-delivery/{number}-{patch_sha[:8]}"
        done = self.store.one("SELECT * FROM operations WHERE op_key=? AND status='done'", ref_key)
        if done:
            commit = json.loads(done["payload"])["commit"]
        else:
            main = self._head_of_main()
            tree, current = self._main_tree(main)
            _, reviewed = self._main_tree(report["main"])
            if any((current.get(p) or {}).get("sha") != (reviewed.get(p) or {}).get("sha")
                   for p in report["changed"]):
                self.store.move(number, "approval_void", reason="main_changed")
                raise Refused("main_changed")
            content = self._patched(number, report, current)
            self._write_gate(vector, [number])
            entries = []
            for path, data in sorted(content.items()):
                blob = self.github.post("/git/blobs",
                                        {"content": base64.b64encode(data).decode(), "encoding": "base64"})
                entries.append({"path": path, "mode": (current.get(path) or {}).get("mode", "100644"), "type": "blob", "sha": blob["sha"]})
            new_tree = self.github.post("/git/trees", {"base_tree": tree, "tree": entries})["sha"]
            commit = self.github.post("/git/commits", {
                "message": f"Microbig: thay đổi cho #{number}\n\nRefs #{number}\nPatch SHA256: {patch_sha}",
                "tree": new_tree, "parents": [main]})["sha"]
            self._write_gate(vector, [number])
            self._reserve(ref_key, "create_ref", number, None, [number], vector,
                          {"commit": commit, "branch": branch, "base": main})
            self.store.move(number, "pr_creating")
            status, _ = self._call(ref_key, vector, lambda: self.github.post(
                "/git/refs", {"ref": "refs/heads/" + branch, "sha": commit}))
            if status != "done":
                return self._create_failed(number, status)
            self._finish(ref_key, "done")
        base = json.loads(self.store.one("SELECT payload FROM operations WHERE op_key=?", ref_key)["payload"])["base"]
        try:
            self._write_gate(vector, [number])
            # What is on record for this branch before the request is sent cannot be what the request makes.
            before = [r["number"] for r in self.store.all("SELECT number FROM prs WHERE branch=?", branch)]
            self._reserve(pr_key, "create_pr", number, None, [number], vector,
                          {"commit": commit, "branch": branch, "base": base, "before": before})
        except (Refused, gate.LockBusy):
            self.store.move(number, "pr_pending", reason="create_not_sent")
            raise
        self.store.move(number, "pr_creating")
        body = flow.pr_body(number, report)
        status, value = self._call(pr_key, vector, lambda: self.github.post(
            "/pulls", {"title": f"Microbig: thay đổi cho #{number}", "body": body, "head": branch, "base": "main"}))
        if status != "done":
            return self._create_failed(number, status)
        self._finish(pr_key, "done", value["number"])
        self._link_created(number, value["number"], commit, base, branch)

    def _create_failed(self, number, status):
        if status == "unknown":
            self.store.alert(f"pr_unknown:{number}:{self.store.now()}", number, "pr_unknown")
            self.store.move(number, "pr_unknown", reason="create_unknown")
        else:
            self.store.move(number, "pr_pending", reason="create_not_sent")

    def _link_created(self, number, pr, commit, base, branch):
        report = json.loads(self.store.ticket(number)["report"])
        with self.store.tx():
            self.store.replace("prs", number=pr, head_sha=commit, base_sha=base, branch=branch, state="open",
                               created_by_gd3=1, auto_eligible=1, files=json.dumps(report["changed"]))
            self.store.replace("ticket_prs", ticket=number, pr=pr, head_sha=commit,
                               scope=json.dumps(report["changed"]))
            self._leave_old_links(number, pr)
            self.store.clear_alerts(number, "held")
            if self.store.ticket(number)["state"] in ("pr_pending", "pr_creating", "pr_unknown"):
                self.store.move(number, "ci_wait", action="link_pr", detail={"pr": pr})

    def _read_pr(self, number):
        pr = self._approval_read(f"/pulls/{number}")
        if pr.get("number") != number:
            raise Refused("pr_unreadable")
        return pr

    def _leave_old_links(self, number, keep):
        """A replaced pull request of its own no longer binds the ticket; a shared one still does."""
        self.store.run("DELETE FROM ticket_prs WHERE ticket=? AND pr!=? AND head_sha LIKE '!%' AND NOT EXISTS("
                       "SELECT 1 FROM ticket_prs o WHERE o.pr=ticket_prs.pr AND o.ticket!=ticket_prs.ticket)",
                       number, keep)

    def _release_withdrawn(self, linked, head, changed):
        """A withdrawn ticket leaves a shared PR once a new head holds no file that is only its own."""
        left = False
        for ticket in linked:
            if not ticket["link_head"].startswith("!") or ticket["link_head"][1:] == head:
                continue
            others = [json.loads(t["scope"]) for t in linked if t["number"] != ticket["number"]]
            own = set(json.loads(ticket["scope"])) - set().union(*others) if others else set()
            if others and not own & set(changed):
                self.store.run("DELETE FROM ticket_prs WHERE ticket=? AND pr=?", ticket["number"], ticket["pr"])
                left = True
        return left

    def _pr_files(self, number):
        items = self.github.pages(f"/pulls/{number}/files")
        names = set()
        for item in items:
            names.add(item["filename"])
            if item.get("previous_filename"):
                names.add(item["previous_filename"])
        return sorted(names)

    def _do_link_pr(self, command, payload):
        number = command["ticket"]
        self._need_state(number, *LINK_STATES)
        approval = self._patch(number)
        if approval is None:
            raise Refused("not_allowed")
        self._grant(command, [number])
        report = json.loads(self.store.ticket(number)["report"])
        pr = self._read_pr(payload["pr"])
        head = pr.get("head") or {}
        if (pr.get("state") != "open" or (pr.get("base") or {}).get("ref") != "main"
                or (head.get("repo") or {}).get("full_name") != flow.REPO):
            raise Refused("pr_unusable")
        changed = self._pr_files(pr["number"])
        if not flow.linkable(changed, report["changed"]):
            raise Refused("pr_unrelated")
        with self.store.tx():
            existing = self.store.one("SELECT * FROM prs WHERE number=?", pr["number"])
            if existing:
                self.store.run("UPDATE prs SET auto_eligible=0 WHERE number=?", pr["number"])
            else:
                self.store.insert("prs", number=pr["number"], head_sha=head["sha"], base_sha=pr["base"]["sha"],
                                  branch=head["ref"], state="open", created_by_gd3=0, auto_eligible=0,
                                  files=json.dumps(changed))
            # The Owner named the pull request: an unanswered attempt to create one is settled by that.
            self.store.run("UPDATE operations SET status='reconciled' WHERE ticket=? AND status='unknown' "
                           "AND kind IN('create_ref','create_pr')", number)
            self.store.clear_alerts(number, "pr_ambiguous")
            self._forget_clicks(pr["number"])
            self.store.replace("ticket_prs", ticket=number, pr=pr["number"], head_sha=head["sha"],
                               scope=json.dumps(report["changed"]))
            self._leave_old_links(number, pr["number"])
            self._drop_reply(number)
            self.store.run("DELETE FROM releases WHERE ticket=?", number)
            self.store.move(number, "ci_wait", actor=command["actor"], action="link_pr",
                            detail={"pr": pr["number"]})

    def _drop_reply(self, number):
        self.store.void_approvals(number, "reply")
        self._drop_outbox(number)

    def _linked_ready(self, command, payload):
        """Every linked ticket of a shared PR, each confirmed at its current revision."""
        linked = self.store.linked_tickets(payload["pr"])
        listed = {item["number"]: item["revision"] for item in payload["tickets"]}
        if command["ticket"] not in listed or set(listed) != {t["number"] for t in linked}:
            raise Refused("tickets_incomplete")
        for ticket in linked:
            if ticket["revision"] != listed[ticket["number"]]:
                raise Refused("revision_changed")
            if ticket["paused"] or self._patch(ticket["number"]) is None:
                raise Refused("shared_blocked")
        return linked

    def _do_approve_head(self, command, payload):
        linked = self._linked_ready(command, payload)
        self._need_state(command["ticket"], "approval_void")
        numbers = [t["number"] for t in linked]
        self._grant(command, numbers)
        pr = self._read_pr(payload["pr"])
        if (pr.get("state") != "open" or pr["head"]["sha"] != payload["head_sha"]
                or self._head_of_main() != payload["base_sha"]):
            raise Refused("head_changed")
        with self.store.tx():
            for ticket in linked:
                self.store.run("UPDATE ticket_prs SET head_sha=? WHERE ticket=? AND pr=?",
                               payload["head_sha"], ticket["number"], payload["pr"])
                self.store.move(ticket["number"], "ci_wait", actor=command["actor"], action="approve_head")
            self.store.run("UPDATE prs SET head_sha=?, base_sha=?, auto_eligible=0 WHERE number=?",
                           payload["head_sha"], payload["base_sha"], payload["pr"])

    def _do_merge(self, command, payload):
        if not delivery_people.can_merge(self.paths, command):
            raise Refused("revoked")
        linked = self._linked_ready(command, payload)
        self._need_state(command["ticket"], "merge_wait")
        if not self.gates()["github_merge"]:
            raise Refused("gate_closed")
        numbers = [t["number"] for t in linked]
        vector = self._grant(command, numbers)
        if any(t["state"] not in ("merge_wait", "merge_queued") or t["link_head"] != payload["head_sha"]
               for t in linked):
            raise Refused("shared_blocked")
        with self.store.tx():
            for ticket in linked:
                self.store.void_approvals(ticket["number"], "merge", payload["pr"])
                self._approve(command, ticket["number"], "merge",
                              [payload["pr"], payload["head_sha"], payload["base_sha"]], vector,
                              pr=payload["pr"], head_sha=payload["head_sha"], base_sha=payload["base_sha"])
                self.store.move(ticket["number"], "merge_queued", actor=command["actor"], action="merge")

    # --- reply commands --------------------------------------------------------

    def _new_draft(self, number, text, origin, reply_seq, *, at=None):
        current = self.store.draft(number)
        self.store.insert("drafts", ticket=number, revision=current["revision"] + 1 if current else 1,
                          text=text, draft_sha=files.digest(text), origin=origin, reply_seq=reply_seq,
                          at=at or self.store.now())

    def _restamp(self, number, command):
        """Admin advanced the reply counter; keep the unchanged draft usable for a new approval."""
        draft = self.store.draft(number)
        counter = gate.ticket_counter(command["ledger"], number, "reply")
        if draft and draft["reply_seq"] != counter:
            self._new_draft(number, draft["text"], draft["origin"], counter, at=draft["at"])

    def _do_edit_draft(self, command, payload):
        number = command["ticket"]
        ticket = self._need_state(number, *EDIT_STATES)
        self._grant(command, [number])
        draft = self.store.draft(number)
        if draft is None or draft["revision"] != payload["draft_revision"]:
            raise Refused("draft_changed")
        problem = flow.check_text(self.frames["completion"], payload["text"])
        if problem:
            raise Refused("text_" + problem)
        with self.store.tx():
            if ticket["state"] in ("reply_wait", "reply_queued"):
                self.store.void_approvals(number, "reply")
                self.store.update_ticket(number, auto_send_grant=None)
                self._unqueue(number, command["actor"])
            self._new_draft(number, payload["text"], "owner",
                            gate.ticket_counter(command["ledger"], number, "reply"))

    def _do_approve_send(self, command, payload):
        number = command["ticket"]
        ticket = self._need_state(number, "reply_wait")
        draft = self.store.draft(number)
        if (draft is None or draft["revision"] != payload["draft_revision"]
                or draft["draft_sha"] != payload["draft_sha"]
                or draft["reply_seq"] != gate.ticket_counter(command["ledger"], number, "reply")
                or flow.needs_description(self.frames["completion"], draft["text"])):
            raise Refused("draft_changed")
        if ticket["source_sha"] != payload["source_sha"] or ticket["source_sha"] is None:
            raise Refused("source_changed")
        release = self.store.one("SELECT * FROM releases WHERE ticket=? AND status='ready'", number)
        if release is None:
            raise Refused("release_not_ready")
        if self._followups_open(number) != 0:
            raise Refused("content_open")
        vector = self._grant(command, [number], reply=draft["reply_seq"])
        with self.store.tx():
            self.store.void_approvals(number, "reply")
            self._approve(command, number, "reply",
                          [draft["draft_sha"], ticket["source_sha"], release["final_sha"],
                           ticket["chat_id"], ticket["message_id"], ticket["topic_id"]],
                          vector, draft_revision=draft["revision"])
            self.store.move(number, "reply_queued", actor=command["actor"], action="approve_send")

    def _do_skip(self, command, payload):
        self._close_reply(command, "skipped", payload["note"])

    def _do_self_replied(self, command, payload):
        self._close_reply(command, "self_replied",
                          f"message {payload['message_id']}: {payload['note']}")

    def _close_reply(self, command, state, note):
        number = command["ticket"]
        self._need_state(number, "reply_wait", "reply_held", "reply_hold_final")
        with self.store.tx():
            self._drop_reply_grant(number)
            self.store.move(number, state, actor=command["actor"], action=state,
                            detail={"note": note[:500] if not contains_secret(note) else "[lược]"})

    def _drop_reply_grant(self, number):
        self.store.void_approvals(number, "reply")
        self.store.update_ticket(number, auto_send_grant=None)
        self._drop_outbox(number)

    # --- reconciliation --------------------------------------------------------

    def _do_reconcile(self, command, payload):
        number, key, seen = command["ticket"], payload["op_key"], payload["observed"] == "done"
        ticket = self.store.ticket(number)
        if key.startswith("send:"):
            return self._reconcile_send(command, ticket, key, seen, payload.get("message_id"))
        if key.startswith("deploy:"):
            merge_sha = key[7:]
            linked = self.store.one("SELECT 1 FROM deployments d JOIN ticket_prs t ON t.pr=d.pr "
                                    "WHERE t.ticket=? AND d.merge_sha=?", number, merge_sha)
            if not linked or seen or key not in {op["op_key"] for op in self._operations(ticket)}:
                raise Refused("not_allowed")
            self.store.run("DELETE FROM deploy_slot WHERE merge_sha=?", merge_sha)
            return None
        row = self.store.one("SELECT * FROM operations WHERE op_key=?", key)
        if row is None or row["status"] != "unknown":
            raise Refused("not_allowed")
        if row["kind"] == "merge":
            if number not in {t["number"] for t in self.store.linked_tickets(row["pr"])}:
                raise Refused("not_allowed")
        elif row["ticket"] != number:
            raise Refused("not_allowed")
        if seen:
            if not self._confirm(row):
                raise Refused("not_confirmed")
            return None
        if self._confirm(row):
            raise Refused("observed_done")
        with self.store.tx():
            self._finish(key, "reconciled", "not_seen")
            if row["kind"] == "merge":
                self.store.run("DELETE FROM deploy_slot WHERE pr=?", row["pr"])
                for linked in self.store.linked_tickets(row["pr"]):
                    if linked["state"] in ("merging", "merge_unknown"):
                        self.store.void_approvals(linked["number"], "merge", row["pr"])
                        self.store.move(linked["number"], "merge_hold", actor=command["actor"],
                                        action="reconcile", reason="merge_not_seen")
            elif row["kind"] == "update_ref":
                fix = self._fixing(number)
                if fix:
                    self._end_fix(fix, "failed", "not_seen")
            else:
                # The reason keeps an automatic step from sending it again; the Owner can still ask for it.
                self.store.move(number, "pr_pending", actor=command["actor"], action="reconcile",
                                reason="create_not_seen")

    def _reconcile_send(self, command, ticket, key, seen, message_id):
        number = ticket["number"]
        if key != f"send:{number}" or ticket["state"] != "reply_unknown":
            raise Refused("not_allowed")
        with self.store.tx():
            if seen:
                if not message_id:
                    raise Refused("receipt_required")
                self.store.run("UPDATE sends SET status='sent', code='manual', message_id=?, at=? WHERE ticket=?",
                               message_id, self.store.now(), number)
                self.store.move(number, "replied", actor=command["actor"], action="reconcile",
                                detail={"receipt": "manual", "message_id": message_id})
            else:
                self.store.move(number, "reply_hold_final", actor=command["actor"], action="reconcile",
                                reason="send_not_seen")
            self.store.clear_alerts(number, "reply_unknown")

    def _confirm(self, row):
        """Read-only look for the result of an unfinished write. True once recorded as done."""
        data = json.loads(row["payload"])
        if row["kind"] == "create_ref":
            try:
                ref = self.github.get("/git/ref/heads/" + data["branch"])
            except GitHubError as error:
                if error.status == 404:
                    return False
                raise
            if ref["object"]["sha"] != data["commit"]:
                return False
            self._finish(row["op_key"], "done")
            if self.store.ticket(row["ticket"])["state"] in ("pr_unknown", "pr_creating"):
                self.store.move(row["ticket"], "pr_pending", reason="branch_ready")
            return True
        if row["kind"] == "create_pr":
            owner = flow.REPO.split("/")[0]
            # Every page, or an error: "none" may only be said after reading the whole list.
            found = self.github.pages(f"/pulls?state=all&base=main&head={owner}:{data['branch']}")
            # A pull request the Owner has meanwhile linked elsewhere still counts. Only one that was on record
            # before the request and is no longer open is history.
            ours = [p for p in found if (p["head"].get("repo") or {}).get("full_name") == flow.REPO
                    and not (p["number"] in data.get("before", []) and p.get("state") != "open")]
            match = [p for p in ours if p["head"]["sha"] == data["commit"]]
            if not ours:
                return False
            recorded = any(self.store.one("SELECT 1 FROM prs WHERE number=?", p["number"]) for p in ours)
            if recorded or len(match) != 1:
                # No certain result, or one that already serves a ticket: neither done nor absent, and nothing
                # recorded about it changes. The Owner links the right one.
                self.store.alert(f"pr_ambiguous:{row['op_key']}", row["ticket"], "pr_ambiguous")
                raise Refused("ambiguous")
            self._finish(row["op_key"], "done", match[0]["number"])
            self.store.clear_alerts(row["ticket"], "pr_ambiguous")
            self._link_created(row["ticket"], match[0]["number"], data["commit"], data["base"], data["branch"])
            return True
        if row["kind"] == "update_ref":
            if self.github.get("/git/ref/heads/" + data["branch"])["object"]["sha"] != data["commit"]:
                return False
            self._finish(row["op_key"], "done")
            self._fix_pushed(row["ticket"], row["pr"], data)
            return True
        pr = self._read_pr(row["pr"])
        if not pr.get("merged"):
            return False
        self._finish(row["op_key"], "done", pr.get("merge_commit_sha"))
        self._merged(pr)
        return True

    def _unknown_operations(self):
        if self.github is None:
            return
        rows = self.store.all("SELECT * FROM operations WHERE status='unknown' ORDER BY reserved_at")

        def look(key):
            self._confirm(next(r for r in rows if r["op_key"] == key))

        self._each([row["op_key"] for row in rows], look)

    # --- intake ----------------------------------------------------------------

    def _refresh(self):
        self._each([row["number"] for row in self.store.all("SELECT number FROM tickets")], self._refresh_one)

    def _refresh_one(self, number):
        entry = self._inbox(number)
        ticket = self.store.ticket(number)
        if entry is None:
            return
        report = entry["report"]
        if report["state"] in flow.CANCEL_STATES and (
                ticket["state"] not in flow.FINAL_STATES or ticket["state"] == "cancelling"):
            if ticket["state"] != report["state"]:
                with self.store.tx():
                    self._void_waiting("worker", number)
                    self.store.update_ticket(number, paused=1)
                    self.store.move(number, report["state"])
            return
        if ticket["state"] in flow.FINAL_STATES or gate.cancelled(self.paths, number):
            return
        values = {}
        if ticket["state"] == "pr_pending" and self._replaced(number):
            self._withdraw(number, reason="report_changed")
            ticket = self.store.ticket(number)
        if ticket["state"] in ("tracking", "patch_pending"):
            values.update(report=json.dumps(report), report_revision=report["revision"],
                          patch_sha=report["patch_sha"], ticket_digest=entry["ticket_digest"] or "")
        if any(ticket[k] != v for k, v in values.items()):
            self.store.update_ticket(number, **values)
        rework = report["rework_command"] and self.store.one(
            "SELECT 1 FROM commands WHERE command_id=? AND ticket=? AND action='rework' AND status='accepted'",
            report["rework_command"], number)
        state = self.store.ticket(number)["state"]
        if state == "tracking" and report["state"] == "review-ready":
            self.store.move(number, "patch_pending")
        elif state == "patch_pending" and report["state"] != "review-ready":
            self.store.move(number, "tracking", reason="rework_running" if rework else None)

    def _admit(self):
        """Take over tickets created while GĐ3 was on. Earlier ones are never adopted."""
        if not self._live() or gate.markers(self.paths):
            return
        activation = self.store.one("SELECT * FROM activations WHERE disabled_at IS NULL ORDER BY id DESC")
        if activation is None or activation["generation"] != self.route["generation"]:
            return
        known = {row["number"] for row in self.store.all("SELECT number FROM tickets")}
        numbers = []
        for name in files.names(self.paths.inbox):
            stem = name[6:-5]
            if name.startswith("issue-") and stem.isdigit() and int(stem) not in known:
                numbers.append(int(stem))
        self._each(sorted(numbers), lambda number: self._admit_one(number, activation))

    def _admit_one(self, number, activation):
        entry = self._inbox(number)
        if (entry is None or entry["generation"] != activation["generation"] or number <= activation["floor"]
                or entry["report"]["state"] in flow.CANCEL_STATES or gate.cancelled(self.paths, number)
                or self.clock() - entry["at"] > INBOX_MAX_AGE):
            return
        # The message and its ticket must both fall inside this activation.
        start, end = _timestamp(activation["enabled_at"]), self.clock() + 60
        for text in (entry["source"].get("received_at"), entry["gd1_created_at"]):
            moment = _timestamp(text)
            if moment is None or not start <= moment <= end:
                return
        report, source = entry["report"], entry["source"]
        admin = source.get("admin")
        request = admin["request_id"] if admin else None
        if self.store.one("SELECT 1 FROM tickets WHERE issue_id=? OR (chat_id=? AND message_id=?) OR admin_request_id=?",
                          entry["issue_id"], source.get("chat_id"), source.get("message_id"), request):
            return
        if admin and (self.github is None or not manual_tickets.check_issue(admin, self.github.get(f"/issues/{number}"))):
            return
        ledger, state, policy = gate.read_ledger(self.paths), gate.read_state(self.paths), self.store.policy()
        now = gate.effective(state, ledger)
        grants = dict(auto_merge_grant=None, auto_send_grant=None)
        if now["auto_merge"]:
            grants["auto_merge_grant"] = json.dumps(
                gate.vector(ledger, [number], auto_merge_off=policy["auto_merge_off"]))
        if now["auto_send"] and not admin:
            grants["auto_send_grant"] = json.dumps(
                gate.vector(ledger, [number], auto_send_off=policy["auto_send_off"]))
        stamp = self.store.now()
        with self.store.tx():
            self.store.insert("tickets", number=number, activation_id=activation["id"], issue_id=entry["issue_id"],
                              chat_id=source.get("chat_id"), message_id=source.get("message_id"), admin_request_id=request,
                              state="patch_pending" if report["state"] == "review-ready" else "tracking",
                              ticket_digest=entry["ticket_digest"] or "", report=json.dumps(report),
                              report_revision=report["revision"], patch_sha=report["patch_sha"],
                              created_at=stamp, updated_at=stamp, **grants)
            self.store.audit("worker", "admit", ticket=number)

    # --- pull requests and CI --------------------------------------------------

    def _pulls(self):
        if self.github is None:
            return
        rows = self.store.all("SELECT DISTINCT t.pr FROM ticket_prs t JOIN prs p ON p.number=t.pr "
                              "JOIN tickets k ON k.number=t.ticket WHERE p.merge_sha IS NULL")
        wanted = []
        for row in rows:
            states = {t["state"] for t in self.store.linked_tickets(row["pr"])
                      if not gate.cancelled(self.paths, t["number"])}
            if states & set(PR_STATES):
                wanted.append(row["pr"])
        self._each(wanted, self._pull)

    def _same_run(self, run):
        """GitHub's current word on the run whose jobs were just read."""
        current = self.github.get(f"/actions/runs/{run['id']}")
        keys = ("id", "run_attempt", "status", "conclusion", "head_sha")
        return current if any(current.get(k) != run.get(k) for k in keys) else None

    def _pull_facts(self, pr):
        """Everything a merge decision needs, read now."""
        head = pr["head"]["sha"]
        reviews = self.github.pages(f"/pulls/{pr['number']}/reviews")
        compare = self.github.get(f"/compare/main...{head}")
        runs = self.github.pages(f"/actions/workflows/{flow.WORKFLOW_ID}/runs?head_sha={head}&event=pull_request",
                                 key="workflow_runs")
        run = flow.select_run(runs, pr)
        jobs = None
        if run and run.get("status") == "completed":
            jobs = self.github.pages(f"/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs", key="jobs")
        main = (compare.get("base_commit") or {}).get("sha")
        newer = run and self._same_run(run)
        if newer:
            run, jobs = newer, None
        reasons = flow.pr_reasons(pr) + (flow.ci_reasons(run, jobs) if not newer else
                                         ["ci_running" if run.get("status") != "completed" else "ci_changed"])
        if not _SHA1(main):
            main = None
            reasons.append("main_unknown")
        if compare.get("behind_by") != 0:
            reasons.append("behind_main")
        if flow.changes_requested(reviews):
            reasons.append("changes_requested")
        return reasons, run, main

    def _pull(self, number):
        pr = self._read_pr(number)
        if pr.get("merged"):
            return self._merged(pr)
        linked = self.store.linked_tickets(number)
        row = self.store.one("SELECT * FROM prs WHERE number=?", number)
        changed = self._pr_files(number)
        if self._release_withdrawn([dict(t, pr=number) for t in linked], pr["head"]["sha"], changed):
            linked = self.store.linked_tickets(number)
        # Only now, when GitHub has said the pull request is not merged.
        for ticket in linked:
            number_of = ticket["number"]
            if (ticket["state"] in PR_STATES and ticket["state"] not in ("merging", "merge_unknown")
                    and self._patch(number_of) and self._replaced(number_of)):
                self._withdraw(number_of, reason="report_changed")
        linked = self.store.linked_tickets(number)
        reasons, run, main = self._pull_facts(pr)
        scopes = [json.loads(t["scope"]) for t in linked
                  if t["state"] != "rejected" and self._patch(t["number"])]
        if flow.uncovered(changed, scopes):
            reasons.append("uncovered_files")
        if any(t["paused"] or t["state"] not in PR_STATES for t in linked):
            reasons.append("shared_blocked")
        for ticket in linked:
            if ticket["state"] in PR_STATES and self._patch(ticket["number"]):
                problem = self._issue_problem(ticket["number"], unchanged=False) or (
                    self.route and self._source_problem(ticket["number"]))
                if problem:
                    reasons.append(problem)
        head = pr["head"]["sha"]
        state = "open" if pr.get("state") == "open" else "closed"
        compared = [head, main, [t["number"] for t in linked]]
        differs = self._differs(row, linked, compared) if main else {}
        self.store.run("UPDATE prs SET base_sha=?, head_sha=?, state=?, files=?, checks=?, checked_at=? "
                       "WHERE number=?", main or row["base_sha"], head, state, json.dumps(changed),
                       json.dumps(dict(reasons=reasons, uncovered=flow.uncovered(changed, scopes),
                                       compared=compared, differs=differs,
                                       run_id=run and run.get("id"), attempt=run and run.get("run_attempt"))),
                       self.store.now(), number)
        for ticket in linked:
            if ticket["state"] in PR_STATES and ticket["state"] not in ("merging", "merge_unknown"):
                self._pull_state(ticket, row, head, reasons)

    def _differs(self, row, linked, compared):
        """Per ticket, files where the pull request is not exactly the approved patch on main.

        Shown to the Owner before a merge.  Read again only when the head, main or the tickets change.
        """
        previous = json.loads(row["checks"] or "{}")
        if previous.get("compared") == compared:
            return previous.get("differs", {})
        head, main, _ = compared
        at_main, at_head = self._main_tree(main)[1], self._main_tree(head)[1]
        result = {}
        for ticket in linked:
            number = ticket["number"]
            if not self._patch(number):
                continue
            report = json.loads(ticket["report"])
            try:
                expected = self._patched(number, report, at_main)
            except (Refused, subprocess.SubprocessError, FileNotFoundError):
                result[str(number)] = sorted(report["changed"])
                continue
            other = [path for path, data in sorted(expected.items())
                     if path not in at_head or self._blob(at_head[path]["sha"]) != data]
            if other:
                result[str(number)] = other
        return result

    def _pull_state(self, ticket, row, head, reasons):
        number = ticket["number"]
        if head != ticket["link_head"]:
            if self._lagging(number, head, ticket["link_head"]):
                return
            self.store.void_approvals(number, "merge", row["number"])
            self.store.move(number, "approval_void", reason="head_changed")
            return
        if ticket["state"] in ("approval_void", "merge_hold"):
            return
        others = [p for p in self.store.links(number) if p["number"] != row["number"] and not p["merge_sha"]]
        if any(p["head_sha"] != p["link_head"] for p in others):
            return
        for other in others:
            reasons = reasons + json.loads(other["checks"] or "{}").get("reasons", [])
        if reasons and set(reasons) <= {"ci_running", "ci_missing"}:
            self.store.move(number, "ci_wait", reason=reasons[0])
        elif reasons:
            busy = set(reasons) <= flow.CI_FAILURES and self._fixing(number)
            self.store.move(number, "pr_blocked", reason="agent_fixing" if busy else reasons[0])
        else:
            self.store.clear_alerts(number, "fix_failed", "fix_exhausted")
            queued = any(self.store.approval(number, "merge", p["number"])
                         for p in self.store.links(number) if not p["merge_sha"])
            self.store.move(number, "merge_queued" if queued else "merge_wait")

    def _merge_checked(self, row, head, merge_sha):
        """(parents, whether main received exactly the checked content on the checked base)."""
        claimed = self.store.one("SELECT payload FROM operations WHERE op_key=?", f"merge:{row['number']}:{head}")
        checked = self.store.one("SELECT base_sha FROM approvals WHERE kind='merge' AND pr=? "
                                 "AND status IN('active','used') ORDER BY id DESC", row["number"])
        base = (json.loads(claimed["payload"])["base"] if claimed
                else checked["base_sha"] if checked else row["base_sha"])
        commit = self.github.get("/git/commits/" + merge_sha)
        head_tree = self.github.get("/git/commits/" + head)["tree"]["sha"]
        parents = [p["sha"] for p in commit["parents"]]
        # GitHub's "Squash and merge" leaves one parent, "Merge pull request" the base and the head.
        return parents, parents in ([base], [base, head]) and commit["tree"]["sha"] == head_tree

    def _merged(self, pr):
        """Record a merge, whoever made it, and whether it is exactly what was checked."""
        number, merge_sha = pr["number"], pr.get("merge_commit_sha")
        row = self.store.one("SELECT * FROM prs WHERE number=?", number)
        if row is None or row["merge_sha"] or not flow.SHA1.fullmatch(str(merge_sha)):
            return
        linked = self.store.linked_tickets(number)
        head = pr["head"]["sha"]
        parents, base_ok = self._merge_checked(row, head, merge_sha)
        head_ok = all(head == t["link_head"] for t in linked)
        with self.store.tx():
            self.store.run("UPDATE prs SET state='merged', head_sha=?, merge_sha=?, merge_parent=?, base_ok=?, "
                           "head_ok=?, merged_at=? WHERE number=?", head, merge_sha, ",".join(parents),
                           int(base_ok), int(head_ok), pr.get("merged_at") or self.store.now(), number)
            self.store.run("INSERT OR IGNORE INTO deployments(merge_sha,pr,proofs,status,first_seen) "
                           "VALUES(?,?,?,'waiting',?)", merge_sha, number,
                           json.dumps(dict.fromkeys(flow.PROOFS, "wait")), self.store.now())
            self.store.run("UPDATE approvals SET status='used' WHERE kind='merge' AND pr=? AND status='active'",
                           number)
            for ticket in linked:
                if ticket["state"] in flow.FINAL_STATES:
                    continue
                if any(not p["merge_sha"] for p in self.store.links(ticket["number"])):
                    # Other pull requests of this ticket are still open: go back to reading them.
                    if ticket["state"] in ("merging", "merge_unknown"):
                        self.store.move(ticket["number"], "ci_wait", action="merged", detail={"pr": number})
                    continue
                self.store.move(ticket["number"], "deploy_wait", action="merged", detail={"pr": number})

    # --- merging ---------------------------------------------------------------

    def _merges(self):
        if self.github is None or not self._live() or not self.gates()["github_merge"]:
            return
        if self.store.one("SELECT 1 FROM deploy_slot"):
            return
        queued = self._numbers("merge_queued") + [
            n for n in self._numbers("merge_wait") if self.store.ticket(n)["auto_merge_grant"]]
        self._each(queued, self._merge)

    def _deny_merge(self, linked, pr):
        with self.store.tx():
            for t in linked:
                number = t["number"]
                self.store.void_approvals(number, "merge", pr)
                self._require_manual_merge(number)
                self._unqueue(number, "worker")

    def _merge_plan(self, number):
        """The one PR to merge for this ticket, with the authority it rests on."""
        ticket = self.store.ticket(number)
        for link in self.store.links(number):
            if link["merge_sha"]:
                continue
            linked = self.store.linked_tickets(link["number"])
            if ticket["state"] == "merge_queued":
                approvals = [self.store.approval(t["number"], "merge", link["number"]) for t in linked]
                if not approvals or any(a is None or a["head_sha"] != link["link_head"] for a in approvals):
                    continue
                if not delivery_people.all_can_merge(self.paths, approvals):
                    self._deny_merge(linked, link["number"])
                    return None
                return link, linked, json.loads(approvals[0]["vector"]), approvals[0]["base_sha"], False, approvals
            grant = ticket["auto_merge_grant"]
            if (grant and link["auto_eligible"] and link["created_by_gd3"] and len(linked) == 1
                    and link["head_sha"] == link["link_head"] and self._effective()["auto_merge"]):
                approvals = [self._patch(number)]
                permit = self.store.approval(number, "execute")
                if permit:
                    approvals.append(permit)
                if not delivery_people.all_can_merge(self.paths, approvals):
                    self._deny_merge(linked, link["number"])
                    return None
                return link, linked, json.loads(grant), link["base_sha"], True, approvals
        return None

    def _merge(self, number):
        if self.store.one("SELECT 1 FROM deploy_slot"):
            return
        try:
            plan = self._merge_plan(number)
        except delivery_people.Pending:
            return
        if plan is None:
            return
        link, linked, vector, base, automatic, approvals = plan
        pr_number, head = link["number"], link["link_head"]
        if not self._allowed(vector) or any(t["paused"] for t in linked):
            return
        pr = self._read_pr(pr_number)
        if pr.get("merged"):
            return self._merged(pr)
        reasons, run, main = self._pull_facts(pr)
        scopes = [json.loads(t["scope"]) for t in linked if self._patch(t["number"])]
        if (reasons or pr["head"]["sha"] != head or main != base
                or flow.uncovered(self._pr_files(pr_number), scopes) or len(scopes) != len(linked)):
            return
        if any(t["state"] not in PR_STATES or t["link_head"] != head for t in linked):
            return
        # An automatic merge also needs the ticket text the Owner approved.
        if any(self._issue_problem(t["number"], unchanged=automatic) for t in linked):
            return
        if self._same_run(run):
            return
        key = f"merge:{pr_number}:{head}"
        previous = self.store.one("SELECT * FROM operations WHERE op_key=?", key)
        if previous and (previous["status"] != "not_sent"
                         or automatic and previous["result"] != json.dumps("admin_unavailable")):
            return
        numbers = [t["number"] for t in linked]
        try:
            self._reserve(key, "merge", number, pr_number, numbers, vector, {"head": head, "base": base},
                          approvals)
        # A refusal here means no claim was written.
        except delivery_people.Pending:
            return
        except Refused as error:
            if error.code == "merge_permission":
                self._deny_merge(linked, pr_number)
            return
        with self.store.tx():
            self.store.run("INSERT OR REPLACE INTO deploy_slot(id,pr,merge_sha,taken_at) VALUES(1,?,NULL,?)",
                           pr_number, self.store.now())
            for n in numbers:
                self.store.move(n, "merging", detail={"pr": pr_number, "auto": automatic})
        status, value = self._call(key, vector, lambda: self.github.put(
            f"/pulls/{pr_number}/merge", {"sha": head, "merge_method": "squash"}), approvals=approvals)
        if status == "done":
            merge_sha = (value or {}).get("sha")
            self._finish(key, "done", merge_sha)
            self.store.run("UPDATE deploy_slot SET merge_sha=? WHERE pr=?", merge_sha, pr_number)
            pr = self._read_pr(pr_number)
            if pr.get("merged"):
                self._merged(pr)
        elif status == "not_sent":
            with self.store.tx():
                self.store.run("DELETE FROM deploy_slot WHERE pr=?", pr_number)
                for n in numbers:
                    if value == "admin_unavailable":
                        self.store.move(n, "merge_wait" if automatic else "merge_queued")
                        continue
                    self.store.void_approvals(n, "merge", pr_number)
                    if value == "merge_permission":
                        self._require_manual_merge(n)
                    else:
                        self.store.update_ticket(n, auto_merge_grant=None)
                    self.store.move(n, "merge_wait", reason="merge_not_sent")
        else:
            for n in numbers:
                self.store.alert(f"merge_unknown:{key}:{n}", n, "merge_unknown")
                self.store.move(n, "merge_unknown", reason="merge_unknown")

    # --- deployment ------------------------------------------------------------

    def _deployments(self):
        if self.github is None:
            return
        self._each([n for n in sorted(self._recheck) if self.store.ticket(n)["state"] == "deploy_unverified"],
                   self._merge_again)
        rows = self.store.all("SELECT * FROM deployments WHERE status!='verified' ORDER BY first_seen")
        wanted = {}
        for row in rows:
            linked = {t["number"] for t in self.store.linked_tickets(row["pr"])}
            if row["status"] == "waiting" or linked & self._recheck:
                wanted[row["merge_sha"]] = row
        self._each(list(wanted), lambda sha: self._deployment(wanted[sha]))

    def _evidence(self, sha):
        """The five proofs for one commit, read in one pass."""
        compare = self.github.get(f"/compare/{sha}...main")
        runs = self.github.pages(f"/actions/workflows/{flow.WORKFLOW_ID}/runs?head_sha={sha}&event=push",
                                 key="workflow_runs")
        run = flow.select_push_run(runs, sha)
        jobs = None
        if run:
            jobs = self.github.pages(f"/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs", key="jobs")
        newer = run and self._same_run(run)
        pinned = self.gates()["workflow_blob"]
        matches = None
        if pinned:
            content = self.github.get(f"/contents/{flow.WORKFLOW_PATH}?ref={sha}")
            matches = content.get("sha") == pinned
        values = flow.proofs(sha, compare_status=compare.get("status"), run=run, jobs=jobs,
                             version=self.github.version(), workflow_matches=matches)
        if newer:
            # Read while the run was moving: nothing about it is proven in this pass.
            failed = newer.get("status") == "completed" and newer.get("conclusion") != "success"
            values.update(run="fail" if failed else "wait", job="wait", pages_smoke="wait")
        return values, run

    def _deployment(self, row):
        sha = row["merge_sha"]
        values, run = self._evidence(sha)
        status = flow.proof_status(values)
        pr = self.store.one("SELECT * FROM prs WHERE number=?", row["pr"])
        linked = [t for t in self.store.linked_tickets(row["pr"]) if t["state"] not in flow.FINAL_STATES]
        age = self.clock() - _timestamp(row["first_seen"])
        with self.store.tx():
            self.store.run("UPDATE deployments SET proofs=?, status=?, run_id=?, attempt=?, verified_at=? "
                           "WHERE merge_sha=?", json.dumps(values), status, run and run.get("id"),
                           run and run.get("run_attempt"), self.store.now() if status == "verified" else None, sha)
            if status == "verified":
                self.store.run("DELETE FROM deploy_slot WHERE pr=?", row["pr"])
            for ticket in linked:
                number = ticket["number"]
                if status == "verified":
                    self.store.clear_alerts(number, "no_run", "slow_run", "deploy_unverified")
                if not pr["base_ok"] or not pr["head_ok"]:
                    if ticket["state"] == "deploy_wait":
                        self._unverified(number, "merge_base_differs" if not pr["base_ok"]
                                         else "merge_outside_approval")
                elif status == "unverified" and ticket["state"] == "deploy_wait":
                    failed = next(name for name in flow.PROOFS if values[name] == "fail")
                    self._unverified(number, "proof_" + failed)
                elif status == "unverified":
                    # Another pull request of this ticket is still open; the Owner must still hear of it.
                    self.store.alert(f"deploy_unverified:{number}:{sha}", number, "deploy_unverified")
                elif status == "waiting" and run is None and age > NO_RUN_AFTER:
                    self.store.alert(f"no_run:{sha}:{number}", number, "no_run")
                elif status == "waiting" and age > SLOW_RUN_AFTER:
                    self.store.alert(f"slow_run:{sha}:{number}", number, "slow_run")

    def _unverified(self, number, reason):
        self.store.alert(f"deploy_unverified:{number}:{reason}", number, "deploy_unverified")
        self.store.update_ticket(number, auto_send_grant=None)
        self._drop_reply(number)
        self.store.move(number, "deploy_unverified", reason=reason)

    # --- release ---------------------------------------------------------------

    def _releases(self):
        if self.github is None:
            return
        for number in sorted(self._recheck):
            if self.store.ticket(number)["state"] == "deploy_unverified":
                self._each([number], self._release)
        wanted = []
        for number in self._numbers(*RELEASE_STATES):
            row = self.store.one("SELECT * FROM releases WHERE ticket=?", number)
            state = self.store.ticket(number)["state"]
            if (state != "reply_wait" or row is None or number in self._recheck
                    or self.clock() - _timestamp(row["checked_at"]) >= RELEASE_RECHECK):
                wanted.append(number)
        self._each(wanted, self._release)

    def _merge_again(self, number):
        """The Owner asked again about a merge that was refused: read it once more."""
        links = self.store.links(number)
        refused = [p for p in links if p["merge_sha"] and not p["base_ok"]]
        if not refused or any(not self._merge_checked(p, p["head_sha"], p["merge_sha"])[1] for p in refused):
            return
        with self.store.tx():
            for link in refused:
                self.store.run("UPDATE prs SET base_ok=1 WHERE number=?", link["number"])
            if all(p["merge_sha"] and p["head_ok"] for p in links):
                self.store.clear_alerts(number, "deploy_unverified")
                self.store.move(number, "deploy_wait", action="merge_checked_again")

    def _check_release(self, number):
        """(status, reason, final_sha) for the single commit that carries every change of the ticket."""
        links = self.store.links(number)
        if not links or any(not p["merge_sha"] for p in links):
            return "waiting", "unmerged", None
        deployed = {p["merge_sha"]: self.store.one("SELECT * FROM deployments WHERE merge_sha=?", p["merge_sha"])
                    for p in links}
        if any(not p["base_ok"] or not p["head_ok"] for p in links):
            return "hold", "merge_outside_approval", None
        ordered = sorted(links, key=lambda p: (p["merged_at"], p["number"]))
        if any(d is None or not d["verified_at"] for d in deployed.values()):
            latest = deployed[ordered[-1]["merge_sha"]]
            earlier = latest is not None and latest["verified_at"]
            return "waiting", "earlier_unverified" if earlier else "unverified", None
        final = ordered[-1]["merge_sha"]
        for link in ordered[:-1]:
            status = self.github.get(f"/compare/{link['merge_sha']}...{final}").get("status")
            if status not in ("ahead", "identical"):
                return "hold", "history", final
        last = {}
        for link in ordered:
            for path in json.loads(link["files"]):
                last[path] = link["merge_sha"]
        tip = self._head_of_main()
        trees = {sha: self._main_tree(sha)[1] for sha in {*last.values(), final, tip}}
        main = trees[tip]
        for path, sha in last.items():
            expected = (trees[sha].get(path) or {}).get("sha")
            if (trees[final].get(path) or {}).get("sha") != expected or (main.get(path) or {}).get("sha") != expected:
                return "hold", "content_changed", final
        values, _ = self._evidence(final)
        if flow.proof_status(values) != "verified":
            failed = next((name for name in flow.PROOFS if values[name] != "pass"), "version")
            return "hold", "final_" + failed, final
        return "ready", None, final

    def _release(self, number):
        status, reason, final = self._check_release(number)
        row = self.store.one("SELECT * FROM releases WHERE ticket=?", number)
        ready_at = None
        if status == "ready":
            ready_at = row["ready_at"] if row and row["final_sha"] == final and row["ready_at"] else self.store.now()
        self.store.replace("releases", ticket=number, final_sha=final, status=status, reason=reason,
                           ready_at=ready_at, checked_at=self.store.now())
        ticket = self.store.ticket(number)
        if status == "ready":
            # The Agent does not re-read an edited issue, so the worker compares it itself.
            changed = int(issue_digest(self.github.get(f"/issues/{number}")) != ticket["ticket_digest"])
            if changed != ticket["content_changed"]:
                ticket = self.store.update_ticket(number, content_changed=changed)
        if status == "hold":
            if ticket["state"] != "deploy_unverified":
                self._unverified(number, reason)
            return
        if status != "ready":
            # The newest merge is live but an earlier one never proved itself: the content is incomplete.
            if reason == "earlier_unverified" and ticket["state"] == "deploy_wait":
                self.store.move(number, "content_wait", reason=reason)
            return
        if ticket["state"] == "deploy_unverified":
            self.store.clear_alerts(number, "deploy_unverified")
        if ticket["admin_request_id"]:
            self.store.move(number, "skipped", reason="admin_source")
            return
        open_jobs = self._followups_open(number)
        if open_jobs is None:
            return
        if open_jobs:
            if ticket["state"] != "content_wait":
                self.store.void_approvals(number, "reply")
                self.store.move(number, "content_wait", reason="followups_open")
        elif ticket["state"] in ("deploy_wait", "content_wait", "deploy_unverified"):
            self.store.move(number, "reply_wait")

    # --- the real website ---------------------------------------------------------

    def _live_check(self, number, final_sha):
        return self.store.one("SELECT * FROM live_checks WHERE ticket=? AND final_sha=?", number, final_sha)

    def _live_checks(self):
        """After the deployment the Agent opens the page once more; only then does a reply go out by itself."""
        self._each([r["ticket"] for r in self.store.all("SELECT ticket FROM live_checks WHERE status='requested'")],
                   self._live_result)
        if self._live():
            self._each(self._numbers("reply_wait"), self._request_live)

    def _request_live(self, number):
        release = self.store.one("SELECT * FROM releases WHERE ticket=? AND status='ready'", number)
        report, permit = json.loads(self.store.ticket(number)["report"]), self._permit(number)
        if not report.get("agent") or release is None or permit is None or self._live_check(number, release["final_sha"]):
            return
        request_id = uuid.uuid4().hex
        with self.store.tx():
            self.store.insert("live_checks", request_id=request_id, ticket=number, final_sha=release["final_sha"],
                              status="requested", at=self.store.now())
            self.store.update_ticket(number, reason="agent_checking")
            files.write_json(self.paths.fixes / f"live-{number}.json", dict(
                schema=1, number=number, request_id=request_id, report_revision=report["revision"],
                final_sha=release["final_sha"], vector=json.loads(permit["vector"]),
                store_id=self.store.policy()["store_id"], at=int(self.clock())))

    def _live_result(self, number):
        row = self.store.one("SELECT * FROM live_checks WHERE ticket=? AND status='requested'", number)
        release = self.store.one("SELECT * FROM releases WHERE ticket=? AND status='ready'", number)
        status, note = None, None
        if (self.store.ticket(number)["state"] not in ("reply_wait", "reply_queued") or release is None
                or release["final_sha"] != row["final_sha"] or self._permit(number) is None):
            status = "void"
        else:
            value = self._answer(f"live-{number}.json", 16384, _LIVE_KEYS, row)
            if value is not None and value["state"] in ("done", "failed"):
                status, note = value["verdict"] if value["state"] == "done" else "failed", str(value["note"])[:400]
            elif self._overdue(row, value):
                status, note = "failed", "timeout"
            else:
                return
        with self.store.tx():
            self.store.run("UPDATE live_checks SET status=?, note=?, at=? WHERE request_id=?", status, note,
                           self.store.now(), row["request_id"])
            if status not in ("fixed", "void"):
                self.store.alert(f"live_check:{row['request_id']}", number, "live_check")
            checking = self.store.ticket(number)["reason"] == "agent_checking"
            self.store.update_ticket(number, **(dict(reason=None) if checking else {}))
        (self.paths.fixes / f"live-{number}.json").unlink(missing_ok=True)

    # --- receipts and permits --------------------------------------------------

    def _receipt(self, outbox_id):
        try:
            value = files.read_json(self.paths.receipts / f"{outbox_id}.json", 4096)
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            return dict(status="unknown", code="bad_receipt", message_id=None, source_sha=None, topic_id=None)
        if value.get("id") != outbox_id or value.get("status") not in ("verified", "sent", "not_sent", "unknown"):
            return dict(status="unknown", code="bad_receipt", message_id=None, source_sha=None, topic_id=None)
        return value

    def _outbox_fate(self, outbox_id, created):
        """A permit without a receipt: still waiting, expired unclaimed, or lost after claim."""
        claim = self.paths.receipts / f"{outbox_id}.claim.json"
        if claim.exists():
            return "unknown" if self.clock() - created > CLAIM_WINDOW else None
        if self.clock() - created <= PERMIT_TTL + 5:
            return None
        with gate.lock(self.paths):
            if claim.exists():
                return None
            (self.paths.outbox / f"{outbox_id}.json").unlink(missing_ok=True)
        return "expired"

    def _receipts(self):
        for row in self.store.all("SELECT number, verify_id, updated_at FROM tickets WHERE verify_id IS NOT NULL"):
            self._each([row["number"]], self._verify_receipt)
        self._each([row["ticket"] for row in self.store.all("SELECT ticket FROM sends WHERE status='permitted'")],
                   self._send_receipt)

    def _verify_receipt(self, number):
        ticket = self.store.ticket(number)
        verify_id, _, created = ticket["verify_id"].partition(":")
        receipt = self._receipt(verify_id)
        if receipt is None:
            if self._outbox_fate(verify_id, int(created)):
                self.store.update_ticket(number, bump=False, verify_id=None)
            return
        if receipt["status"] == "verified" and flow.SHA256.fullmatch(str(receipt["source_sha"])):
            self.store.update_ticket(number, source_sha=receipt["source_sha"], topic_id=receipt["topic_id"],
                                     source_code="ok", verify_id=None)
            return
        code = str(receipt["code"])
        self.store.update_ticket(number, source_code=code, verify_id=None)
        if code in SOURCE_CODES and ticket["state"] == "reply_wait":
            self.store.alert(f"reply_held:{number}:{code}", number, "reply_held")
            self.store.move(number, "reply_held", reason=code)

    def _send_receipt(self, number):
        row = self.store.one("SELECT * FROM sends WHERE ticket=? AND status='permitted'", number)
        if row is None:
            return
        receipt = self._receipt(row["outbox_id"])
        if receipt is None:
            fate = self._outbox_fate(row["outbox_id"], _timestamp(row["at"]))
            if fate is None:
                return
            receipt = dict(status="unknown" if fate == "unknown" else "not_sent", code=fate, message_id=None)
        status, code = receipt["status"], str(receipt.get("code"))
        with self.store.tx():
            if status == "sent" and type(receipt.get("message_id")) is int:
                self.store.run("UPDATE sends SET status='sent', code=?, message_id=?, at=? WHERE ticket=?",
                               code, receipt["message_id"], self.store.now(), number)
                self.store.run("UPDATE approvals SET status='used' WHERE ticket=? AND kind='reply' "
                               "AND status='active'", number)
                self.store.move(number, "replied", action="sent", detail={"message_id": receipt["message_id"]})
                if code == "reply_mismatch":
                    self.store.alert(f"reply_mismatch:{number}", number, "reply_mismatch")
                self._check_after_send(number, row["final_sha"])
            elif status == "not_sent":
                self.store.run("UPDATE sends SET status='not_sent', code=? WHERE ticket=?", code, number)
                self.store.void_approvals(number, "reply")
                if row["origin"] == "auto":
                    self.store.update_ticket(number, auto_send_grant=None)
                if code == "version_changed":
                    self._unverified(number, "version_changed")
                elif code in SOURCE_CODES:
                    self.store.alert(f"reply_held:{number}:{code}", number, "reply_held")
                    self.store.update_ticket(number, source_sha=None, source_code=code)
                    self.store.move(number, "reply_held", reason=code)
                elif code == "duplicate" or code not in RETRY_CODES:
                    self._unknown_send(number, code)
                elif self.store.ticket(number)["state"] == "reply_queued":
                    self.store.move(number, "reply_wait", reason=code)
            else:
                self._unknown_send(number, code)

    def _unknown_send(self, number, code):
        self.store.run("UPDATE sends SET status='unknown', code=? WHERE ticket=?", code, number)
        self.store.alert(f"reply_unknown:{number}", number, "reply_unknown")
        self.store.move(number, "reply_unknown", reason=code)

    def _check_after_send(self, number, final_sha):
        if self.github is not None and self.github.version() not in (final_sha, None):
            self.store.alert(f"changed_after_send:{number}", number, "changed_after_send")

    def _publish(self, kind, ticket, *, vector=None, **values):
        """Write one permit. Returns its id, or None when the gate refuses it."""
        if self.store.ticket(ticket)["admin_request_id"]:
            return None
        try:
            if kind == "ops":
                problem = self._route_problem()
                if problem:
                    return None
            else:
                self._require_sources([ticket])
        except Refused:
            return None
        outbox_id = uuid.uuid4().hex
        policy = self.store.policy()
        now = int(self.clock())
        permit = dict(schema=1, id=outbox_id, kind=kind, ticket=ticket, store_id=policy["store_id"],
                      generation=policy["generation"], chat_id=None, message_id=None, topic_id=None, text=None,
                      draft_revision=None, draft_sha=None, source_sha=None, final_sha=None, origin=None,
                      approval_id=None, inbox_at=self.route["at"], vector=vector, created_at=now,
                      expires_at=now + PERMIT_TTL)
        permit.update(values)
        try:
            with gate.lock(self.paths):
                if vector is not None and gate.check(self.paths, vector) is not None:
                    return None
                current = gate.effective(gate.read_state(self.paths), gate.read_ledger(self.paths))
                if not current["enabled"] or current["stopped"]:
                    return None
                files.write_json(self.paths.outbox / f"{outbox_id}.json", permit, exclusive=True)
        except gate.LockBusy:
            return None
        return outbox_id

    def _permits(self):
        self._cleanup_outbox()
        if not self._live():
            return
        self._each(self._numbers("content_wait", "reply_wait"), self._request_verify)
        self._each(self._numbers("reply_queued"), self._send_manual)
        self._each([n for n in self._numbers("reply_wait") if self.store.ticket(n)["auto_send_grant"]],
                   self._send_auto)
        self._ops()

    def _request_verify(self, number):
        ticket = self.store.ticket(number)
        if ticket["source_code"] in SOURCE_CODES and ticket["state"] == "reply_wait":
            self.store.alert(f"reply_held:{number}:{ticket['source_code']}", number, "reply_held")
            self.store.move(number, "reply_held", reason=ticket["source_code"])
            return
        if ticket["source_sha"] or ticket["verify_id"] or ticket["source_code"] in SOURCE_CODES:
            return
        outbox_id = self._publish("verify", number, chat_id=ticket["chat_id"], message_id=ticket["message_id"])
        if outbox_id:
            self.store.update_ticket(number, bump=False, verify_id=f"{outbox_id}:{int(self.clock())}")

    def _send_manual(self, number):
        approval = self.store.approval(number, "reply")
        if approval is None:
            self.store.move(number, "reply_wait", reason="approval_void")
            return
        vector = json.loads(approval["vector"])
        draft = self.store.draft(number)
        if draft["revision"] != approval["draft_revision"] or not self._allowed(vector):
            self.store.void_approvals(number, "reply")
            self.store.move(number, "reply_wait", reason="approval_void")
            return
        self._send(number, draft, vector, "owner", approval["id"])

    def _send_auto(self, number):
        ticket = self.store.ticket(number)
        draft = self.store.draft(number)
        release = self.store.one("SELECT * FROM releases WHERE ticket=? AND status='ready'", number)
        if release is not None and json.loads(ticket["report"]).get("agent"):
            # "Đã kiểm tra trên website" is only said by itself when the Agent has really looked.
            check = self._live_check(number, release["final_sha"])
            if check is None or check["status"] != "fixed":
                return
        vector, policy = json.loads(ticket["auto_send_grant"]), self.store.policy()
        by_switch = vector["auto_send_off"] is not None
        if (not self._effective()["auto_send"] or ticket["content_changed"] or draft is None
                or release is None
                or draft["origin"] == "template" or flow.needs_description(self.frames["completion"], draft["text"])
                or _timestamp(draft["at"]) > _timestamp(release["ready_at"])):
            return
        if policy["auto_send"] and not by_switch:
            # Turning the switch off takes back every waiting reply at once, this one included.
            vector["auto_send_off"] = policy["auto_send_off"]
        vector["tickets"][str(number)]["reply"] = draft["reply_seq"]
        if not self._allowed(vector):
            self.store.update_ticket(number, auto_send_grant=None)
            return
        self._send(number, draft, vector, "auto", None)

    def _send(self, number, draft, vector, origin, approval_id):
        ticket = self.store.ticket(number)
        previous = self.store.one("SELECT * FROM sends WHERE ticket=?", number)
        if (ticket["source_sha"] is None or self._followups_open(number) != 0
                or (previous and previous["status"] != "not_sent") or self.github is None):
            return
        self._release(number)
        release = self.store.one("SELECT * FROM releases WHERE ticket=? AND status='ready'", number)
        ticket = self.store.ticket(number)
        if (release is None or ticket["state"] not in ("reply_wait", "reply_queued")
                or (origin == "auto" and ticket["content_changed"])):
            return
        outbox_id = self._publish(
            "send", number, vector=vector, chat_id=ticket["chat_id"], message_id=ticket["message_id"],
            topic_id=ticket["topic_id"], text=draft["text"], draft_revision=draft["revision"],
            draft_sha=draft["draft_sha"], source_sha=ticket["source_sha"], final_sha=release["final_sha"],
            origin=origin, approval_id=approval_id)
        if outbox_id is None:
            return
        with self.store.tx():
            self.store.replace("sends", ticket=number, outbox_id=outbox_id, draft_revision=draft["revision"],
                               draft_sha=draft["draft_sha"], source_sha=ticket["source_sha"],
                               final_sha=release["final_sha"], origin=origin, status="permitted", code=None,
                               message_id=None, at=self.store.now())
            if ticket["state"] == "reply_wait":
                self.store.move(number, "reply_queued", action="auto_send" if origin == "auto" else "permit")

    def _ops(self):
        if not self._effective()["ops_alert"] or not self.route["ops_group"]:
            return
        ledger, policy = gate.read_ledger(self.paths), self.store.policy()
        for row in self.store.all("SELECT a.* FROM alerts a JOIN tickets t ON t.number=a.ticket "
                                  "WHERE a.outbox_id IS NULL AND a.cleared_at IS NULL "
                                  "AND t.admin_request_id IS NULL ORDER BY first_at LIMIT 3"):
            if gate.cancelled(self.paths, row["ticket"]):
                self.store.clear_alerts(row["ticket"], row["kind"])
                continue
            text = self.frames["ops"].replace("{number}", str(row["ticket"])).replace("{reason}", row["kind"])
            vector = gate.vector(ledger, [row["ticket"]], ops_off=policy["ops_off"])
            outbox_id = self._publish("ops", row["ticket"], vector=vector,
                                      chat_id=self.route["ops_group"], text=text, draft_sha=files.digest(text))
            if outbox_id:
                self.store.run("UPDATE alerts SET outbox_id=? WHERE alert_key=?", outbox_id, row["alert_key"])

    def _cleanup_outbox(self):
        """Expired permits and permits of an earlier database are removed by their writer."""
        store_id = self.store.policy()["store_id"]
        for name in files.names(self.paths.outbox):
            path = self.paths.outbox / name
            try:
                permit = files.read_json(path, 16384)
                stale = permit.get("store_id") != store_id or self.clock() > permit["expires_at"] + CLAIM_WINDOW
            except (OSError, ValueError, KeyError, TypeError):
                stale = True
            if stale:
                path.unlink(missing_ok=True)

    # --- views -----------------------------------------------------------------

    def _revocable(self):
        """How many tickets hold an authority that turning each switch off would take back."""
        merge, send, clicked = set(), set(), set()
        for ticket in self.store.tickets():
            number, state = ticket["number"], ticket["state"]
            if state in flow.FINAL_STATES or state == "replied":
                continue
            links = self.store.links(number)
            if ticket["auto_merge_grant"] and (not links or any(not link["merge_sha"] for link in links)):
                merge.add(number)
            if ticket["auto_send_grant"]:
                send.add(number)
            if state in ("merge_queued", "reply_queued"):
                clicked.add(number)
        return dict(enabled=len(merge | send | clicked), auto_merge=len(merge), auto_send=len(send), ops_alert=0)

    def _views(self):
        now = self._effective()
        policy = self.store.policy()
        gates = self.gates()
        alerts = self.store.all("SELECT ticket, kind, first_at FROM alerts WHERE cleared_at IS NULL "
                                "ORDER BY first_at DESC LIMIT 50")
        summaries = []
        for ticket in self.store.tickets()[:200]:
            view = self._ticket_view(ticket, now, gates, alerts)
            view["cancel_reason"] = flow.cancel_reason(view)
            view["open_pr"] = any(pr["state"] == "open" for pr in view["pr"])
            if gate.cancelled(self.paths, ticket["number"]):
                view["actions"] = []
            files.write_json(self.paths.tickets / f"{ticket['number']}.json", view)
            summaries.append({k: view[k] for k in ("number", "title", "state", "paused", "reason", "revision",
                                                   "step", "actions", "updated_at", "cancel_reason", "open_pr")})
            if view["state"] not in flow.FINAL_STATES:
                paths = (("", path) for pr in view["pr"] if pr["state"] in ("open", "merged")
                         for path in pr["files"][:12])
                if summary := flow.file_summary("patch", paths):
                    summaries[-1]["files"] = summary
        actions = ["set_policy"]
        actions.append("resume" if now["stopped"] else "emergency_stop")
        files.write_json(self.paths.view / "overview.json", dict(
            schema=1, store_id=policy["store_id"], revocable=self._revocable(), policy=dict(enabled=now["enabled"], auto_merge=now["auto_merge"], auto_send=now["auto_send"],
                                  ops_alert=now["ops_alert"], stopped=now["stopped"], revision=policy["revision"]),
            gates=dict(github_write=gates["github_write"], github_merge=gates["github_merge"]),
            heartbeat_at=int(self.clock()), route_live=bool(self.route and self.route["live"]),
            capabilities=dict(github_read=self.github is not None,
                              github_write=self.github is not None and gates["github_write"],
                              github_denied=bool(self.store.policy()["github_denied"])),
            actions=actions, alerts=alerts, tickets=summaries))
        history = self.store.all("SELECT at, actor, action, ticket, pr, before, after, detail FROM audit "
                                 "ORDER BY id DESC LIMIT 200")
        files.write_json(self.paths.view / "history.json", dict(schema=1, rows=history))

    def _operations(self, ticket):
        """Unsettled operations the Owner can reconcile for this ticket."""
        number, result = ticket["number"], []
        for row in self.store.all("SELECT * FROM operations WHERE status='unknown' ORDER BY reserved_at"):
            pr_tickets = {t["number"] for t in self.store.linked_tickets(row["pr"])} if row["pr"] else set()
            if row["ticket"] == number or number in pr_tickets:
                result.append(dict(op_key=row["op_key"], kind=row["kind"], status=row["status"]))
        if ticket["state"] == "reply_unknown":
            result.append(dict(op_key=f"send:{number}", kind="send", status="unknown"))
        # Recording a finding never marks a deployment.  It is offered for every merge of an unverified
        # ticket, and in any state while a failed or overdue merge still holds the one merge slot.
        sql = ("SELECT DISTINCT d.merge_sha FROM deployments d JOIN ticket_prs t ON t.pr=d.pr "
               "WHERE t.ticket=?")
        if ticket["state"] != "deploy_unverified":
            sql += (" AND EXISTS(SELECT 1 FROM deploy_slot s WHERE s.pr=d.pr) AND (d.status='unverified' OR "
                    "d.status='waiting' AND EXISTS(SELECT 1 FROM alerts a WHERE a.ticket=t.ticket "
                    "AND a.kind IN('no_run','slow_run') AND a.cleared_at IS NULL))")
        for row in self.store.all(sql, number):
            result.append(dict(op_key=f"deploy:{row['merge_sha']}", kind="deploy", status="unverified"))
        return result

    def _ticket_view(self, ticket, now, gates, alerts):
        number = ticket["number"]
        report = json.loads(ticket["report"])
        entry = self._inbox(number)
        links = self.store.links(number)
        pulls, blocked, proofs = [], [], dict.fromkeys(flow.PROOFS, "wait")
        for link in links:
            checks = json.loads(link["checks"] or "{}")
            deployment = (self.store.one("SELECT * FROM deployments WHERE merge_sha=?", link["merge_sha"])
                          if link["merge_sha"] else None)
            if deployment:
                proofs = json.loads(deployment["proofs"])
            linked = self.store.linked_tickets(link["number"])
            pulls.append(dict(
                number=link["number"], url=f"https://github.com/{flow.REPO}/pull/{link['number']}", state=link["state"],
                checked=bool(link["checked_at"]), head_sha=link["head_sha"], base_sha=link["base_sha"],
                approved_head=None if link["link_head"].startswith("!") else link["link_head"], files=json.loads(link["files"]), merge_sha=link["merge_sha"],
                reasons=checks.get("reasons", []), uncovered=checks.get("uncovered", []),
                differs=checks.get("differs", {}).get(str(number), []),
                proofs=json.loads(deployment["proofs"]) if deployment else None,
                tickets=[dict(number=t["number"], revision=t["revision"], state=t["state"], paused=bool(t["paused"]))
                         for t in linked]))
            if not link["merge_sha"]:
                blocked.extend(checks.get("reasons", []))
        release = self.store.one("SELECT final_sha, status, reason FROM releases WHERE ticket=?", number)
        draft = self.store.draft(number)
        frame = self.frames["completion"]
        actions = flow.actions(ticket["state"], enabled=now["enabled"], stopped=now["stopped"],
                               paused=bool(ticket["paused"]),
                               needs_description=draft is None or flow.needs_description(frame, draft["text"])
                               or ticket["source_sha"] is None)
        if ticket["admin_request_id"]:
            actions = [a for a in actions if a not in flow.REPLY_ACTIONS]
        if self._rework_pending(ticket):
            actions = [a for a in actions if a not in ("approve_patch", "rework")]
            blocked.append("rework_pending")
        permit = self.store.approval(number, "execute")
        proposed = report.get("state") == "awaiting-approval"
        if permit and proposed and permit["binding_sha"] != files.digest([report.get("revision")]):
            permit = None
        if "execute" in actions and (permit or not proposed):
            actions = [a for a in actions if a != "execute"]
        operations = self._operations(ticket)
        if not operations:
            actions = [a for a in actions if a != "reconcile"]
        elif (not ticket["paused"] and "reconcile" not in actions
              and any(op["kind"] == "deploy" for op in operations)):
            actions = [*actions, "reconcile"]
        if self.store.policy()["github_denied"] and {"create_pr", "merge"} & set(actions):
            actions = [a for a in actions if a not in ("create_pr", "merge")]
            blocked.append("github_denied")
        busy = self.store.one("SELECT 1 FROM deploy_slot")
        if "merge" in actions and (busy or not gates["github_merge"]):
            actions = [a for a in actions if a != "merge"]
            blocked.append("deploy_busy" if busy else "merge_gate_closed")
        if "create_pr" in actions and not gates["github_write"]:
            actions = [a for a in actions if a != "create_pr"]
            blocked.append("write_gate_closed")
        last = self.store.one("SELECT command_id, action, status, code FROM commands WHERE ticket=? "
                              "ORDER BY rowid DESC", number)
        sent = self.store.one("SELECT status, code, message_id, origin, at FROM sends WHERE ticket=?", number)
        reason = ticket["reason"]
        if ticket["state"] == "merge_wait" and not ticket["auto_merge_grant"] and self.store.one(
                "SELECT 1 FROM audit WHERE ticket=? AND action='merge_permission' LIMIT 1", number):
            reason = "merge_permission"
        return dict(
            schema=1, store_id=self.store.policy()["store_id"], number=number, title=report.get("title") or "", state=ticket["state"],
            paused=bool(ticket["paused"]), reason=reason, revision=ticket["revision"],
            step=flow.step(ticket["state"], report.get("state")), updated_at=ticket["updated_at"],
            blocked=sorted(set(blocked)), actions=actions,
            report=dict(state=report.get("state"), revision=report.get("revision"), main=report.get("main"),
                        patch_sha=report.get("patch_sha"), changed=report.get("changed")),
            content_changed=bool(ticket["content_changed"]), pr=pulls,
            linked_tickets=sorted({t["number"] for p in pulls for t in p["tickets"]}),
            proofs=proofs, release=release,
            source=dict(kind="admin") if ticket["admin_request_id"] else dict(
                        chat_id=ticket["chat_id"], message_id=ticket["message_id"], topic_id=ticket["topic_id"],
                        source_sha=ticket["source_sha"], code=ticket["source_code"],
                        text=entry["source"].get("text", "") if entry else ""),
            draft=None if draft is None else dict(
                revision=draft["revision"], text=draft["text"], draft_sha=draft["draft_sha"], origin=draft["origin"],
                needs_description=flow.needs_description(frame, draft["text"])),
            auto=dict(merge=bool(ticket["auto_merge_grant"]), send=bool(ticket["auto_send_grant"])),
            permitted=permit is not None,
            agent=report.get("agent"),
            live=self.store.one("SELECT status, note, at FROM live_checks WHERE ticket=? AND status!='void' "
                                "ORDER BY rowid DESC", number),
            fixes=self.store.all("SELECT status, code, at FROM fixes WHERE ticket=? ORDER BY rowid", number),
            receipt=sent, alerts=[a for a in alerts if a["ticket"] == number], ops=operations,
            history=self.store.all("SELECT at, actor, action, before, after, detail FROM audit WHERE ticket=? "
                                   "ORDER BY id DESC LIMIT 50", number),
            last_command=last)
