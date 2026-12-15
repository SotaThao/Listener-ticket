"""Offline rehearsal only. No deployment entry point or publication authority.

Actor receipts come from the supervisor after identity and image verification.
Only the trusted host can bind jobs, acknowledge process death or supply time.
"""
import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager

STAGES = ("play", "store", "judge", "done")
PINS = {"job_id", "revision", "target_ref", "operation_id", "plan_hash", "domain"}
HEX = re.compile(r"[0-9a-f]{64}")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def require(ok):
    if not ok:
        raise ValueError("invalid binding, lease, stage or receipt")


def token():
    return secrets.token_hex(32)


def validate(lease, proof, previous):
    require(type(proof) is dict and set(proof) == {
        "origin", "lease_hash", "domain", "before_sha256", "after_sha256", "sample_hash"})
    require(proof["origin"] == lease["stage"] and proof["lease_hash"] == fingerprint(lease))
    require(proof["domain"] == lease["binding"]["domain"] == "rehearsal")
    pair = proof["before_sha256"], proof["after_sha256"], proof["sample_hash"]
    require(pair[0] != pair[1] and all(type(h) is str and HEX.fullmatch(h) for h in pair))
    require(previous is None or previous == pair)
    return pair


class Queue:
    """One SQLite queue per isolated lab. Never hold a lock over browser or store I/O."""

    def __init__(self, db: sqlite3.Connection, *, clock=lambda: int(time.time())):
        require(not db.in_transaction)
        self.db, self.clock = db, clock
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("""CREATE TABLE IF NOT EXISTS rehearsal(
            id INTEGER PRIMARY KEY, job_id TEXT NOT NULL, revision INTEGER NOT NULL,
            operation_id TEXT UNIQUE NOT NULL, binding TEXT NOT NULL,
            queued INTEGER NOT NULL, started INTEGER, runtime TEXT, session TEXT,
            epoch TEXT, state TEXT NOT NULL DEFAULT 'WAIT', stage TEXT DEFAULT 'play',
            pending TEXT, verdict TEXT, sample TEXT, receipts TEXT NOT NULL DEFAULT '[]', UNIQUE(job_id,revision))""")
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS rehearsal_slot ON rehearsal((1))
                    WHERE state IN ('RUN','RESUME','HOLD')""")
        db.execute("CREATE TABLE IF NOT EXISTS rehearsal_time(id INTEGER PRIMARY KEY, stamp INTEGER)")

    @contextmanager
    def _tx(self):
        require(not self.db.in_transaction)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            sql = self.db.execute
            now = self.clock()
            prev = sql("SELECT stamp FROM rehearsal_time WHERE id=1").fetchone()
            require(type(now) is int and now >= 0 and (not prev or now >= prev[0]))
            sql("INSERT OR REPLACE INTO rehearsal_time VALUES(1,?)", (now,))
            sql("SAVEPOINT transition")
            try:
                yield sql, now
            except (ValueError, sqlite3.IntegrityError):
                # Never let a later wall-clock rollback resurrect an expired capability.
                sql("ROLLBACK TO transition")
                sql("COMMIT")
                raise
            sql("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def add(self, binding, *, start=False):
        require(type(binding) is dict and PINS <= binding.keys())
        require(all(type(binding[k]) is str and binding[k].strip() for k in PINS - {"revision"}))
        require(type(binding["revision"]) is int and binding["revision"] > 0)
        require(binding["domain"] == "rehearsal" and HEX.fullmatch(binding["plan_hash"]))
        with self._tx() as (sql, now):
            if start:
                require(not self._slot(sql) and not sql("SELECT 1 FROM rehearsal WHERE state='WAIT'").fetchone())
            previous = sql("SELECT max(revision) FROM rehearsal WHERE job_id=?", (binding["job_id"],)).fetchone()[0]
            require(previous is None or previous < binding["revision"])
            sql("UPDATE rehearsal SET state='STALE' WHERE job_id=? AND state='WAIT'", (binding["job_id"],))
            # Active revisions must reconcile before the new revision is admitted.
            active = self._slot(sql)
            require(not active or active["job_id"] != binding["job_id"])
            row_id = sql("""INSERT INTO rehearsal(job_id,revision,operation_id,binding,queued)
                VALUES(?,?,?,?,?)""", (binding["job_id"], binding["revision"], binding["operation_id"],
                                       canonical(binding), now)).lastrowid
            return self._start(sql, now, row_id) if start else row_id

    @staticmethod
    def _slot(sql):
        return sql("SELECT * FROM rehearsal WHERE state IN ('RUN','RESUME','HOLD')").fetchone()

    @staticmethod
    def _lease(r):
        return dict(id=r["id"], binding=json.loads(r["binding"]), epoch=r["epoch"],
                    runtime=r["runtime"], session=r["session"], stage=r["stage"],
                    deadline=r["started"] + 300)

    def _history(self, r):
        lease = self._lease(r)
        require(all(lease["binding"][k] == r[k] for k in ("job_id", "operation_id", "revision")))
        events = json.loads(r["receipts"])
        require(type(events) is list and len(events) < 3 and STAGES[len(events)] == r["stage"])
        pair = None
        for i, (epoch, proof) in enumerate(events):
            require(type(epoch) is str and HEX.fullmatch(epoch))
            pair = validate(dict(lease, epoch=epoch, stage=STAGES[i]), proof, pair)
        return events, pair

    def _safe(self, r):
        try:
            self._history(r)
            return r["pending"] is None
        except (ValueError, TypeError, KeyError, IndexError):
            return False

    def claim(self):
        with self._tx() as (sql, now):
            sql("UPDATE rehearsal SET state='EXPIRED' WHERE state='WAIT' AND queued<=?", (now - 900,))
            r = self._slot(sql)
            if r and r["state"] == "RUN" and now >= r["started"] + 300:
                sql("UPDATE rehearsal SET state='HOLD' WHERE id=?", (r["id"],))
                return None
            if r and r["state"] != "RESUME":
                return None
            if r and not self._safe(r):
                sql("UPDATE rehearsal SET state='HOLD' WHERE id=?", (r["id"],))
                return None
            if r and now >= r["started"] + 300:
                sql("UPDATE rehearsal SET state='EXPIRED' WHERE id=?", (r["id"],))
                r = None
            if not r:
                r = sql("SELECT * FROM rehearsal WHERE state='WAIT' ORDER BY id LIMIT 1").fetchone()
            if not r:
                return None
            return self._start(sql, now, r["id"])

    def _start(self, sql, now, row_id):
        sql("""UPDATE rehearsal SET state='RUN', epoch=?, started=coalesce(started,?),
               runtime=coalesce(runtime,?),session=coalesce(session,?) WHERE id=?""",
            (token(), now, token(), token(), row_id))
        return self._lease(self._slot(sql))

    def _current(self, sql, lease, now):
        r = self._slot(sql)
        require(r and r["state"] == "RUN" and r["started"] <= now < r["started"] + 300)
        require(canonical(lease) == canonical(self._lease(r)))
        return r

    def begin(self, lease):
        with self._tx() as (sql, now):
            r = self._current(sql, lease, now)
            require(self._safe(r))
            sql("UPDATE rehearsal SET pending=? WHERE id=?", (fingerprint(lease), r["id"]))
            return r["stage"]

    def advance(self, lease, origin, proof, *, sample=None):
        with self._tx() as (sql, now):
            r = self._current(sql, lease, now)
            require(r["pending"] == fingerprint(lease) and origin == r["stage"])
            events, pair = self._history(r)
            validate(lease, proof, pair)
            events.append([r["epoch"], proof])
            stage = STAGES[len(events)]
            verdict = record = None
            if stage == "done":
                require(type(sample) is dict and fingerprint(sample) == proof["sample_hash"])
                verdict = judge(lease["binding"], sample)
                record = canonical(sample)
            sql("""UPDATE rehearsal SET receipts=?,pending=NULL,stage=?,state=?,verdict=?,sample=?
                   WHERE id=?""", (canonical(events), stage, "DONE" if stage == "done" else "RUN",
                                   verdict, record, r["id"]))
        lease["stage"] = stage
        return stage

    def recover(self, *, stopped_epoch=None):
        with self._tx() as (sql, now):
            r = self._slot(sql)
            if not r:
                return None
            require(stopped_epoch == r["epoch"])
            state = "HOLD"
            if self._safe(r):
                state = "EXPIRED" if now >= r["started"] + 300 else "RESUME"
            sql("UPDATE rehearsal SET state=? WHERE id=?", (state, r["id"]))
            return state

    def result(self, lease):
        """Read back a completed result, including after loss of the final reply."""
        row = self.db.execute("SELECT * FROM rehearsal WHERE id=?", (lease["id"],)).fetchone()
        return self.verified_result(row, lease)

    @staticmethod
    def verified_result(row, lease):
        require(row and row["state"] == "DONE" and row["pending"] is None and row["stage"] == "done")
        require(canonical(dict(lease, stage="done")) == canonical(Queue._lease(row)))
        events = json.loads(row["receipts"])
        require(len(events) == 3 and events[-1][0] == row["epoch"])
        pair = None
        for i, (epoch, proof) in enumerate(events):
            pair = validate(dict(lease, epoch=epoch, stage=STAGES[i]), proof, pair)
        sample = json.loads(row["sample"])
        require(fingerprint(sample) == pair[2] and judge(lease["binding"], sample) == row["verdict"])
        return row["verdict"]

    def rows(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM rehearsal ORDER BY id")]


def compile_read(plan, proposal, *, proof, view, roles, enabled):
    """Resolve references in a host-supplied, pinned semantic view, never model code.

    This rehearsal supports two operations on a local list and no business writes.
    The synthetic adapter owns the view and the mapping to accessible names.
    """
    require(enabled is True and plan["intent"] == "bug" and
            (len(plan["objectives"]) == 1 or (plan.get("state") == "APPEND" and
             len(plan["objectives"]) == 2 and plan["facts"][-1]["name"] == "append")))
    require(type(proposal) is dict and set(proposal) == {"action", "role", "subject", "control", "target"})
    require(set(view) == {"title", "role", "tab", "search", "query", "items", "route", "component", "id"})
    if len(roles) != 1 or roles[0] != view["role"]:
        raise ValueError("Cần xác nhận vai nào đang mở màn hình này.")
    require(proposal["role"] == view["role"] and re.fullmatch(r"[a-z]{2,24}", view["role"]))
    require(re.fullmatch(r"/[a-z0-9-]{1,64}", view["route"]))
    require(all(type(view[k]) is str and re.fullmatch(r"[\w -]{1,60}", view[k])
                for k in ("title", "tab", "search", "query", "component", "id")))
    items = view["items"]
    require(type(items) is list and len(items) == 2 and
            all(type(t) is str and re.fullmatch(r"[\w -]{1,60}", t) for t in items))
    require(len({t.casefold() for t in items}) == 2 and
            items == [proposal["subject"], proposal["control"]])
    method = proposal["action"]
    require(method in ("select_tab", "filter_local"))
    target = "tab" if method == "select_tab" else "search"
    require(proposal["target"] == view[target])
    reports = [f["text"] for f in plan["facts"] if f["name"] == "observed"]
    require(len(reports) == 1)
    text = reports[0]
    require(all(re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", text, re.I)
                for v in (view["title"], proposal["subject"])))
    events = {"select_tab": (r"(?:chọn|bấm|đổi sang|chuyển sang)(?:\s+(?:thẻ|tab))?", view["tab"]),
              "filter_local": (r"(?:tìm|lọc|nhập)(?:\s+(?:kiếm|theo|từ khóa))?", view["query"])}
    # Conservative lab grammar. Ambiguous wording must go to clarification, never execution.
    require(not re.search(r"(?<!\w)(không|chưa|đừng|biến mất|đã mất)(?!\w)", text, re.I))
    subject = r"""(?<!\w)["“‘']?""" + re.escape(proposal["subject"]) + r"""["”’']?(?!\w)"""
    stale = r"(?<!\w)vẫn\s+(?:còn(?:\s+hiện)?|thấy|hiện|có|hiển thị|xuất hiện)(?!\w)"
    require(re.search(subject + r"\s+" + stale + r"(?=\s*[,.;!?]|$)", text, re.I)
            or re.search(stale + r"\s+(?:dòng\s+)?" + subject + r"(?=\s*[,.;!?]|$|\s+(?:và|trong|trên)\b)",
                         text, re.I))
    matches = []
    for key, (verb, label) in events.items():
        literal = re.escape(label)
        exact = r"""(?:["“‘']""" + literal + r"""["”’']|""" + literal + r"(?=[.,!?;:]|$|\s+(?:thì|vẫn|nhưng|mà)\b))"
        if re.search(r"(?<!\w)" + verb + r"\s+" + exact, text, re.I):
            matches.append(key)
    require(matches == [method])
    require(view["query"].casefold() in items[1].casefold() and view["query"].casefold() not in items[0].casefold())
    # Synthetic source is a data file, read in full via CaseTools, not executable input.
    require(proof["location"]["target"] == "fe_webapp" and proof["location"]["method"] == "source_lookup"
            and json.loads(" ".join(proof["untrusted_lines"])) == view)
    ref = proof["ref"]
    case = dict(claim="reported", subject_ref="subject", role=view["role"], environment="rehearsal",
                source_refs=[ref], test_data_ref="data:" + fingerprint(view), mask_policy_ref="mask-v1",
                expected_basis="reported_only", steps=[
                    dict(action=act, target_ref=name, ready_ref="stable", observation_ref=obs)
                    for act, name, obs in (("open_view", "view", "loaded"), ("capture_masked", "view", "pre"),
                                            (method, target, "changed"), ("wait_for_signal", target, "active"),
                                            ("read_value", "subject", "value"), ("capture_masked", "view", "post"))],
                comparison=dict(predicate="contains_item", positive_control_ref="control", subject_ref="subject",
                                before_ref="pre", after_ref="post", inconclusive_if=["missing", "unstable"]))
    return dict(platform="Webapp", read_only=True, plan_digest=plan["binding_digest"],
                objective_ref=plan["objectives"][0]["id"], source_refs=[ref], case_contract=case)


def sealed_read(session, grant, view):
    """Trusted Listener host only. Re-read the current sealed M2 row, never trust a model preview."""
    current = session.next(session.job_id, session.version)
    result = current["preview"]
    require(result and result["route"] == "ui_review" and result["intent"] == "bug"
            and result["publication"] is False and result["write_owner"] == "Listener"
            and result["binding_digest"] == current["binding_digest"] == grant["plan_digest"]
            and result["revision"] == current["revision"] and len(result["items"]) in (1, 2))
    if len(result["items"]) == 2:
        require(result["target_ref"] and result["revision"] > 1
                and result["items"][1]["method"] == "context" and result["items"][1]["runtime"] == "not_applicable")
    item = result["items"][0]
    case = grant["case_contract"]
    require(item["objective_ref"] == grant["objective_ref"] and item["case_contract"] == case
            and item["status"] == "awaiting_ui" and case["test_data_ref"] == "data:" + fingerprint(view)
            and case["role"] == view["role"] and case["expected_basis"] == "reported_only")
    evidence = item["proofs"][case["source_refs"][0]]
    require(evidence["sha"] == result["source_pins"]["fe_webapp"]["sha40"])
    return dict(domain="rehearsal", job_id=session.job_id, revision=result["revision"],
                operation_id=current["operation_id"], source_pins=result["source_pins"],
                plan_hash=fingerprint(case), policy_hash=fingerprint(grant),
                target_ref=result["target_ref"] or result["topic_ref"], topic_ref=result["topic_ref"],
                actor_ref=result["actor_ref"], decision_ref=result["decision_ref"], input_digest=current["input_digest"],
                scenario_id=item["scenario_id"], objective_ref=item["objective_ref"], role=case["role"], version=session.version,
                action=case["steps"][2]["action"], view_hash=fingerprint(view), publication=False)


def judge(binding, sample):
    """Interpret a measured stale list only when the positive control is visible."""
    if binding.get("domain") != "rehearsal" or binding.get("publication") is not False:
        return "UNKNOWN"
    return measure_list(binding, sample)


def measure_list(binding, sample):
    """Pure comparison. A measurement by itself never confers permission."""
    if (type(sample) is not dict or set(sample) != {"action", "role", "before", "after", "safe"}
            or sample["role"] != binding.get("role") or sample["action"] != binding.get("action")
            or sample["action"] not in ("select_tab", "filter_local")
            or sample["safe"] is not True):
        return "UNKNOWN"
    for name in ("before", "after"):
        state = sample[name]
        if (type(state) is not dict or set(state) != {"active", "control", "subject", "ready"}
                or any(type(x) is not bool for x in state.values()) or not state["ready"]
                or not state["control"] or state["active"] != (name == "after")):
            return "UNKNOWN"
    if not sample["before"]["subject"]:
        return "UNKNOWN"
    return "OBSERVED" if sample["after"]["subject"] else "NOT_OBSERVED"
