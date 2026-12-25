"""Durable ticket creation and local previews for READY rules cases."""

import hashlib
import json
import logging
import sqlite3
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from uuid import uuid4

from . import code_repro_store, document_reader, evidence_format, group_notices
from .published_evidence import compose_creation_body
from . import rules_creation_store as creation
from .decision_rules import Field
from .issue_format import format_issue, plain_present
from .models import Classification, Decision
from .rules_pending_store import RulesHalt, _creation_effect_proof, release_parent_pull_rows
from .store import _to_message

LOG = logging.getLogger(__name__)
_RETRY_DELAY = timedelta(seconds=30)


class _AdmissionConflict(Exception):
    pass


class ParentPullConflict(_AdmissionConflict):
    pass


def _key(message):
    return message.chat_id, message.message_id


def should_park(pipeline, decision):
    return (pipeline.config.code_repro.enabled and pipeline.config.mode in ('dry-run', 'live')
            and not pipeline.rules_pending.gd2_repro
            and decision.state == 'READY'
            and decision.intent in ('bug', 'task'))


def _preview_enabled(pipeline):
    return pipeline.config.mode == 'dry-run' and pipeline.config.code_repro.enabled


def _existing_result(intent):
    if intent['state'] == 'done' and intent['issue_receipt']:
        receipt = json.loads(intent['issue_receipt'])
        return Decision('issue', 'rule', case_key=intent['topic_id'],
                        issue_number=receipt['number'], issue_url=receipt['url'])
    if intent['state'] == 'done' and json.loads(intent['plan']).get('preview') is True:
        return Decision('dry_run_issue', 'rule', case_key=intent['topic_id'],
                        reason='rules_repro_preview')
    reason = 'rules_creation_escalated' if intent['state'] == 'escalated' else 'rules_repro_parked'
    return Decision('pending_review', 'rule', case_key=intent['topic_id'], reason=reason)


def _detach_unposted_followup_case(store, topic, current):
    """Detach the exact provisional SF1 assignment during intent admission."""
    connection = store.connection
    creation.require_transaction(connection)
    if not any(row['case_key'] is not None or row['group_key'] is not None
               for key in current if (row := store.get(*key)) is not None):
        return
    chat, first = min(current)
    case_key = f'{chat}:{first}'
    case = connection.execute("""SELECT status,chat_id,first_message_id,message_count
        FROM cases WHERE case_key=? AND status IN ('open','analyzing') AND closed_at IS NULL
          AND decision IS NULL AND error IS NULL AND github_called_at IS NULL
          AND issue_number IS NULL AND issue_url IS NULL""", (case_key,)).fetchone()
    ambiguous = 'followup case has unresolved reservation or different members; Owner inspection required'
    if case is None or tuple(case)[1:] != (chat, first, len(current)):
        raise RulesHalt(ambiguous)
    groups = connection.execute("""SELECT group_key,case_key,chat_id,first_message_id,message_count,status,
        github_called_at,issue_number,issue_url,closed_at,decision,error FROM groups
        WHERE case_key=? OR group_key=?""", (case_key, case_key)).fetchall()
    # Store recovery reopens a clean case and removes its provisional group.
    expected_group = case_key if case['status'] == 'analyzing' else None
    expected_groups = [(case_key, case_key, chat, first, len(current), 'planned', *([None] * 6))]
    if list(map(tuple, groups)) != (expected_groups if expected_group else []):
        raise RulesHalt(ambiguous)
    rows = connection.execute("""SELECT chat_id,message_id,case_key,group_key,decision,github_called_at,
        issue_number,issue_url,reacted_ok FROM messages WHERE case_key=? OR group_key=?""",
        (case_key, case_key)).fetchall()
    if ({tuple(row)[:2] for row in rows} != current
            or any(tuple(row)[2:] != (case_key, expected_group, 'in_case', None, None, None, 0)
                   for row in rows)):
        raise RulesHalt(ambiguous)
    proof = connection.execute("""WITH member AS (
        SELECT chat_id,message_id FROM messages WHERE case_key=?
    )
    SELECT 1 FROM attachments WHERE case_key IN (?,?)
    UNION ALL SELECT 1 FROM attachments JOIN member USING(chat_id,message_id)
    UNION ALL SELECT 1 FROM group_notices JOIN member USING(chat_id,message_id)
    UNION ALL SELECT 1 FROM rules_comments JOIN member USING(chat_id,message_id)
    UNION ALL SELECT 1 FROM rules_append_completions JOIN member USING(chat_id,message_id)
    UNION ALL SELECT 1 FROM rules_readonly_notices JOIN member USING(chat_id,message_id)
    UNION ALL SELECT 1 FROM rules_lifecycle_answers a JOIN member m ON a.chat_id=m.chat_id
        AND m.message_id IN (a.source_id,a.answer_id)
    UNION ALL SELECT 1 FROM rules_related_episodes r JOIN member m ON r.chat_id=m.chat_id
        AND m.message_id IN (r.source_id,r.answer_id)
    UNION ALL SELECT 1 FROM followup_jobs JOIN member USING(chat_id,message_id)
    UNION ALL SELECT 1 FROM followup_episode_sources JOIN member USING(chat_id,message_id)
    UNION ALL SELECT 1 FROM followup_roots WHERE case_key=? OR group_key=?
    UNION ALL SELECT 1 FROM reconciliation WHERE case_key=?
    UNION ALL SELECT 1 FROM rules_notices WHERE topic_id=? AND (kind!='question' OR status!='sent')
    LIMIT 1""", (case_key, case_key, topic, case_key, case_key, case_key, topic)).fetchone()
    if proof is not None:
        raise RulesHalt(ambiguous)
    if creation.table_exists(connection, 'autonomous_confirmations') and connection.execute("""SELECT 1
        FROM autonomous_confirmations c JOIN messages m USING(chat_id,message_id)
        WHERE m.case_key=? LIMIT 1""", (case_key,)).fetchone() is not None:
        raise RulesHalt(ambiguous)
    if creation.table_exists(connection, 'triage_topics') and connection.execute("""SELECT 1
        FROM triage_topics WHERE case_key=? AND (issue_number IS NOT NULL OR issue_url IS NOT NULL) LIMIT 1""",
        (case_key,)).fetchone() is not None:
        raise RulesHalt(ambiguous)
    connection.execute('DELETE FROM groups WHERE case_key=?', (case_key,))
    connection.execute('DELETE FROM cases WHERE case_key=?', (case_key,))
    connection.execute("""UPDATE messages SET case_key=NULL,group_key=NULL,decision='classifying'
        WHERE case_key=?""", (case_key,))
    store.project_topics(chat, case_key)


