"""Read-only proof of a GĐ1 ticket. An APPEND belongs to the original creation."""
from datetime import datetime
import hashlib
import json
import re

from .code_repro_store import V1_READY
from .models import TICKET_CATEGORIES
from .rules import command_type
from .rules_pending_store import _creation_effect_proof
from .scenario_plans import _digest, _plans, _ref


def _check(ok):
    if not ok:
        raise ValueError("unproven_case")


# Use the creation anchor, never a later comment, its classification, or a model-supplied target.
_ROOT = """SELECT f.*, m.type, m.received_at, m.github_called_at, d.recorded_at,
                  d.id AS decision_id, d.present_sources, d.topic_id, n.notice_id
    FROM followup_roots f
    JOIN messages m ON m.chat_id=f.chat_id AND m.message_id=f.source_message_id
        AND m.case_key=f.case_key AND m.group_key=f.group_key AND m.issue_number=f.issue_number
    JOIN cases c ON c.case_key=f.case_key AND c.issue_number=f.issue_number AND c.chat_id=f.chat_id
    JOIN groups g ON g.group_key=f.group_key AND g.case_key=f.case_key AND g.chat_id=f.chat_id
        AND g.issue_number=f.issue_number AND g.type=m.type
    JOIN rules_sources s ON s.chat_id=f.chat_id AND s.message_id=f.source_message_id
    JOIN rules_topics t ON t.topic_id=s.topic_id AND t.source_chat_id=f.chat_id
    JOIN rules_scenario_plans p ON p.topic_id=t.topic_id AND p.revision=1
    JOIN rules_decisions d ON d.id=p.decision_id AND d.topic_id=p.topic_id AND d.state='READY'
    JOIN rules_notices n ON n.topic_id=t.topic_id AND n.kind='other' AND n.status='sent'
    WHERE t.status='CLOSED' AND n.notice_id>0 AND n.ops_chat_id=?
      AND c.decision='issue' AND g.decision='issue' AND m.decision='issue'
      AND g.status='done' AND c.status='done'
      AND m.github_called_at IS NOT NULL AND c.github_called_at IS NOT NULL AND g.github_called_at IS NOT NULL
      AND m.issue_url=('https://github.com/'||?||'/issues/'||f.issue_number) COLLATE NOCASE
      AND c.issue_url=m.issue_url AND g.issue_url=m.issue_url
      AND NOT EXISTS (SELECT 1 FROM rules_decisions x WHERE x.topic_id=t.topic_id AND x.id>d.id)
      AND NOT EXISTS (SELECT 1 FROM followup_roots x WHERE x.issue_number=f.issue_number
                      AND x.root_key!=f.root_key)
"""


def heads(conn, config, since):
    return conn.execute(_ROOT + """ AND julianday(m.received_at)>=julianday(?,'unixepoch')
            ORDER BY d.id""", (config.telegram.ops_chat_id, config.gh_repo, since)).fetchall()


def root_for(conn, repo, number, topic, ops):
    root, = conn.execute(_ROOT + " AND f.issue_number=? LIMIT 2", (ops, repo, number)).fetchall()
    _check(root["topic_id"] == topic)
    return root


