"""The delivery worker's own SQLite database. No other process opens it."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import secrets
import sqlite3

VERSION = 2
_TICKETS = """
CREATE TABLE tickets(number INTEGER PRIMARY KEY,
  activation_id INTEGER NOT NULL REFERENCES activations(id), issue_id INTEGER NOT NULL UNIQUE,
  chat_id INTEGER, message_id INTEGER, topic_id INTEGER, source_sha TEXT, source_code TEXT,
  verify_id TEXT, state TEXT NOT NULL, paused INTEGER NOT NULL DEFAULT 0, reason TEXT,
  ticket_digest TEXT NOT NULL, report TEXT NOT NULL, report_revision TEXT, patch_sha TEXT,
  content_changed INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1,
  auto_merge_grant TEXT, auto_send_grant TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, admin_request_id TEXT UNIQUE,
  UNIQUE(chat_id,message_id),
  CHECK ((admin_request_id IS NULL AND chat_id IS NOT NULL AND message_id IS NOT NULL)
      OR (admin_request_id IS NOT NULL AND chat_id IS NULL AND message_id IS NULL AND auto_send_grant IS NULL)));
"""
SCHEMA = """
CREATE TABLE IF NOT EXISTS policy(id INTEGER PRIMARY KEY CHECK(id=1), store_id TEXT NOT NULL, ledger_id TEXT,
  generation TEXT, enabled INTEGER NOT NULL DEFAULT 0, enabled_disable INTEGER NOT NULL DEFAULT 0,
  resumed_stop INTEGER NOT NULL DEFAULT 0,
  auto_merge INTEGER NOT NULL DEFAULT 0, auto_merge_off INTEGER NOT NULL DEFAULT 0,
  auto_send INTEGER NOT NULL DEFAULT 0, auto_send_off INTEGER NOT NULL DEFAULT 0,
  ops_alert INTEGER NOT NULL DEFAULT 0, ops_off INTEGER NOT NULL DEFAULT 0,
  revision INTEGER NOT NULL DEFAULT 1, github_denied INTEGER NOT NULL DEFAULT 0,
  state_written TEXT, state_writing TEXT,
  CHECK(enabled=1 OR (auto_merge=0 AND auto_send=0 AND ops_alert=0)));
CREATE TABLE IF NOT EXISTS activations(id INTEGER PRIMARY KEY, generation TEXT NOT NULL, floor INTEGER NOT NULL,
  enabled_at TEXT NOT NULL, disabled_at TEXT);
""" + _TICKETS + """
CREATE TABLE IF NOT EXISTS approvals(id INTEGER PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES tickets(number),
  kind TEXT NOT NULL CHECK(kind IN('execute','patch','merge','reply')), pr INTEGER, head_sha TEXT, base_sha TEXT,
  draft_revision INTEGER, binding_sha TEXT NOT NULL, vector TEXT NOT NULL, command_id TEXT NOT NULL,
  actor TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN('active','used','void')), at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS prs(number INTEGER PRIMARY KEY, head_sha TEXT NOT NULL, base_sha TEXT NOT NULL,
  branch TEXT NOT NULL, state TEXT NOT NULL, created_by_gd3 INTEGER NOT NULL,
  auto_eligible INTEGER NOT NULL DEFAULT 0, files TEXT NOT NULL DEFAULT '[]', checks TEXT NOT NULL DEFAULT '{}',
  merge_sha TEXT, merge_parent TEXT, base_ok INTEGER, head_ok INTEGER, merged_at TEXT, checked_at TEXT);
CREATE TABLE IF NOT EXISTS ticket_prs(ticket INTEGER NOT NULL REFERENCES tickets(number),
  pr INTEGER NOT NULL REFERENCES prs(number), head_sha TEXT NOT NULL, scope TEXT NOT NULL,
  PRIMARY KEY(ticket,pr));
CREATE TABLE IF NOT EXISTS operations(op_key TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN('create_ref','create_pr','update_ref','merge')),
  ticket INTEGER, pr INTEGER, payload TEXT NOT NULL, vector TEXT NOT NULL, claim TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN('reserved','done','not_sent','unknown','reconciled')),
  reserved_at TEXT NOT NULL, finished_at TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS fixes(request_id TEXT PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES tickets(number),
  permit INTEGER NOT NULL REFERENCES approvals(id), pr INTEGER NOT NULL, head TEXT NOT NULL, new_head TEXT,
  status TEXT NOT NULL CHECK(status IN('requested','sending','applied','failed','void')), code TEXT,
  at TEXT NOT NULL, UNIQUE(ticket,pr,head));