def park_ready_creation(pipeline, source, topic, decision, *, caller, members, originals=None,
                        batch=None, snapshot=None, pulled_keys=(), document_reads=(), attempt=None,
                        ops_message=None, related=None, refs=(), record_decision=True, intake=None):
    """Commit the creation intent, exact source claims and its job without a write reservation."""
    from .rules_parent_pull import _claim_pulled_source
    from .rules_evaluation import _source_evidence_id

    if not should_park(pipeline, decision):
        return None
    store, pending = pipeline.store, pipeline.rules_pending
    originals = list(members if originals is None else originals)
    by_key = {_key(message): message for message in originals}
    current, pulled = {_key(member) for member in members}, set(map(tuple, pulled_keys))
    anchor = _key(source)
    new_intent = uuid4().hex
    batch_id, ordinal = batch or (None, None)
    result = Decision('pending_review', 'rule', case_key=topic, reason='rules_repro_parked')
    try:
        with store.transaction() as connection:
            previous = (creation.intent_for_batch(connection, *batch) if batch else
                        creation.active_intent_for_topic(connection, topic))
            if previous is not None:
                return _existing_result(previous)
            topic_state = pending.topic_snapshot(topic)
            if snapshot is not None and snapshot != topic_state:
                raise _AdmissionConflict
            if topic_state is None:
                connection.execute("INSERT INTO rules_topics(topic_id,source_chat_id,last_at,status) VALUES(?,?,?,'OPEN')",
                                   (topic, source.chat_id, store.clock().isoformat()))
                topic_state = pending.topic_snapshot(topic)
            if topic_state['status'] != 'OPEN' or not current or anchor not in current or not current <= by_key.keys():
                raise _AdmissionConflict
            defer_sf1 = pending.source_followup_context(topic, topic_state,
                                                       ready_recorded=not record_decision)
            claim = connection.execute('SELECT batch_id FROM rules_inflight_topics WHERE topic_id=?', (topic,)).fetchone()
            if claim is not None and (caller != 'source_followup' or claim[0] != 'single:' + topic):
                raise _AdmissionConflict
            if caller == 'source_followup':
                _detach_unposted_followup_case(store, topic, current)
            for key in pulled:
                if key not in by_key or not _claim_pulled_source(connection, key):
                    raise ParentPullConflict
            linked = {tuple(row[1:]): row[0] for row in topic_state['sources']}
            if linked and linked.get(anchor) != 1 or not linked.keys() <= by_key.keys():
                raise _AdmissionConflict
            order = [anchor, *(key for key in by_key if key != anchor)]
            for key in order:
                if key not in linked:
                    ref = max(linked.values(), default=0) + 1
                    connection.execute('INSERT INTO rules_sources VALUES(?,?,?,?)', (topic, ref, *key))
                    linked[key] = ref
            changed = connection.execute("""UPDATE rules_topics SET phase='CREATE_CLAIMED',attempt_reserved=0,
                attempts=0,last_at=? WHERE topic_id=? AND source_chat_id=? AND status='OPEN'
                AND phase!='CREATE_CLAIMED' AND (? IS NULL OR (attempts=? AND attempt_reserved=1))""",
                (store.clock().isoformat(), topic, source.chat_id, attempt, attempt)).rowcount
            if changed != 1:
                raise _AdmissionConflict
            plan = dict(preview=pipeline.config.mode == 'dry-run', ops_chat_id=pipeline.config.telegram.ops_chat_id,
                        defer_sf1=defer_sf1,
                        intent=decision.intent, intent_rule=decision.intent_rule, rule=decision.rule,
                        present={name: asdict(value) for name, value in decision.present.items()},
                        snapshot=pending.topic_snapshot(topic), current_keys=list(map(_key, members)),
                        originals=order, pulled_keys=list(pulled_keys), related=related, refs=list(refs),
                        document_reads=document_reader.proof(document_reads),
                        ops_key=_key(ops_message) if ops_message is not None else None)
            creation.insert_intent(connection, intent_id=new_intent, topic_id=topic, caller=caller,
                                   source_chat_id=source.chat_id, anchor_message_id=source.message_id,
                                   repo=pipeline.config.gh_repo, plan=plan, fingerprint=decision.fingerprint,
                                   now=store.clock(), batch_id=batch_id, batch_ordinal=ordinal)
            for key in order:
                row = store.get(*key)
                if row is None or _source_evidence_id(_to_message(row)) != _source_evidence_id(by_key[key]):
                    raise _AdmissionConflict
                role = 'pulled' if key in pulled else 'current' if key in current else 'ops'
                if any(row[name] is not None for name in ('case_key', 'group_key', 'github_called_at',
                                                          'issue_number', 'issue_url')):
                    raise _AdmissionConflict
                if role == 'ops' and not connection.execute("""SELECT 1 FROM rules_ops_replies o
                    JOIN rules_notices n ON n.topic_id=o.topic_id AND n.kind='question' AND n.status='sent'
                    WHERE o.topic_id=? AND o.ref=? AND o.chat_id=? AND o.message_id=?
                    AND n.ops_chat_id=o.chat_id AND n.notice_id=?""",
                    (topic, linked[key], *key, row['reply_to_id'])).fetchone():
                    raise _AdmissionConflict
                if role != 'pulled':
                    if row['decision'] not in ('pending_review', 'classifying', 'queued', 'chat'):
                        raise _AdmissionConflict
                    store._finish_message_sql(by_key[key], result)
                creation.insert_source(connection, intent_id=new_intent, chat_id=key[0], message_id=key[1],
                                       ref=linked[key], role=role, digest=_source_evidence_id(by_key[key]), owned=True)
            if record_decision:
                decision_refs = decision.present
                if caller == 'batch' and snapshot is None:
                    decision_refs = {name: Field(field.value, tuple(linked[(source.chat_id, mid)]
                                                                   for mid in field.source_ids))
                                     for name, field in decision.present.items()}
                pending._record_decision_sql(topic, replace(decision, present=decision_refs), intake=intake)
            if batch and not pending.transition_group(batch_id, ordinal, 'PLANNED', 'REPRO', intent_id=new_intent):
                raise _AdmissionConflict
            if claim is not None:
                connection.execute('DELETE FROM rules_inflight_topics WHERE topic_id=? AND batch_id=?',
                                   (topic, claim[0]))
            code_repro_store.enqueue_create(connection, job_id=new_intent, intent_id=new_intent,
                                            source_refs=order, now=store.clock())
    except ParentPullConflict:
        raise
    except (_AdmissionConflict, sqlite3.IntegrityError):
        return Decision('pending_review', 'rule', case_key=topic, reason='rules_pending_changed')
    return result


