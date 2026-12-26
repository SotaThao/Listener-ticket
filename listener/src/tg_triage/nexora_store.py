"""A separate database. GitHub numbers are local to a repository, even for one ticket."""
import json

from .delivery_store import Store as BaseStore

SCHEMA = """
CREATE TABLE policy(id INTEGER PRIMARY KEY CHECK(id=1), store_id TEXT NOT NULL, ledger_id TEXT,
 generation TEXT, enabled INTEGER DEFAULT 0, enabled_disable INTEGER DEFAULT 0, resumed_stop INTEGER DEFAULT 0,
 auto_merge INTEGER DEFAULT 0, auto_merge_off INTEGER DEFAULT 0, auto_send INTEGER DEFAULT 0,
 auto_send_off INTEGER DEFAULT 0, ops_alert INTEGER DEFAULT 0, ops_off INTEGER DEFAULT 0,
 revision INTEGER DEFAULT 1, gates TEXT, route TEXT);
CREATE TABLE activations(id INTEGER PRIMARY KEY, generation TEXT NOT NULL, floor INTEGER NOT NULL,
 enabled_at TEXT NOT NULL, disabled_at TEXT);
CREATE TABLE tickets(number INTEGER PRIMARY KEY, activation_id INTEGER NOT NULL REFERENCES activations(id),
 issue_id INTEGER NOT NULL UNIQUE, chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, topic_id INTEGER,
 source_sha TEXT, verify_id TEXT, state TEXT NOT NULL, paused INTEGER DEFAULT 0, reason TEXT,
 ticket_digest TEXT NOT NULL, report TEXT NOT NULL, report_revision TEXT, patch_sha TEXT,
 content_changed INTEGER DEFAULT 0, revision INTEGER DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(chat_id,message_id));
CREATE TABLE prs(number INTEGER PRIMARY KEY, repo TEXT NOT NULL CHECK(repo IN ('be','fe')),
 github_number INTEGER NOT NULL, target TEXT NOT NULL CHECK(target IN ('staging','master')),
 head_sha TEXT NOT NULL, base_sha TEXT NOT NULL, tree_sha TEXT, head_tree TEXT, branch TEXT NOT NULL, state TEXT NOT NULL,
 merge_sha TEXT, merged_at TEXT, carried INTEGER, reason TEXT, can_merge INTEGER DEFAULT 0,
 UNIQUE(repo,github_number), UNIQUE(number,repo,target));
CREATE TABLE ticket_prs(ticket INTEGER NOT NULL REFERENCES tickets(number), pr INTEGER NOT NULL UNIQUE,
 repo TEXT NOT NULL, target TEXT NOT NULL, head_sha TEXT NOT NULL, scope TEXT NOT NULL,
 PRIMARY KEY(ticket,repo,target), FOREIGN KEY(pr,repo,target) REFERENCES prs(number,repo,target));
CREATE TABLE approvals(id INTEGER PRIMARY KEY, ticket INTEGER NOT NULL REFERENCES tickets(number),
 kind TEXT NOT NULL, pr INTEGER REFERENCES prs(number), binding_sha TEXT NOT NULL, vector TEXT NOT NULL,
 command_id TEXT NOT NULL, actor TEXT NOT NULL, status TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE operations(op_key TEXT PRIMARY KEY,
 kind TEXT NOT NULL CHECK(kind IN ('create_tree','create_commit','create_ref','create_pr','ready','merge','close_issue')),
 ticket INTEGER NOT NULL, pr INTEGER REFERENCES prs(number), payload TEXT NOT NULL, vector TEXT NOT NULL,
 claim TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('reserved','done','not_sent','unknown')),
 reserved_at TEXT NOT NULL, finished_at TEXT, result TEXT);
CREATE TABLE deploy_slot(id INTEGER PRIMARY KEY CHECK(id=1), pr INTEGER REFERENCES prs(number), taken_at TEXT);
CREATE TABLE deployments(pr INTEGER PRIMARY KEY REFERENCES prs(number), merge_sha TEXT NOT NULL,
 run_id INTEGER, attempt INTEGER, proofs TEXT NOT NULL, status TEXT NOT NULL, first_seen INTEGER NOT NULL,
 verified_at INTEGER, need TEXT NOT NULL, tip TEXT NOT NULL);
CREATE TABLE live_checks(request_id TEXT PRIMARY KEY, ticket INTEGER REFERENCES tickets(number), env TEXT NOT NULL,
 release_id TEXT NOT NULL, status TEXT NOT NULL, note TEXT, at INTEGER NOT NULL);
CREATE UNIQUE INDEX pending ON live_checks(ticket,env,release_id) WHERE status='requested';
CREATE TABLE releases(ticket INTEGER PRIMARY KEY REFERENCES tickets(number), release_id TEXT NOT NULL,
 versions TEXT NOT NULL, checked_at INTEGER NOT NULL);
CREATE TABLE drafts(ticket INTEGER REFERENCES tickets(number), revision INTEGER NOT NULL, text TEXT NOT NULL,
 draft_sha TEXT NOT NULL, origin TEXT NOT NULL, reply_seq INTEGER NOT NULL, at TEXT NOT NULL,
 PRIMARY KEY(ticket,revision));
CREATE TABLE sends(ticket INTEGER PRIMARY KEY REFERENCES tickets(number), outbox_id TEXT UNIQUE NOT NULL,
 draft_revision INTEGER NOT NULL, draft_sha TEXT NOT NULL, source_sha TEXT NOT NULL, release_id TEXT NOT NULL,
 origin TEXT NOT NULL, status TEXT NOT NULL, code TEXT, message_id INTEGER, at INTEGER NOT NULL);
CREATE TABLE commands(command_id TEXT PRIMARY KEY, action TEXT NOT NULL, ticket INTEGER,
 status TEXT NOT NULL, code TEXT, actor TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE audit(id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL,
 action TEXT NOT NULL, ticket INTEGER, pr INTEGER, before TEXT, after TEXT, detail TEXT);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT,'audit'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT,'audit'); END;
"""


class Store(BaseStore):
    def __init__(self, path, *, clock):
        super().__init__(path, clock=clock, schema=SCHEMA)
        self.one("SELECT repo,github_number,target FROM prs LIMIT 1")

    def link(self, ticket, repo, target, github_number, branch, head, base, scope):
        with self.tx():
            key = self.insert("prs", repo=repo, github_number=github_number, target=target,
                              branch=branch, head_sha=head, base_sha=base, state="draft").lastrowid
            self.insert("ticket_prs", ticket=ticket, pr=key, repo=repo, target=target,
                        head_sha=head, scope=json.dumps(scope))
            self.audit("worker", "link", ticket=ticket, pr=key, detail=[repo, target, github_number])
            self.update_ticket(ticket)

    def cell(self, row, **values):
        changes = {k: v for k, v in values.items() if row[k] != v}
        if changes:
            with self.tx():
                ticket = self.linked_tickets(row["number"])[0]["number"]
                self.run("UPDATE prs SET " + ",".join(k + "=?" for k in changes) + " WHERE number=?",
                         *changes.values(), row["number"])
                self.audit("worker", "pr", ticket=ticket, pr=row["number"], detail=changes)
                # A moved target branch changes nothing the Owner decides on; what binds it is in the command itself.
                self.update_ticket(ticket, bump=not changes.keys() <= {"base_sha", "tree_sha", "head_tree", "carried"})
            row.update(changes)