CREATE TABLE IF NOT EXISTS live_checks(request_id TEXT PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES tickets(number),
  final_sha TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN('requested','fixed','still','unsure','failed','void')), note TEXT,
  at TEXT NOT NULL, UNIQUE(ticket,final_sha));
CREATE TABLE IF NOT EXISTS deploy_slot(id INTEGER PRIMARY KEY CHECK(id=1), pr INTEGER, merge_sha TEXT,
  taken_at TEXT);
CREATE TABLE IF NOT EXISTS deployments(merge_sha TEXT PRIMARY KEY, pr INTEGER NOT NULL, run_id INTEGER,
  attempt INTEGER, proofs TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN('waiting','verified','unverified')),
  first_seen TEXT NOT NULL, verified_at TEXT);
CREATE TABLE IF NOT EXISTS releases(ticket INTEGER PRIMARY KEY REFERENCES tickets(number), final_sha TEXT,
  status TEXT NOT NULL CHECK(status IN('waiting','ready','hold')), reason TEXT, ready_at TEXT,
  checked_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drafts(ticket INTEGER NOT NULL REFERENCES tickets(number), revision INTEGER NOT NULL,
  text TEXT NOT NULL, draft_sha TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN('template','agent','owner')),
  reply_seq INTEGER NOT NULL, at TEXT NOT NULL, PRIMARY KEY(ticket,revision));
