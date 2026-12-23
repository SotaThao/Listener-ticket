"""Declarative GĐ1 plans. The caller owns the journal transaction."""

from copy import deepcopy
import hashlib
import json

from .code_redact import RedactError
from .issue_format import redact, redact_public_ticket_text
from .models import TICKET_CATEGORIES
from .rules import command_type


def ensure_schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS rules_scenario_plans (
        topic_id TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK (revision > 0),
        decision_id INTEGER NOT NULL REFERENCES rules_decisions(id) ON DELETE CASCADE,
        event_ref TEXT NOT NULL UNIQUE,
        proof TEXT,
        payload TEXT NOT NULL,
        PRIMARY KEY (topic_id, revision)
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS rules_scenario_plan_decision ON rules_scenario_plans(decision_id)")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS rules_scenario_plan_cleanup
        AFTER DELETE ON rules_decisions BEGIN
            DELETE FROM rules_scenario_plans WHERE decision_id=OLD.id;
        END""")


def _digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def _ref(kind, *parts):
    return kind + ":" + _digest(parts)


def _journal_ref(conn, topic_id, decision_id):
    row = conn.execute("""SELECT fingerprint, intent_rule, decision_rule, present_sources, recorded_at
        FROM rules_decisions WHERE id=? AND topic_id=? AND state='READY'""", (decision_id, topic_id)).fetchone()
    if row is None:
        raise ValueError("Missing GĐ1 decision")
    return _ref("journal", *row)


def _plans(conn, topic_id):
    """Validate the entire chain, including the pinned receipt of each supplement."""
    sql = """SELECT decision_id, revision, event_ref, proof, payload FROM rules_scenario_plans
        WHERE topic_id=? ORDER BY revision"""
    previous = None
    for number, row in enumerate(conn.execute(sql, (topic_id,)), 1):
        decision_id, revision, event, proof, payload = row
        plan = json.loads(payload)
        digest = plan.pop("binding_digest", None)
        if (digest != _digest(plan) or plan.get("topic_ref") != _ref("topic", topic_id)
                or plan.get("decision_ref") != _ref("decision", decision_id)
                or plan.get("revision") != number or revision != number or plan.get("intent") not in _FIELDS
                or plan.get("event_ref") != event):
            raise ValueError("Invalid scenario binding")
        plan["binding_digest"] = digest
        if previous is None:
            if (event != _ref("ready", topic_id) or proof is not None
                    or plan["journal_ref"] != _journal_ref(conn, topic_id, decision_id)):
                raise ValueError("Invalid GĐ1 receipt")
        else:
            if (plan["previous_digest"] != previous["binding_digest"]
                    or any(previous[k] != plan[k] for k in ("decision_ref", "intent", "journal_ref", "intake_ref"))
                    or previous.get("target_ref", plan["target_ref"]) != plan["target_ref"]):
                raise ValueError("Broken scenario history")
            receipt = _receipt(conn, *json.loads(proof))
            if not receipt or receipt["receipt_ref"] != plan["receipt_ref"]:
                raise ValueError("Invalid APPEND receipt")
        previous = plan
        yield plan


def latest_plan(conn, topic_id):
    head = None
    for head in _plans(conn, topic_id):
        pass
    return head


# Field semantics come exclusively from GĐ1. Source content is never a tool name.
_GOALS = {
    "observed": ("Xác minh hiện tượng lỗi", "Hành vi nào đã xảy ra trên đối tượng được báo?",
                 "Chỉ ra hiện tượng có bằng chứng và điều kiện còn thiếu để tái hiện."),
    "work": ("Làm rõ phạm vi công việc", "Cần thay đổi gì trên đối tượng được nêu?",
             "Nêu đầu việc, kết quả cần bàn giao và phạm vi chưa rõ."),
    "problem": ("Làm rõ vấn đề người dùng gặp", "Người dùng bị vướng ở bước nào?",
                "Tách tác động được ghi nhận khỏi giả định về nguyên nhân."),
    "proposal": ("Làm rõ đề xuất", "Người gửi muốn thay đổi điều gì?",
                 "Nêu thay đổi được đề nghị và điểm cần xác nhận."),
    "capability": ("Làm rõ khả năng mới", "Người dùng muốn có thể làm gì?",
                   "Nêu khả năng được yêu cầu và kết quả người dùng mong đợi."),
    "append": ("Đối chiếu thông tin bổ sung", "Nguồn mới bổ sung hoặc đính chính điểm nào?",
               "Gắn thông tin mới với mục tiêu gốc và nêu mâu thuẫn còn lại."),
}
_FIELDS = {"bug": ("object", "observed", "expected"), "task": ("object", "work"),
           "feedback": ("object", "problem", "proposal")}


def _fact(name, value, refs):
    try:
        clean = " ".join(redact(redact_public_ticket_text(value)).split())[:800]
    except RedactError:
        clean = ""
    return {"name": name, "text": clean, "basis_refs": sorted(set(refs)), "untrusted": True}


def _ready_inputs(conn, topic_id, decision, source_key):
    fields = {name: (f.value, [source_key(i) for i in f.source_ids])
              for name, f in decision.present.items()}
    facts = []
    for name in _FIELDS[decision.intent]:
        if name not in fields:
            continue
        value, keys = fields[name]
        if not keys:
            continue
        if (name == "proposal" or (name == "problem" and "proposal" not in fields)) and any(
            command_type(row[0] or "") == "feature" for key in keys
            for row in conn.execute("SELECT text FROM messages WHERE chat_id=? AND message_id=?", key)
        ):
            name = "capability"
        facts.append(_fact(name, value, [_ref("source", *key) for key in keys]))
    binding = _digest((topic_id, decision.state, decision.intent, decision.intent_rule,
                       decision.rule, decision.fingerprint, fields, facts))
    return binding, facts


def intake_binding(conn, topic_id, decision, source_key):
    """Draft the plan before routing. The journal rechecks the final source mapping."""
    if decision.state != "READY" or decision.intent not in _FIELDS:
        return None
    binding, facts = _ready_inputs(conn, topic_id, decision, source_key)
    if not any(f["name"] in _GOALS for f in facts):
        from . import gd2_toolbox
        from .assistant_contract import docs_only_enabled
        if facts and docs_only_enabled() and gd2_toolbox.configured():
            return compose_plan(topic_id, None, 1, decision.intent, facts, intake_ref=binding)
        return None
    return compose_plan(topic_id, None, 1, decision.intent, facts, intake_ref=binding)


def compose_plan(topic_id, decision_id, revision, intent, facts, *, intake_ref, target_ref=None, previous_digest=None):
    facts = [dict(f, id=f"F{i}") for i, f in enumerate(facts, 1)]
    shared_ids = [f["id"] for f in facts if f["name"] in ("object", "expected")]
    sources = sorted({ref for f in facts for ref in f["basis_refs"]})
    plan = {
        "topic_ref": _ref("topic", topic_id), "facts_ref": _ref("facts", facts),
        "decision_ref": None if decision_id is None else _ref("decision", decision_id),
        "intake_ref": intake_ref, "state": "APPEND" if previous_digest else "READY",
        "write_owner": "Listener", "revision": revision, "intent": intent, "output_template": intent + ".md",
        "source_refs": sources, "facts": facts, "objectives": [], "scenarios": [], "gaps": [],
    }
    shared = {ref for f in facts if f["name"] in ("object", "expected") for ref in f["basis_refs"]}
    names = {f["name"] for f in facts}
    shared_facts = [f for f in facts if f["id"] in shared_ids]
    for fact in facts:
        name = fact["name"]
        if name not in _GOALS:
            continue
        goal, question, criteria = _GOALS[name]
        refs = sorted(shared.union(fact["basis_refs"]))
        index = len(plan["objectives"]) + 1
        oid = f"O{index}"
        fact_refs = [*shared_ids, fact["id"]]
        plan["objectives"].append({"id": oid, "text": goal, "basis_refs": refs, "fact_refs": fact_refs})
        for linked in (*shared_facts, fact):
            if not linked["text"] or linked.get("missing_text"):
                plan["gaps"].append({"objective_ref": oid, "field": linked["name"],
                                     "reason": "no_safe_text", "basis_refs": linked["basis_refs"]})
        optional = {"observed": "expected", "problem": "proposal", "proposal": "problem"}.get(name)
        if optional and optional not in names and "capability" not in names:
            plan["gaps"].append({"objective_ref": oid, "field": optional, "reason": "missing_field",
                                 "optional": True, "basis_refs": refs})
        plan["scenarios"].append({
            "scenario_id": f"S{index}.1", "objective_ref": oid, "basis_refs": refs, "fact_refs": fact_refs,
            "question": question, "method": "context", "completion_criteria": criteria,
            "required_tools": ["inspect_case"], "result_kind": "context", "status": "planned",
        })
        if name in ("observed", "work", "proposal", "capability"):
            question = ("Luồng xử lý nào có thể giải thích hiện tượng đã ghi nhận?"
                        if name == "observed" else "Phần nào của hệ thống đã hỗ trợ yêu cầu này?")
            plan["scenarios"].append({
                "scenario_id": f"S{index}.2", "objective_ref": oid, "basis_refs": refs, "fact_refs": fact_refs,
                "question": question, "method": "source_lookup",
                "completion_criteria": "Dẫn vị trí mã liên quan hoặc ghi rõ giới hạn tra cứu.",
                "required_tools": ["search_source"], "result_kind": "source_evidence", "status": "planned",
            })
    if facts and not plan["objectives"]:
        # Keep a stable reference for the QA tools without inventing a missing fact.
        plan["objectives"].append(dict(id="O1", text="Đối chiếu yêu cầu đã ghi nhận",
                                       basis_refs=sources, fact_refs=[f["id"] for f in facts]))
    if previous_digest is not None:
        plan.update(previous_digest=previous_digest, target_ref=target_ref)
    plan["binding_digest"] = _digest(plan)
    return plan


def _save(conn, topic_id, decision_id, event, plan, proof=None):
    plan["event_ref"] = event
    plan.pop("binding_digest", None)
    plan["binding_digest"] = _digest(plan)
    conn.execute("""INSERT INTO rules_scenario_plans
        (topic_id, revision, decision_id, event_ref, proof, payload) VALUES (?,?,?,?,?,?)""",
        (topic_id, plan["revision"], decision_id, event,
         json.dumps(proof) if proof else None, json.dumps(plan, ensure_ascii=False)))


def record_ready(conn, decision_ref, decision, provenance, frozen=None, *, gd2_repro=False, project_id=None):
    if decision.state != "READY" or decision.intent not in _FIELDS:
        return
    row = conn.execute("SELECT topic_id FROM rules_decisions WHERE id=? AND state='READY'",
                       (decision_ref,)).fetchone()
    if not row or latest_plan(conn, row[0]):
        return
    topic = row[0]
    refs = {ref: (a["chat_id"], a["message_id"]) for k, field in decision.present.items()
            for ref, a in zip(field.source_ids, provenance[k], strict=True)}
    if frozen is None:
        frozen = intake_binding(conn, topic, decision, refs.__getitem__)
        if frozen is None:
            return
    else:
        binding, _ = _ready_inputs(conn, topic, decision, refs.__getitem__)
        if binding != frozen["intake_ref"]:
            raise ValueError("Scenario sources changed after routing")
    plan = dict(frozen)
    digest = plan.pop("binding_digest", None)
    if (digest != _digest(plan) or plan["decision_ref"] is not None
            or plan["topic_ref"] != _ref("topic", topic) or plan["intent"] != decision.intent):
        raise ValueError("Invalid scenario draft")
    plan["decision_ref"] = _ref("decision", decision_ref)
    plan["journal_ref"] = _journal_ref(conn, topic, decision_ref)
    if gd2_repro:
        # Bind the handoff to revision one, before any GitHub operation. Never infer it
        # from the absence of a legacy job after recovery.
        plan["source_stage"] = "gd2"
        if project_id is not None:
            plan["project_id"] = project_id
    _save(conn, topic, decision_ref, _ref("ready", topic), plan)


def _receipt(conn, chat_id, message_id, topic, ops_chat_id, sequence=None):
    """Read the acknowledged target and every member. Pin the exact notice for later reads."""
    rows = conn.execute("""
        SELECT DISTINCT p.topic_id, p.decision_id, p.payload, root.type,
                        root.message_id AS root_id, m.case_key, m.issue_number, m.issue_url,
                        n.sequence, n.notice_id, c.result, m.group_key, root.github_called_at, c.repo
        FROM rules_append_completions a
        JOIN rules_comments c USING(chat_id, message_id)
        JOIN messages m USING(chat_id, message_id)
        JOIN messages root ON root.chat_id=m.chat_id AND root.case_key=m.case_key
            AND root.issue_number=m.issue_number AND root.issue_url=m.issue_url COLLATE NOCASE
        JOIN rules_sources s ON s.chat_id=root.chat_id AND s.message_id=root.message_id
        JOIN rules_scenario_plans p ON p.topic_id=s.topic_id AND p.revision=1
        JOIN rules_notices n ON n.topic_id=a.topic_id
        WHERE a.chat_id=? AND a.message_id=? AND a.topic_id=? AND a.status='done'
          AND c.status='done' AND c.result>0 AND m.decision='followup'
          AND m.issue_number=c.issue_number AND m.issue_number>0
          AND m.issue_url=('https://github.com/'||c.repo||'/issues/'||c.issue_number) COLLATE NOCASE
          AND root.decision='issue' AND root.github_called_at IS NOT NULL AND trim(root.case_key)<>''
          AND n.ops_chat_id=? AND n.kind='other' AND n.status='sent' AND n.notice_id>0
          AND n.sequence=COALESCE(?,(SELECT MAX(sequence) FROM rules_notices WHERE topic_id=a.topic_id))
        ORDER BY p.topic_id, root.message_id
    """, (chat_id, message_id, topic, ops_chat_id, sequence))
    targets = {}
    for row in rows:
        initial = json.loads(row["payload"])
        if row["type"] not in TICKET_CATEGORIES or row["type"] != initial["intent"]:
            continue
        if "project_id" in initial and initial.get("source_stage") == "gd2":
            # In a batch the GitHub creation anchor can precede the message
            # describing the bug. Require the original issue and Ops receipt.
            from .gd2_intake import root_for
            try:
                anchor = root_for(conn, row["repo"], row["issue_number"], row["topic_id"], ops_chat_id)
            except ValueError:
                continue
            if (anchor["chat_id"], anchor["source_message_id"]) != (chat_id, row["root_id"]):
                continue
        elif _ref("source", chat_id, row["root_id"]) not in initial["source_refs"]:
            continue
        targets.setdefault(row["topic_id"], row)
    if len(targets) != 1:
        return None
    root_topic, row = next(iter(targets.items()))
    members = conn.execute("""
        SELECT s.chat_id, s.message_id, m.text, m.decision, m.case_key, m.issue_number, m.issue_url, m.group_key
        FROM rules_sources s LEFT JOIN messages m USING(chat_id, message_id)
        WHERE s.topic_id=? ORDER BY s.ref
    """, (topic,)).fetchall()
    if not members or any(m[0] != chat_id or m[3] != "followup" or
                          any(m[k] != row[k] for k in ("case_key", "issue_number", "issue_url", "group_key"))
                          for m in members):
        return None
    target = _ref("target", chat_id, row["case_key"], row["issue_number"], row["issue_url"].casefold())
    proof = [chat_id, message_id, topic, ops_chat_id, row["sequence"]]
    sources = [(m[0], m[1], m[2]) for m in members]
    receipt = _ref("receipt", proof, target, root_topic, row["decision_id"], row["result"],
                   row["notice_id"], row["group_key"], row["root_id"], row["github_called_at"], sources)
    return {"receipt_ref": receipt, "proof": proof, "target_ref": target, "topic": root_topic,
            "sources": sources, "initial": json.loads(row["payload"]), "decision_id": row["decision_id"]}


def record_append(conn, chat_id, message_id, topic, ops_chat_id, *, member_refs=None):
    if ops_chat_id is None:
        return
    event = _ref("append", chat_id, message_id)
    if conn.execute("SELECT 1 FROM rules_scenario_plans WHERE event_ref=?", (event,)).fetchone():
        return
    receipt = _receipt(conn, chat_id, message_id, topic, ops_chat_id)
    if not receipt:
        return
    lead = (chat_id, message_id)
    keys = set(member_refs) if member_refs is not None else {lead}
    members = receipt["sources"]
    if lead not in keys or len(members) != len(keys) or {(c, mid) for c, mid, _ in members} != keys:
        return
    root_topic, initial, target = receipt["topic"], receipt["initial"], receipt["target_ref"]
    seen = set()
    prior = None
    for prior in _plans(conn, root_topic):
        seen.update(prior["source_refs"])
    if prior is None or prior.get("target_ref", target) != target:
        return
    supplements = []
    for chat, mid, text in members:
        source = _ref("source", chat, mid)
        if source in seen:
            return
        fact = _fact("append", text or "", [source])
        if not fact["text"]:
            fact.update(text="Phản hồi bổ sung không có văn bản có thể hiển thị.", missing_text=True)
        supplements.append(fact)
    plan = compose_plan(root_topic, receipt["decision_id"], prior["revision"] + 1, initial["intent"],
                        initial["facts"] + supplements, intake_ref=initial["intake_ref"],
                        target_ref=target, previous_digest=prior["binding_digest"])
    plan.update(receipt_ref=receipt["receipt_ref"], journal_ref=prior["journal_ref"])
    _save(conn, root_topic, receipt["decision_id"], event, plan, receipt["proof"])


_READS = frozenset({"find_modules", "get_module", "search_code", "read_file", "list_dir"})


class ScenarioContext:
    """Host-bound view of a plan and optional existing knowledge/read tools."""

    def __init__(self, store, topic_id):
        self._store, self._topic = store, topic_id
        self._plan = self._load()
        if self._plan is None:
            raise ValueError("Scenario plan unavailable")
        self._tools = self._knowledge = None
        self._schemas = ()
        self._allowed = frozenset()

    def _load(self):
        with self._store._lock:
            return latest_plan(self._store.connection, self._topic)

    def load_tools(self, *, settings, repo, readers, pins, cancel=None):
        from .code_repro_knowledge import load_knowledge

        self._check()
        task_id = f"tg-scenario-{self._plan['binding_digest'][:24]}"
        bundle = load_knowledge(settings, task_id=task_id, repo=repo,
                                cancel=cancel.is_set if cancel is not None else None)
        self.bind_tools(bundle, readers, pins, cancel=cancel)

    def bind_tools(self, bundle, readers, pins, *, cancel=None):
        from .code_tools import CaseTools

        self._check()
        self._knowledge = bundle
        self._tools = CaseTools(dict(readers), dict(pins), bundle.catalog, cancel=cancel)
        self._schemas = tuple(s for s in self._tools.schemas() if s["name"] in _READS)
        self._allowed = frozenset(s["name"] for s in self._schemas)

    def _check(self):
        head = self._load()
        if head is None or head["binding_digest"] != self._plan["binding_digest"]:
            raise ValueError("Stale scenario context")

    def inspect_case(self):
        self._check()
        return {"plan": deepcopy(self._plan), "guidance": getattr(self._knowledge, "guidance", None),
                "knowledge_sha": getattr(self._knowledge, "sha", None), "reads": deepcopy(self._schemas)}

    def supplements(self):
        """Return only the verified additions, newest first."""
        with self._store._lock:
            history = []
            head = None
            for head in _plans(self._store.connection, self._topic):
                if head["revision"] > 1:
                    history.append({"revision": head["revision"],
                                    "facts": [f for f in head["facts"] if f["name"] == "append"]})
            if head is None or head["binding_digest"] != self._plan["binding_digest"]:
                raise ValueError("Stale scenario context")
            return history[::-1]

    def schemas(self):
        self._check()
        return deepcopy(self._schemas)

    def call(self, name, args):
        self._check()
        if name not in self._allowed:
            raise ValueError("Read tool unavailable for this case")
        result = self._tools.call(name, args)
        self._check()
        return result

    def search_source(self, objective_ref):
        self._check()
        if not any(s["objective_ref"] == objective_ref and s["method"] == "source_lookup"
                   for s in self._plan["scenarios"]):
            raise ValueError("No source lookup planned for this objective")
        goal = next(o for o in self._plan["objectives"] if o["id"] == objective_ref)
        query = " ".join(f["text"] for f in self._plan["facts"] if f["id"] in goal["fact_refs"])[:160]
        if not query.strip():
            raise ValueError("No safe source query")
        return self.call("find_modules", {"query": query, "platform": "both"})