def _stored_evidence(intent):
    evidence = intent['evidence']
    marker = evidence_format.evidence_marker(intent['run_id'])
    if evidence is None:
        evidence = evidence_format.render_evidence(None, run_id=intent['run_id'])
    elif (hashlib.sha256(evidence.encode()).hexdigest() != intent['evidence_sha']
          or not evidence.endswith('\n' + marker) or evidence.count(marker) != 1):
        raise ValueError('invalid Evidence receipt')
    return evidence


def _issue_plan(intent, plan, messages, *, preview=False, include_evidence=True, media=None,
                source_evidence_allowed=False, private_chat=False, evidence_max_bytes=evidence_format.EVIDENCE_MAX_BYTES):
    from .rules_effects import _ready_details, _ready_summary, _related_lines

    # The stored facts were sanitized once by the assistant guard; format_issue sanitizes again.
    present = plain_present({name: Field(**field) for name, field in plan['present'].items()})
    if not preview:
        from .issue_format import redact_public_ticket_text
        present = {name: replace(field, value=redact_public_ticket_text(field.value))
                   for name, field in present.items()}
    summary = _ready_summary(plan['intent'], present)
    classification = Classification(plan['intent'], 1.0, summary[:80], summary, 'medium')
    details = _ready_details(present)
    anchor = messages[0]
    notes = _related_lines(plan['related'], plan['refs'])
    options = {} if preview else ({'private_chat': True} if private_chat else {'public_repro': True})
    if media is not None and source_evidence_allowed:
        options.update(images=media.images, documents=media.documents)
        notes += list(media.notes)
    issue = format_issue(anchor, classification, 'rule', False, case_messages=messages,
                         max_quoted=len(messages), details=details, rule_id=plan['rule'],
                         notes=notes, **options)
    evidence = None
    if include_evidence:
        if preview:
            evidence = _stored_evidence(intent)
        else:
            pins = json.loads(intent['run_pins'] or '{}')
            result = json.loads(intent['run_result']) if intent['run_result'] is not None else None
            evidence = evidence_format.render_creation_summary(result, run_id=intent['run_id'],
                                                               knowledge=pins.get('_knowledge'))

    if evidence is not None and len(evidence.encode('utf-8')) > evidence_max_bytes:
        evidence = None

    def minimal_base():
        return format_issue(anchor, classification, 'rule', False, case_messages=[anchor],
                            max_quoted=1, details=details, rule_id=plan['rule'],
                            **({'public_repro': True} if not preview else {})).body

    body, published = compose_creation_body(
        issue.body, evidence, intent['run_id'], minimal_base=None if private_chat else minimal_base)
    return classification, details, replace(issue, body=body), published


