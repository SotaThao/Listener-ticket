"""Admin side of GĐ3: reads worker views and accepts commands.

Admin can only narrow authority (ledger counter or block marker) and record what
the Owner asked for.  It never grants authority, never calls GitHub or Telegram.
Authentication stays in admin.py; this module assumes it already passed.
"""
import logging
from pathlib import Path
import threading
import time

from . import delivery_files as files
from . import delivery_flow as flow
from . import delivery_gate as gate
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
    def __init__(self, paths, *, decisions, telegram_send=False, clock=time.time, lock_timeout=2.0):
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
        stale = value is None or self.clock() - value.get("heartbeat_at", 0) > STALE_AFTER
        if value is not None:
            value.setdefault("gates", {})["telegram_send"] = self.telegram_send
        return dict(configured=True, stale=stale, overview=value)

    def _view_of(self, number, overview):
        """A ticket view only counts when the database behind the current overview wrote it.

        The files of a lost or replaced database stay on disk; they are never served or acted on."""
        value = self._json(self.paths.tickets / f"{number}.json", 1 << 20)
        if value is None or overview is None or value.get("store_id") != overview.get("store_id"):
            return None
        return value

    def ticket(self, number):
        value = self._view_of(number, self.overview()["overview"])
        if value is None:
            return None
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

    def _check(self, action, number, revision, payload):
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
        if action not in _ALWAYS:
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
                if other is None or other["revision"] != item["revision"]:
                    raise Rejected(409, "revision_changed")

    def _publish(self, command, ledger):
        """Write the command with the ledger snapshot it was accepted against. Keeps the first copy."""
        action, number, payload = command["action"], command["ticket"], command["payload"]
        numbers = {number} if number is not None else set()
        if action in ("merge", "approve_head"):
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

    def command(self, body, actor):
        """(status, response) for one authenticated command."""
        try:
            return 202, self._command(body, actor)
        except Rejected as error:
            return error.status, dict(error=error.code)
        except gate.RevokeFailed:
            return 503, dict(error="revoke_failed")
        except (gate.LockBusy, OSError, KeyError, TypeError, AttributeError):
            return 503, dict(error="unavailable")

    def _command(self, body, actor):
        action, number, revision, payload = (body.get(name) for name in FIELDS)
        if (set(body) != set(FIELDS) or not isinstance(action, str) or not valid_payload(action, payload)
                or type(revision) is not int or revision < 0
                or (action in POLICY_ACTIONS) != (number is None)
                or (number is not None and (type(number) is not int or number <= 0))):
            raise Rejected(400, "bad_request")
        counter = restriction(action, payload)
        # The command answers for the worker database whose view the Owner was looking at. A rebuilt
        # database restarts its revisions, so the same click must also get a new identity there.
        view = self.overview()["overview"]
        store = view.get("store_id") if view else None
        command_id = files.digest("|".join((str(store), action, str(number), str(revision),
                                            files.canonical(payload).decode())))
        inflight = lambda: gate.unfinished_claims(self.paths, ticket=number)
        if action != "emergency_stop" and (self.paths.commands / f"{command_id}.json").exists():
            return dict(accepted=True, command_id=command_id, revocation="confirmed" if counter else None,
                        inflight=inflight() if counter else [])
        self._check(action, number, revision, payload)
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
