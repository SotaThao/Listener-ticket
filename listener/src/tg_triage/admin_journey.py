"""Bounded read-only projection of a classification run, in the caller's snapshot."""

import re
import hashlib
import json
from .classification_log import topic_fingerprint, _json
import sqlite3
from collections import defaultdict

from .editor_publish import history_for
from .scenario_enrichment import _result
from .scenario_plans import _plans, _ref


_INVALID = (sqlite3.Error, ValueError, TypeError, KeyError, IndexError, AttributeError,
            OverflowError, RecursionError)
_BOARD = "queued reserved done failed ambiguous skipped"
_INTENTS = "bug task feedback"
_GOALS = "observed work problem proposal capability append"
_GAPS = ("permission_denied source_required ui_grant_missing qa_scope_unverified "
         "observation_required limited_search source_unavailable not_searched "
         "no_citation unapproved_document")


def _check(condition):
    if not condition:
        raise ValueError("Incomplete journey")


def _enum(value, options):
    return value if type(value) is str and value in options.split() else None


def _decode(value, default):
    try:
        return json.loads(value) if type(value) is str and len(value) <= 262144 else default
    except (ValueError, RecursionError):
        return default


def _number(value):
    return value if type(value) is int and 0 < value < 2**53 else None


def _publication(entry):
    phase = _enum(entry["phase"], "planned reserved ambiguous done")
    kind = _enum(entry["kind"], "issue append evidence feedback n9 refresh")
    _check(kind and phase and len(entry["files"]) <= 16)
    verified = phase == "done" and entry["verified"] is True
    issue = _number(entry["issue"]) if verified else None
    files = [dict(origin=_enum(f["origin"], "runtime telegram"),
                  state=_enum(f["state"], "planned reserved ambiguous verified skipped"),
                  reason=_enum(f.get("reason"), "quota policy")) for f in entry["files"]]
    return dict(kind=kind, phase=phase, verified=verified, issue=issue, rehearsal=entry.get("rehearsal") is True,
                comment=_number(entry["comment"]) if issue else None,
                media=_enum(entry["media"], "pending verified unverified none"),
                board=_enum(entry.get("board"), _BOARD), files=files)


def _enrich(db, topic, plan, goals):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rules_scenario_rounds'").fetchone():
        return None
    count, size = db.execute("""SELECT count(DISTINCT job_id), max(length(preview))
        FROM rules_scenario_rounds WHERE topic_id=? AND revision=?""", (topic, plan["revision"])).fetchone()
    _check(count <= 1 and (size is None or size <= 524288))
    rows = db.execute("""SELECT * FROM rules_scenario_rounds WHERE topic_id=? AND revision=?
        ORDER BY version DESC LIMIT 2""", (topic, plan["revision"])).fetchall()
    if not rows or rows[0]["preview"] is None:
        return None
    _check(len(rows[0]["preview"]) <= 524288 and rows[0]["job_id"] == rows[-1]["job_id"])
    result = _result(rows[0])
    _check(all(result[k] == plan[k] for k in
               ("topic_ref", "decision_ref", "revision", "intent", "binding_digest")))
    _check(result["target_ref"] == plan.get("target_ref") and result["publication"] is False)
    additions = []
    for goal, item in zip(plan["objectives"], result["items"], strict=True):
        _check(item["objective_ref"] == goal["id"] and item["basis_refs"] == goal["basis_refs"])
        _check(len(item["gaps"]) <= 8 and len(item["proofs"]) <= 12)
        contract = item.get("case_contract", {})
        role = _enum(contract.get("role"), "owner manager business staff customer admin")
        steps = contract.get("steps", [])
        _check(type(steps) is list and len(steps) <= 32)
        versions = sorted({p["sha"][:12] for p in item["proofs"].values()
                           if re.fullmatch("[0-9a-f]{40}", p.get("sha", ""))})
        additions.append(dict(
            steps=len(steps), role=role, versions=versions,
            rehearsal=contract.get("environment") == "rehearsal",
            method=_enum(item["method"], "context docs_lookup source_lookup ui_read"),
            status=_enum(item["status"], "context_only unverified awaiting_ui documented located"),
            runtime=_enum(item["runtime"], "not_applicable rehearsal_preview skipped blocked"),
            gaps=[_enum(g, _GAPS) for g in item["gaps"]],
            sources=len(item["proofs"]), carried=goal["id"] in result["carried"]))
    route = _enum(result["route"], "hold ui_review analysis")
    _check(route)
    for goal, extra in zip(goals, additions, strict=True):
        goal.update(extra)
    return route


