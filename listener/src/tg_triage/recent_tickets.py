"""Local ticket context for assistant decide turns."""

import hashlib
import json
from dataclasses import replace
from datetime import datetime, timedelta

from agentfleet_common.ai_transport import redact as redact_provider

from . import rules_creation_store as creation
from .decision_rules import Field
from .issue_format import plain_inline, redact, redact_public_ticket_text, sanitize
from .store import _aware, _to_message

WINDOW = timedelta(minutes=10)
MAX_CANDIDATES = 3
MAX_TITLE_CHARS = 200
MAX_EXCERPT_CHARS = 240

# Use the newest member of a completed group; only the authority source carries
# its create reservation or comment receipt. An effect with any future member
# is not historical evidence, even if its authority source is old enough.
# An intent can use a cross-chat ops confirmation sent after the waiting bundle.
# The T4 validator separately proves that confirmation was already bound at P.
_EFFECTS = """
    WITH scope AS (
      SELECT m.* {intent_columns} FROM messages m {intent_join}
      WHERE m.chat_id=:chat_id AND m.issue_number IS NOT NULL AND m.issue_number>0
        AND m.issue_url=('https://github.com/' || :repo || '/issues/' || m.issue_number) COLLATE NOCASE
        AND m.message_id<:earliest_id
        AND julianday(m.received_at)<=julianday(:window_end)
        {source_filter}
    ), anchors AS (
      SELECT m.message_id, COALESCE(g.first_message_id, k.first_message_id, m.message_id) AS authority_id,
             'create' AS evidence
      FROM scope m
      LEFT JOIN groups g ON g.group_key=m.group_key AND g.chat_id=m.chat_id
        AND g.issue_number=m.issue_number AND g.decision=m.decision
      LEFT JOIN cases k ON m.group_key IS NULL AND k.case_key=m.case_key AND k.chat_id=m.chat_id
        AND k.issue_number=m.issue_number AND k.decision=m.decision
      WHERE m.decision IN ('issue','needs_human')
      UNION ALL
      SELECT m.message_id, m.message_id, 'append' FROM scope m WHERE m.decision='followup'
      UNION ALL
      SELECT m.message_id, a.message_id, 'append' FROM scope m
      CROSS JOIN rules_sources s ON s.chat_id=m.chat_id AND s.message_id=m.message_id
      CROSS JOIN rules_append_completions a ON a.topic_id=s.topic_id AND a.chat_id=m.chat_id AND a.status='done'
      WHERE m.decision='followup' AND a.message_id!=m.message_id
    ), effects AS (
      SELECT m.message_id AS source_message_id, m.received_at, m.issue_number AS number,
             m.title, p.title AS authority_title, m.text, m.group_key, m.case_key,
             p.message_id AS authority_message_id, anchors.evidence, m.creation_intent_id,
             m.creation_plan_sha
      FROM scope m
      JOIN anchors ON anchors.message_id=m.message_id
      CROSS JOIN messages p ON p.chat_id=m.chat_id AND p.message_id=anchors.authority_id
        AND p.decision=m.decision AND p.issue_number=m.issue_number AND p.issue_url=m.issue_url COLLATE NOCASE
        AND p.message_id<:earliest_id AND julianday(p.received_at)<=julianday(:window_end)
      LEFT JOIN rules_comments c ON anchors.evidence='append' AND c.chat_id=p.chat_id AND c.message_id=p.message_id
        AND c.repo=:repo COLLATE NOCASE AND c.issue_number=m.issue_number AND c.status='done' AND c.result>0
      LEFT JOIN rules_append_completions receipt ON c.chat_id=receipt.chat_id AND c.message_id=receipt.message_id
      WHERE ((anchors.evidence='create' AND p.github_called_at IS NOT NULL)
             OR (anchors.evidence='append' AND c.message_id IS NOT NULL))
        AND NOT EXISTS (
          SELECT 1 FROM messages sibling INDEXED BY idx_messages_group
          WHERE anchors.evidence='create' AND sibling.group_key=m.group_key
            AND sibling.chat_id=m.chat_id AND sibling.issue_number=m.issue_number AND sibling.decision=m.decision
            AND (sibling.message_id>=:earliest_id OR julianday(sibling.received_at)>julianday(:window_end))
        )
        AND NOT EXISTS (
          SELECT 1 FROM messages sibling INDEXED BY idx_messages_case
          WHERE anchors.evidence='create' AND m.group_key IS NULL AND sibling.case_key=m.case_key
            AND sibling.chat_id=m.chat_id AND sibling.issue_number=m.issue_number AND sibling.decision=m.decision
            AND (sibling.message_id>=:earliest_id OR julianday(sibling.received_at)>julianday(:window_end))
        )
        AND NOT EXISTS (
          SELECT 1 FROM rules_sources s
          JOIN messages sibling ON sibling.chat_id=s.chat_id AND sibling.message_id=s.message_id
          WHERE s.topic_id=CASE anchors.evidence WHEN 'create' THEN p.case_key ELSE receipt.topic_id END
            AND ((sibling.chat_id=m.chat_id AND sibling.message_id>=:earliest_id) OR
                 ((m.creation_intent_id IS NULL OR sibling.chat_id=m.chat_id)
                  AND julianday(sibling.received_at)>julianday(:window_end)))
        )
    )
"""