def _load_owned_sources(pipeline, connection, intent, plan):
    from .rules_evaluation import _source_evidence_id

    config = pipeline.config
    telegram = config.telegram
    source_chat = intent['source_chat_id']
    refs = pipeline.rules_pending.sources(intent['topic_id'])
    owned = connection.execute("""SELECT ref,chat_id,message_id,digest,role FROM rules_creation_sources
        WHERE intent_id=? AND owned=1""", (intent['intent_id'],)).fetchall()
    sources = {(row['chat_id'], row['message_id']): row for row in owned}
    keys = list(map(tuple, plan['originals']))
    current = set(map(tuple, plan['current_keys']))
    expected_refs = {row['ref']: key for key, row in sources.items()}
    if (len(keys) != len(sources) or set(keys) != sources.keys()
            or keys[0] != (source_chat, intent['anchor_message_id'])
            or current != {key for key, row in sources.items() if row['role'] == 'current'}
            or any(refs.get(ref) != key for ref, key in expected_refs.items())
            or any(key[0] != (plan.get('ops_chat_id', telegram.ops_chat_id) if row['role'] == 'ops' else source_chat)
                   for key, row in sources.items())):
        raise ValueError('creation source ownership changed')
    messages = [_to_message(pipeline.store.get(*key)) for key in keys]
    exact = refs == expected_refs and all(
        _source_evidence_id(message) == sources[_key(message)]['digest'] for message in messages)
    return messages, exact


def _creation_authorized(pipeline, intent, plan):
    config = pipeline.config
    telegram = config.telegram
    source_chat = intent['source_chat_id']
    return (plan['intent'] in ('bug', 'task')
            and intent['repo'].casefold() == config.gh_repo.casefold()
            and source_chat != telegram.ops_chat_id
            and (telegram.listen_all_groups or source_chat in telegram.chat_ids)
            and plan['snapshot'] == pipeline.rules_pending.topic_snapshot(intent['topic_id']))


def _complete_preview(pipeline, connection, intent, plan, messages):
    store, pending = pipeline.store, pipeline.rules_pending
    classification, _, issue, _ = _issue_plan(intent, plan, messages, preview=True,
        evidence_max_bytes=pipeline.config.code_repro.evidence_max_bytes)
    body_sha = hashlib.sha256(issue.body.encode()).hexdigest()
    topic, intent_id = intent['topic_id'], intent['intent_id']
    result = Decision('dry_run_issue', 'rule', classification, case_key=topic, reason='rules_repro_preview')
    receipt = creation.encode_record(dict(preview=True, run_id=intent['run_id'], sha=body_sha))
    changed = connection.execute("""UPDATE rules_creation_intents
        SET state='done',write_kind='create',body_receipt=?,finished_at=?
        WHERE intent_id=? AND state='parked' AND write_kind IS NULL AND body_receipt IS NULL
        AND issue_receipt IS NULL AND notice_receipt IS NULL""",
        (receipt, creation.utc_timestamp(store.clock()), intent_id)).rowcount
    if changed != 1:
        raise ValueError('preview intent changed')
    if intent['batch_id'] is not None:
        batch = (intent['batch_id'], intent['batch_ordinal'])
        if intent['caller'] == 'source_followup':
            pending._finish_source_followup_sql(*batch, topic, result, expected='REPRO')
        elif connection.execute("""UPDATE rules_batch_groups SET status='DONE'
            WHERE batch_id=? AND ordinal=? AND status='REPRO'""", batch).rowcount != 1:
            raise ValueError('preview group changed')
    current = set(map(tuple, plan['current_keys']))
    for message in messages:
        if _key(message) in current:
            store._finish_message_sql(message, result)
        elif list(_key(message)) == plan['ops_key']:
            store._finish_message_sql(message, Decision('chat', 'rule', case_key=topic,
                                                        reason='rules_reply_processed'))
    release_parent_pull_rows(connection, topic, plan['pulled_keys'])
    connection.execute('UPDATE rules_creation_sources SET owned=0 WHERE intent_id=?', (intent_id,))
    changed = connection.execute("""UPDATE rules_topics SET status='CLOSED',phase='WAITING'
        WHERE topic_id=? AND status='OPEN' AND phase='CREATE_CLAIMED'""", (topic,)).rowcount
    if changed != 1:
        raise ValueError('preview topic changed')
    creation.release_deferred(connection, intent_id, 'preview')
    return result


def _next_creation(pipeline, exclude_chat_ids, aged_intent_id):
    store = pipeline.store
    with store._lock:
        candidates = store.connection.execute(f"""SELECT i.*,j.job_id,r.run_id,r.evidence,r.evidence_sha,
                r.result AS run_result,r.pins AS run_pins,r.status_target
            FROM rules_creation_intents i
            JOIN code_repro_jobs j ON j.kind='create' AND j.intent_id=i.intent_id AND j.status='done'
              AND {code_repro_store.V1_READY}
            JOIN code_repro_runs r ON r.job_id=j.job_id AND r.worker_epoch=j.worker_epoch
            WHERE i.state IN ('parked','posting','issue_proven') AND j.repo=i.repo AND j.batch_id IS i.batch_id
              AND j.batch_ordinal IS i.batch_ordinal AND r.repo=i.repo
              AND r.issue_number IS NULL AND r.published_at IS NULL
              AND (i.next_at IS NULL OR julianday(i.next_at)<=julianday(?))
              AND (? IS NULL OR i.intent_id=?)
            ORDER BY COALESCE(i.eligible_since,j.finished_at),i.created_at,i.intent_id""",
            (creation.utc_timestamp(store.clock()), aged_intent_id, aged_intent_id))
        try:
            return next((row for row in candidates
                         if aged_intent_id is not None or row['source_chat_id'] not in exclude_chat_ids), None)
        finally:
            candidates.close()