def _repro(db, topic, proof, expected, members):
    # Create jobs belong to an intent. Supplements belong to the acknowledged lead.
    query = """SELECT j.job_id,j.status,j.source_refs,r.outcome,b.status AS board,
            j.started_at,j.created_at,j.finished_at,j.worker_epoch,j.kind
        FROM code_repro_jobs j
        LEFT JOIN code_repro_runs r ON j.job_id=r.job_id AND j.worker_epoch=r.worker_epoch
          AND j.repo=r.repo AND (j.kind='create' OR j.issue_number IS r.issue_number)
        LEFT JOIN code_repro_board_ops b ON b.job_id=j.job_id AND b.repo=j.repo
          AND b.issue_number=r.issue_number AND (j.kind='create' OR j.issue_number=b.issue_number) """
    if proof:
        query += "WHERE j.kind='followup' AND j.append_chat_id=? AND j.append_message_id=?"
        args = proof[:2]
    else:
        query += """JOIN rules_creation_intents i ON i.intent_id=j.intent_id AND i.repo=j.repo
            WHERE j.kind='create' AND i.topic_id=?"""
        args = (topic,)
    jobs = db.execute(query + " LIMIT 2", args).fetchall()
    if len(jobs) != 1:
        return None
    job = jobs[0]
    keys = _decode(job["source_refs"], [])
    _check(0 < len(keys) <= 128)
    refs = {_ref("source", c, m) for c, m in keys if type(c) is int and type(m) is int}
    _check(len(refs) == len(keys) and expected <= refs <= members and (not proof or refs == expected))
    state = _enum(job["status"], "queued running done")
    _check(state and (state != "done" or job["outcome"]))
    versions, runtime = [], None
    tools = db.execute("""SELECT tool,COUNT(*) FROM code_repro_tool_calls
        WHERE job_id=? AND worker_epoch=? GROUP BY tool LIMIT 32""",
        (job["job_id"],job["worker_epoch"])).fetchall()
    allowed = {"find_modules","get_module","search_code","read_file","list_dir","read_ticket"}
    tools = [dict(name=k,count=n) for k,n in tools if k in allowed]
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='code_repro_runtime'").fetchone():
        from . import runtime_evidence as ev
        from .runtime_handoff import _decision
        current = ev._row(db,job["job_id"])
        if current:
            _check(ev._intact(db,current) and current["worker_epoch"] == job["worker_epoch"])
            terminal = current["stage"] == "verified"
            verdict = _decision(current) if terminal else None
            versions = list(dict.fromkeys(current[k][:12] for k in ("source_sha","input_sha")
                            if re.fullmatch("[0-9a-f]{40,64}", current[k])))
            runtime = dict(stage=_enum(current["stage"], "queued capturing staged stored verified failed expired"),
                role=_enum(verdict.actor, "owner manager business staff customer admin") if verdict else None,
                environment=_enum(current["mode"], "rehearse live"),
                verdict=_enum(verdict.verdict, "OBSERVED NOT_OBSERVED UNKNOWN BLOCKED") if verdict else None)
    from datetime import datetime
    wait = None
    if job["started_at"]:
        wait = int((datetime.fromisoformat(job["started_at"])-datetime.fromisoformat(job["created_at"])).total_seconds())
        _check(0 <= wait < 31536000)
    return dict(status=state, ok=state == "done" and job["outcome"] == "ok",
                tools=tools, versions=versions, runtime=runtime, wait=wait, board=_enum(job["board"], _BOARD))


def _trial(db, topic, plan, proof, goals, events):
    """Only project a measured rehearsal that matches this source and its editor receipt."""
    if plan["intent"] != "bug" or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='rehearsal'").fetchone():
        return None
    from .scenario_drill import Queue, fingerprint

    event = plan["event_ref"]
    row = db.execute("SELECT * FROM rehearsal WHERE operation_id=?",
                     (fingerprint(["bug-trial", event]),)).fetchone()
    if not row:
        return None
    lease = Queue._lease(row)
    bound = lease["binding"]
    origin = plan["previous_digest"] if proof else plan["binding_digest"]
    _check(bound["domain"] == "rehearsal" and bound["publication"] is False
           and bound["topic_ref"] == plan["topic_ref"] and bound["decision_ref"] == plan["decision_ref"]
           and bound["trial_event"] == event and bound["trial_plan"] == origin)
    source = db.execute("""SELECT m.text,m.issue_number FROM rules_sources s
        JOIN messages m USING(chat_id,message_id) WHERE s.topic_id=? LIMIT 2""",
        (proof[2] if proof else topic,)).fetchall()
    _check(len(source) == 1 and fingerprint(source[0][0]) == bound["trial_source"]
           and bound["trial_target"] == (source[0][1] if proof else None))
    sha = bound["source_pins"]["fe_webapp"]["sha40"]
    _check(re.fullmatch("[0-9a-f]{40}", sha))
    held = row["state"] == "HOLD"
    verdict = "BLOCKED" if held else Queue.verified_result(row, lease)
    if events:
        _check(len(events) == 1 and events[0].get("trial") == (fingerprint(bound), verdict))
    complete = verdict in ("OBSERVED", "NOT_OBSERVED")
    first = goals[0]
    first.update(status="done" if complete else "hold", runtime=verdict, rehearsal=True,
                 role=_enum(bound["role"], "owner manager business staff customer admin"), versions=[sha[:12]])
    if complete:
        first["gaps"] = [gap for gap in first.get("gaps", []) if gap != "observation_required"]
    return dict(status="done" if complete else "hold", ok=complete, tools=[], versions=[sha[:12]],
                runtime=dict(stage="failed" if held else "verified", environment="rehearse",
                             role=first["role"], verdict=verdict), wait=None, board=None)