_INTENT_COLUMNS = """, ci.intent_id AS creation_intent_id, ci.plan_sha AS creation_plan_sha"""
_NO_INTENT_COLUMNS = """, NULL AS creation_intent_id, NULL AS creation_plan_sha"""
_INTENT_JOIN = """LEFT JOIN rules_creation_intents ci ON ci.source_chat_id=m.chat_id
    AND m.decision IN ('issue','needs_human')
    AND (ci.anchor_message_id=m.message_id OR ci.group_key=m.group_key OR ci.case_key=m.case_key)"""
_LEGACY_WINDOW = "julianday(m.received_at)>=julianday(:window_start)"
_T4_WINDOW = """ci.state='done' AND julianday(ci.finished_at)>=julianday(:window_start)
    AND julianday(ci.finished_at)<=julianday(:window_end)"""


def _effects(connection, *, history=False, source_id=False):
    source_filter = ''
    if creation.table_exists(connection):
        intent_columns, intent_join = _INTENT_COLUMNS, _INTENT_JOIN
        source_filter = "AND (ci.intent_id IS NULL OR ci.state='done')"
        if history:
            source_filter += f""" AND ({_LEGACY_WINDOW} OR m.group_key IN (
                SELECT ci.group_key FROM rules_creation_intents ci
                WHERE ci.source_chat_id=:chat_id AND ci.repo=:repo COLLATE NOCASE AND {_T4_WINDOW}
            ))
            AND CASE WHEN ci.intent_id IS NULL THEN {_LEGACY_WINDOW} ELSE {_T4_WINDOW} END"""
    else:
        intent_columns, intent_join = _NO_INTENT_COLUMNS, ''
        if history:
            source_filter = 'AND ' + _LEGACY_WINDOW
    if source_id:
        source_filter += ' AND m.message_id=:source_message_id'
    return _EFFECTS.format(source_filter=source_filter, intent_join=intent_join, intent_columns=intent_columns)


def candidates(store, sources, repo, *, include_upcoming=True):
    """Return local historical effects and proven upcoming claims in one shortlist."""
    parameters = _bounds(sources, repo)
    with store._lock:
        real = _recent_candidates(store, parameters)
        upcoming = _upcoming_candidates(store, parameters) if include_upcoming else []
    selected = sorted(real + upcoming, key=candidate_order, reverse=True)[:MAX_CANDIDATES]
    if real and upcoming:
        if all(row.get('kind') == 'upcoming' for row in selected):
            selected[-1] = real[0]
        if all(row.get('kind') != 'upcoming' for row in selected):
            selected[-1] = upcoming[0]
    next_id = 1
    for row in selected:
        if row.get('kind') == 'upcoming':
            row['candidate_id'] = f'u{next_id}'
            next_id += 1
    return selected


def _recent_candidates(store, bounds):
    connection = store.connection
    rows = connection.execute(f"""
        {_effects(connection, history=True)}
        SELECT effects.*, r.context_state FROM effects
        LEFT JOIN followup_roots r
          ON r.root_key=(:chat_id || ':' || COALESCE(effects.group_key,effects.case_key))
          AND r.chat_id=:chat_id AND r.issue_number=effects.number
        ORDER BY julianday(received_at) DESC, source_message_id DESC, authority_message_id DESC
        """, bounds)
    result, seen = [], set()
    for row in rows:
        if row['number'] in seen:
            continue
        proof = _recent_proof(store, row, bounds)
        if proof is not None:
            seen.add(row['number'])
            result.append(dict(proof, title=_title(row, bounds['repo']),
                               source_excerpt=_text(row['text'], MAX_EXCERPT_CHARS)))
            if len(result) == MAX_CANDIDATES:
                break
    return result