CREATE TABLE IF NOT EXISTS sends(ticket INTEGER PRIMARY KEY REFERENCES tickets(number),
  outbox_id TEXT NOT NULL UNIQUE, draft_revision INTEGER NOT NULL, draft_sha TEXT NOT NULL,
  source_sha TEXT NOT NULL, final_sha TEXT NOT NULL, origin TEXT NOT NULL CHECK(origin IN('owner','auto')),
  status TEXT NOT NULL CHECK(status IN('permitted','sent','not_sent','unknown')),
  code TEXT, message_id INTEGER, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS commands(command_id TEXT PRIMARY KEY, action TEXT NOT NULL, ticket INTEGER,
  status TEXT NOT NULL CHECK(status IN('accepted','rejected')), code TEXT, actor TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS alerts(alert_key TEXT PRIMARY KEY, ticket INTEGER, kind TEXT NOT NULL,
  first_at TEXT NOT NULL, cleared_at TEXT, outbox_id TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL,
  action TEXT NOT NULL, ticket INTEGER, pr INTEGER, before TEXT, after TEXT, detail TEXT);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT,'audit'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT,'audit'); END;
"""


def iso(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


class Store:
    def __init__(self, path, *, clock, schema=SCHEMA):
        self.clock = clock
        fresh = not path.exists()
        self.db = sqlite3.connect(path, timeout=2.0, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        for pragma in ("journal_mode=WAL", "synchronous=FULL", "foreign_keys=ON", "busy_timeout=2000"):
            self.db.execute("PRAGMA " + pragma)
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        target = VERSION if schema is SCHEMA else 1  # Nexora owns its separate v1 schema.
        if version not in range(target + 1):
            self.db.close()
            raise RuntimeError("delivery database version not supported")
        if version == 0:
            self.db.executescript("BEGIN;" + schema + f"PRAGMA user_version={target};COMMIT;")
        elif version == 1 and target == 2:
            try:
                self._upgrade_sources()
            except BaseException:
                self.db.close()
                raise
        if fresh and os.name == "posix":
            os.chmod(path, 0o600)
        self.db.execute("INSERT OR IGNORE INTO policy(id,store_id) VALUES(1,?)", (secrets.token_hex(16),))

    def _upgrade_sources(self):
        """Rebuild only Microbig tickets to allow a source without Telegram identifiers."""
        self.run("PRAGMA foreign_keys=OFF")
        with self.tx():
            self.run(_TICKETS.replace("CREATE TABLE tickets(", "CREATE TABLE tickets_v2("))
            columns = [row["name"] for row in self.all("PRAGMA table_info(tickets_v2)")][:-1]
            if columns != [row["name"] for row in self.all("PRAGMA table_info(tickets)")]:
                raise RuntimeError("unexpected delivery tickets schema")
            self.run("INSERT INTO tickets_v2 SELECT *, NULL FROM tickets")
            self.run("DROP TABLE tickets")
            self.run("ALTER TABLE tickets_v2 RENAME TO tickets")
            if self.one("PRAGMA foreign_key_check"):
                raise RuntimeError("delivery foreign key mismatch")
            self.run("PRAGMA user_version=2")
        self.run("PRAGMA foreign_keys=ON")

    def close(self):
        self.db.close()

    def now(self):
        return iso(self.clock())

    @contextmanager
    def tx(self):
        if self.db.in_transaction:
            yield self
            return
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def one(self, sql, *args):
        row = self.db.execute(sql, args).fetchone()
        return dict(row) if row else None

    def all(self, sql, *args):
        return [dict(row) for row in self.db.execute(sql, args)]

    def run(self, sql, *args):
        return self.db.execute(sql, args)

    def insert(self, table, **values):
        columns = ",".join(values)
        marks = ",".join("?" * len(values))
        return self.db.execute(f"INSERT INTO {table}({columns}) VALUES({marks})", tuple(values.values()))

    def replace(self, table, **values):
        columns = ",".join(values)
        marks = ",".join("?" * len(values))
        return self.db.execute(f"INSERT OR REPLACE INTO {table}({columns}) VALUES({marks})", tuple(values.values()))

    def policy(self):
        return self.one("SELECT * FROM policy WHERE id=1")

    def set_policy(self, **values):
        values["revision"] = self.policy()["revision"] + 1
        assignments = ",".join(f"{key}=?" for key in values)
        self.run(f"UPDATE policy SET {assignments} WHERE id=1", *values.values())

    def ticket(self, number):
        return self.one("SELECT * FROM tickets WHERE number=?", number)

    def tickets(self):
        return self.all("SELECT * FROM tickets ORDER BY number DESC")

    def update_ticket(self, number, *, bump=True, **values):
        """Every visible change advances the revision the Owner confirms against."""
        current = self.ticket(number)
        changed = {k: v for k, v in values.items() if current[k] != v}
        if not changed and not bump:
            return current
        changed["updated_at"] = self.now()
        if bump:
            changed["revision"] = current["revision"] + 1
        assignments = ",".join(f"{key}=?" for key in changed)
        self.run(f"UPDATE tickets SET {assignments} WHERE number=?", *changed.values(), number)
        return self.ticket(number)

    def move(self, number, state, *, actor="worker", action="state", reason=None, detail=None):
        """Change state once, with one audit line."""
        current = self.ticket(number)
        if current["state"] == state and current["reason"] == reason:
            return current
        self.audit(actor, action, ticket=number, before=current["state"], after=state, detail=detail or reason)
        return self.update_ticket(number, state=state, reason=reason)

    def audit(self, actor, action, *, ticket=None, pr=None, before=None, after=None, detail=None):
        self.insert("audit", at=self.now(), actor=actor, action=action, ticket=ticket, pr=pr,
                    before=before, after=after,
                    detail=detail if detail is None or isinstance(detail, str) else json.dumps(detail))

    def links(self, number):
        """The ticket's pull requests with their current GitHub facts."""
        return self.all("SELECT p.*, t.head_sha AS link_head, t.scope FROM ticket_prs t "
                        "JOIN prs p ON p.number=t.pr WHERE t.ticket=? ORDER BY p.number", number)

    def linked_tickets(self, pr):
        return self.all("SELECT t.*, l.scope, l.head_sha AS link_head FROM ticket_prs l "
                        "JOIN tickets t ON t.number=l.ticket WHERE l.pr=? ORDER BY t.number", pr)

    def approval(self, number, kind, pr=None):
        return self.one("SELECT * FROM approvals WHERE ticket=? AND kind=? AND (? IS NULL OR pr=?) "
                        "AND status='active' ORDER BY id DESC", number, kind, pr, pr)

    def void_approvals(self, number, kind, pr=None, status="void"):
        self.run("UPDATE approvals SET status=? WHERE ticket=? AND kind=? AND (? IS NULL OR pr=?) "
                 "AND status='active'", status, number, kind, pr, pr)

    def draft(self, number):
        return self.one("SELECT * FROM drafts WHERE ticket=? ORDER BY revision DESC", number)

    def alert(self, key, ticket, kind):
        self.run("INSERT OR IGNORE INTO alerts(alert_key,ticket,kind,first_at) VALUES(?,?,?,?)",
                 key, ticket, kind, self.now())

    def clear_alerts(self, ticket, *kinds):
        for kind in kinds:
            self.run("UPDATE alerts SET cleared_at=? WHERE ticket=? AND kind=? AND cleared_at IS NULL",
                     self.now(), ticket, kind)