def _trial_wait(db, run):
    """A pending reply has no committed APPEND revision. Never borrow the parent result."""
    if run.get("final_state") not in ("READY", "APPEND"):
        return None
    sources = db.execute("""SELECT m.chat_id,m.message_id,m.reason,m.decision
        FROM classification_run_sources r JOIN messages m USING(chat_id,message_id)
        WHERE r.run_id=? LIMIT 2""", (run["run_id"],)).fetchall()
    if len(sources) != 1:
        return None
    chat, mid, reason, decision = sources[0]
    code = _enum(reason, "trial_not_allowed trial_unchanged trial_unverified trial_scope "
                         "trial_target_unverified trial_inconclusive")
    if decision == "pending_review" and code:
        return code
    if decision == "error" and reason == "comment_ambiguous" and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='editor_routes'").fetchone():
        row = db.execute("""SELECT 1 FROM editor_routes r JOIN editor_jobs j USING(intent)
                WHERE r.binding=? AND json_extract(j.data,'$.rehearsal')=1 LIMIT 1""",
                         (_ref("append", chat, mid),)).fetchone()
        if row:
            return "trial_reconcile"
    return None


def _members(db, topic):
    rows = db.execute("""SELECT s.chat_id,s.message_id FROM rules_sources s
        JOIN messages USING(chat_id,message_id) WHERE s.topic_id=? LIMIT 129""", (topic,)).fetchall()
    _check(0 < len(rows) <= 128)
    return {_ref("source", *key) for key in rows}


def _chain(db, topic, hits):
    rows = db.execute("""SELECT proof,length(payload) FROM rules_scenario_plans
        WHERE topic_id=? ORDER BY revision LIMIT 17""", (topic,)).fetchall()
    if not rows:
        return []
    _check(len(rows) <= 16 and sum(r[1] for r in rows) <= 1048576)
    chain, linked = [], False
    for plan, row in zip(_plans(db, topic), rows, strict=True):
        proof = json.loads(row[0]) if row[0] is not None else None
        _check(_number(plan["revision"]))
        _check(plan["state"] == ("APPEND" if proof else "READY"))
        source = topic
        if proof:
            _check(len(proof) == 5 and plan["event_ref"] == _ref("append", *proof[:2]))
            source = proof[2]
        members = _members(db, source)
        expected = {ref for fact in plan["facts"] if not proof or fact["name"] == "append"
                    for ref in fact["basis_refs"]}
        _check(expected and expected <= members and expected <= set(plan["source_refs"]))
        if proof:
            _check(_ref("source", *proof[:2]) in expected and expected == members)
        linked |= bool(expected.intersection(hits.get(source, ())))
        _check(1 <= len(plan["objectives"]) <= 16)
        facts = {f["id"]: f["name"] for f in plan["facts"]}
        goals = []
        for obj in plan["objectives"]:
            name = _enum(facts[obj["fact_refs"][-1]], _GOALS)
            _check(name)
            goals.append(dict(goal=name, missing=any(g["objective_ref"] == obj["id"] for g in plan["gaps"])))
        chain.append((plan, goals, proof, expected, members))
    return chain if linked else []