def _creation(conn, root, repo, snapshot, policy, initial):
    """A recorded direct handoff is distinct from a missing legacy receipt."""
    direct = initial.get("source_stage") == "gd2"
    items = conn.execute("""SELECT * FROM rules_creation_intents WHERE topic_id=?
        OR (source_chat_id=? AND anchor_message_id=?) OR case_key=? OR group_key=? LIMIT 2""",
        (root["topic_id"], root["chat_id"], root["source_message_id"], root["case_key"], root["group_key"])).fetchall()
    if not items:
        _check(direct or root["type"] in ("task", "feedback"))
        if policy is not None and root["type"] == "bug":
            _check(all(policy["start"] <= datetime.fromisoformat(root[field]).timestamp() < policy["end"]
                       for field in ("received_at", "recorded_at", "github_called_at")))
        _check(not conn.execute("""
            SELECT 1 FROM rules_creation_sources WHERE chat_id=? AND message_id=?
            UNION ALL SELECT 1 FROM code_repro_runs r JOIN code_repro_jobs j USING(job_id)
              WHERE j.kind='create' AND r.repo=? COLLATE NOCASE AND r.issue_number=? LIMIT 1""",
            (root["chat_id"], root["source_message_id"], repo, root["issue_number"])).fetchone())
        return None, []
    _check(not direct)
    item, = items
    _check(item["state"] == "done" and item["write_kind"] == "create"
           and item["topic_id"] == root["topic_id"] and item["repo"].casefold() == repo.casefold()
           and item["anchor_message_id"] == root["source_message_id"] and item["source_chat_id"] == root["chat_id"]
           and item["case_key"] == root["case_key"] and item["group_key"] == root["group_key"]
           and hashlib.sha256(item["plan"].encode()).hexdigest() == item["plan_sha"])
    draft = json.loads(item["plan"])
    _check(draft["preview"] is False and draft["intent"] == root["type"])
    _creation_effect_proof(conn, item)
    body = json.loads(item["body_receipt"])
    _check(body["sha"] == snapshot["body_sha"] and body["labels"] == snapshot["owned_labels"])
    run, = conn.execute(f"""SELECT j.created_at,r.published_at,r.outcome,r.run_id,r.result
        FROM code_repro_jobs j JOIN code_repro_runs r ON r.job_id=j.job_id AND r.worker_epoch=j.worker_epoch
        WHERE j.intent_id=? AND j.kind='create' AND j.status='done' AND j.repo=? AND r.repo=j.repo
          AND r.issue_number=? AND r.published_at IS NOT NULL AND {V1_READY}""",
        (item["intent_id"], repo, root["issue_number"])).fetchall()
    # Capture has its own approval window. It never gates a read-only source assessment.
    if policy is not None and root["type"] == "bug":
        _check(run["outcome"] == "ok" and all(
            policy["start"] <= datetime.fromisoformat(run[k]).timestamp() < policy["end"]
            for k in ("created_at", "published_at")))
    from .gd2_worker import module_hints
    hints = module_hints(run["result"], target="fe_webapp") if run["outcome"] == "ok" else []
    return _digest([item["intent_id"], item["plan_sha"], body, run["run_id"]]), hints


def _basis(conn, root, plan, ops, ready):
    """Check fact membership against the journal and current source rows, not message commands alone."""
    facts, topic = plan["facts"], root["topic_id"]
    provenance = json.loads(root["present_sources"])
    sources = {_ref("source", row[0], row[1]): tuple(row) for row in conn.execute("""
        SELECT m.chat_id,m.message_id,m.text,m.case_key,m.group_key,m.issue_number,m.decision
        FROM rules_sources s JOIN messages m USING(chat_id,message_id)
        WHERE s.topic_id=?""", (topic,))}
    names = set()
    for fact in facts:
        name = fact["name"]
        _check(name not in names and fact["basis_refs"] and fact["untrusted"] is True)
        field = ("proposal" if "proposal" in provenance else "problem") if name == "capability" else name
        refs = {_ref("source", p["chat_id"], p["message_id"]) for p in provenance[field]}
        _check(set(fact["basis_refs"]) == refs)
        feature = False
        for ref in refs:
            chat, mid, text, case, group, number, decision = sources[ref]
            if chat == ops:
                _check(conn.execute("""SELECT 1 FROM rules_ops_replies WHERE chat_id=? AND message_id=?
                      AND topic_id=?""", (chat, mid, topic)).fetchone())
            else:
                _check(chat == root["chat_id"] and case == root["case_key"] and group == root["group_key"]
                       and number == root["issue_number"] and decision == "issue")
            feature |= command_type(text) == "feature"
        if field in ("proposal", "problem") and (field == "proposal" or "proposal" not in provenance):
            _check((name == "capability") == feature)
        names.add(name)
    valid = names | ({"proposal"} if "capability" in names else set())
    _check(set(ready.get("all", [])) <= valid and ("any" not in ready or valid.intersection(ready["any"])))
    return _digest(sorted(sources.items())), "capability" in names