def candidate_order(row):
    return _aware(datetime.fromisoformat(row['received_at'])), row['source_message_id']


def _upcoming_candidates(store, bounds):
    from .rules_effects import _ready_summary

    connection = store.connection
    if not creation.table_exists(connection):
        return []
    rows = connection.execute("""
        SELECT i.*
        FROM rules_creation_intents i JOIN messages m
          ON m.chat_id=i.source_chat_id AND m.message_id=i.anchor_message_id
        WHERE i.source_chat_id=:chat_id AND i.repo=:repo COLLATE NOCASE
          AND i.state IN ('parked','posting','issue_proven')
          AND m.message_id<:earliest_id AND julianday(m.received_at)<=julianday(:window_end)
        ORDER BY julianday(m.received_at) DESC,m.message_id DESC,i.intent_id
        """, bounds)
    result = []
    for intent in rows:
        binding = _intent_binding(store, intent, bounds)
        if binding is None:
            continue
        plan, source, keys = binding
        facts = {name: replace(field, value=redact_public_ticket_text(redact_provider(plain_inline(field.value))))
                 for name, field in ((name, Field(**value)) for name, value in plan['present'].items())}
        title = _text(_ready_summary(plan['intent'], facts), MAX_TITLE_CHARS)
        result.append(dict(kind='upcoming', intent_id=intent['intent_id'], plan_sha=intent['plan_sha'],
                           source_keys=keys, chat_id=bounds['chat_id'], repo=bounds['repo'], title=title,
                           source_message_id=source['message_id'], source_excerpt=_text(source['text'], MAX_EXCERPT_CHARS),
                           received_at=source['received_at']))
        if len(result) == MAX_CANDIDATES:
            break
    return result


def _get_intent(connection, intent_id):
    return connection.execute('SELECT * FROM rules_creation_intents WHERE intent_id=?', (intent_id,)).fetchone()


def _exact_creation_sources(store, intent, plan, bounds, *, complete):
    from .rules_ops import _ops_notice_identity
    from .rules_evaluation import _source_evidence_id

    connection = store.connection
    topic = intent['topic_id']
    links = connection.execute("""SELECT ref,chat_id,message_id FROM rules_sources
        WHERE topic_id=? ORDER BY ref""", (topic,)).fetchall()
    refs = {tuple(row[1:]): row[0] for row in links}
    owned = connection.execute("""SELECT chat_id,message_id,ref,role,digest,owned
        FROM rules_creation_sources WHERE intent_id=? ORDER BY ref""", (intent['intent_id'],)).fetchall()
    keys = [(row['chat_id'], row['message_id']) for row in owned]
    anchor = (intent['source_chat_id'], intent['anchor_message_id'])
    current, pulled = set(map(tuple, plan['current_keys'])), set(map(tuple, plan['pulled_keys']))
    originals = list(map(tuple, plan['originals']))
    if (not keys or keys[0] != anchor or anchor not in current
            or len(originals) != len(keys) or set(keys) != set(originals) or set(keys) != refs.keys()
            or not (current | pulled) <= refs.keys() or current & pulled
            or [list(row) for row in links] != plan['snapshot']['sources']):
        raise ValueError('creation source identities changed')
    cutoff = _aware(datetime.fromisoformat(bounds['window_end']))
    issue = json.loads(intent['issue_receipt']) if complete else None
    source = None
    for key, row in zip(keys, owned):
        role = 'current' if key in current else 'pulled' if key in pulled else 'ops'
        member = store.get(*key)
        if (row['ref'] != refs[key] or bool(row['owned']) == complete
                or row['role'] != role or key[0] != (plan['ops_chat_id'] if role == 'ops' else anchor[0])
                or member is None or _source_evidence_id(_to_message(member)) != row['digest']
                or (key[0] == bounds['chat_id'] and (key[1] >= bounds['earliest_id']
                    or _aware(datetime.fromisoformat(member['received_at'])) > cutoff))):
            raise ValueError('creation source evidence changed or does not precede this batch')
        if role == 'ops':
            notice = connection.execute("""SELECT n.notice_id FROM rules_ops_replies o
                JOIN rules_notices n ON n.topic_id=o.topic_id AND n.ops_chat_id=o.chat_id
                WHERE o.topic_id=? AND o.ref=? AND o.chat_id=? AND o.message_id=?
                  AND n.kind='question' AND n.status='sent' AND n.notice_id=?""",
                (topic, row['ref'], *key, member['reply_to_id'])).fetchone()
            if notice is None or not _ops_notice_identity(connection, key[0], notice[0]):
                raise ValueError('creation ops source no longer matches its question')
        elif complete and (member['case_key'], member['group_key'], member['issue_number'], member['issue_url']) != (
                intent['case_key'], intent['group_key'], issue['number'], issue['url']):
            raise ValueError('creation source no longer maps to its issue')
        if key == anchor:
            source = member
    return source, [[row['chat_id'], row['message_id'], row['digest']] for row in owned]