def _finish_one_disabled_job(pipeline, exclude_chat_ids, aged_intent_id):
    """Drain one queued live create when a repro worker is no longer enabled."""
    store = pipeline.store
    with store.transaction() as connection:
        if connection.execute("SELECT 1 FROM code_repro_jobs WHERE status='running' LIMIT 1").fetchone():
            return
        rows = connection.execute("""SELECT j.job_id,i.plan,i.source_chat_id
            FROM code_repro_jobs j JOIN rules_creation_intents i ON i.intent_id=j.intent_id
            WHERE j.kind='create' AND j.status='queued' AND i.state='parked' AND j.repo=i.repo
              AND j.batch_id IS i.batch_id AND j.batch_ordinal IS i.batch_ordinal
              AND (? IS NULL OR i.intent_id=?)
            ORDER BY j.created_at,j.job_id""", (aged_intent_id, aged_intent_id))
        job = next((row for row in rows if (aged_intent_id is not None or row['source_chat_id'] not in exclude_chat_ids)
                    and json.loads(row['plan']).get('preview') is False), None)
        rows.close()
        if job is None:
            return
        now, epoch = store.clock(), f'disabled-{uuid4().hex}'
        changed = connection.execute("""UPDATE code_repro_jobs SET status='running',worker_epoch=?,started_at=?
            WHERE job_id=? AND status='queued'""", (epoch, creation.utc_timestamp(now), job['job_id'])).rowcount
        if changed != 1 or not code_repro_store.finish_job(connection, job['job_id'], epoch,
                code_repro_store.TerminalRun(uuid4().hex, 'disabled'), now=now):
            raise RulesHalt('disabled repro job completion refused; Owner inspection required')


def _checkpoint(pipeline, intent):
    store = pipeline.store
    connection = store.connection
    if hashlib.sha256(intent['plan'].encode()).hexdigest() != intent['plan_sha']:
        raise ValueError('creation plan digest changed')
    plan = json.loads(intent['plan'])
    topic = connection.execute('SELECT status,phase FROM rules_topics WHERE topic_id=?',
                               (intent['topic_id'],)).fetchone()
    if topic is None or tuple(topic) != ('OPEN', 'CREATE_CLAIMED'):
        raise ValueError('creation topic changed')
    if intent['batch_id'] is not None:
        group = connection.execute('SELECT status FROM rules_batch_groups WHERE batch_id=? AND ordinal=?',
                                   (intent['batch_id'], intent['batch_ordinal'])).fetchone()
        if group is None or group['status'] != ('REPRO' if intent['state'] == 'parked' else 'RESERVED'):
            raise ValueError('creation group changed')
    pulled = _creation_effect_proof(connection, intent)
    if intent['state'] != 'issue_proven' and pulled != set(map(tuple, plan['pulled_keys'])):
        raise ValueError('creation parent claim changed')
    messages, exact = _load_owned_sources(pipeline, connection, intent, plan)
    return plan, messages, exact


def _move_batch(pending, intent, old, new):
    if intent['batch_id'] is not None and not pending.transition_group(
            intent['batch_id'], intent['batch_ordinal'], old, new, intent_id=intent['intent_id']):
        raise RulesHalt('creation batch transition refused; Owner inspection required')


def _move_intent(store, connection, intent, new, **fields):
    if not creation.transition_intent(connection, intent['intent_id'], intent['state'], new,
                                      now=store.clock(), **fields):
        raise RulesHalt('creation intent transition refused; Owner inspection required')


def _creation_retry(store, intent, reason):
    with store._lock, store.connection:
        store.connection.execute("""UPDATE rules_creation_intents SET next_at=?,eligible_since=NULL
            WHERE intent_id=? AND state=?""",
            (creation.utc_timestamp(store.clock() + _RETRY_DELAY), intent['intent_id'], intent['state']))
    LOG.info('creation intent deferred id=%s reason=%s', intent['intent_id'], reason)


def _assign_creation(pipeline, intent, members):
    store = pipeline.store
    with store.transaction() as connection:
        for item in members:
            connection.execute("""UPDATE messages SET decision='classifying'
                WHERE chat_id=? AND message_id=? AND decision='pending_review'
                  AND case_key IS NULL AND group_key IS NULL AND github_called_at IS NULL
                  AND issue_number IS NULL AND issue_url IS NULL""", _key(item))
        case, group, _ = store._autonomy_case_sql(members)
        _move_intent(store, connection, intent, 'posting', write_kind='create', case_key=case, group_key=group)
        _move_batch(pipeline.rules_pending, intent, 'REPRO', 'RESERVED')
    return dict(intent, state='posting', write_kind='create', case_key=case, group_key=group)


def _body_receipt(issue, source, published):
    marker = f'<!-- tg:{source.chat_id}:{source.message_id} -->'
    if issue.body.partition('\n')[0] != marker:
        raise ValueError('creation body source marker changed')
    return dict(sha=hashlib.sha256(issue.body.encode()).hexdigest(), marker=marker, labels=list(issue.labels),
                **{key: published[key] for key in ('evidence_run_id', 'evidence_sha') if key in published})