def _candidates(db, run):
    keys = db.execute("""SELECT r.ordinal,r.input_id,r.chat_id,r.message_id
        FROM classification_run_sources r JOIN messages USING(chat_id,message_id)
        WHERE r.run_id=? ORDER BY r.ordinal LIMIT 129""", (run["run_id"],)).fetchall()
    ids = _decode(run["message_ids"], [])
    _check(type(ids) is list and 0 < len(keys) <= 128 and len(keys) == len(ids))
    by_ref = run["id_space"] == "topic_ref"
    _check(by_ref or run["id_space"] == "message")
    for i, (ordinal, key, chat, mid) in enumerate(keys):
        _check(i == ordinal and type(ids[i]) is int and ids[i] == key and (by_ref or key == mid))
        _check(type(chat) is int and chat and type(mid) is int and mid > 0)
    _check(keys[0]["chat_id"] == run["chat_id"])
    sources = sorted([chat, mid] for _, _, chat, mid in keys)
    fingerprint = (topic_fingerprint(run["topic_id"], sources) if by_ref
                   else hashlib.sha256(_json(sources).encode("utf-8")).hexdigest())
    _check(fingerprint == run["batch_fingerprint"])
    _check(len({(r["chat_id"], r["message_id"]) for r in keys}) == len(keys))
    rows = db.execute("""SELECT s.topic_id,s.chat_id,s.message_id FROM classification_run_sources r
        JOIN rules_sources s USING(chat_id,message_id) WHERE r.run_id=? AND (?=0 OR s.ref=r.input_id)
        ORDER BY r.ordinal,s.topic_id LIMIT 257""", (run["run_id"], by_ref)).fetchall()
    _check(len(rows) <= 256)
    hits = defaultdict(set)
    for topic, chat, mid in rows:
        if run["phase"] != "assistant_decide" and run["final_state"] != "MULTI" and run["topic_id"]:
            if topic != run["topic_id"]:
                continue
        hits[topic].add(_ref("source", chat, mid))
    _check(len(hits) <= 8)
    roots = dict.fromkeys(hits)
    for topic in hits:
        try:
            receipts = db.execute("""SELECT chat_id,message_id FROM rules_append_completions
                WHERE topic_id=? AND status='done' LIMIT 17""", (topic,)).fetchall()
        except sqlite3.OperationalError:
            continue
        _check(len(receipts) <= 16)
        for receipt in receipts:
            root = db.execute("SELECT topic_id FROM rules_scenario_plans WHERE event_ref=?",
                              (_ref("append", *receipt),)).fetchone()
            if root:
                roots[root[0]] = None
    _check(len(roots) <= 16)
    return hits, roots


def journey(db, row):
    run = dict(row)
    trace = _decode(run.get("code_precheck_json"), {})
    handled = trace.get("handled_by_code") if isinstance(trace, dict) else None
    proposal = _decode(run.get("proposal_json"), [])
    intents = [_enum(p.get("intent"), _INTENTS + " other status analyze")
               for p in proposal[:32] if isinstance(p, dict)] if isinstance(proposal, list) else []
    data = dict(precheck=handled if type(handled) is bool else None,
                proposal=[i for i in intents if i],
                decision=_enum(run.get("final_state"), "READY APPEND HOLD NEED NEED_INFO CHAT ESC ESCALATE MULTI"),
                topics=[], partial=False)
    try:
        hits, roots = _candidates(db, run)
        wait = _trial_wait(db, run)
        if wait:
            data["trial_wait"] = wait
    except _INVALID:
        data["partial"] = True
        return data
    budget = 16
    for topic in roots:
        try:
            chain = _chain(db, topic, hits)
            if not chain:
                continue
            _check(len(chain) <= budget)
            budget -= len(chain)
            versions = []
            for plan, goals, proof, expected, members in chain:
                revision = plan["revision"]
                version = dict(revision=revision, state=plan["state"], objectives=goals,
                               route=None, history=[], repro=None)
                try:
                    version["route"] = _enrich(db, topic, plan, goals)
                except _INVALID:
                    data["partial"] = True
                try:
                    version["repro"] = _repro(db, topic, proof, expected, members)
                except _INVALID:
                    data["partial"] = True
                try:
                    events = history_for(db, topic, revision, plan["binding_digest"])
                    if len(events) > 8:
                        data["partial"] = True
                    if version["repro"] is None:
                        trial = _trial(db, topic, plan, proof, goals, events)
                        if trial:
                            version.update(repro=trial, route=trial["status"])
                        elif data.get("trial_wait") == "trial_not_allowed":
                            goals[0].update(status="hold", runtime="blocked", gaps=["permission_denied"])
                            version["route"] = "hold"
                    version["history"] = [_publication(e) for e in events[:8]]
                except _INVALID:
                    data["partial"] = True
                versions.append(version)
            data["topics"].append(dict(index=len(data["topics"]) + 1,
                                       intent=_enum(plan["intent"], _INTENTS), versions=versions))
        except _INVALID:
            data["partial"] = True
    return data
