"""Admin side of GĐ3: reads worker views and accepts commands.

Admin can only narrow authority (ledger counter or block marker) and record what
the Owner asked for.  It never grants authority, never calls GitHub or Telegram.
Authentication stays in admin.py; this module assumes it already passed.
"""
import json
import logging
from pathlib import Path
import threading
import time

from . import delivery_files as files
from . import delivery_flow as flow
from . import delivery_gate as gate
from . import delivery_people
from .delivery_profiles import MICROBIG, TARGETS
from .delivery_worker import POLICY_ACTIONS, narrowing, valid_payload

LOG = logging.getLogger(__name__)
STALE_AFTER = 180
FIELDS = ("action", "ticket", "revision", "payload")
_COUNTER = {"enabled": "disable", "auto_merge": "auto_merge_off", "auto_send": "auto_send_off",
            "ops_alert": "ops_off"}
_TICKET_COUNTER = {"stop_ticket": "ticket", "reject_patch": "ticket", "rework": "ticket", "skip": "ticket",
                   "self_replied": "ticket", "edit_draft": "reply", "link_pr": "reply"}
# Allowed while GĐ3 is off or stopped.
_ALWAYS = ("set_policy", "emergency_stop", "resume", "recheck", "reconcile")


def restriction(action, payload):
    """The counter a command raises before it is acknowledged, or None for grants."""
    if action == "emergency_stop":
        return "stop"
    if action == "set_policy":
        return None if payload["value"] else _COUNTER[payload["key"]]
    return _TICKET_COUNTER.get(action)