def _intent_binding(store, intent, bounds, *, complete=False):
    from .rules_ops import _ops_notice_identity
    from .rules_pending_store import _creation_effect_proof

    if intent is None or intent['source_chat_id'] != bounds['chat_id'] or intent['repo'].casefold() != bounds['repo'].casefold():
        return None
    state = intent['state']
    if (state not in (('done',) if complete else creation.PENDING_STATES)
            or (state != 'parked' and intent['write_kind'] != 'create')):
        return None
    connection = store.connection
    try:
        if hashlib.sha256(intent['plan'].encode()).hexdigest() != intent['plan_sha']:
            return None
        plan = json.loads(intent['plan'])
        fields = plan['present']
        required = {'bug': {'object', 'observed'}, 'task': {'object', 'work'}}.get(plan['intent'])
        if (plan.get('preview') is not False or not required or not required <= fields.keys()
                or any(not isinstance(Field(**value).value, str) for value in fields.values())):
            return None
        topic = connection.execute("""SELECT status,phase,source_chat_id,last_at,asked,fallback_asked
            FROM rules_topics WHERE topic_id=?""", (intent['topic_id'],)).fetchone()
        phase = ('CLOSED', 'WAITING') if complete else ('OPEN', 'CREATE_CLAIMED')
        if topic is None or tuple(topic[:3]) != (*phase, bounds['chat_id']):
            return None
        if not complete and any(topic[key] != plan['snapshot'][key]
                                for key in ('status', 'last_at', 'asked', 'fallback_asked')):
            return None
        if intent['batch_id'] is not None:
            status = connection.execute('SELECT status FROM rules_batch_groups WHERE batch_id=? AND ordinal=?',
                                        (intent['batch_id'], intent['batch_ordinal'])).fetchone()
            expected = 'DONE' if complete else 'REPRO' if state == 'parked' else 'RESERVED'
            if status is None or status[0] != expected:
                return None
        claims = _creation_effect_proof(connection, intent)
        if state in ('parked', 'posting') and claims != set(map(tuple, plan['pulled_keys'])):
            return None
        if state in ('done', 'issue_proven'):
            notice = connection.execute("""SELECT ops_chat_id,notice_id FROM rules_notices
                WHERE topic_id=? AND kind='other' AND status='sent'""", (intent['topic_id'],)).fetchone()
            if complete and (notice is None or intent['finished_at'] is None
                             or _aware(datetime.fromisoformat(intent['finished_at']))
                             < _aware(datetime.fromisoformat(intent['created_at']))):
                return None
            if notice is not None and (notice[0] != plan['ops_chat_id']
                                       or not _ops_notice_identity(connection, *notice)):
                return None
        source, keys = _exact_creation_sources(store, intent, plan, bounds, complete=complete)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return None
    return plan, source, keys