def verify(conn, root, config, box, policy):
    repo, chat, number = config.gh_repo, root["chat_id"], root["issue_number"]
    tg = config.telegram
    _check(chat < 0 and chat != tg.ops_chat_id and (tg.listen_all_groups or chat in tg.chat_ids)
           and root["type"] in TICKET_CATEGORIES and number > 0)
    for field in ("received_at", "recorded_at", "github_called_at"):
        stamp = datetime.fromisoformat(root[field])
        _check(stamp.utcoffset() is not None and stamp.timestamp() >= box.since)
    # Reject multiple eligible original topics for the same target before loading any skills or source.
    _check(dict(root_for(conn, repo, number, root["topic_id"], tg.ops_chat_id)) == dict(root))
    from .gd2_publish import managed_snapshot
    snapshot, _, _ = managed_snapshot(conn, root, repo, number)
    intent = root["type"]
    _check(snapshot["analysis"]["type"] == snapshot["analysis"]["category"] == intent
           and snapshot["analysis"]["actionable"] is True and snapshot["analysis"]["verdict"] == "ticket"
           and set(snapshot["owned_labels"]) == {intent, "triage", "source:telegram"}
           and root["source_message_id"] in snapshot["source_ids"]
           and re.fullmatch(r"[0-9a-f]{64}", snapshot["body_sha"]))
    plans = list(_plans(conn, root["topic_id"]))
    initial, head = plans[0], plans[-1]
    creation, hints = _creation(conn, root, repo, snapshot, policy, initial)
    _check(initial["state"] == "READY" and initial["intent"] == intent
           and initial["decision_ref"] == _ref("decision", root["decision_id"]))
    box.route(head)
    sources, feature = _basis(conn, root, initial, tg.ops_chat_id, box.workflow["gd1"]["ready"][intent])
    target = _ref("target", chat, root["case_key"], number, f"https://github.com/{repo}/issues/{number}".casefold())
    seen = set()
    for plan in plans:
        facts = plan["facts"]
        _check(plan["facts_ref"] == _ref("facts", facts)
               and plan["source_refs"] == sorted({r for f in facts for r in f["basis_refs"]}))
        if plan is not initial:
            _check(plan["state"] == "APPEND" and plan["target_ref"] == target
                   and facts[:len(initial["facts"])] == initial["facts"])
            proof, = conn.execute("""SELECT proof FROM rules_scenario_plans
                WHERE topic_id=? AND revision=?""", (root["topic_id"], plan["revision"])).fetchone()
            lead, mid, topic, ops, seq = json.loads(proof)
            _check(lead == chat and ops == tg.ops_chat_id and plan["event_ref"] == _ref("append", lead, mid))
            members = conn.execute("""SELECT s.chat_id,s.message_id,m.text FROM rules_sources s
                JOIN messages m USING(chat_id,message_id) JOIN rules_topics t ON t.topic_id=s.topic_id
                WHERE s.topic_id=? AND t.status='CLOSED' ORDER BY s.ref""", (topic,)).fetchall()
            from .scenario_plans import _fact
            extra = facts[len(initial["facts"]):]
            _check(extra and len(members) == len(extra))
            for fact, (c, m, text) in zip(extra, members):
                expected = _fact("append", text, [_ref("source", c, m)])
                _check(expected["text"] and fact == dict(expected, id=fact["id"]))
        for fact in facts:
            text = " ".join(fact["text"].casefold().split())
            if text:
                seen.add(text)
    return dict(toolbox=box.digest, since=box.since, intent=intent,
                context=box.workflow["gd1"]["commands"]["/feature"]["context"] if feature else intent,
                revision=head["revision"], binding_digest=head["binding_digest"], delta=_digest(sorted(seen)),
                target=target, ops=tg.ops_chat_id, hints=hints,
                origin=_digest([dict(root), creation, sources]),
                actor=config.gd2.actor, repo_id=config.gd2.repo_id)