def _record_created_issue(pipeline, intent, plan, messages, members, issue, classification, details, number, media, published):
    from .rules_parent_pull import _settle_parent_pull_sql

    store = pipeline.store
    source = messages[0]
    case, group = intent['case_key'], intent['group_key']
    url = f"https://github.com/{pipeline.config.gh_repo}/issues/{number}"
    images = [(name, link) for name, link in media.images if f']({link})' in issue.body] if media is not None else []
    documents = [(name, link) for name, link in media.documents if f']({link})' in issue.body] if media is not None else []
    result = Decision('issue', 'rule', classification, issue_number=number, issue_url=url,
                      case_key=case, reason=plan['rule'], images=len(images), documents=len(documents))
    projection = dict(type=classification.type, category=classification.type,
                      confidence=classification.confidence, title=classification.title,
                      summary=classification.summary, priority=classification.priority, actionable=True,
                      verdict='ticket', key_message_ids=[], missing_info=[], details=details)
    with store.transaction() as connection:
        reserved = connection.execute('SELECT body_receipt FROM rules_creation_intents WHERE intent_id=?',
                                      (intent['intent_id'],)).fetchone()
        if reserved is None or json.loads(reserved[0]) != _body_receipt(issue, source, published):
            raise RulesHalt('creation body reservation changed; Owner inspection required')
        store._finish_message_sql(source, result)
        changed = connection.execute("""UPDATE cases SET issue_number=?,issue_url=?
            WHERE case_key=? AND status='analyzing' AND github_called_at IS NOT NULL
              AND issue_number IS NULL AND issue_url IS NULL""", (number, url, case)).rowcount
        if changed != 1:
            raise RulesHalt('creation case receipt refused; Owner inspection required')
        if plan['pulled_keys']:
            pulled = set(map(tuple, plan['pulled_keys']))
            local = [item for item in messages if item.chat_id == source.chat_id]
            _settle_parent_pull_sql(store, source, intent['topic_id'], case, group,
                                   local, pulled, result)
        if store._register_managed_issue_sql(source, group, case, number, intent['repo'], issue, projection,
                                            [item.message_id for item in members], images, documents,
                                            published=published) is False:
            raise RulesHalt('creation managed receipt refused; Owner inspection required')
        receipt = dict(number=number, url=url, images=result.images, documents=result.documents)
        receipt.update({key: published[key] for key in ('evidence_run_id', 'evidence_sha') if key in published})
        _move_intent(store, connection, intent, 'issue_proven', issue_receipt=receipt)
        proven = connection.execute('SELECT * FROM rules_creation_intents WHERE intent_id=?',
                                     (intent['intent_id'],)).fetchone()
        _creation_effect_proof(connection, proven)
    return result


def _post_redacted_issue(pipeline, intent, plan, messages, members, issue, classification, details, media, published, runtime=None):
    """Only the caller with the exact committed body reservation may call the issue transport."""
    store = pipeline.store
    source = messages[0]
    from .editor_publish import create, staged

    def reserve(final, files):
        return store.reserve_github_call(source, pipeline.config.max_issues_per_hour,
            intent_id=intent['intent_id'], body_receipt=_body_receipt(final, source, published))

    if not runtime and not staged(media) and not reserve(issue, ()):
        _creation_retry(store, intent, 'issue_quota_or_reservation')
        return None
    try:
        route = "feedback" if plan["intent"] == "feedback" else "issue"
        if runtime is not None:
            sent = runtime.publish(pipeline, issue.title, issue.body, topic=intent["topic_id"],
                                   key=intent["intent_id"], marker=issue.body.partition("\n")[0],
                                   labels=tuple(issue.labels),
                                   check=lambda: _creation_authorized(pipeline, intent, plan),
                                   before=lambda body, files: reserve(replace(issue, body=body), files))
            number, issue = sent.issue, replace(issue, body=sent.body)
        else:
            number, _, issue = create(pipeline, media, issue, intent["topic_id"], route=route,
                                      before=reserve, key=intent["intent_id"])
        if type(number) is not int or number <= 0:
            raise ValueError('unverified issue number')
        return _record_created_issue(pipeline, intent, plan, messages, members, issue,
                                     classification, details, number, media, published)
    except Exception as error:
        with store.transaction() as connection:
            _move_intent(store, connection, intent, 'ambiguous')
            _move_batch(pipeline.rules_pending, intent, 'RESERVED', 'AMBIGUOUS')
        LOG.warning('issue creation proof unavailable id=%s error=%s', intent['intent_id'], type(error).__name__)
        raise RulesHalt('issue creation outcome unresolved; Owner inspection required') from None


def _read_creation_notice(connection, intent, kind, ops_chat):
    from .rules_ops import _ops_notice_identity

    rows = connection.execute("""SELECT ops_chat_id,notice_id,status FROM rules_notices
        WHERE topic_id=? AND kind=?""", (intent['topic_id'], kind)).fetchall()
    if not rows:
        return None
    row = rows[0]
    if (len(rows) != 1 or row['status'] != 'sent' or row['ops_chat_id'] != ops_chat
            or not _ops_notice_identity(connection, ops_chat, row['notice_id'])):
        raise RulesHalt('creation notice outcome unresolved; Owner inspection required')
    return dict(ops_chat_id=ops_chat, notice_id=row['notice_id'])