class Rejected(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


class DeliveryAdmin:
    def __init__(self, paths, *, decisions, telegram_send=False, clock=time.time, lock_timeout=2.0, profile=None):
        self.profile = profile
        self.accounts = None
        self.paths = paths
        self.decisions = Path(decisions)
        self.telegram_send = telegram_send is True
        self.clock = clock
        self.lock_timeout = lock_timeout
        self._stop = threading.Event()
        self._thread = None

    # --- reads -------------------------------------------------------------------

    def _json(self, path, limit):
        try:
            return files.read_json(path, limit)
        except (OSError, ValueError):
            return None

    def overview(self):
        value = self._json(self.paths.view / "overview.json", 1 << 20)
        if self.profile and value is not None:
            if (value.get("project_id") != self.profile.project or not value.get("store_id")
                    or type(value.get("heartbeat_at")) not in (int, float) or value["heartbeat_at"] > self.clock()
                    or not isinstance(value.get("policy"), dict) or not isinstance(value.get("gates"), dict)
                    or any(type(value["policy"].get(k)) is not bool for k in ("enabled", "stopped"))
                    or type(value["policy"].get("revision")) is not int
                    or not isinstance(value.get("tickets"), list)
                    or any(not isinstance(t, dict) or t.get("project_id") != self.profile.project
                           for t in value["tickets"])):
                value = None
        stale = value is None or self.clock() - value.get("heartbeat_at", 0) > STALE_AFTER
        if value is not None:
            value.setdefault("gates", {})["telegram_send"] = self.telegram_send
        return dict(configured=True, stale=stale, overview=value)

    def _view_of(self, number, overview):
        """A ticket view only counts when the database behind the current overview wrote it.

        The files of a lost or replaced database stay on disk; they are never served or acted on."""
        if type(number) is not int or number <= 0:
            return None
        value = self._json(self.paths.tickets / f"{number}.json", 1 << 20)
        if value is None or overview is None or value.get("store_id") != overview.get("store_id"):
            return None
        if self.profile and (value.get("project_id") != self.profile.project or value.get("number") != number
                             or type(value.get("revision")) is not int):
            return None
        return value

    def board(self):
        """Attach only the facts behind a board action or a receipt, never a message or patch."""
        result = self.overview()
        overview = result["overview"]
        for summary in (overview or {}).get("tickets", []):
            if summary.get("state") in ("tracking", "cancelled"):
                continue
            ticket = self._view_of(summary.get("number"), overview)
            if not ticket or any(summary.get(k) != ticket.get(k) for k in ("revision", "state")):
                summary.update(actions=[], cancel_reason="Thiếu trạng thái mới nhất")
                continue
            for key in ("cancel_reason", "receipt", "live", "prs", "gates"):
                if key in ticket:
                    summary[key] = ticket[key]
        return result

    def merge_target(self, number, payload):
        """Verify the requested target against the ticket's unique repository and PR."""
        if type(number) is not int or number <= 0 or not isinstance(payload, dict):
            return None
        ticket = self._view_of(number, self.overview()["overview"])
        if not ticket or not isinstance(ticket.get("prs"), list):
            return None
        matches = [cell.get("target") for cell in ticket["prs"] if isinstance(cell, dict)
                   and cell.get("repo") == payload.get("repo") and cell.get("pr") == payload.get("pr")]
        if len(matches) == 1 and matches[0] in TARGETS and matches[0] == payload.get("target"):
            return matches[0]
        return None

    def ticket(self, number):
        value = self._view_of(number, self.overview()["overview"])
        if value is None:
            return None
        if self.profile:
            return value
        patch = None
        patch_sha = (value.get("report") or {}).get("patch_sha")
        if isinstance(patch_sha, str) and flow.SHA256.fullmatch(patch_sha):
            try:
                data = files.read_bytes(self.paths.inbox / f"issue-{number}-{patch_sha}.patch", 65536)
                if files.digest(data) == patch_sha:
                    patch = data.decode("utf-8", errors="replace")
            except (OSError, ValueError):
                pass
        return dict(value, patch=patch)

    def history(self):
        value = self._json(self.paths.view / "history.json", 1 << 20)
        return dict(rows=value["rows"] if value else [])

    # --- commands ----------------------------------------------------------------

    def _check_release(self, action, ticket, payload, overview):
        # The shared validator checks syntax. Authority comes only from this revision of the worker view.
        number = ticket["number"]
        if ([row.get("revision") for row in overview["tickets"] if row.get("number") == number] != [ticket["revision"]]
                or not isinstance(ticket.get("actions"), list) or action not in ticket["actions"]
                or ticket.get("paused") and action != "resume_ticket"):
            raise Rejected(409, "not_allowed")
        if action in ("merge", "approve_external"):
            target = payload["target"]
            matches = [p for p in ticket["prs"] if p["repo"] == payload["repo"] and p["target"] == target]
            # The team merges into a branch that others move too: only the Listener's own merge binds base and tree.
            # The team may also have merged before the approval; then the Owner confirms that merge.
            team = action == "approve_external"
            states = ("merge_wait", "merge_unknown") if team else ("merge_wait",)
            if (len(matches) != 1 or ticket["state"] not in states or matches[0]["state"] != ticket["state"]
                    or matches[0].get("merge_sha") or action not in matches[0]["actions"]
                    or any(matches[0][k] != payload[k] for k in ("pr", "head_sha")
                           + (() if team else ("base_sha", "tree_sha")))):
                raise Rejected(409, "revision_changed")
            cell = matches[0]
            if target == "staging" and ticket["state"] == "merge_unknown":
                pass
            elif target == "staging":
                if type(cell.get("carried")) is not int or cell["carried"] < 0:
                    raise Rejected(409, "not_allowed")
            else:
                live = ticket["live"].get("staging", {})
                if live.get("verdict") != "fixed" or live.get("release_id") != payload["staging_release_id"]:
                    raise Rejected(409, "revision_changed")
            if action == "merge" and (cell.get("can_merge") is not True or any(
                    view.get("gates", {}).get(key) is not True for view in (ticket, overview)
                    for key in ("github_write", "merge_" + target))):
                raise Rejected(409, "gate_closed")
        elif action == "confirm_live":
            live = ticket["live"].get(payload["env"], {})
            if (ticket["state"] != "live_hold" or live.get("release_id") != payload["release_id"]
                    or live.get("verdict") not in ("still", "unsure", "failed")):
                raise Rejected(409, "revision_changed")
        elif action == "execute":
            report = ticket["report"]
            revision = payload["report_revision"]
            if ticket["state"] != "tracking" or (report.get("decision") or report.get("revision")) != revision:
                raise Rejected(409, "revision_changed")
            try:
                path = self.decisions / f"{number}-{revision}.json"
                decision = json.loads(files.read_bytes(path, 16384, mode=0o600))
                current = files.read_bytes(self.profile.reports / f"issue-{number}.json", 131072, mode=0o600)
            except FileNotFoundError:
                raise Rejected(409, "not_allowed") from None
            # After the approval the Agent goes on writing this report, and it names the approval it works under.
            later = json.loads(current).get("decision") or {}
            if files.digest(current) != revision and (later.get("action"), later.get("revision")) != ("approve", revision):
                raise Rejected(409, "revision_changed")
            if (not decision or decision.get("number") != number or decision.get("revision") != revision
                    or decision.get("action") != "approve"):
                raise Rejected(409, "not_allowed")
        elif action in ("edit_draft", "approve_send"):
            draft = ticket.get("reply") or {}
            if draft.get("draft_revision") != payload["draft_revision"]:
                raise Rejected(409, "revision_changed")
            if action == "edit_draft" and flow.check_text(files.frames()["completion"], payload["text"]):
                raise Rejected(409, "bad_request")
            if action == "approve_send":
                if not self.telegram_send or ticket["gates"].get("telegram_send") is not True:
                    raise Rejected(409, "gate_closed")
                live = ticket["live"].get("master", {})
                if (ticket["state"] != "reply_wait" or live.get("verdict") != "fixed"
                        or not flow.SHA256.fullmatch(live.get("release_id") or "")
                        or ticket["source"].get("source_sha") != payload["source_sha"]
                        or any(draft.get(k) != payload[k] for k in ("draft_sha", "source_sha"))):
                    raise Rejected(409, "revision_changed")

    def _check(self, action, number, revision, payload, for_cancel):
        """Refuse what the current view cannot support. The worker checks again."""
        view = self.overview()
        overview = view["overview"]
        if action == "emergency_stop":
            return
        if overview is None:
            raise Rejected(503, "unavailable")
        if view["stale"]:
            raise Rejected(409, "stale")
        policy = overview["policy"]
        stop = for_cancel and action == "stop_ticket"
        if action not in _ALWAYS and not stop:
            if not policy["enabled"]:
                raise Rejected(409, "disabled")
            if policy["stopped"]:
                raise Rejected(409, "stopped")
        narrow = narrowing(action, payload)
        if action in POLICY_ACTIONS:
            if not narrow and revision != policy["revision"]:
                raise Rejected(409, "revision_changed")
            if action not in overview["actions"]:
                raise Rejected(409, "not_allowed")
            return
        ticket = self._view_of(number, overview)
        if ticket is None:
            raise Rejected(404, "not_found")
        if action in flow.REPLY_ACTIONS and (ticket.get("source") or {}).get("kind") == "admin":
            raise Rejected(409, "not_allowed")
        if self.profile and not narrow:
            if revision != ticket["revision"]:
                raise Rejected(409, "revision_changed")
            return self._check_release(action, ticket, payload, overview)
        if narrow:
            return
        if revision != ticket["revision"]:
            raise Rejected(409, "revision_changed")
        if action not in ticket["actions"]:
            gates = overview.get("gates", {})
            if (action == "create_pr" and not gates.get("github_write")
                    or action == "merge" and not gates.get("github_merge")):
                raise Rejected(409, "gate_closed")
            raise Rejected(409, "not_allowed")
        if action in ("merge", "approve_head"):
            for item in payload["tickets"]:
                other = self._view_of(item["number"], overview)
                if other is None or other["revision"] != item["revision"] or gate.cancelled(self.paths, item["number"]):
                    raise Rejected(409, "revision_changed")

    def _publish(self, command, ledger):
        """Write the command with the ledger snapshot it was accepted against. Keeps the first copy."""
        action, number, payload = command["action"], command["ticket"], command["payload"]
        numbers = {number} if number is not None else set()
        if not self.profile and action in ("merge", "approve_head"):
            numbers.update(item["number"] for item in payload["tickets"])
        snapshot = {key: ledger[key] for key in ("ledger_id", "stop", "disable", "auto_merge_off",
                                                 "auto_send_off", "ops_off")}
        snapshot["tickets"] = {str(n): dict(ticket=gate.ticket_counter(ledger, n),
                                            reply=gate.ticket_counter(ledger, n, "reply")) for n in sorted(numbers)}
        if action == "rework":
            vector = dict(ledger_id=ledger["ledger_id"], stop=ledger["stop"], disable=ledger["disable"],
                          ticket=gate.ticket_counter(ledger, number))
            # Replaced on a newer request: an older one whose authority lapsed must not block it.
            files.write_json(self.decisions / f"{number}-{payload['report_revision']}.rework.json",
                             dict(number=number, revision=payload["report_revision"], actor=command["actor"],
                                  at=command["at"], command_id=command["command_id"], vector=vector,
                                  store_id=command["store"]),
                             mode=0o600)
        self._exclusive(self.paths.commands / f"{command['command_id']}.json",
                        dict(schema=1, ledger=snapshot, **command))

    def _exclusive(self, path, value, **options):
        try:
            files.write_json(path, value, exclusive=True, **options)
        except FileExistsError:
            pass

    def command(self, body, actor, *, for_cancel=False):
        """(status, response) for one authenticated command."""
        try:
            return 202, self._command(body, actor, for_cancel)
        except Rejected as error:
            return error.status, dict(error=error.code)
        except gate.RevokeFailed:
            return 503, dict(error="revoke_failed")
        except (gate.LockBusy, OSError, KeyError, TypeError, AttributeError, ImportError, ValueError):
            return 503, dict(error="unavailable")

    def _command(self, body, actor, for_cancel):
        action, number, revision, payload = (body.get(name) for name in FIELDS)
        cell_action = self.profile and action in ("merge", "approve_external", "confirm_live")
        if (set(body) != set(FIELDS) or not isinstance(action, str) or not isinstance(payload, dict)
                or (not cell_action and not valid_payload(action, payload))
                or (self.profile and action == "set_policy" and payload["key"] not in ("enabled", "auto_send"))
                or type(revision) is not int or revision < 0
                or (action in POLICY_ACTIONS) != (number is None)
                or (number is not None and (type(number) is not int or number <= 0))):
            raise Rejected(400, "bad_request")
        if self.profile and action not in ("emergency_stop", "stop_ticket"):
            from .nexora_flow import validate_command
            if validate_command(self.profile, action, number, payload) is not True:
                raise Rejected(409, "not_allowed")
        # A replay of an earlier grant must not look successful after cancellation.
        if number is not None and not (for_cancel and action == "stop_ticket") and (
                gate.cancelled(self.paths, number) or (self.decisions / f"{number}.cancel.json").exists()):
            raise Rejected(409, "cancel_not_allowed")
        counter = restriction(action, payload)
        # The command answers for the worker database whose view the Owner was looking at. A rebuilt
        # database restarts its revisions, so the same click must also get a new identity there.
        view = self.overview()["overview"]
        store = view.get("store_id") if view else None
        project = self.profile.project if self.profile else MICROBIG
        person = self.accounts.person(actor) if self.accounts else None
        grant = person.get("merge", {}).get(project) if person else None
        command_id = delivery_people.command_id(store, action, number, revision, payload, actor, grant)
        inflight = lambda: gate.unfinished_claims(self.paths, ticket=number)
        if self.profile:
            # Even a repeated click has to match the current cell and its authority.
            self._check(action, number, revision, payload, for_cancel)
        if action != "emergency_stop" and (self.paths.commands / f"{command_id}.json").exists():
            return dict(accepted=True, command_id=command_id, revocation="confirmed" if counter else None,
                        inflight=inflight() if counter else [])
        if not self.profile:
            self._check(action, number, revision, payload, for_cancel)
        command = dict(command_id=command_id, action=action, ticket=number, revision=revision,
                       payload=payload, actor=actor, at=int(self.clock()), store=store)
        if counter:
            state, outstanding = gate.revoke(self.paths, counter, number, command, self._publish,
                                             timeout=self.lock_timeout, now=self.clock())
            return dict(accepted=True, command_id=command_id, revocation=state, inflight=outstanding)
        ledger = gate.snapshot_for_grant(self.paths, self._publish, actor, timeout=self.lock_timeout,
                                         now=self.clock())
        self._publish(command, ledger)
        return dict(accepted=True, command_id=command_id, revocation=None, inflight=[])

    def _cancel_target(self, number):
        view = self.overview()
        if view["stale"]:
            raise Rejected(409, "cancel_unconfirmed")
        overview = view["overview"]
        ticket = self._view_of(number, overview)
        if ticket is None:
            if (self.paths.tickets / f"{number}.json").exists() or any(t["number"] == number for t in overview["tickets"]):
                raise Rejected(409, "cancel_unconfirmed")
        elif ticket["number"] != number:
            raise Rejected(409, "cancel_unconfirmed")
        elif self.profile:
            if (ticket.get("cancel_reason") or ticket.get("ops") or not isinstance(ticket.get("prs"), list)
                    or ticket["state"] in ("merge_unknown", "merging", "reply_unknown", "replied")
                    or any(p.get("merge_sha") or p["state"] not in ("draft", "merge_wait", "external_wait", "approval_void")
                           for p in ticket["prs"])):
                raise Rejected(409, "cancel_not_allowed")
        elif ticket.get("cancel_reason") or flow.cancel_reason(ticket):
            raise Rejected(409, "cancel_not_allowed")
        return ticket

    def stop_for_cancel(self, number, actor):
        """Do not acknowledge a cancel on a pending revocation or an outward call in flight."""
        try:
            ticket = self._cancel_target(number)
            if ticket is not None:
                status, result = self.command(dict(action="stop_ticket", ticket=number, revision=ticket["revision"],
                                                   payload={}), actor, for_cancel=True)
                if status != 202 or result.get("revocation") != "confirmed" or result["inflight"]:
                    return "cancel_unconfirmed"
            # A claim could have won the lock since the first read. Block future grants too,
            # even if intake has yet to discover the ticket or the worker database is rebuilt.
            with gate.lock(self.paths, self.lock_timeout):
                current = self._cancel_target(number)
                if ((current is not None and ticket is None) or gate.unfinished_claims(self.paths, ticket=number)):
                    return "cancel_unconfirmed"
                self._exclusive(self.paths.revoke / f"{number}.cancel", dict(schema=1, ticket=number))
        except Rejected as error:
            return error.code
        except (gate.LockBusy, OSError, KeyError, TypeError, ValueError, AttributeError):
            return "cancel_unconfirmed"
        return None

    def permit(self, number, report_revision, actor):
        """Record that approving this proposal also lets GĐ3 carry it to a pull request and a reply.

        Called only after the Agent decision was saved. False leaves the ticket on the manual path."""
        value = self._view_of(number, self.overview()["overview"])
        if value is None or "execute" not in value.get("actions", ()):
            return False
        status, _ = self.command(dict(action="execute", ticket=number, revision=value["revision"],
                                      payload=dict(report_revision=report_revision)), actor)
        return status == 202

    # --- leftover block markers ----------------------------------------------------

    def settle(self):
        try:
            return gate.settle(self.paths, self._publish)
        except (OSError, KeyError, TypeError, ValueError) as error:
            LOG.warning("Delivery block markers not applied exception=%s", type(error).__name__)
            return False

    def start(self):
        """Apply markers now and retry every second while any remain."""
        def loop():
            while True:
                self.settle()
                if self._stop.wait(1):
                    return

        self._thread = threading.Thread(target=loop, name="delivery-settle", daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