def _recent_proof(store, row, bounds):
    proof = dict(number=row['number'], repo=bounds['repo'], chat_id=bounds['chat_id'],
                 source_message_id=row['source_message_id'], authority_message_id=row['authority_message_id'],
                 received_at=row['received_at'], evidence=row['evidence'])
    if row['creation_intent_id'] is not None:
        intent = _get_intent(store.connection, row['creation_intent_id'])
        if (_intent_binding(store, intent, bounds, complete=True) is None
                or intent['case_key'] != row['case_key'] or intent['group_key'] != row['group_key']
                or intent['anchor_message_id'] != row['authority_message_id']
                or json.loads(intent['issue_receipt'])['number'] != row['number']):
            return None
        proof.update(creation_intent_id=intent['intent_id'], creation_plan_sha=intent['plan_sha'])
    return proof


def _saved_upcoming(store, proof, bounds, *, complete=False):
    if (proof.get('basis') != 'upcoming' or proof.get('chat_id') != bounds['chat_id']
            or proof.get('repo') != bounds['repo'] or not creation.table_exists(store.connection)):
        return None
    intent = _get_intent(store.connection, proof.get('intent_id'))
    binding = _intent_binding(store, intent, bounds, complete=complete)
    if binding is None:
        return None
    _, source, keys = binding
    if (proof.get('plan_sha') != intent['plan_sha'] or proof.get('source_keys') != keys
            or proof.get('source_message_id') != source['message_id']
            or proof.get('received_at') != source['received_at']):
        return None
    return intent, source


def upcoming_still_proven(store, proof, members, repo):
    """Recheck an exact unnumbered claim before the executor owns a waiting bundle."""
    if not members or any(member.chat_id != members[0].chat_id for member in members):
        return False
    with store._lock:
        return _saved_upcoming(store, proof, _bounds(members, repo)) is not None


def upcoming_replay_target(store, proof, members, repo):
    """Resolve only the originally selected claim once it has a proven T4 receipt."""
    if not members or any(member.chat_id != members[0].chat_id for member in members):
        return None
    with store._lock:
        saved = _saved_upcoming(store, proof, _bounds(members, repo), complete=True)
        if saved is None:
            return None
        intent, source = saved
        target = dict(basis='recent', state='open', number=json.loads(intent['issue_receipt'])['number'],
                      repo=repo, chat_id=source['chat_id'], source_message_id=source['message_id'],
                      authority_message_id=source['message_id'], received_at=source['received_at'],
                      evidence='create', creation_intent_id=intent['intent_id'], creation_plan_sha=intent['plan_sha'])
        return target if still_proven(store, target, members, repo) else None


def _title(row, repo):
    try:
        state = json.loads(row['context_state'] or '{}')
        snapshot = state.get('managed_snapshot') or {}
        title = (state.get('created_title') if snapshot.get('issue_number') == row['number']
                 and str(snapshot.get('repo', '')).casefold() == repo.casefold() else None)
    except (ValueError, TypeError, AttributeError):
        title = None
    return _text(title or row['authority_title'] or row['title'], MAX_TITLE_CHARS)


def _text(value, limit):
    if not isinstance(value, str):
        return None
    cleaned = redact_public_ticket_text(redact_provider(value))
    return redact(sanitize(cleaned, inline=True))[:limit] or None


def still_proven(store, proof, members, repo):
    """Recheck the specific source and effect before using a saved plan."""
    parameters = _bounds(members, repo)
    if proof.get('chat_id') != parameters['chat_id'] or proof.get('repo') != repo:
        return False
    with store._lock:
        connection = store.connection
        keys = ('source_message_id', 'authority_message_id', 'number', 'received_at', 'evidence')
        if any(key not in proof for key in keys):
            return False
        parameters.update({key: proof[key] for key in keys})
        rows = connection.execute(f"""
            {_effects(connection, source_id=True)}
            SELECT * FROM effects WHERE authority_message_id=:authority_message_id
              AND number=:number AND received_at=:received_at AND evidence=:evidence
            """, parameters)
        for row in rows:
            current = _recent_proof(store, row, parameters)
            binding = ('creation_intent_id', 'creation_plan_sha')
            if current is not None and (not any(key in proof for key in binding)
                                        or all(proof.get(key) == current.get(key) for key in binding)):
                return True
        return False


def _bounds(sources, repo):
    anchor_time = min(_aware(source.received_at) for source in sources)
    return dict(chat_id=sources[0].chat_id, repo=repo, earliest_id=min(s.message_id for s in sources),
                window_start=(anchor_time - WINDOW).isoformat(), window_end=anchor_time.isoformat())