def _creation_notice(pipeline, intent, source, kind, body, ops_chat):
    from .rules_ops import _ops_text, _send_reserved_ops

    store, pending = pipeline.store, pipeline.rules_pending
    with store._lock:
        receipt = _read_creation_notice(store.connection, intent, kind, ops_chat)
    if receipt is not None:
        return receipt
    telegram = pipeline.config.telegram
    if not group_notices.is_ops_target(telegram, ops_chat) or not callable(pipeline.notice_sender):
        _creation_retry(store, intent, 'ops_transport_unavailable')
        return None
    text = _ops_text(source, intent['topic_id'], body)
    with store.transaction() as connection:
        if kind == 'escalation':
            if intent['state'] == 'parked':
                _move_intent(store, connection, intent, 'posting', write_kind='escalation')
                _move_batch(pending, intent, 'REPRO', 'RESERVED')
            else:
                latest = connection.execute('SELECT * FROM rules_creation_intents WHERE intent_id=?',
                                            (intent['intent_id'],)).fetchone()
                if latest is None:
                    raise RulesHalt('creation escalation intent disappeared')
                _creation_effect_proof(connection, latest)
                if not creation.switch_posting_to_escalation(connection, intent['intent_id']):
                    raise RulesHalt('creation escalation was not reserved')
        sequence = pending._reserve_notice_sql(intent['topic_id'], ops_chat, kind, once=True)
        if sequence is None:
            raise RulesHalt('creation notice reservation refused; Owner inspection required')
    _send_reserved_ops(pipeline, intent['topic_id'], kind, ops_chat, sequence, text)
    with store._lock:
        return _read_creation_notice(store.connection, intent, kind, ops_chat)


def _finish_live_creation(pipeline, intent, plan, messages, result, notice):
    from .rules_effects import _link_decide_tickets

    store, pending = pipeline.store, pipeline.rules_pending
    topic, intent_id = intent['topic_id'], intent['intent_id']
    issued = result.decision == 'issue'
    ending_group = 'DONE' if issued else 'BLOCKED'
    elapsed_ms = max(0, int((store.clock() - datetime.fromisoformat(intent['created_at'])).total_seconds() * 1000))
    result = replace(result, latency_ms=elapsed_ms)
    source = messages[0]
    with store.transaction() as connection:
        saved_notice = _read_creation_notice(connection, intent, 'other' if issued else 'escalation',
                                                notice['ops_chat_id'])
        if saved_notice != notice:
            raise RulesHalt('creation notice receipt changed; Owner inspection required')
        _move_intent(store, connection, intent, 'done' if issued else 'escalated', notice_receipt=notice)
        if intent['caller'] == 'source_followup':
            pending._finish_source_followup_sql(intent['batch_id'], intent['batch_ordinal'], topic, result,
                                                expected='RESERVED', status=ending_group)
        else:
            _move_batch(pending, intent, 'RESERVED', ending_group)
        if not issued:
            release_parent_pull_rows(connection, topic, plan['pulled_keys'])
            if intent['case_key'] is not None:
                store._finish_message_sql(source, result)
            else:
                for message in messages:
                    if list(_key(message)) in plan['current_keys']:
                        store._finish_message_sql(message, result)
        if intent['case_key'] is not None:
            store._close_case_sql(intent['case_key'], result, elapsed_ms)
        for message in messages:
            if message.chat_id == notice['ops_chat_id']:
                decision = 'chat' if issued else 'pending_review'
                store._finish_message_sql(message, Decision(decision, 'rule', case_key=topic,
                                                            reason='rules_reply_processed'))
        status = 'CLOSED' if issued else 'ESCALATED'
        changed = connection.execute("""UPDATE rules_topics SET status=?,phase='WAITING'
            WHERE topic_id=? AND status='OPEN' AND phase='CREATE_CLAIMED'""", (status, topic)).rowcount
        if changed != 1:
            raise RulesHalt('creation topic completion refused; Owner inspection required')
        connection.execute('UPDATE rules_creation_sources SET owned=0 WHERE intent_id=?', (intent_id,))
        try:
            creation.release_deferred(connection, intent_id, 'issue' if issued else 'no_ticket')
        except ValueError:
            raise RulesHalt('deferred creation source changed; Owner inspection required') from None
        if issued and pipeline.config.code_repro.enabled:
            now = creation.utc_timestamp(store.clock())
            connection.execute("""UPDATE code_repro_runs SET issue_number=?,published_at=?
                WHERE job_id=? AND issue_number IS NULL AND published_at IS NULL""",
                (result.issue_number, now, intent['job_id']))
            board = pipeline.config.code_repro.board
            if board.enabled:
                target = 'Todo' if intent['status_target'] == 'Todo' else 'Define'
                snapshot = creation.encode_record(dict(asdict(board), status_target=target))
                connection.execute("""INSERT INTO code_repro_board_ops
                    (job_id,kind,repo,issue_number,stage,status,board_snapshot,created_at)
                    VALUES(?,'initial',?,?,'locate','queued',?,?)""",
                    (intent['job_id'], intent['repo'], result.issue_number, snapshot, now))
    if issued and intent['batch_id'] is not None and intent['caller'] == 'batch':
        _, groups = pending.batch(intent['batch_id'])
        _link_decide_tickets(store, groups)
    if issued:
        result = replace(result, reaction_message_id=source.message_id, reaction_chat_id=source.chat_id,
                         reaction_message_ids=(source.message_id,), reaction_targets=(_key(source),))
    return result


def _resume_live_creation(pipeline, intent, plan, messages, exact):
    from .ticket_templates import active

    store, source = pipeline.store, messages[0]
    ops_chat = plan.get('ops_chat_id')
    if intent['state'] == 'issue_proven':
        saved = json.loads(intent['issue_receipt'])
        result = Decision('issue', 'rule', issue_number=saved['number'], issue_url=saved['url'],
                          case_key=intent['case_key'], reason=plan['rule'],
                          images=saved.get('images'), documents=saved.get('documents'))
        body = group_notices.notice_text(result, (), intent['repo'])
        notice = _creation_notice(pipeline, intent, source, 'other', body, ops_chat)
        return _finish_live_creation(pipeline, intent, plan, messages, result, notice) if notice else None

    transport_repo = getattr(pipeline.github, 'repo', pipeline.config.gh_repo)
    authorized = exact and _creation_authorized(pipeline, intent, plan) and not (
        isinstance(transport_repo, str) and transport_repo.casefold() != intent['repo'].casefold())
    escalation = intent['write_kind'] == 'escalation' or not authorized
    if not escalation:
        if (not callable(getattr(pipeline.github, 'create_issue', None)) or not callable(pipeline.notice_sender)
                or not group_notices.is_ops_target(pipeline.config.telegram, ops_chat)):
            _creation_retry(store, intent, 'creation_transport_unavailable')
            return None
        if store.count_recent_issues() >= pipeline.config.max_issues_per_hour:
            _creation_retry(store, intent, 'issue_quota')
            return None
        current = set(map(tuple, plan['current_keys']))
        members = [item for item in messages if _key(item) in current]
        if intent['state'] == 'parked':
            intent = _assign_creation(pipeline, intent, members)
        from .attachments import creation_source_evidence_allowed
        source_evidence_allowed = (pipeline.creation_source_evidence_allowed is True
                                   and creation_source_evidence_allowed(intent['repo']))
        media = None
        if source_evidence_allowed and any(item.has_attachment for item in messages):
            media = pipeline._images(intent['group_key'], messages, live=True,
                                     document_reads=plan['document_reads'], intent_id=intent['intent_id'])
        try:
            private_chat = source_evidence_allowed and getattr(pipeline, 'private_creation_chat_allowed', False) is True
            classification, details, issue, published = _issue_plan(intent, plan, messages,
                include_evidence=pipeline.config.code_repro.enabled, media=media,
                source_evidence_allowed=source_evidence_allowed, private_chat=private_chat,
                evidence_max_bytes=pipeline.config.code_repro.evidence_max_bytes)
        except (ValueError, UnicodeError):
            escalation = True
        runtime = None
        canary = getattr(pipeline, "bug_live", None)
        if not escalation and canary is not None:
            if plan["intent"] == "bug" and len(messages) == 1 and not source.has_attachment:
                _, runtime = canary.prepare(pipeline, intent["topic_id"], source)
            escalation = runtime is None
        if not escalation:
            result = _post_redacted_issue(pipeline, intent, plan, messages, members, issue,
                                          classification, details, media, published, runtime)
            if result is None:
                return None
            intent = dict(intent, state='issue_proven')
            body = group_notices.notice_text(result, (), intent['repo'])
            notice = _creation_notice(pipeline, intent, source, 'other', body, ops_chat)
            return _finish_live_creation(pipeline, intent, plan, messages, result, notice) if notice else None
    body = active().render('group-replies.md', 'notice.creation_escalated')
    notice = _creation_notice(pipeline, intent, source, 'escalation', body, ops_chat)
    if notice is None:
        return None
    intent = dict(intent, state='posting', write_kind='escalation')
    result = Decision('pending_review', 'rule', case_key=intent['case_key'] or intent['topic_id'],
                      reason='rules_creation_escalated')
    return _finish_live_creation(pipeline, intent, plan, messages, result, notice)


def resume_creation(pipeline, *, exclude_chat_ids=(), aged_intent_id=None):
    """Advance one eligible creation under the caller's Pipeline lock."""
    if pipeline.config.mode != 'live' and not _preview_enabled(pipeline):
        return None
    with pipeline.store._lock:
        # Some legacy sweeps run under a caller-owned save. Leave intent
        # reservations and transport work for the next standalone sweep.
        if pipeline.store.connection.in_transaction:
            return None
    try:
        intent = _next_creation(pipeline, exclude_chat_ids, aged_intent_id)
        if intent is None and pipeline.config.mode == 'live' and not pipeline.config.code_repro.enabled:
            _finish_one_disabled_job(pipeline, exclude_chat_ids, aged_intent_id)
            intent = _next_creation(pipeline, exclude_chat_ids, aged_intent_id)
        if intent is None:
            return None
        if pipeline.config.mode == 'dry-run':
            with pipeline.store.transaction() as connection:
                plan, messages, exact = _checkpoint(pipeline, intent)
                if (intent['state'] != 'parked' or plan.get('preview') is not True
                        or not exact or not _creation_authorized(pipeline, intent, plan)):
                    raise ValueError('preview checkpoint changed')
                return _complete_preview(pipeline, connection, intent, plan, messages)
        with pipeline.store._lock:
            plan, messages, exact = _checkpoint(pipeline, intent)
            if plan.get('preview') is not False:
                raise ValueError('live creation requires a live checkpoint')
        return _resume_live_creation(pipeline, intent, plan, messages, exact)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        action = 'preview' if pipeline.config.mode == 'dry-run' else 'intent'
        raise RulesHalt(f'unproven creation {action} checkpoint; Owner inspection required') from error
