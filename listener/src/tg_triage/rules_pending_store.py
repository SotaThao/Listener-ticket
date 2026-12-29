"""Durable rules-intake attempts and cross-chat question bindings.

This helper never sends or retries external effects. Callers reserve first and
must treat an unfinished reservation as consumed, not as permission to resend.
"""
import json
import hashlib
import sqlite3
from collections.abc import Sequence
from datetime import timedelta

from . import rules_creation_store as creation


class RulesHalt(RuntimeError):
    """An unresolved side effect requires Owner inspection before restart."""


class _CreationHandoffChanged(Exception):
    """An upcoming target or replay bundle changed before its local commit."""


PARENT_PULL_CLAIM = 'rules_parent_pull_claimed'
PARENT_PULL_AMBIGUOUS = 'rules_parent_pull_ambiguous'


def _parent_pull_before_post(connection, plan):
    """Prove the claim owns an intact topic and no issue reservation exists."""
    if plan.get('pull_claimed') is not True or plan.get('state') != 'READY' or plan.get('pending_topic'):
        return None
    originals = plan.get('source_keys', [])
    pulled = plan.get('pulled_keys', [])
    if (not isinstance(originals, list) or not originals or not isinstance(pulled, list) or not pulled
            or any(not isinstance(key, list) or len(key) != 2 or any(type(value) is not int for value in key)
                   for key in originals + pulled)):
        return None
    chat = originals[0][0]
    original_keys = set(map(tuple, originals))
    pulled_keys = set(map(tuple, pulled))
    keys = original_keys | pulled_keys
    if len(keys) != len(originals) + len(pulled) or any(key[0] != chat for key in keys):
        return None
    anchor = min(mid for _, mid in originals)
    topic = f'{chat}:{anchor}'
    root = connection.execute("""SELECT t.status,t.source_chat_id,s.message_id FROM rules_topics t
        JOIN rules_sources s ON s.topic_id=t.topic_id AND s.ref=1 AND s.chat_id=t.source_chat_id
        WHERE t.topic_id=?""", (topic,)).fetchone()
    if root is None or tuple(root) != ('OPEN', chat, anchor):
        return None
    sources = connection.execute('SELECT chat_id,message_id FROM rules_sources WHERE topic_id=?', (topic,))
    if {tuple(row) for row in sources} != keys:
        return None
    if connection.execute('SELECT 1 FROM rules_notices WHERE topic_id=? LIMIT 1', (topic,)).fetchone():
        return None
    if connection.execute("""SELECT 1 FROM attachments WHERE case_key=? AND status IN ('uploading','ambiguous') LIMIT 1""",
                          (topic,)).fetchone():
        return None
    bound = set()
    for key in keys:
        row = connection.execute("""SELECT decision,reason,case_key,group_key,github_called_at,issue_number,issue_url
            FROM messages WHERE chat_id=? AND message_id=?""", key).fetchone()
        if row is None or any(value is not None for value in row[4:]):
            return None
        if key in pulled_keys:
            if tuple(row[:4]) != ('chat', PARENT_PULL_CLAIM, None, None):
                return None
        else:
            if row[0] not in ('pending_review', 'classifying', 'in_case'):
                return None
            if tuple(row[2:4]) == (topic, topic):
                bound.add(key)
            elif tuple(row[2:4]) != (None, None):
                return None
    if bound and bound != original_keys:
        return None
    if connection.execute('SELECT 1 FROM followup_roots WHERE case_key=? LIMIT 1', (topic,)).fetchone():
        return None
    case = connection.execute("""SELECT chat_id,first_message_id,status,github_called_at,issue_number,issue_url
        FROM cases WHERE case_key=?""", (topic,)).fetchone()
    groups = connection.execute("""SELECT chat_id,first_message_id,status,github_called_at,issue_number,issue_url,group_key
        FROM groups WHERE case_key=? OR group_key=?""", (topic, topic)).fetchall()
    if not bound:
        return topic if case is None and not groups else None
    assigned = connection.execute('SELECT chat_id,message_id FROM messages WHERE case_key=? OR group_key=?',
                                  (topic, topic))
    if (case is None or tuple(case) != (chat, anchor, 'analyzing', None, None, None)
            or [tuple(row) for row in groups] != [(chat, anchor, 'planned', None, None, None, topic)]
            or {tuple(row) for row in assigned} != bound):
        return None
    return topic


def release_parent_pull_rows(connection, topic, keys):
    """Detach historical sources without changing historical topics or accounting."""
    for chat, mid in keys:
        changed = connection.execute("""UPDATE messages SET reason='F2'
            WHERE chat_id=? AND message_id=? AND decision='chat' AND reason=?
                AND case_key IS NULL AND group_key IS NULL AND github_called_at IS NULL
                AND issue_number IS NULL AND issue_url IS NULL""", (chat, mid, PARENT_PULL_CLAIM))
        if changed.rowcount != 1:
            raise RulesHalt('parent pull claim changed; Owner inspection required')
        connection.execute('DELETE FROM rules_sources WHERE topic_id=? AND chat_id=? AND message_id=?',
                           (topic, chat, mid))


def retain_ambiguous_parent_pull(connection, keys):
    """A reserved POST may have created an issue. Keep its historical sources quarantined."""
    for chat, mid in keys:
        changed = connection.execute("""UPDATE messages SET reason=?
            WHERE chat_id=? AND message_id=? AND decision='chat' AND reason=?""",
            (PARENT_PULL_AMBIGUOUS, chat, mid, PARENT_PULL_CLAIM))
        if changed.rowcount != 1:
            raise RulesHalt('parent pull claim changed; Owner inspection required')


def restore_unposted_parent_pull(store, batch_id, ordinal):
    """Recover a provably pre-POST claim and leave the original group replayable."""
    with store._lock, store.connection:
        connection = store.connection
        if creation.table_exists(connection) and creation.intent_for_batch(connection,batch_id,ordinal) is not None:
            return False
        row = connection.execute("""SELECT plan FROM rules_batch_groups
            WHERE batch_id=? AND ordinal=? AND status='RESERVED'""", (batch_id, ordinal)).fetchone()
        if row is None:
            return False
        plan = json.loads(row[0])
        topic = _parent_pull_before_post(connection, plan)
        if topic is None:
            return False
        release_parent_pull_rows(connection, topic, plan['pulled_keys'])
        for key in plan['source_keys']:
            connection.execute("""UPDATE messages SET decision='pending_review',reason='rules_extract_pending',
                case_key=NULL,group_key=NULL WHERE chat_id=? AND message_id=?""", key)
        connection.execute('DELETE FROM groups WHERE case_key=?', (topic,))
        connection.execute('DELETE FROM cases WHERE case_key=?', (topic,))
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='triage_topics'").fetchone():
            from .topic_store import project_chat
            project_chat(connection, plan['source_keys'][0][0], store.clock().isoformat(), topic)
        plan.pop('pull_claimed')
        connection.execute("""UPDATE rules_batch_groups SET plan=?,status='PLANNED'
            WHERE batch_id=? AND ordinal=? AND status='RESERVED'""",
            (json.dumps(plan, ensure_ascii=False, separators=(',', ':')), batch_id, ordinal))
        connection.execute('UPDATE rules_topics SET attempt_reserved=0 WHERE topic_id=?', (batch_id,))
        return True


def recover_parent_pulls(store):
    """Called by Store before generic case and queue recovery."""
    connection = store.connection
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rules_batch_groups'").fetchone():
        return
    if not connection.execute("SELECT 1 FROM messages WHERE reason=? LIMIT 1", (PARENT_PULL_CLAIM,)).fetchone():
        return
    rows = connection.execute("""SELECT g.batch_id,g.ordinal FROM rules_batch_groups g
        WHERE g.status='RESERVED' AND g.plan LIKE '%"pull_claimed":true%'""" +
        _exclude_intent_groups(connection)).fetchall()
    for batch_id, ordinal in rows:
        restore_unposted_parent_pull(store, batch_id, ordinal)


def _remove_unposted_pull_topic(connection, keys, fingerprint):
    """Remove only the transient group topic created by a claim, not the old F2 topic."""
    chat, anchor = min(keys, key=lambda key: key[1])
    topic = f'{chat}:{anchor}'
    row = connection.execute("""SELECT status,phase,attempts,attempt_reserved,asked,fallback_asked
        FROM rules_topics WHERE topic_id=? AND source_chat_id=?""", (topic, chat)).fetchone()
    if row is None:
        return
    refs = {ref[0]: tuple(ref[1:]) for ref in connection.execute(
        'SELECT ref,chat_id,message_id FROM rules_sources WHERE topic_id=?', (topic,))}
    if (tuple(row) != ('OPEN', 'NEW', 0, 0, '{}', 0) or refs.get(1) != (chat, anchor)
            or not set(refs.values()) <= keys
            or connection.execute('SELECT 1 FROM rules_notices WHERE topic_id=? LIMIT 1', (topic,)).fetchone()
            or connection.execute('SELECT 1 FROM rules_inflight_topics WHERE topic_id=?', (topic,)).fetchone()
            or connection.execute('SELECT 1 FROM rules_ops_replies WHERE topic_id=? LIMIT 1', (topic,)).fetchone()
            or connection.execute('SELECT 1 FROM rules_deferred_ops WHERE topic_id=? LIMIT 1', (topic,)).fetchone()
            or connection.execute("SELECT 1 FROM rules_decisions WHERE topic_id=? AND (state!='READY' OR fingerprint!=?)",
                                  (topic, fingerprint)).fetchone()
            or connection.execute('SELECT 1 FROM cases WHERE case_key=?', (topic,)).fetchone()
            or connection.execute('SELECT 1 FROM groups WHERE group_key=? OR case_key=?', (topic, topic)).fetchone()):
        raise RulesHalt('parent pull staging topic is not safe to reset; Owner inspection required')
    connection.execute('DELETE FROM rules_decisions WHERE topic_id=?', (topic,))
    connection.execute('DELETE FROM rules_sources WHERE topic_id=?', (topic,))
    connection.execute('DELETE FROM rules_topics WHERE topic_id=?', (topic,))


def readonly_plan_id(batch_id, ordinal, fingerprint, plan):
    payload=json.dumps([batch_id,ordinal,fingerprint,plan],sort_keys=True,ensure_ascii=False,separators=(',',':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _unmarked_open_comment(connection,tables):
    if 'rules_comments' not in tables:
        return False
    if not {'rules_sources','rules_topics'}<=tables:
        return bool(connection.execute('SELECT 1 FROM rules_comments LIMIT 1').fetchone())
    marker=("AND NOT EXISTS (SELECT 1 FROM rules_append_completions a WHERE a.chat_id=c.chat_id AND a.message_id=c.message_id AND a.status='done')"
            if 'rules_append_completions' in tables else '')
    return bool(connection.execute("""SELECT 1 FROM rules_comments c
        JOIN rules_sources s ON s.chat_id=c.chat_id AND s.message_id=c.message_id
        JOIN rules_topics t ON t.topic_id=s.topic_id
        WHERE c.status='done' AND t.status='OPEN' """+marker+" LIMIT 1").fetchone())


def _recent_append_completed(connection, topic, keys, target):
    chat, repo, number = target['chat_id'], target['repo'], target['number']
    if target['state'] != 'open' or not repo or any(key[0] != chat for key in keys):
        return False
    authority = min(mid for _, mid in keys)
    completed = connection.execute("""SELECT 1 FROM rules_comments c JOIN rules_append_completions a
        ON a.chat_id=c.chat_id AND a.message_id=c.message_id
        WHERE c.chat_id=? AND c.message_id=? AND c.repo=? AND c.issue_number=?
          AND c.status='done' AND c.result>0 AND a.topic_id=? AND a.status='done'""",
        (chat, authority, repo, number, topic)).fetchone()
    notice = connection.execute("""SELECT 1 FROM rules_notices
        WHERE topic_id=? AND kind='other' AND status='sent' AND notice_id>0""", (topic,)).fetchone()
    url = f'https://github.com/{repo}/issues/{number}'
    return bool(completed and notice and all(connection.execute("""SELECT 1 FROM messages m
        JOIN rules_sources s ON s.chat_id=m.chat_id AND s.message_id=m.message_id
        WHERE m.chat_id=? AND m.message_id=? AND s.topic_id=?
          AND m.decision='followup' AND m.issue_number=? AND m.issue_url=?""",
        (*key, topic, number, url)).fetchone() for key in keys))


def _unposted_upcoming_replay(connection, batch_id, ordinal, topic, keys, plan, *, fallback=False,
                              group_required=True):
    """Prove a materialized W2-C replay has made no external reservation."""
    from contextlib import nullcontext
    from types import SimpleNamespace
    from .recent_tickets import upcoming_replay_target
    from .rules_evaluation import _source_evidence_id
    from .store import _to_message

    if (ordinal!=0 or not keys or plan.get('upcoming_replay') is not True or plan.get('pending_topic')
            or plan.get('state')!='APPEND' or plan.get('authority')!='decide'):
        return False
    expected = set(map(tuple,keys))
    targets = plan.get('targets', ())
    if len(targets)!=1 or targets[0].get('basis')!='recent' or targets[0].get('state')!='open':
        return False
    target = targets[0]
    for name, phase in ((batch_id, 'HOLD'), (topic, 'NEW')):
        current = connection.execute("""SELECT status,phase,source_chat_id FROM rules_topics
            WHERE topic_id=? AND attempt_reserved=0""", (name,)).fetchone()
        sources = {tuple(source) for source in connection.execute(
            'SELECT chat_id,message_id FROM rules_sources WHERE topic_id=?',(name,))}
        if current is None and not group_required and name==topic and not sources:
            if not connection.execute('SELECT 1 FROM rules_topics WHERE topic_id=?',(topic,)).fetchone():
                continue
        statuses = ('OPEN', 'EXPIRED', 'CLOSED') if name==topic else ('OPEN',)
        if (current is None or current[0] not in statuses or tuple(current)[1:]!=(phase,target['chat_id'])
                or sources!=expected):
            return False
    if connection.execute('SELECT 1 FROM rules_notices WHERE topic_id IN (?,?) LIMIT 1',
                          (batch_id,topic)).fetchone():
        return False
    if connection.execute('SELECT count(*) FROM rules_batch_groups WHERE batch_id=?',(batch_id,)).fetchone()[0]!=1:
        return False

    saved_factory = connection.row_factory
    connection.row_factory = sqlite3.Row
    try:
        receipts = connection.execute("""SELECT * FROM rules_creation_deferred
            WHERE replay_key=?""", (batch_id,)).fetchall()
        if not receipts or {(row['chat_id'],row['message_id']) for row in receipts}!=expected:
            return False
        bundles = {(row['intent_id'],row['bundle_key'],row['proof']) for row in receipts}
        if len(bundles)!=1:
            return False
        intent, bundle, proof = next(iter(bundles))
        if not bundle or intent!=target.get('creation_intent_id') or not isinstance(proof,str):
            return False
        members = []
        origins = set()
        for receipt in receipts:
            chat, mid = receipt['chat_id'], receipt['message_id']
            binding = json.loads(receipt['binding'])
            if (receipt['state']!='done' or receipt['disposition']!='replay_append'
                    or binding.get('kind')!='upcoming' or binding.get('repo')!=target.get('repo')):
                return False
            origins.add((binding['batch_id'],binding['batch_ordinal']))
            source = connection.execute('SELECT * FROM messages WHERE chat_id=? AND message_id=?',(chat,mid)).fetchone()
            if (source is None or source['decision'] not in ('queued','classifying','pending_review')
                    or not RulesPendingStore._has_unassigned_creation_source(connection, chat, mid, source)
                    or connection.execute("""SELECT 1 FROM attachments WHERE chat_id IS NULL AND message_id=?
                        AND case_key IN (?,?) LIMIT 1""",(mid,topic,batch_id)).fetchone()):
                return False
            member = _to_message(source)
            if binding.get('source_digest')!=_source_evidence_id(member):
                return False
            members.append(member)
        if len(origins)!=1 or len(expected)!=len(keys):
            return False
        origin, index = next(iter(origins))
        original = connection.execute("""SELECT o.plan FROM rules_batch_groups o
            JOIN rules_batches ob ON ob.batch_id=o.batch_id JOIN rules_batches rb ON rb.batch_id=?
            WHERE o.batch_id=? AND o.ordinal=? AND o.status='DONE' AND ob.fingerprint=rb.fingerprint""",
            (batch_id,origin,index)).fetchone()
        if original is None or _upcoming_batch_keys(connection,origin,index,'DONE')!=expected:
            return False
        original_plan = json.loads(original['plan'])
        proof = json.loads(proof)
        if (original_plan.get('targets')!=[proof]
                or dict(original_plan, targets=[target], upcoming_replay=True)!=plan
                or proof.get('intent_id')!=intent or proof.get('chat_id')!=target.get('chat_id')
                or proof.get('repo')!=target.get('repo') or proof.get('plan_sha')!=target.get('creation_plan_sha')
                or (proof.get('chat_id'),proof.get('source_message_id')) in expected):
            return False
        if fallback:
            return True
        # This read-only view shares exactly the connection used by the startup gate.
        def get_source(chat_id, message_id):
            return connection.execute('SELECT * FROM messages WHERE chat_id=? AND message_id=?',
                                      (chat_id, message_id)).fetchone()

        reader = SimpleNamespace(connection=connection, _lock=nullcontext(), get=get_source)
        return upcoming_replay_target(reader, proof, members, target['repo'])==target
    finally:
        connection.row_factory = saved_factory


def _exclude_intent_groups(connection):
    return (""" AND NOT EXISTS (SELECT 1 FROM rules_creation_intents i
        WHERE i.batch_id=g.batch_id AND i.batch_ordinal=g.ordinal)"""
        if creation.table_exists(connection) else '')


def _creation_checkpoints(connection, *, include_terminal=False, allow_preview=True):
    """Prove safe local checkpoints, without inferring any external outcome."""
    if not creation.table_exists(connection):
        return set(), set()
    where = '' if include_terminal else f'WHERE state IN {creation.ACTIVE_STATES_SQL}'
    cursor = connection.cursor()
    cursor.row_factory = sqlite3.Row
    rows = cursor.execute(f"""SELECT intent_id,topic_id,batch_id,batch_ordinal,source_chat_id,anchor_message_id,repo,
        state,write_kind,case_key,group_key,issue_receipt,body_receipt,notice_receipt,
        CASE WHEN {creation.WRITE_KIND_CHECK} THEN 1 ELSE 0 END AS valid_kind,
        plan_sha,CASE WHEN length(CAST(plan AS BLOB))<={creation.MAX_RECORD_BYTES} THEN plan END AS plan
        FROM rules_creation_intents {where}""")
    checkpoints, pulled = set(), set()
    for row in rows:
        try:
            if row['state'] == 'ambiguous':
                raise RulesHalt('ambiguous creation intent; Owner inspection required')
            if (not row['valid_kind'] or not isinstance(row['plan'], str)
                    or hashlib.sha256(row['plan'].encode()).hexdigest() != row['plan_sha']):
                raise ValueError()
            plan = json.loads(row['plan'])
            preview = plan.get('preview') is True
            if preview and not allow_preview:
                raise RulesHalt('code-repro preview database requires rules dry-run mode')
            if preview and row['state'] not in ('parked', 'done'):
                raise ValueError()
            if row['state'] in creation.PENDING_STATES:
                phase = connection.execute('SELECT status,phase FROM rules_topics WHERE topic_id=?',
                                           (row['topic_id'],)).fetchone()
                if phase is None or tuple(phase) != ('OPEN','CREATE_CLAIMED'):
                    raise ValueError()
                if row['batch_id'] is not None:
                    status = connection.execute('SELECT status FROM rules_batch_groups WHERE batch_id=? AND ordinal=?',
                                                (row['batch_id'],row['batch_ordinal'])).fetchone()
                    if status is None or status[0] != ('REPRO' if row['state']=='parked' else 'RESERVED'):
                        raise ValueError()
            if preview and row['state'] == 'done':
                _creation_preview_proof(connection, row)
                claimed = set()
            else:
                claimed = _creation_effect_proof(connection, row)
            if row['state'] in ('parked','posting'):
                keys = plan.get('pulled_keys',[])
                if {tuple(key) for key in keys} != claimed:
                    raise ValueError()
            pulled.update(claimed)
            if row['batch_id'] is not None:
                checkpoints.add((row['batch_id'], row['batch_ordinal']))
        except (ValueError, KeyError, TypeError, AttributeError, sqlite3.Error):
            raise RulesHalt('unproven creation intent checkpoint; Owner inspection required') from None
    return checkpoints, pulled


def _creation_preview_proof(connection, intent):
    """Prove local completion without accepting it as an issue receipt."""
    receipt = json.loads(intent['body_receipt'])
    if (not isinstance(receipt, dict) or set(receipt) != {'preview', 'run_id', 'sha'}
            or receipt['preview'] is not True or not isinstance(receipt['sha'], str)
            or len(receipt['sha']) != 64 or any(ch not in '0123456789abcdef' for ch in receipt['sha'])
            or any(intent[field] is not None for field in ('issue_receipt', 'notice_receipt', 'case_key', 'group_key'))):
        raise ValueError('invalid local preview receipt')
    if connection.execute("""SELECT 1 FROM code_repro_jobs j JOIN code_repro_runs r
        ON r.job_id=j.job_id AND r.worker_epoch=j.worker_epoch
        WHERE j.intent_id=? AND j.kind='create' AND j.status='done' AND r.run_id=?
          AND r.issue_number IS NULL AND r.published_at IS NULL""",
        (intent['intent_id'], receipt['run_id'])).fetchone() is None:
        raise ValueError('preview job receipt missing')
    source = connection.execute("""SELECT decision,reason,github_called_at,issue_number,issue_url,case_key,group_key
        FROM messages WHERE chat_id=? AND message_id=?""",
        (intent['source_chat_id'], intent['anchor_message_id'])).fetchone()
    if (source is None or tuple(source) != ('dry_run_issue', 'rules_repro_preview', None, None, None, None, None)
            or connection.execute("""SELECT 1 FROM rules_notices
                WHERE topic_id=? AND kind IN ('other','escalation','error') LIMIT 1""",
                (intent['topic_id'],)).fetchone() is not None):
        raise ValueError('preview source has unresolved effect')


def _creation_effect_proof(connection, intent):
    state, kind = intent['state'], intent['write_kind']
    case, group = intent['case_key'], intent['group_key']
    topic = intent['topic_id']
    root = (intent['source_chat_id'], intent['anchor_message_id'])
    issue_proven = state in ('issue_proven','done')
    terminal = state in creation.TERMINAL_STATES
    live_plan = json.loads(intent['plan']).get('preview') is False
    issue = (None, None)
    if issue_proven:
        receipt = json.loads(intent['issue_receipt'])
        body = json.loads(intent['body_receipt'])
        number, url = receipt['number'], receipt['url']
        if (type(number) is not int or number <= 0 or not isinstance(url, str)
                or url.lower() != f"https://github.com/{intent['repo'].lower()}/issues/{number}"
                or not isinstance(body, dict) or not isinstance(body.get('sha'), str) or len(body['sha']) != 64):
            raise ValueError()
        if live_plan:
            from .github_issues import LABELS
            if (body.get('marker') != f'<!-- tg:{root[0]}:{root[1]} -->'
                    or any(ch not in '0123456789abcdef' for ch in body['sha'])
                    or not isinstance(body.get('labels'), list) or not body['labels']
                    or any(label not in LABELS for label in body['labels'])):
                raise ValueError()
            if state == 'issue_proven':
                managed = connection.execute("""SELECT context_state FROM followup_roots
                    WHERE chat_id=? AND source_message_id=? AND group_key=? AND case_key=? AND issue_number=?""",
                    (*root, group, case, number)).fetchall()
                if (len(managed) != 1
                        or json.loads(managed[0][0]).get('managed_snapshot', {}).get('body_sha') != body['sha']):
                    raise ValueError()
        issue = (number, url)
        source = connection.execute("""SELECT decision,github_called_at,issue_number,issue_url,case_key,group_key
            FROM messages WHERE chat_id=? AND message_id=?""", root).fetchone()
        if source is None or source[0] != 'issue' or source[1] is None or tuple(source[2:]) != (*issue,case,group):
            raise ValueError()
    elif intent['issue_receipt'] is not None or (live_plan and intent['body_receipt'] is not None):
        raise ValueError()
    if (case is None) != (group is None) or (state == 'parked' and case is not None):
        raise ValueError()
    if kind == 'create' and case is None:
        raise ValueError()
    if case is not None:
        for table, key, value, allowed in (
            ('cases','case_key',case,('analyzing',)), ('groups','group_key',group,('planned',)),
        ):
            row = connection.execute(f"""SELECT chat_id,status,github_called_at,issue_number,issue_url
                FROM {table} WHERE {key}=?""", (value,)).fetchone()
            if row is None or row[0] != root[0] or tuple(row[3:]) != issue:
                raise ValueError()
            if issue_proven:
                if row[2] is None:
                    raise ValueError()
            elif row[2] is not None or (state != 'escalated' and row[1] not in allowed):
                raise ValueError()
        actual = connection.execute('SELECT case_key FROM groups WHERE group_key=?', (group,)).fetchone()
        if actual[0] != case:
            raise ValueError()
        if connection.execute("""SELECT 1 FROM attachments a WHERE a.case_key=? AND (
            a.status NOT IN ('uploaded','prewrite_error') OR a.status IS NULL OR
            (a.status='uploaded' AND (length(a.asset_name)=0 OR NOT EXISTS (
                SELECT 1 FROM rules_creation_sources s WHERE s.intent_id=? AND s.message_id=a.message_id
                  AND s.role IN ('current','pulled','ops') AND (a.chat_id=s.chat_id OR a.chat_id IS NULL)))))
            LIMIT 1""", (case,intent['intent_id'])).fetchone():
            raise ValueError()
        if live_plan:
            from .attachments import creation_asset_url, creation_source_evidence_allowed
            assets = connection.execute("""SELECT a.chat_id,a.message_id,a.asset_name,m.has_image,m.has_document
                FROM attachments a LEFT JOIN rules_creation_sources s
                  ON s.intent_id=? AND s.chat_id=a.chat_id AND s.message_id=a.message_id
                 AND s.role IN ('current','pulled','ops')
                LEFT JOIN messages m ON m.chat_id=s.chat_id AND m.message_id=s.message_id
                WHERE a.case_key IN (?,?) AND a.status='uploaded'""", (intent['intent_id'], case, group))
            for chat_id, message_id, name, image, document in assets:
                media = [('image', image), ('document', document)]
                if (not creation_source_evidence_allowed(intent['repo']) or not any(
                        present and creation_asset_url(intent['repo'], intent['intent_id'], chat_id,
                                                       message_id, name, kind=media_kind)
                        for media_kind, present in media)):
                    raise ValueError()
    notice_kind = 'escalation' if kind == 'escalation' else 'other'
    writes = connection.execute("""SELECT kind,status,ops_chat_id,notice_id FROM rules_notices
        WHERE topic_id=? AND kind IN ('other','escalation','error')""", (topic,)).fetchall()
    if (not issue_proven and kind != 'escalation' and writes
            or len(writes) > 1 or any(row[0] != notice_kind or row[1] != 'sent'
                or type(row[3]) is not int or row[3] <= 0 for row in writes)):
        raise ValueError()
    if terminal or kind == 'escalation':
        if not writes:
            raise ValueError()
    if terminal or intent['notice_receipt'] is not None:
        note = json.loads(intent['notice_receipt'])
        if not writes or (note['ops_chat_id'],note['notice_id']) != tuple(writes[0][2:]):
            raise ValueError()
    if terminal:
        return set()

    owned = connection.execute("""SELECT s.chat_id,s.message_id,s.role,m.decision,m.reason,m.case_key,
        m.group_key,m.github_called_at,m.issue_number,m.issue_url
        FROM rules_creation_sources s LEFT JOIN messages m ON m.chat_id=s.chat_id AND m.message_id=s.message_id
        WHERE s.intent_id=? AND s.owned=1""", (intent['intent_id'],))
    assigned, pulled = set(), set()
    for chat,mid,role,decision,reason,ck,gk,called,number,url in owned:
        if not issue_proven and (called is not None or number is not None or url is not None):
            raise ValueError()
        if role == 'pulled' and not issue_proven:
            if (decision,reason,ck,gk) != ('chat',PARENT_PULL_CLAIM,None,None):
                raise ValueError()
            pulled.add((chat,mid))
        elif role in ('current','pulled'):
            if case is None:
                if (ck,gk) != (None,None) or decision not in ('pending_review','classifying'):
                    raise ValueError()
            else:
                expected = ('issue',) if issue_proven else ('in_case','pending_review')
                if (ck,gk) != (case,group) or decision not in expected:
                    raise ValueError()
                if issue_proven and (number,url) != issue:
                    raise ValueError()
                assigned.add((chat,mid))
        elif role != 'ops' or (ck,gk,called,number,url) != (None,None,None,None,None):
            raise ValueError()
    if case is not None:
        members = connection.execute('SELECT chat_id,message_id FROM messages WHERE case_key=? OR group_key=?',(case,group))
        if not assigned or {tuple(row) for row in members} != assigned:
            raise ValueError()
    return pulled


def _recoverable_batch_groups(connection, *, parent_claims=None, intent_checkpoints=None):
    """Classify only checkpoints whose completed work can be proved from ledgers."""
    if intent_checkpoints is None:
        intent_checkpoints, pulled = _creation_checkpoints(connection)
        if parent_claims is not None:
            parent_claims.update(pulled)
    rows=connection.execute("""SELECT batch_id,ordinal,plan,status FROM rules_batch_groups
        WHERE status IN ('RESERVED','AMBIGUOUS')""")
    recover=[]
    for batch_id,ordinal,raw,status in rows:
        if status == 'AMBIGUOUS': raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
        if (batch_id,ordinal) in intent_checkpoints:
            continue  # Only the intent owner can resume/finalize this checkpoint.
        try:
            plan=json.loads(raw); state=plan['state']; keys=plan['source_keys']
            if not keys or not all(isinstance(k,list) and len(k)==2 and all(type(x) is int for x in k) for k in keys): raise ValueError()
            topic=plan.get('pending_topic') or f'{keys[0][0]}:{min(k[1] for k in keys)}'
            if state == 'CHAT':
                current=connection.execute('SELECT status FROM rules_topics WHERE topic_id=?',(topic,)).fetchone()
                if current and current[0]=='CLOSED':
                    complete=all(connection.execute("""SELECT 1 FROM messages m JOIN rules_sources s
                        ON s.chat_id=m.chat_id AND s.message_id=m.message_id
                        WHERE m.chat_id=? AND m.message_id=? AND s.topic_id=? AND m.decision='chat' AND m.reason=?""",(*key,topic,plan['rule'])).fetchone() for key in keys)
                    if not complete: raise ValueError()
                    recover.append((batch_id,ordinal,'DONE')); continue
                if current and current[0]!='OPEN': raise ValueError()
                recover.append((batch_id,ordinal,'PLANNED')); continue
            if state == 'MEDIA_ONLY':
                recover.append((batch_id,ordinal,'PLANNED')); continue
            if state == 'RELATED':
                if not plan.get('targets') or len({p['number'] for p in plan['targets']})!=1: raise ValueError()
                if any(key[0]!=keys[0][0] for key in keys): raise ValueError()
                import sqlite3
                from .store import _to_message
                from .rules_evaluation import _source_evidence_id
                old_factory=connection.row_factory
                try:
                    connection.row_factory=sqlite3.Row
                    rows=[connection.execute('SELECT * FROM messages WHERE chat_id=? AND message_id=?',key).fetchone() for key in keys]
                    context=[connection.execute('SELECT * FROM messages WHERE chat_id=? AND message_id=?',(keys[0][0],int(mid))).fetchone()
                        for mid in plan.get('lifecycle_context',{})]
                finally:
                    connection.row_factory=old_factory
                if any(row is None for row in [*rows,*context]): raise ValueError()
                members=[_to_message(row) for row in rows]
                lifecycle=plan.get('lifecycle') or {}
                from .lifecycle import partition_source_roles
                history,_,unknown=partition_source_roles(lifecycle,{m.message_id:m.reply_to_id for m in members})
                if unknown: raise ValueError()
                recurrence=sorted([m for m in members if m.message_id not in history],key=lambda m:(m.received_at,m.message_id))
                if not recurrence: raise ValueError()
                anchor=recurrence[0]; authority=[keys[0][0],plan['targets'][0]['reply_message_id']]
                notice_key=[anchor.chat_id,anchor.message_id]
                episode=connection.execute('SELECT status,issue_number,issue_url,notice_body,repo,parent_number FROM rules_related_episodes WHERE chat_id=? AND source_id=? AND answer_id=?',
                    (*notice_key,anchor.message_id)).fetchone()
                answer=connection.execute('SELECT status,choice,answer_id FROM rules_lifecycle_answers WHERE chat_id=? AND source_id=?',authority).fetchone()
                notice=connection.execute("SELECT kind,status,notice_id,ops_chat_id FROM rules_notices WHERE topic_id=? AND kind='other'",(topic,)).fetchone()
                question_notice=connection.execute('SELECT 1 FROM rules_lifecycle_questions WHERE chat_id=? AND source_id=?',authority).fetchone()
                if episode is None and answer is None and notice is None and question_notice is None:
                    recover.append((batch_id,ordinal,'PLANNED')); continue
                if episode is not None:
                    expected_hash=hashlib.sha256(json.dumps(plan,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf8')).hexdigest()
                    receipt=connection.execute('SELECT plan_hash,recurrence_keys,source_keys FROM rules_related_receipts WHERE chat_id=? AND repo=? COLLATE NOCASE AND parent_number=?',
                        (anchor.chat_id,episode[4],episode[5])).fetchone()
                    if (not receipt or receipt[0]!=expected_hash
                            or json.loads(receipt[1])!=[[m.chat_id,m.message_id] for m in recurrence]
                            or json.loads(receipt[2])!=keys
                            or plan.get('lifecycle_sources')!={str(m.message_id):_source_evidence_id(m) for m in members}
                            or plan.get('lifecycle_context')!={str(row['message_id']):_source_evidence_id(_to_message(row)) for row in context}): raise ValueError()
                    for row in rows:
                        historical=row['message_id'] in history
                        target_number=episode[5] if historical else episode[1]
                        target_url=f'https://github.com/{episode[4]}/issues/{target_number}'
                        expected_decision='issue' if row['message_id']==anchor.message_id else 'followup'
                        if (row['decision']!=expected_decision or row['issue_number']!=target_number or row['issue_url']!=target_url
                                or row['reason']!='lifecycle_related_episode' or not historical and not row['github_called_at']): raise ValueError()
                    current=connection.execute('SELECT status FROM rules_topics WHERE topic_id=?',(topic,)).fetchone()
                    from .rules_ops import _ops_notice_identity
                    if (episode[0]=='done' and episode[5]==plan['targets'][0]['number']
                            and episode[2]==f'https://github.com/{episode[4]}/issues/{episode[1]}'
                            and answer and tuple(answer)==('done','recurrence',anchor.message_id)
                            and current and current[0]=='CLOSED' and notice and notice[0]=='other'
                            and notice[1]=='sent' and _ops_notice_identity(connection,notice[3],notice[2])):
                        recover.append((batch_id,ordinal,'DONE')); continue
                    raise ValueError()
                if answer is not None: raise ValueError()
            if state in ('LIFECYCLE_QUESTION','RELATED'):
                if not plan.get('targets') or len({p['number'] for p in plan['targets']})!=1: raise ValueError()
                target=plan['targets'][0]
                question_key=[target['chat_id'],target['reply_message_id']]
                if question_key not in keys: raise ValueError()
                batch=connection.execute('SELECT fingerprint FROM rules_batches WHERE batch_id=?',(batch_id,)).fetchone()
                q=connection.execute('SELECT parent_number,repo,plan_id,question,fingerprint,evidence_answer,recurrence_answer,batch_id,ordinal FROM rules_lifecycle_questions WHERE chat_id=? AND source_id=?',question_key).fetchone()
                notices=connection.execute("SELECT kind,status,notice_id,ops_chat_id FROM rules_notices WHERE topic_id=? AND kind='question'",(topic,)).fetchall()
                notice=notices[0] if len(notices)==1 else None
                if q is None and notice is None:
                    recover.append((batch_id,ordinal,'PLANNED')); continue
                current=connection.execute('SELECT status FROM rules_topics WHERE topic_id=?',(topic,)).fetchone()
                source=connection.execute("SELECT 1 FROM messages WHERE chat_id=? AND message_id=? AND decision='pending_review' AND reason='lifecycle_question_sent'",question_key).fetchone()
                import sqlite3
                old_factory=connection.row_factory
                try:
                    connection.row_factory=sqlite3.Row
                    evidence_row=connection.execute('SELECT * FROM messages WHERE chat_id=? AND message_id=?',question_key).fetchone()
                finally:
                    connection.row_factory=old_factory
                from .store import _to_message
                from .rules_evaluation import _source_evidence_id
                evidence_ok=bool(evidence_row and (plan.get('lifecycle_sources') or {}).get(str(question_key[1]),plan.get('lifecycle_source_evidence'))==_source_evidence_id(_to_message(evidence_row)))
                parent=target['reply_to_id']; root_id=target.get('target_source_id',parent)
                if parent>=target['reply_message_id']: raise ValueError()
                if root_id!=parent and not (root_id<parent<target['reply_message_id']): raise ValueError()
                if root_id!=parent and not connection.execute('''SELECT 1 FROM group_notices n JOIN rules_related_episodes e
                    ON e.chat_id=n.chat_id AND e.answer_id=n.message_id WHERE n.chat_id=? AND n.notice_message_id=?
                    AND n.message_id=? AND n.kind='LIFECYCLE_EPISODE' AND n.status='sent' AND e.status='done' ''',(target['chat_id'],parent,root_id)).fetchone(): raise ValueError()
                if root_id!=parent and connection.execute("SELECT count(*) FROM group_notices WHERE chat_id=? AND notice_message_id=? AND status='sent'",(target['chat_id'],parent)).fetchone()[0]!=1: raise ValueError()
                if root_id!=parent and connection.execute('SELECT 1 FROM messages WHERE chat_id=? AND message_id=?',(target['chat_id'],parent)).fetchone(): raise ValueError()
                root=connection.execute("SELECT issue_number,issue_url FROM messages WHERE chat_id=? AND message_id=? AND decision IN ('issue','followup')",(target['chat_id'],root_id)).fetchone()
                root_ok=bool(root and q and root[0]==target.get('recurrence_origin_number',q[0])
                    and root[1]==f'https://github.com/{q[1]}/issues/{root[0]}')
                if root_ok and target.get('recurrence_origin_number'):
                    from .rules_lifecycle import _stored_recurrence_lineage
                    chain=_stored_recurrence_lineage(connection,target['chat_id'],q[1],root[0])
                    root_ok=any(edge=={'number':q[0],'source_id':target.get('recurrence_parent_source_id')} for edge in chain)
                from .rules_ops import _ops_notice_identity
                if (q and notice and batch and current and current[0]=='OPEN' and source and evidence_ok and
                        q[0]==target['number'] and q[3]==plan.get('lifecycle_question') and q[4]==batch[0] and
                        q[5]==plan.get('lifecycle_evidence_answer') and q[6]==plan.get('lifecycle_recurrence_answer') and
                        q[7]==batch_id and q[8]==ordinal and
                        root_ok and
                        q[2]==readonly_plan_id(batch_id,ordinal,batch[0],plan) and
                        notice[0]=='question' and notice[1]=='sent' and _ops_notice_identity(connection,notice[3],notice[2])):
                    recover.append((batch_id,ordinal,'DONE')); continue
                raise ValueError()
            if state in ('ANALYZE','STATUS'):
                if len(keys)!=1 and (state=='STATUS' or not plan.get('analysis_review')): raise ValueError()
                reason='semantic_analyze' if state=='ANALYZE' else 'semantic_status'
                finished=all(connection.execute("SELECT 1 FROM messages WHERE chat_id=? AND message_id=? AND decision='chat' AND reason=?",(*key,reason)).fetchone() for key in keys)
                notices=connection.execute("SELECT status,notice_id,kind,ops_chat_id FROM rules_notices WHERE topic_id=? AND kind IN ('other','question')",(topic,)).fetchall()
                notice=notices[0] if len(notices)==1 else None
                proof=connection.execute("SELECT kind,plan_id,body_hash,body FROM rules_readonly_notices WHERE chat_id=? AND message_id=?",keys[0]).fetchone()
                batch=connection.execute('SELECT fingerprint FROM rules_batches WHERE batch_id=?',(batch_id,)).fetchone()
                expected=readonly_plan_id(batch_id,ordinal,batch[0],plan) if batch else None
                content_ok=bool(proof and isinstance(proof[3],str) and hashlib.sha256(proof[3].encode('utf-8')).hexdigest()==proof[2])
                if content_ok and state=='ANALYZE':
                    from .analysis_task import render, render_excerpts, explicit_task
                    source=connection.execute('SELECT text,is_forward FROM messages WHERE chat_id=? AND message_id=?',keys[0]).fetchone()
                    content_ok=bool(source and proof[3]==(render(plan['task']) if plan.get('analysis_review') or explicit_task(plan['task'],source[0],source[1]) else render_excerpts(plan['task'])))
                from .rules_analysis import has_binding
                if state=='ANALYZE' and not plan.get('analysis_review') and has_binding(connection,keys): raise ValueError()
                if plan.get('analysis_review'):
                    from .rules_analysis import load
                    receipt=load(connection,plan,batch[0])
                    from .rules_analysis import source_bindings_valid,member_states_valid
                    content_ok=content_ok and receipt is not None and source_bindings_valid(connection,receipt) and member_states_valid(connection,plan,topic)
                    finished=content_ok
                from .rules_ops import _ops_notice_identity
                if finished and notice and proof and proof[0]==state and proof[1]==expected and content_ok and notice[0]=='sent' and _ops_notice_identity(connection,notice[3],notice[1]):
                    current=connection.execute('SELECT status FROM rules_topics WHERE topic_id=?',(topic,)).fetchone()
                    if not current or current[0] not in ('OPEN','CLOSED'): raise ValueError()
                    recover.append((batch_id,ordinal,'DONE')); continue
                # No reservation proves no notice was sent by this path.
                if not notices and proof is None:
                    recover.append((batch_id,ordinal,'PLANNED')); continue
                raise ValueError()
            if state == 'READY':
                if _parent_pull_before_post(connection, plan):
                    if parent_claims is not None:
                        parent_claims.update(map(tuple, plan['pulled_keys']))
                    recover.append((batch_id,ordinal,'PLANNED'))
                    continue
                root=connection.execute('SELECT chat_id,message_id FROM rules_sources WHERE topic_id=? AND ref=1',(topic,)).fetchone()
                if not root: raise ValueError()
                issue=connection.execute("SELECT 1 FROM messages WHERE chat_id=? AND message_id=? AND decision='issue' AND github_called_at IS NOT NULL AND issue_number>0 AND issue_url IS NOT NULL",root).fetchone()
                notice=connection.execute("SELECT 1 FROM rules_notices WHERE topic_id=? AND kind='other' AND status='sent' AND notice_id>0",(topic,)).fetchone()
                if issue and notice:
                    recover.append((batch_id,ordinal,'DONE')); continue
            if state in ('APPEND','APPEND_CLOSED'):
                targets=plan['targets']
                if not isinstance(targets,list) or not targets: raise ValueError()
                target=targets[0]
                number=target['number']
                if type(number) is not int or number<=0: raise ValueError()
                if target.get('basis') == 'recent':
                    if (state == 'APPEND' and len(targets) == 1 and plan.get('authority') == 'decide'
                            and _recent_append_completed(connection, topic, keys, target)):
                        recover.append((batch_id,ordinal,'DONE')); continue
                    if (state == 'APPEND' and len(targets) == 1 and plan.get('authority') == 'decide'
                            and _unposted_upcoming_replay(connection,batch_id,ordinal,topic,keys,plan)):
                        recover.append((batch_id,ordinal,'PLANNED')); continue
                    raise ValueError()
                comment=connection.execute("SELECT repo FROM rules_comments WHERE chat_id=? AND message_id=? AND issue_number=? AND status='done' AND result>0",(target['chat_id'],target['reply_message_id'],number)).fetchone()
                if not comment: raise ValueError()
                repo=comment[0]
                for proof in targets:
                    chat=proof['chat_id']; reply=proof['reply_message_id']; parent=proof['reply_to_id']
                    if parent>=reply: raise ValueError()
                    expected_state='closed' if state=='APPEND_CLOSED' else 'open'
                    if proof['number']!=number or proof['state']!=expected_state or [chat,reply] not in keys: raise ValueError()
                    source=connection.execute('SELECT reply_to_id FROM messages WHERE chat_id=? AND message_id=?',(chat,reply)).fetchone()
                    root_id=proof.get('target_source_id',parent)
                    if root_id!=parent and not (root_id<parent<reply): raise ValueError()
                    if root_id!=parent and not connection.execute('''SELECT 1 FROM group_notices n JOIN rules_related_episodes e
                        ON e.chat_id=n.chat_id AND e.answer_id=n.message_id WHERE n.chat_id=? AND n.notice_message_id=?
                        AND n.message_id=? AND n.kind='LIFECYCLE_EPISODE' AND n.status='sent' AND e.status='done' ''',(chat,parent,root_id)).fetchone(): raise ValueError()
                    if root_id!=parent and connection.execute("SELECT count(*) FROM group_notices WHERE chat_id=? AND notice_message_id=? AND status='sent'",(chat,parent)).fetchone()[0]!=1: raise ValueError()
                    if root_id!=parent and connection.execute('SELECT 1 FROM messages WHERE chat_id=? AND message_id=?',(chat,parent)).fetchone(): raise ValueError()
                    root=connection.execute("SELECT issue_number,issue_url FROM messages WHERE chat_id=? AND message_id=? AND decision IN ('issue','followup')",(chat,root_id)).fetchone()
                    if not source or source[0]!=parent or not root or root[0]!=number or root[1]!=f'https://github.com/{repo}/issues/{number}': raise ValueError()
                notice=connection.execute("SELECT 1 FROM rules_notices WHERE topic_id=? AND kind='other' AND status='sent' AND notice_id>0",(topic,)).fetchone()
                if comment and notice:
                    recover.append((batch_id,ordinal,'DONE')); continue
        except (ValueError,KeyError,TypeError,json.JSONDecodeError):
            pass
        raise RulesHalt('batch checkpoint requires Owner inspection')
    return recover


def _source_followup_blocker(connection, tables, *, before_recovery=False):
    """Read only: reject unusable committed links, not clean PLANNED recovery.

    A connection has no running RulesSnapshot; fingerprint comparison remains
    in the worker/sweep. No other batch family is interpreted here.
    """
    if 'rules_batch_groups' not in tables: return None
    rows=connection.execute("""SELECT batch_id,ordinal,CASE WHEN length(CAST(plan AS BLOB))<=262144 THEN plan ELSE NULL END
        FROM rules_batch_groups WHERE batch_id LIKE 'source-followup:%' AND status='PLANNED' LIMIT 1001""").fetchall()
    if not rows: return None
    if len(rows)>1000: return 'source-followup validation incomplete; Owner inspection required'
    used=0
    for batch,ordinal,raw in rows:
        def blocked(reason): return f'source-followup checkpoint {batch}: {reason}; Owner inspection required'
        try:
            if not {'rules_batches','rules_topics','rules_sources','rules_inflight_topics','messages'}<=tables:
                return blocked('required ledger missing')
            if not isinstance(raw,str): return blocked('plan cannot be inspected within validation budget')
            used+=len(raw.encode('utf8'))
            if used>8*1024*1024: return blocked('validation incomplete')
            plan=json.loads(raw)
            required={'topic','state','intent','intent_rule','rule','present','questions','asked_fields','sources'}
            if not isinstance(plan,dict) or not required<=plan.keys(): return blocked('invalid replay plan')
            topic=plan['topic']; sources=plan['sources']
            if (ordinal!=0 or not isinstance(topic,str) or not topic or plan['state'] not in ('READY','NEED_INFO','CHAT','MEDIA_ONLY')
                    or not isinstance(sources,list) or not sources
                    or any(not isinstance(s,list) or len(s)!=3 or any(type(v) is not int for v in s) or s[0]<=0 or s[2]<=0 for s in sources)
                    or len({s[0] for s in sources})!=len(sources) or len({tuple(s[1:]) for s in sources})!=len(sources)
                    or batch!=f'source-followup:{sources[-1][1]}:{sources[-1][2]}'):
                return blocked('invalid replay identity or state')
            if (any(not isinstance(plan[k],str) for k in ('intent','intent_rule','rule'))
                    or not isinstance(plan['present'],dict)
                    or any(not isinstance(v,dict) or not isinstance(v.get('value'),str) or not isinstance(v.get('source_ids'),list)
                           or any(type(i) is not int or i not in {s[0] for s in sources} for i in v['source_ids']) for v in plan['present'].values())
                    or any(not isinstance(plan[k],list) or any(not isinstance(v,str) for v in plan[k]) for k in ('questions','asked_fields'))):
                return blocked('invalid replay facts')
            if not connection.execute('SELECT 1 FROM rules_batches WHERE batch_id=?',(batch,)).fetchone(): return blocked('header missing')
            if not connection.execute('SELECT 1 FROM rules_topics WHERE topic_id=?',(topic,)).fetchone(): return blocked('topic missing')
            current=[list(r) for r in connection.execute('SELECT ref,chat_id,message_id FROM rules_sources WHERE topic_id=? ORDER BY ref',(topic,))]
            if current!=sources: return blocked('sources changed')
            if 'rules_creation_intents' in tables:
                owner = creation.active_intent_for_topic(connection,topic)
                if owner is not None and all(
                    (bound := creation.owned_source(connection,chat,mid)) is not None and bound['intent_id']==owner['intent_id']
                    for _,chat,mid in sources):
                    continue
            members=[]
            for _,chat,mid in sources:
                row=connection.execute('''SELECT chat_id,message_id,decision,attempts,github_called_at,case_key,issue_number,issue_url
                    FROM messages WHERE chat_id=? AND message_id=?''',(chat,mid)).fetchone()
                if row is None: return blocked('source message missing')
                member=dict(zip(('chat','mid','decision','attempts','github','case','issue','url'),row))
                if member['decision']=='error': return blocked(f'member {chat}:{mid} is quarantined')
                if (type(member['attempts']) is not int or member['attempts']<0
                        or member['attempts']>=2 and (member['decision']=='queued' or before_recovery and member['decision']=='classifying')):
                    return blocked(f'member {chat}:{mid} cannot be recovered within the attempt limit')
                members.append(member)
            claim=connection.execute('SELECT batch_id FROM rules_inflight_topics WHERE topic_id=?',(topic,)).fetchone()
            if claim and claim[0]!='single:'+topic: return blocked('effect claimed by another operation')
            root=members[0]
            if plan['state']=='READY' and not (root['decision']=='issue' and root['issue'] is not None):
                local=[m for m in members if m['chat']==root['chat']]
                keys={(m['chat'],m['mid']) for m in local}
                cases={m['case'] for m in local if m['case'] is not None}
                for case in cases:
                    bound=connection.execute('SELECT chat_id,message_id,github_called_at FROM messages WHERE case_key=?',(case,)).fetchall()
                    if {tuple(r)[:2] for r in bound}!=keys or any(r[2] is not None for r in bound):
                        return blocked('case has unresolved reservation or different members')
                    if 'groups' not in tables or connection.execute('SELECT 1 FROM groups WHERE case_key=? AND github_called_at IS NOT NULL',(case,)).fetchone():
                        return blocked('group has unresolved reservation')
                for m in local:
                    if m['case'] is None and (m['github'] is not None or m['decision'] not in ('queued','classifying','pending_review')):
                        return blocked(f"member {m['chat']}:{m['mid']} is no longer available for READY")
        except (ValueError,TypeError,KeyError,sqlite3.Error):
            return blocked('cannot inspect replay plan safely')
    return None


def check_before_recovery(db_path, *, rules_mode=True, allow_preview=False):
    """Inspect existing side-effect ledgers read-only before Store can recover anything."""
    import sqlite3
    from pathlib import Path
    if str(db_path) == ':memory:': return
    path=Path(db_path)
    if not path.exists(): return
    connection=None
    try:
        connection=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
        if not rules_mode:
            from .editor_publish import audit_connection
            audit_connection(connection)
        if rules_mode:
            check_connection_before_recovery(connection, allow_preview=allow_preview)
        elif creation.count_active_intents(connection):
            raise RulesHalt('active code-repro creation intents require rules mode; '
                            'Owner: keep rules mode on until the intents are drained or reconciled')
        elif creation.table_exists(connection) and any(
            json.loads(plan).get('preview') is True for (plan,) in connection.execute(
                """SELECT plan FROM rules_creation_intents WHERE plan LIKE '%"preview":true%'""")
        ):
            raise RulesHalt('code-repro preview database requires rules dry-run mode')
    except sqlite3.Error:
        raise RulesHalt('cannot inspect operation ledger safely; Owner inspection required') from None
    finally:
        if connection is not None: connection.close()


def check_connection_before_recovery(connection,*,binding_limit=None,allow_preview=False):
    """Pure local gate; reports may retain their historical binding validation budget."""
    tables={row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "editor_jobs" in tables or "editor_routes" in tables:
        from .editor_publish import audit_connection
        audit_connection(connection)
    if local_binding_blockers(connection,tables,limit=binding_limit):raise RulesHalt('invalid local ownership or receipt binding; Owner inspection required')
    from .legacy_preflight import REGISTRY,_category
    for table,spec in REGISTRY.items():
        if table not in tables:continue
        assessment=_category(connection,table,spec,None)
        if assessment['schema']!='SUPPORTED' or not assessment['validation_complete']:
            raise RulesHalt('unknown schema, identifier, state or record; Owner inspection required')
    intent_checkpoints, parent_claims = _creation_checkpoints(connection, include_terminal=True,
                                                              allow_preview=allow_preview)
    if 'rules_creation_deferred' in tables:
        _check_deferred_receipts(connection,tables)
    if 'messages' in tables and connection.execute('SELECT 1 FROM messages WHERE reason=? LIMIT 1',
                                                    (PARENT_PULL_AMBIGUOUS,)).fetchone():
        raise RulesHalt('unresolved ambiguous operation (parent pull); Owner inspection required. '
                        'See listener/README.md#owner-runbook-for-ambiguous-parent-pulls')
    followup_blocker=_source_followup_blocker(connection,tables,before_recovery=True)
    if followup_blocker: raise RulesHalt(followup_blocker)
    for table in ('messages','cases','groups'):
        if table in tables and not {'github_called_at','issue_number','issue_url'} <= {r[1] for r in connection.execute('PRAGMA table_info('+table+')')}:
            raise RulesHalt('reservation schema unknown; Owner inspection required')
        if table in tables and connection.execute('SELECT 1 FROM '+table+" WHERE github_called_at IS NOT NULL AND (typeof(issue_number)!='integer' OR issue_number<=0 OR typeof(issue_url)!='text' OR issue_url='') LIMIT 1").fetchone():
            raise RulesHalt('unconfirmed issue metadata; Owner inspection required')
    checks=(('rules_comments',"SELECT 1 FROM rules_comments WHERE status IN ('reserved','ambiguous') LIMIT 1"),
            ('rules_append_completions',"SELECT 1 FROM rules_append_completions WHERE status!='done' OR status IS NULL LIMIT 1"),
            ('rules_notices',"SELECT 1 FROM rules_notices WHERE status IN ('reserved','ambiguous') LIMIT 1"),
            ('rules_lifecycle_answers',"SELECT 1 FROM rules_lifecycle_answers WHERE status IN ('reserved','ambiguous') LIMIT 1"),
            ('rules_related_episodes',"SELECT 1 FROM rules_related_episodes WHERE status != 'done' OR status IS NULL LIMIT 1"),
            ('rules_batch_groups',"SELECT 1 FROM rules_batch_groups WHERE status='AMBIGUOUS' LIMIT 1"))
    for table,query in checks:
        if table in tables and connection.execute(query).fetchone():
            raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
    if _unmarked_open_comment(connection,tables):
        raise RulesHalt('unmarked open comment requires Owner inspection')
    # Legacy work is not represented by rules_topics. Do not let Store's
    # startup recovery rewrite it or feed it to a different decision path.
    # This is a barrier, not a migration or permission to replay it.
    legacy_checks = (
        ('followup_jobs', "SELECT 1 FROM followup_jobs WHERE status NOT IN ('done','blocked') OR status IS NULL LIMIT 1"),
        ('followup_operations', "SELECT 1 FROM followup_operations WHERE status != 'done' OR status IS NULL LIMIT 1"),
        ('followup_analysis_retries', "SELECT 1 FROM followup_analysis_retries WHERE edit_status != 'done' OR edit_status IS NULL LIMIT 1"),
        ('autonomous_confirmations', "SELECT 1 FROM autonomous_confirmations WHERE status != 'sent' OR status IS NULL LIMIT 1"),
        ('group_notices', "SELECT 1 FROM group_notices WHERE status != 'sent' OR status IS NULL LIMIT 1"),
        ('attachments', "SELECT 1 FROM attachments WHERE status NOT IN ('uploaded','prewrite_error') OR status IS NULL LIMIT 1"),
    )
    for table, query in legacy_checks:
        if table in tables and connection.execute(query).fetchone():
            raise RulesHalt('unsupported legacy pending or uncertain operation; Owner inspection required')
    if 'autonomous_plans' in tables:
        # Legacy numbered offers remain replyable indefinitely. Until the
        # rules route supports their selection ledger, never silently
        # switch them to a classifier that cannot honor those replies.
        rows=connection.execute('SELECT CASE WHEN length(CAST(plan AS BLOB))<=262144 THEN plan ELSE NULL END FROM autonomous_plans LIMIT 1001')
        used=0
        for index,(raw,) in enumerate(rows):
            used+=len(raw.encode('utf8')) if isinstance(raw,str) else 0
            if index>=1000 or used>8*1024*1024:raise RulesHalt('legacy plan validation truncated; Owner inspection required')
            try:
                plan=json.loads(raw)
                if not isinstance(plan,dict): raise ValueError()
                if plan.get('action')=='ANALYZE' and 'task' not in plan and plan.get('options'):
                    raise RulesHalt('legacy analysis offer needs reconciliation before rules mode')
            except (TypeError,ValueError):
                raise RulesHalt('cannot inspect legacy plan safely; Owner inspection required') from None
    if 'messages' in tables:
        columns={row[1] for row in connection.execute('PRAGMA table_info(messages)')}
        bound = "AND NOT (" + _bound_to_open_topic(tables, case_member=False) + ")"
        if 'rules_creation_deferred' in tables:
            bound += """ AND NOT EXISTS (SELECT 1 FROM rules_creation_deferred d
                WHERE d.chat_id=m.chat_id AND d.message_id=m.message_id AND d.state IN ('waiting','released'))"""
        if 'rules_deferred_ops' in tables:
            bound += " AND NOT EXISTS (SELECT 1 FROM rules_deferred_ops d JOIN rules_topics t ON t.topic_id=d.topic_id WHERE d.chat_id=m.chat_id AND d.message_id=m.message_id AND t.status='OPEN')"
        if 'rules_sources' in tables:
            # Live 2026-11-12: expiry is terminal per states.md but leaves NEED_INFO
            # sources pending_review, including their completed CLOSED batch binding.
            # No notice is required for expiry. Binding and uncertain-effect checks
            # above still apply, and another ESCALATED binding must retain its sent
            # escalation proof. Only no-GitHub/no-issue pending_review is settled.
            unnotified = ("NOT EXISTS (SELECT 1 FROM rules_notices n WHERE n.topic_id=t.topic_id AND n.kind='escalation'"
                          " AND n.status='sent' AND n.notice_id>0)" if 'rules_notices' in tables else '1')
            bound += (" AND NOT (m.decision='pending_review' AND m.github_called_at IS NULL AND m.issue_number IS NULL"
                      " AND m.issue_url IS NULL AND EXISTS (SELECT 1 FROM rules_sources s JOIN rules_topics t ON t.topic_id=s.topic_id"
                      " WHERE s.chat_id=m.chat_id AND s.message_id=m.message_id AND t.status='EXPIRED')"
                      " AND NOT EXISTS (SELECT 1 FROM rules_sources s JOIN rules_topics t ON t.topic_id=s.topic_id"
                      " WHERE s.chat_id=m.chat_id AND s.message_id=m.message_id AND t.status='ESCALATED' AND " + unnotified + "))")
        if {'rules_sources','rules_notices'} <= tables:
            # Live 2026-11-05: an escalated HOLD (terminal per states.md) left its no-ticket
            # `pending_review` source here and halted every later restart. Settled only when the
            # Owner was provably notified (a sent escalation notice), with no GitHub call and no
            # issue. An escalation without a sent notice (e.g. lifecycle HOLD) still halts.
            bound += (" AND NOT (m.decision='pending_review' AND m.github_called_at IS NULL AND m.issue_number IS NULL"
                      " AND m.issue_url IS NULL AND EXISTS (SELECT 1 FROM rules_sources s JOIN rules_topics t ON t.topic_id=s.topic_id"
                      " WHERE s.chat_id=m.chat_id AND s.message_id=m.message_id AND t.status='ESCALATED'"
                      " AND EXISTS (SELECT 1 FROM rules_notices n WHERE n.topic_id=t.topic_id AND n.kind='escalation'"
                      " AND n.status='sent' AND n.notice_id>0)))")
        if ({'rules_topics', 'rules_sources', 'collection_batches', 'collection_batch_messages'} <= tables
                and {'decision', 'attempts', 'github_called_at', 'issue_number', 'issue_url',
                     'case_key', 'group_key', 'processed_at', 'reason', 'error'} <= columns):
            # Live 2026-12-29: stopping the service during ChatCollector's pacing window
            # (or before intake claims the batch) marks `collection_batches` interrupted and
            # leaves untouched live messages as `queued` (`attempts=0`, no topic/case/GitHub
            # /classification/attachment state). Startup re-enqueues `store.queued_messages()`.
            # Require an established rules-mode DB (`EXISTS (SELECT 1 FROM rules_topics)`) and
            # an unfinished/interrupted batch record so legacy preflight DBs still halt.
            untouched = ""
            for table in ('rules_sources', 'rules_creation_sources', 'rules_creation_deferred',
                          'rules_deferred_ops', 'rules_ops_replies', 'classification_run_sources',
                          'followup_job_sources', 'followup_episode_sources'):
                if table in tables:
                    untouched += (f" AND NOT EXISTS (SELECT 1 FROM {table} x"
                                  " WHERE x.chat_id=m.chat_id AND x.message_id=m.message_id)")
            if 'attachments' in tables and {'chat_id', 'message_id'} <= {r[1] for r in connection.execute('PRAGMA table_info(attachments)')}:
                untouched += (" AND NOT EXISTS (SELECT 1 FROM attachments a"
                              " WHERE a.chat_id=m.chat_id AND a.message_id=m.message_id)")
            bound += (" AND NOT (m.decision='queued' AND m.attempts=0 AND m.github_called_at IS NULL"
                      " AND m.issue_number IS NULL AND m.issue_url IS NULL AND m.case_key IS NULL"
                      " AND m.group_key IS NULL AND m.processed_at IS NULL AND m.reason IS NULL"
                      " AND m.error IS NULL AND EXISTS (SELECT 1 FROM rules_topics)"
                      + untouched +
                      " AND EXISTS (SELECT 1 FROM collection_batch_messages bm"
                      " JOIN collection_batches b ON b.batch_id=bm.batch_id"
                      " WHERE b.chat_id=m.chat_id AND bm.message_id=m.message_id"
                      " AND b.status IN ('collecting','queued','processing','interrupted'))"
                      " AND NOT EXISTS (SELECT 1 FROM collection_batch_messages bm"
                      " JOIN collection_batches b ON b.batch_id=bm.batch_id"
                      " WHERE b.chat_id=m.chat_id AND bm.message_id=m.message_id"
                      " AND b.status='finished'))")
        unowned=connection.execute("SELECT m.chat_id,m.message_id FROM messages m WHERE m.decision IN ('queued','classifying','in_case','pending','pending_review') " + bound + " LIMIT 1001").fetchall()
        if unowned:
            settled=_proven_closed_chat_sources(connection)
            if len(unowned)>1000 or any(tuple(row) not in settled for row in unowned):
                raise RulesHalt('unsupported legacy pending messages; Owner inspection required')
        # Older stores may have errors from before POST reservations existed.
        # Their outcome cannot be inferred from a missing reservation column.
        uncertain = ("m.github_called_at IS NOT NULL AND m.decision IN ('pending','error','queued','classifying','in_case','pending_review')"
                     if 'github_called_at' in columns else "m.decision='error'")
        if connection.execute('SELECT 1 FROM messages m WHERE ' + uncertain + ' LIMIT 1').fetchone():
            raise RulesHalt('unresolved legacy POST outcome; Owner inspection required')
    if 'cases' in tables:
        owner = _bound_to_open_topic(tables, case_member=True)
        bound = (f"""AND (NOT EXISTS (SELECT 1 FROM messages m WHERE m.case_key=c.case_key)
            OR EXISTS (SELECT 1 FROM messages m WHERE m.case_key=c.case_key AND NOT ({owner})))"""
            if {'messages','rules_sources'} <= tables else '')
        if connection.execute("SELECT 1 FROM cases c WHERE c.status IN ('open','analyzing') " + bound + " LIMIT 1").fetchone():
            raise RulesHalt('unsupported legacy pending case; Owner inspection required')
    for table in ('cases','groups'):
        if table not in tables: continue
        columns={row[1] for row in connection.execute('PRAGMA table_info('+table+')')}
        if 'github_called_at' not in columns:
            condition="status='error'"
        elif 'issue_number' not in columns:
            condition='github_called_at IS NOT NULL'
        else:
            condition='github_called_at IS NOT NULL AND (issue_number IS NULL OR issue_number<=0)'
        if connection.execute('SELECT 1 FROM '+table+' WHERE '+condition+' LIMIT 1').fetchone():
            raise RulesHalt('unresolved legacy issue reservation; Owner inspection required')
    if {'rules_sources','attachments'} <= tables:
        columns={row[1] for row in connection.execute('PRAGMA table_info(attachments)')}
        join=("(a.chat_id=s.chat_id AND a.message_id=s.message_id) OR (a.chat_id IS NULL AND a.case_key=s.topic_id AND a.message_id=s.message_id)"
              if 'chat_id' in columns else "a.case_key=s.topic_id AND a.message_id=s.message_id")
        if connection.execute("SELECT 1 FROM attachments a JOIN rules_sources s ON " + join + " WHERE a.status IN ('uploading','ambiguous') LIMIT 1").fetchone():
            raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
    if 'rules_batch_groups' in tables:
        rows=connection.execute("""SELECT length(CAST(g.plan AS BLOB)) FROM rules_batch_groups g
            WHERE g.status IN ('RESERVED','AMBIGUOUS')""" + _exclude_intent_groups(connection) + " LIMIT 1001").fetchall()
        if len(rows)>1000 or sum(row[0] or 0 for row in rows)>8*1024*1024 or any(row[0] is None or row[0]>262144 for row in rows):raise RulesHalt('checkpoint validation incomplete; Owner inspection required')
        _recoverable_batch_groups(connection, parent_claims=parent_claims, intent_checkpoints=intent_checkpoints)
    if 'messages' in tables:
        marked = connection.execute('SELECT chat_id,message_id FROM messages WHERE reason=?', (PARENT_PULL_CLAIM,))
        if {tuple(row) for row in marked} != parent_claims:
            raise RulesHalt('unowned parent pull claim; Owner inspection required')
    if {'rules_sources','messages'} <= tables and connection.execute("""SELECT 1 FROM rules_sources s
        JOIN messages m ON m.chat_id=s.chat_id AND m.message_id=s.message_id
        WHERE m.github_called_at IS NOT NULL AND m.decision IN ('pending','error') LIMIT 1""").fetchone():
        raise RulesHalt('unresolved ambiguous operation; Owner inspection required')


def _bound_to_open_topic(tables, *, case_member):
    if 'rules_sources' not in tables:
        return '0'
    legacy = """EXISTS (SELECT 1 FROM rules_sources s JOIN rules_topics t ON t.topic_id=s.topic_id
        WHERE s.chat_id=m.chat_id AND s.message_id=m.message_id AND t.status='OPEN'
        AND t.phase IN ('NEW','HOLD','WAITING','LEGACY_REVIEW'))"""
    if not {'rules_creation_intents','rules_creation_sources'} <= tables:
        return legacy
    case = " AND i.case_key=c.case_key AND i.group_key=m.group_key AND s.role IN ('current','pulled')" if case_member else ''
    return legacy + f""" OR EXISTS (SELECT 1 FROM rules_creation_sources s
        JOIN rules_creation_intents i ON i.intent_id=s.intent_id JOIN rules_topics t ON t.topic_id=i.topic_id
        WHERE s.chat_id=m.chat_id AND s.message_id=m.message_id AND s.owned=1
            AND i.state IN {creation.ACTIVE_STATES_SQL} AND t.status='OPEN' AND t.phase='CREATE_CLAIMED'{case})"""


def _upcoming_batch_keys(connection, batch_id, ordinal, status):
    row = connection.execute("""SELECT CASE WHEN length(CAST(plan AS BLOB))<=? THEN plan END
        FROM rules_batch_groups WHERE batch_id=? AND ordinal=? AND status=?""",
        (creation.MAX_RECORD_BYTES,batch_id,ordinal,status)).fetchone()
    if row is None:
        return None
    plan = json.loads(row[0])
    keys = plan.get('source_keys')
    targets = plan.get('targets')
    if (plan.get('state') != 'APPEND' or plan.get('authority') != 'decide'
            or not isinstance(targets,list) or len(targets)!=1
            or not isinstance(targets[0],dict) or targets[0].get('basis')!='upcoming'
            or not isinstance(keys,list) or not keys or any(not isinstance(key,list) or len(key)!=2
                or any(type(value) is not int for value in key) for key in keys)):
        return None
    members = set(map(tuple,keys))
    return members if len(members)==len(keys) else None


def _reject_json_constant(_):
    raise ValueError()


def _plan_basis(plan):
    """$.targets[0].basis of a valid JSON plan, else None (broken or missing => None)."""
    try:
        value = json.loads(plan, parse_constant=_reject_json_constant)
        basis = value['targets'][0]['basis']
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        return None
    return basis


def _check_deferred_receipts(connection,tables):
    """Validate only durable receipt identity. Replay and its policy live elsewhere."""
    bundles = {}
    rows=connection.execute("""
        SELECT d.chat_id,d.message_id,i.intent_id,i.topic_id,i.source_chat_id,i.repo,
            m.reply_to_id,d.state,d.bundle_key,d.replay_key,d.binding
        FROM rules_creation_deferred d JOIN rules_creation_intents i ON i.intent_id=d.intent_id
        JOIN messages m ON m.chat_id=d.chat_id AND m.message_id=d.message_id"""
        ) if {'rules_creation_intents','messages'} <= tables else ()
    for chat,mid,intent,topic,source_chat,repo,reply,state,bundle,replay,raw in rows:
        try:
            binding = json.loads(raw)
            kind = binding['kind']
            if kind == 'ops_question':
                valid = connection.execute("""SELECT 1 FROM rules_notices WHERE topic_id=? AND ops_chat_id=?
                    AND notice_id=? AND kind='question' AND status='sent'""",(topic,chat,reply)).fetchone()
            elif kind == 'source_reply':
                valid = chat==source_chat and connection.execute("""SELECT 1 FROM rules_creation_sources
                    WHERE intent_id=? AND chat_id=? AND message_id=? AND role!='context'
                      AND (?!='waiting' OR owned=1)
                    UNION ALL SELECT 1 FROM rules_creation_deferred
                    WHERE intent_id=? AND chat_id=? AND message_id=? AND message_id<?
                      AND (?!='waiting' OR state='waiting') LIMIT 1""",
                    (intent,chat,reply,state,intent,chat,reply,mid,state)).fetchone()
            elif kind == 'sf1':
                valid = chat==source_chat and connection.execute("""SELECT 1 FROM rules_creation_sources s
                    JOIN messages original ON original.chat_id=s.chat_id AND original.message_id=s.message_id
                    JOIN messages incoming ON incoming.chat_id=? AND incoming.message_id=?
                    WHERE s.intent_id=? AND s.chat_id=incoming.chat_id AND original.sender_id=incoming.sender_id""",
                    (chat,mid,intent)).fetchone()
            elif kind == 'upcoming':
                batch, ordinal = binding['batch_id'],binding['batch_ordinal']
                if (chat!=source_chat or binding['repo'].lower()!=repo.lower() or not isinstance(batch,str) or not batch
                        or type(ordinal) is not int or ordinal<0
                        or not isinstance(bundle,str) or not bundle or not isinstance(replay,str) or not replay):
                    raise ValueError()
                key = (batch,ordinal)
                if key not in bundles:
                    bundles[key] = (intent,bundle,replay,_upcoming_batch_keys(connection,*key,'DONE'),set())
                target,saved_bundle,saved_replay,members,seen = bundles[key]
                valid = (target,saved_bundle,saved_replay)==(intent,bundle,replay) and members and (chat,mid) in members
                seen.add((chat,mid))
            else:
                valid = False
            if not valid:
                raise ValueError()
        except (ValueError, TypeError, KeyError, AttributeError):
            raise RulesHalt('invalid creation deferred receipt; Owner inspection required') from None
    if any(expected != seen for _,_,_,expected,seen in bundles.values()):
        raise RulesHalt('incomplete upcoming handoff receipt; Owner inspection required')
    if 'rules_batch_groups' in tables:
        # Parse in Python, not SQLite JSON1: a host without JSON1 must not halt every startup.
        for batch,ordinal,plan in connection.execute("SELECT batch_id,ordinal,plan FROM rules_batch_groups WHERE status='DONE'").fetchall():
            if _plan_basis(plan) != 'upcoming':
                continue
            if (batch,ordinal) not in bundles:
                raise RulesHalt('missing upcoming handoff receipt; Owner inspection required')


class RulesPendingStore:
    def __init__(self, store, *, scenario_plans=False):
        self.bug_only = False
        self.scenario_plans = scenario_plans
        self.gd2_repro = False
        self.project_id = None
        self.store = store
        with store._lock, store.connection:
            store.connection.execute("""CREATE INDEX IF NOT EXISTS idx_messages_recent_ticket_source
                ON messages(chat_id, julianday(received_at), message_id)
                WHERE issue_number IS NOT NULL""")
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_topics (
                topic_id TEXT PRIMARY KEY, source_chat_id INTEGER NOT NULL,
                last_at TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                attempt_reserved INTEGER NOT NULL DEFAULT 0, phase TEXT NOT NULL DEFAULT 'NEW', asked TEXT NOT NULL DEFAULT '{}',
                fallback_asked INTEGER NOT NULL DEFAULT 0)''')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_sources (
                topic_id TEXT NOT NULL, ref INTEGER NOT NULL, chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL, PRIMARY KEY(topic_id,ref),
                UNIQUE(topic_id,chat_id,message_id))''')
            store.connection.execute("""CREATE INDEX IF NOT EXISTS idx_rules_sources_message
                ON rules_sources(chat_id,message_id)""")
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_ops_replies (
                chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, topic_id TEXT NOT NULL,
                ref INTEGER NOT NULL, PRIMARY KEY(chat_id,message_id))''')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_inflight_topics (
                topic_id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, ordinal INTEGER NOT NULL)''')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_deferred_ops (
                chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, topic_id TEXT NOT NULL,
                PRIMARY KEY(chat_id,message_id))''')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_notices (
                topic_id TEXT NOT NULL, sequence INTEGER NOT NULL, ops_chat_id INTEGER NOT NULL,
                kind TEXT NOT NULL, status TEXT NOT NULL, notice_id INTEGER,
                PRIMARY KEY(topic_id,sequence), UNIQUE(ops_chat_id,notice_id))''')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_decisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT, topic_id TEXT NOT NULL, recorded_at TEXT NOT NULL,
                state TEXT NOT NULL, intent_rule TEXT NOT NULL, decision_rule TEXT NOT NULL,
                fingerprint TEXT NOT NULL, present_sources TEXT NOT NULL, confidence REAL)''')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_batches (
                batch_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, recorded_at TEXT NOT NULL)''')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_batch_groups (
                batch_id TEXT NOT NULL, ordinal INTEGER NOT NULL, plan TEXT NOT NULL,
                status TEXT NOT NULL, PRIMARY KEY(batch_id,ordinal))''')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_comments (
                chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, repo TEXT NOT NULL,
                issue_number INTEGER NOT NULL, status TEXT NOT NULL, result INTEGER,
                PRIMARY KEY(chat_id,message_id))''')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_append_completions (
                chat_id INTEGER NOT NULL,message_id INTEGER NOT NULL,topic_id TEXT NOT NULL,status TEXT NOT NULL,
                PRIMARY KEY(chat_id,message_id))''')
            store.connection.execute("""CREATE INDEX IF NOT EXISTS idx_rules_append_completions_topic
                ON rules_append_completions(topic_id,chat_id)""")
            from .rules_analysis import init_store as init_analysis_store
            init_analysis_store(store.connection)
            if scenario_plans:
                from .scenario_plans import ensure_schema
                ensure_schema(store.connection)
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_readonly_notices (
                chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, kind TEXT NOT NULL,
                plan_id TEXT NOT NULL, body_hash TEXT NOT NULL, body TEXT NOT NULL,
                PRIMARY KEY(chat_id,message_id))''')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_lifecycle_questions (
                chat_id INTEGER NOT NULL,source_id INTEGER NOT NULL,topic_id TEXT NOT NULL,
                parent_number INTEGER NOT NULL,repo TEXT NOT NULL,plan_id TEXT NOT NULL,question TEXT NOT NULL,
                fingerprint TEXT,evidence_answer TEXT,recurrence_answer TEXT,batch_id TEXT,ordinal INTEGER,
                PRIMARY KEY(chat_id,source_id))''')
            question_columns={row[1] for row in store.connection.execute('PRAGMA table_info(rules_lifecycle_questions)')}
            for column in ('fingerprint','evidence_answer','recurrence_answer','batch_id','ordinal'):
                if column not in question_columns:
                    store.connection.execute('ALTER TABLE rules_lifecycle_questions ADD COLUMN '+column+' TEXT')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_lifecycle_answers (
                chat_id INTEGER NOT NULL,source_id INTEGER NOT NULL,answer_id INTEGER NOT NULL,
                choice TEXT NOT NULL,status TEXT NOT NULL,PRIMARY KEY(chat_id,source_id),UNIQUE(chat_id,answer_id))''')
            store.connection.execute('''CREATE TABLE IF NOT EXISTS rules_related_episodes (
                chat_id INTEGER NOT NULL,repo TEXT NOT NULL,parent_number INTEGER NOT NULL,
                source_id INTEGER NOT NULL,answer_id INTEGER NOT NULL,status TEXT NOT NULL,
                issue_number INTEGER,issue_url TEXT,notice_body TEXT,
                PRIMARY KEY(chat_id,repo,parent_number),UNIQUE(chat_id,answer_id))''')
            store.connection.execute("""CREATE TABLE IF NOT EXISTS rules_related_receipts (
                chat_id INTEGER NOT NULL,repo TEXT NOT NULL,parent_number INTEGER NOT NULL,
                plan_hash TEXT NOT NULL,recurrence_keys TEXT NOT NULL,source_keys TEXT NOT NULL,PRIMARY KEY(chat_id,repo,parent_number))""")
            store.connection.execute('CREATE UNIQUE INDEX IF NOT EXISTS rules_related_parent_once ON rules_related_episodes(repo COLLATE NOCASE,parent_number)')
            # An interrupted model call consumed its attempt; no operation may be replayed.
            store.connection.execute("UPDATE rules_topics SET attempt_reserved=0 WHERE attempt_reserved=1 AND phase!='CREATE_CLAIMED'")
            store.connection.execute("UPDATE rules_comments SET status='ambiguous' WHERE status='reserved'")
            store.connection.execute("""UPDATE rules_notices SET status='ambiguous' WHERE status='reserved'
                AND NOT EXISTS (SELECT 1 FROM rules_topics t WHERE t.topic_id=rules_notices.topic_id
                    AND t.phase='CREATE_CLAIMED')""")
            try:
                recoverable=_recoverable_batch_groups(store.connection)
            except RulesHalt:
                recoverable=None
            if recoverable is not None:
                for batch_id,ordinal,status in recoverable:
                    if status == 'PLANNED' and restore_unposted_parent_pull(store, batch_id, ordinal):
                        continue
                    if status=='DONE':
                        row=store.connection.execute('SELECT plan FROM rules_batch_groups WHERE batch_id=? AND ordinal=?',(batch_id,ordinal)).fetchone()
                        plan=json.loads(row[0])
                        if plan.get('state') == 'APPEND' and plan['targets'][0].get('basis') == 'recent':
                            keys = plan['source_keys']
                            topic = f'{keys[0][0]}:{min(key[1] for key in keys)}'
                            store.connection.execute("UPDATE rules_topics SET status='CLOSED' WHERE topic_id=? AND status='OPEN'",
                                                     (topic,))
                        if plan.get('state') in ('ANALYZE','STATUS'):
                            key=plan['source_keys'][0]
                            topic=plan.get('pending_topic') or f'{key[0]}:{key[1]}'
                            if plan.get('analysis_review'):
                                from .rules_analysis import finish_members
                                from .models import Decision
                                finish_members(store,plan,Decision('chat','rule',case_key=topic,reason='semantic_analyze'))
                            question=store.connection.execute("SELECT 1 FROM rules_notices WHERE topic_id=? AND kind='question' AND status='sent'",(topic,)).fetchone()
                            if plan.get('state')!='STATUS' or not question:
                                store.connection.execute("UPDATE rules_topics SET status='CLOSED' WHERE topic_id=? AND status='OPEN'",(topic,))
                    store.connection.execute("UPDATE rules_batch_groups SET status=? WHERE batch_id=? AND ordinal=? AND status='RESERVED'",(status,batch_id,ordinal))
            # Internal claims have no external effect of their own.  Reconcile
            # only after proving that every actual write reservation is resolved.
            if not self.unresolved_ambiguity():
                store.connection.execute("""UPDATE rules_topics SET status='CLOSED'
                    WHERE status='OPEN' AND topic_id IN (
                        SELECT i.topic_id FROM rules_inflight_topics i
                        JOIN rules_sources s ON s.topic_id=i.topic_id AND s.ref=1
                        JOIN messages m ON m.chat_id=s.chat_id AND m.message_id=s.message_id
                         WHERE m.decision='issue' AND m.github_called_at IS NOT NULL
                           AND m.issue_number > 0 AND m.issue_url IS NOT NULL)
                     AND phase!='CREATE_CLAIMED'""")
                store.connection.execute('DELETE FROM rules_inflight_topics')

    def unresolved_ambiguity(self):
        with self.store._lock:
            tables={row[0] for row in self.store.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if _unmarked_open_comment(self.store.connection,tables): return True
            try:
                checkpoints, _ = _creation_checkpoints(self.store.connection)
            except (RulesHalt, sqlite3.Error):
                return True
            if any(status=='AMBIGUOUS' or (batch,ordinal) not in checkpoints
                   for batch,ordinal,status in self.store.connection.execute("""SELECT batch_id,ordinal,status
                       FROM rules_batch_groups WHERE status IN ('REPRO','RESERVED','AMBIGUOUS')""")):
                return True
            for query in ("SELECT 1 FROM rules_comments WHERE status IN ('reserved','ambiguous') LIMIT 1",
                          "SELECT 1 FROM rules_append_completions WHERE status!='done' OR status IS NULL LIMIT 1",
                          "SELECT 1 FROM rules_notices WHERE status IN ('reserved','ambiguous') LIMIT 1",
                          "SELECT 1 FROM rules_lifecycle_answers WHERE status IN ('reserved','ambiguous') LIMIT 1",
                          "SELECT 1 FROM rules_related_episodes WHERE status != 'done' OR status IS NULL LIMIT 1",
                          "SELECT 1 FROM group_notices WHERE status IN ('reserved','failed') LIMIT 1",
                          """SELECT 1 FROM attachments a JOIN rules_sources s
                             ON (a.chat_id=s.chat_id AND a.message_id=s.message_id) OR (a.chat_id IS NULL AND a.case_key=s.topic_id AND a.message_id=s.message_id)
                             WHERE a.status IN ('uploading','ambiguous') LIMIT 1""",
                          """SELECT 1 FROM rules_sources s JOIN messages m ON m.chat_id=s.chat_id AND m.message_id=s.message_id
                             WHERE m.github_called_at IS NOT NULL AND m.decision IN ('pending','error') LIMIT 1"""):
                if self.store.connection.execute(query).fetchone(): return True
            return _source_followup_blocker(self.store.connection,tables) is not None

    def reserve_comment(self, chat_id, message_id, repo, issue_number, topic=None, *, require_open=False):
        with self.store._lock,self.store.connection:
            connection = self.store.connection
            if require_open:
                if not connection.in_transaction:
                    connection.execute('BEGIN IMMEDIATE')
                if connection.execute("""SELECT 1 FROM rules_topics t JOIN rules_sources s ON s.topic_id=t.topic_id
                    WHERE t.topic_id=? AND t.status='OPEN' AND t.phase!='CREATE_CLAIMED'
                      AND s.chat_id=? AND s.message_id=?""", (topic,chat_id,message_id)).fetchone() is None:
                    return False
            replay = creation.deferred_message(connection, chat_id, message_id)
            if replay is not None and replay['state']=='waiting':
                return False
            if replay is not None and replay['state']=='released':
                row = connection.execute('SELECT status,phase FROM rules_topics WHERE topic_id=?',
                                         (topic,)).fetchone()
                if row is None or row['status']!='OPEN' or row['phase']=='CREATE_CLAIMED':
                    return False
            inserted=self.store.connection.execute("INSERT OR IGNORE INTO rules_comments VALUES(?,?,?,?,'reserved',NULL)", (chat_id,message_id,repo,issue_number)).rowcount == 1
            if inserted and topic is not None:
                changed=self.store.connection.execute("INSERT INTO rules_append_completions VALUES(?,?,?,'reserved')",(chat_id,message_id,topic)).rowcount
                row=self.store.connection.execute('SELECT topic_id,status FROM rules_append_completions WHERE chat_id=? AND message_id=?',(chat_id,message_id)).fetchone()
                if changed!=1 or row is None or tuple(row)!=(topic,'reserved'):
                    raise RulesHalt('append reservation unresolved; Owner inspection required')
            if inserted and replay is not None and replay['state']=='released' and not creation.consume_deferred(
                    connection, chat_id, message_id, replay['replay_key'], disposition='append_reserved'):
                raise RulesHalt('append replay receipt changed before reservation')
            return inserted

    def plans_for(self, decision):
        return self.scenario_plans and (not self.bug_only or decision.intent == "bug")

    def finish_append(self,chat_id,message_id,topic,*,repro_sources=(),ops_chat_id=None,scenario_sources=None):
        with self.store._lock,self.store.connection:
            connection = self.store.connection
            changed=connection.execute("UPDATE rules_append_completions SET status='done' WHERE chat_id=? AND message_id=? AND topic_id=? AND status='reserved'",(chat_id,message_id,topic)).rowcount
            row=connection.execute('SELECT topic_id,status FROM rules_append_completions WHERE chat_id=? AND message_id=?',(chat_id,message_id)).fetchone()
            if changed!=1 or row is None or tuple(row)!=(topic,'done'):
                raise RulesHalt('append completion unresolved; Owner inspection required')
            if self.scenario_plans:
                from .scenario_plans import record_append
                record_append(connection, chat_id, message_id, topic, ops_chat_id,
                              member_refs=scenario_sources if scenario_sources is not None else repro_sources or None)
            if repro_sources:
                from .code_repro_store import enqueue_proven_append

                enqueue_proven_append(connection, chat_id=chat_id, message_id=message_id, topic=topic,
                                      ops_chat_id=ops_chat_id, source_refs=repro_sources, now=self.store.clock())

    def finish_comment(self, chat_id, message_id, comment_id):
        status='done' if type(comment_id) is int and comment_id > 0 else 'ambiguous'
        with self.store._lock,self.store.connection:
            return self.store.connection.execute("UPDATE rules_comments SET status=?,result=? WHERE chat_id=? AND message_id=? AND status='reserved'", (status,comment_id if status=='done' else None,chat_id,message_id)).rowcount == 1

    def comment_status(self, chat_id, message_id):
        with self.store._lock:
            row=self.store.connection.execute('SELECT status FROM rules_comments WHERE chat_id=? AND message_id=?',(chat_id,message_id)).fetchone()
            return row['status'] if row else None

    def create(self, topic_id, chat_id, message_id):
        with self.store._lock, self.store.connection:
            now = self.store.clock().isoformat()
            added = self.store.connection.execute('INSERT OR IGNORE INTO rules_topics(topic_id,source_chat_id,last_at,status) VALUES(?,?,?,?)',
                                                  (topic_id, chat_id, now, 'OPEN')).rowcount
            if added:
                self.store.connection.execute('INSERT INTO rules_sources VALUES(?,?,?,?)', (topic_id, 1, chat_id, message_id))
            return bool(added)

    def add_source(self, topic_id, chat_id, message_id):
        with self.store._lock, self.store.connection:
            row = self.store.connection.execute('SELECT status,phase FROM rules_topics WHERE topic_id=?', (topic_id,)).fetchone()
            if row is None or row['status'] != 'OPEN' or row['phase'] == 'CREATE_CLAIMED': return None
            found = self.store.connection.execute('SELECT ref FROM rules_sources WHERE topic_id=? AND chat_id=? AND message_id=?', (topic_id,chat_id,message_id)).fetchone()
            if found: return found['ref']
            ref = self.store.connection.execute('SELECT COALESCE(MAX(ref),0)+1 FROM rules_sources WHERE topic_id=?', (topic_id,)).fetchone()[0]
            self.store.connection.execute('INSERT INTO rules_sources VALUES(?,?,?,?)', (topic_id,ref,chat_id,message_id))
            self.store.connection.execute('UPDATE rules_topics SET last_at=? WHERE topic_id=?', (self.store.clock().isoformat(), topic_id))
            return ref

    def sources(self, topic_id):
        with self.store._lock:
            return {r['ref']: (r['chat_id'],r['message_id']) for r in self.store.connection.execute('SELECT ref,chat_id,message_id FROM rules_sources WHERE topic_id=?', (topic_id,))}

    def topic_snapshot(self, topic_id):
        with self.store._lock:
            row = self.store.connection.execute("SELECT status,last_at,asked,fallback_asked FROM rules_topics WHERE topic_id=?", (topic_id,)).fetchone()
            if row is None: return None
            sources = [[r['ref'],r['chat_id'],r['message_id']] for r in self.store.connection.execute(
                "SELECT ref,chat_id,message_id FROM rules_sources WHERE topic_id=? ORDER BY ref", (topic_id,))]
            return dict(status=row['status'],last_at=row['last_at'],asked=row['asked'],fallback_asked=row['fallback_asked'],sources=sources)

    def is_bound_ops_reply(self, chat_id, message_id):
        with self.store._lock:
            return self.store.connection.execute('SELECT 1 FROM rules_ops_replies WHERE chat_id=? AND message_id=? UNION ALL SELECT 1 FROM rules_deferred_ops WHERE chat_id=? AND message_id=?', (chat_id,message_id,chat_id,message_id)).fetchone() is not None

    def is_deferred_ops_reply(self, chat_id, message_id):
        with self.store._lock:
            return self.store.connection.execute('SELECT 1 FROM rules_deferred_ops WHERE chat_id=? AND message_id=?', (chat_id,message_id)).fetchone() is not None

    def topic_for_ops_reply(self, chat_id, message_id):
        with self.store._lock:
            row = self.store.connection.execute('''SELECT t.topic_id,t.status,t.phase,t.asked FROM rules_ops_replies r
                JOIN rules_topics t ON t.topic_id=r.topic_id WHERE r.chat_id=? AND r.message_id=?''', (chat_id,message_id)).fetchone()
            return (row['topic_id'],json.loads(row['asked'])) if row and row['status'] == 'OPEN' and row['phase'] != 'CREATE_CLAIMED' else None

    def topic_for_source_reply(self, chat_id, reply_to_id, expiry_days):
        self.expire_due(expiry_days)
        with self.store._lock:
            rows=self.store.connection.execute('''SELECT t.topic_id,t.asked FROM rules_sources s JOIN rules_topics t ON t.topic_id=s.topic_id
                WHERE s.chat_id=? AND s.message_id=? AND t.source_chat_id=? AND t.status='OPEN'
                  AND t.phase!='CREATE_CLAIMED' AND t.topic_id NOT LIKE 'batch:%' ''',
                (chat_id,reply_to_id,chat_id)).fetchall()
            return (rows[0]['topic_id'],json.loads(rows[0]['asked'])) if len(rows)==1 else None

    def parked_source_reply(self, chat_id, reply_to_id):
        """An exact same-chat Reply to an owned source or its waiting receipt."""
        if type(reply_to_id) is not int or reply_to_id <= 0:
            return None
        with self.store._lock:
            rows = self.store.connection.execute("""SELECT i.intent_id,i.topic_id,s.digest
                FROM rules_creation_intents i JOIN rules_topics t ON t.topic_id=i.topic_id
                JOIN rules_creation_sources s ON s.intent_id=i.intent_id
                WHERE s.chat_id=? AND s.message_id=? AND s.owned=1 AND i.source_chat_id=s.chat_id
                  AND s.role IN ('current','pulled') AND i.state IN ('parked','posting','issue_proven')
                  AND t.status='OPEN' AND t.phase='CREATE_CLAIMED'
                UNION ALL
                SELECT i.intent_id,i.topic_id,NULL FROM rules_creation_intents i
                JOIN rules_topics t ON t.topic_id=i.topic_id
                JOIN rules_creation_deferred d ON d.intent_id=i.intent_id
                WHERE d.chat_id=? AND d.message_id=? AND d.state='waiting' AND i.source_chat_id=d.chat_id
                  AND i.state IN ('parked','posting','issue_proven')
                  AND t.status='OPEN' AND t.phase='CREATE_CLAIMED'""",
                (chat_id, reply_to_id, chat_id, reply_to_id)).fetchall()
            if len(rows) != 1:
                return None
            intent, topic, digest = rows[0]
            return creation.ParkedBinding(intent, topic, 'source_reply',
                                          {'reply_to_id': reply_to_id, 'target_digest': digest})

    def parked_ops_reply(self, ops_chat_id, notice_id):
        """Accept only the sent question whose exact topic currently has a creation claim."""
        if type(notice_id) is not int or notice_id <= 0:
            return None
        with self.store._lock:
            notice = self._sent_question(ops_chat_id, notice_id)
            if notice is None:
                return None
            intent = creation.active_intent_for_topic(self.store.connection, notice['topic_id'])
            if (intent is None or intent['state'] not in creation.PENDING_STATES
                    or intent['source_chat_id'] == ops_chat_id or notice['status'] != 'OPEN'
                    or notice['phase'] != 'CREATE_CLAIMED'):
                return None
            return creation.ParkedBinding(intent['intent_id'], notice['topic_id'], 'ops_question',
                                          {'notice_id': notice_id, 'sequence': notice['sequence']})

    def source_followup_context(self, topic, snapshot, *, ready_recorded=False):
        """Capture the eligible topic state before READY takes its durable creation claim."""
        states = [row[0] for row in self.store.connection.execute("""SELECT state FROM rules_decisions
            WHERE topic_id=? ORDER BY id DESC LIMIT 2""", (topic,))]
        if ready_recorded and states[:1] == ['READY']:
            states = states[1:]
        if not states or states[0] not in ('NEED_INFO', 'MEDIA_ONLY') or not snapshot['sources']:
            return None
        return dict(state=states[0], sources=snapshot['sources'])

    def parked_source_followup(self, message, window_minutes):
        """Reuse the pre-park SF1 evidence and reject competing eligible topics."""
        from datetime import datetime
        from .store import _aware

        if message.sender_id is None or message.reply_to_id is not None or message.is_forward:
            return None
        if type(window_minutes) is not int or window_minutes <= 0:
            raise ValueError('invalid followup window')
        with self.store._lock:
            if self._open_source_followup_topics(message.chat_id, message.sender_id, window_minutes, message.received_at):
                return None
            rows = self.store.connection.execute("""SELECT i.intent_id,i.topic_id,i.plan,i.plan_sha
                FROM rules_creation_intents i JOIN rules_topics t ON t.topic_id=i.topic_id
                WHERE i.source_chat_id=? AND i.state IN ('parked','posting','issue_proven')
                  AND t.status='OPEN' AND t.phase='CREATE_CLAIMED'""", (message.chat_id,)).fetchall()
            matches = []
            for intent, topic, plan, digest in rows:
                if hashlib.sha256(plan.encode()).hexdigest() != digest:
                    continue
                context = json.loads(plan).get('defer_sf1')
                if not context or context['state'] not in ('NEED_INFO', 'MEDIA_ONLY'):
                    continue
                sources = [self.store.get(chat, mid) for _, chat, mid in context['sources']]
                if not sources or any(source is None or source['has_document'] for source in sources):
                    continue
                if not any(source['chat_id']==message.chat_id and source['sender_id']==message.sender_id
                           for source in sources):
                    continue
                latest = max(_aware(datetime.fromisoformat(source['received_at'])) for source in sources)
                if not timedelta(0) <= _aware(message.received_at) - latest < timedelta(minutes=window_minutes):
                    continue
                if context['state'] == 'MEDIA_ONLY' and any(source['chat_id']!=message.chat_id
                        or source['sender_id']!=message.sender_id or source['text'].strip()
                        or not source['has_image'] or source['is_forward'] for source in sources):
                    continue
                matches.append(creation.ParkedBinding(intent, topic, 'sf1',
                    {'sender_id': message.sender_id, 'window_minutes': window_minutes, 'plan_sha': digest}))
            return matches[0] if len(matches)==1 else None

    def topic_for_source_followup(self, chat_id, sender_id, window_minutes, received_at=None):
        """questions.source_followup SF1: read only; ambiguity never picks a winner."""
        matches = self._open_source_followup_topics(chat_id, sender_id, window_minutes, received_at)
        return matches[0] if len(matches)==1 else None

    def _open_source_followup_topics(self, chat_id, sender_id, window_minutes, received_at):
        from datetime import datetime
        from .store import _aware
        if sender_id is None: return []
        if type(window_minutes) is not int or window_minutes <= 0: raise ValueError('invalid followup window')
        with self.store._lock:
            rows = self.store.connection.execute('''SELECT t.topic_id,t.last_at FROM rules_topics t
                WHERE t.source_chat_id=? AND t.status='OPEN' AND t.topic_id NOT LIKE 'batch:%'
                AND t.phase NOT IN ('LEGACY_REVIEW','HOLD','CREATE_CLAIMED')
                AND NOT EXISTS (SELECT 1 FROM rules_inflight_topics i WHERE i.topic_id=t.topic_id)
                AND (SELECT d.state FROM rules_decisions d WHERE d.topic_id=t.topic_id ORDER BY d.id DESC LIMIT 1) IN ('NEED_INFO','MEDIA_ONLY')
                AND NOT EXISTS (SELECT 1 FROM rules_sources s JOIN messages m
                    ON m.chat_id=s.chat_id AND m.message_id=s.message_id
                    WHERE s.topic_id=t.topic_id AND m.has_document=1)
                AND EXISTS (SELECT 1 FROM rules_sources s JOIN messages m
                    ON m.chat_id=s.chat_id AND m.message_id=s.message_id
                    WHERE s.topic_id=t.topic_id AND s.chat_id=? AND m.sender_id=?)''',
                (chat_id,chat_id,sender_id)).fetchall()
            now = _aware(received_at or self.store.clock())
            matches = []
            for row in rows:
                sources = self.store.connection.execute('''SELECT m.* FROM rules_sources s JOIN messages m
                    ON m.chat_id=s.chat_id AND m.message_id=s.message_id WHERE s.topic_id=?''', (row['topic_id'],)).fetchall()
                latest = max(_aware(datetime.fromisoformat(m['received_at'])) for m in sources)
                if not timedelta(0) <= now - latest < timedelta(minutes=window_minutes): continue
                state = self.store.connection.execute('SELECT state FROM rules_decisions WHERE topic_id=? ORDER BY id DESC LIMIT 1', (row['topic_id'],)).fetchone()[0]
                if state == 'MEDIA_ONLY':
                    if any(m['chat_id'] != chat_id or m['sender_id'] != sender_id or m['text'].strip()
                           or not m['has_image'] or m['is_forward'] for m in sources): continue
                matches.append(row['topic_id'])
            return matches

    def defer_creation_message(self, message, binding, *, enqueue=False, refund_attempt=None):
        """Durably park one exact ingress, with no effect or topic membership mutation."""
        with self.store.transaction() as connection:
            return self._defer_creation_message_sql(connection, message, binding, enqueue, refund_attempt)

    def _defer_creation_message_sql(self, connection, message, binding, enqueue, refund_attempt):
        if binding.kind == 'source_reply':
            if message.reply_to_id is None or message.reply_to_id >= message.message_id:
                return False
            actual = self.parked_source_reply(message.chat_id, message.reply_to_id)
        elif binding.kind == 'ops_question':
            if message.reply_to_id == message.message_id:
                return False
            actual = self.parked_ops_reply(message.chat_id, message.reply_to_id)
        elif binding.kind == 'sf1':
            actual = self.parked_source_followup(message, binding.proof.get('window_minutes'))
        else:
            return False
        if actual != binding:
            return False

        key = (message.chat_id, message.message_id)
        previous = creation.deferred_message(connection, *key)
        if previous is not None:
            return (not enqueue and previous['state']=='waiting' and previous['intent_id']==binding.intent_id
                    and json.loads(previous['binding']).get('kind')==binding.kind)
        if refund_attempt is not None and (type(refund_attempt) is not int or refund_attempt <= 0 or enqueue):
            raise ValueError('invalid deferral attempt refund')
        connection.execute('SAVEPOINT park_creation_source')
        try:
            if enqueue and not self.store._enqueue_sql(message):
                return False
            row = self.store.get(*key)
            if (row is None or row['reply_to_id']!=message.reply_to_id or row['sender_id']!=message.sender_id
                    or row['received_at']!=message.received_at.isoformat()
                    or row['text']!=message.text or row['decision'] not in ('queued','classifying')
                    or (refund_attempt is not None and (row['decision']!='classifying' or row['attempts']!=refund_attempt))
                    or not self._has_unassigned_creation_source(connection, *key, row)):
                connection.execute('ROLLBACK TO park_creation_source')
                return False
            changed = connection.execute("""UPDATE messages SET decision='pending_review',
                reason='rules_creation_deferred',attempts=attempts-?
                WHERE chat_id=? AND message_id=? AND decision=? AND attempts=?""",
                (int(refund_attempt is not None), *key, row['decision'], row['attempts'])).rowcount
            if changed != 1:
                connection.execute('ROLLBACK TO park_creation_source')
                return False
            receipt = creation.DeferredReceipt(*key, message.received_at, {'kind': binding.kind}, binding.proof)
            creation.insert_deferred(connection, binding.intent_id, receipt)
            return True
        except BaseException:
            connection.execute('ROLLBACK TO park_creation_source')
            raise
        finally:
            connection.execute('RELEASE park_creation_source')

    @staticmethod
    def _has_unassigned_creation_source(connection, chat_id, message_id, row):
        if any(row[name] is not None for name in ('case_key','group_key','github_called_at','issue_number','issue_url')):
            return False
        key = (chat_id, message_id)
        if creation.owned_source(connection, *key) is not None:
            return False
        return connection.execute("""SELECT 1 FROM rules_comments WHERE chat_id=? AND message_id=?
            UNION ALL SELECT 1 FROM rules_append_completions WHERE chat_id=? AND message_id=?
            UNION ALL SELECT 1 FROM attachments WHERE chat_id=? AND message_id=?
            UNION ALL SELECT 1 FROM group_notices WHERE chat_id=? AND message_id=?
            UNION ALL SELECT 1 FROM rules_ops_replies WHERE chat_id=? AND message_id=?
            UNION ALL SELECT 1 FROM rules_deferred_ops WHERE chat_id=? AND message_id=? LIMIT 1""",
            key * 6).fetchone() is None

    def prepare_source_followup(self, message, max_retries, fingerprint):
        """Own HOLD checkpoint before speculative IO; never touches the candidate."""
        topic = f'{message.chat_id}:{message.message_id}'
        with self.store._lock, self.store.connection:
            now = self.store.clock().isoformat()
            self.store.connection.execute("INSERT OR IGNORE INTO rules_topics(topic_id,source_chat_id,last_at,status) VALUES(?,?,?,'OPEN')", (topic,message.chat_id,now))
            self.store.connection.execute('INSERT OR IGNORE INTO rules_sources VALUES(?,1,?,?)', (topic,message.chat_id,message.message_id))
            row = self.store.connection.execute('SELECT attempts,attempt_reserved FROM rules_topics WHERE topic_id=?', (topic,)).fetchone()
            if row['attempt_reserved'] or row['attempts'] >= max_retries + 1: return None
            attempt = row['attempts'] + 1
            self.store.connection.execute("UPDATE rules_topics SET phase='HOLD',attempts=?,attempt_reserved=1 WHERE topic_id=?", (attempt,topic))
            self.store.connection.execute("UPDATE messages SET decision='pending_review',reason='rules_extract_pending' WHERE chat_id=? AND message_id=?", (message.chat_id,message.message_id))
            batch = 'source-followup-confirmation:' + topic
            self.store.connection.execute('INSERT OR IGNORE INTO rules_batches VALUES(?,?,?)', (batch,fingerprint,now))
            self.store.connection.execute("INSERT OR IGNORE INTO rules_batch_groups VALUES(?,0,?,'PLANNED')", (batch,json.dumps(dict(topic=topic))))
            return attempt

    def release_source_confirmation(self, message):
        """Keep a replayable HOLD until the old path durably records its outcome."""
        with self.store._lock, self.store.connection:
            topic = f'{message.chat_id}:{message.message_id}'
            if creation.active_intent_for_topic(self.store.connection,topic) is not None or creation.owned_source(
                    self.store.connection,message.chat_id,message.message_id) is not None:
                return
            batch = 'source-followup-confirmation:' + topic
            row = self.store.connection.execute("SELECT plan FROM rules_batch_groups WHERE batch_id=? AND ordinal=0 AND status='PLANNED'", (batch,)).fetchone()
            if row is None: return
            plan = json.loads(row['plan'])
            if plan.get('released'): return
            self.store.connection.execute("UPDATE rules_topics SET phase='HOLD',attempts=0,attempt_reserved=0 WHERE topic_id=? AND status='OPEN'", (topic,))
            plan['released'] = True
            self.store.connection.execute('UPDATE rules_batch_groups SET plan=? WHERE batch_id=? AND ordinal=0', (json.dumps(plan),batch))

    def finish_source_confirmations(self):
        """Reconcile only this feature's own checkpoints, including after restart."""
        with self.store._lock, self.store.connection:
            rows = self.store.connection.execute("SELECT batch_id,plan FROM rules_batch_groups WHERE batch_id LIKE 'source-followup-confirmation:%' AND ordinal=0 AND status='PLANNED'").fetchall()
            for row in rows:
                topic = json.loads(row['plan'])['topic']
                if creation.active_intent_for_topic(self.store.connection,topic) is not None:
                    continue
                # A terminal intent (done/escalated) pinned this topic to CLOSED/ESCALATED +
                # WAITING; startup validation requires that, so only retire the scratch group.
                if self.store.connection.execute(
                        'SELECT 1 FROM rules_creation_intents WHERE topic_id=? LIMIT 1', (topic,)).fetchone():
                    self.store.connection.execute("UPDATE rules_batch_groups SET status='DONE' WHERE batch_id=? AND ordinal=0", (row['batch_id'],))
                    continue
                # The extension path owns a different topic. Retire the scratch
                # only after its replacement has durably reserved an attempt.
                state = self.store.connection.execute('SELECT state FROM rules_decisions WHERE topic_id=? ORDER BY id DESC LIMIT 1', (topic,)).fetchone()
                replacement = self.store.connection.execute('SELECT attempts,phase,status FROM rules_topics WHERE topic_id=?', ('batch:'+topic,)).fetchone()
                if replacement and (replacement['attempts'] or replacement['phase'] == 'WAITING' or replacement['status'] != 'OPEN'):
                    if state is None:
                        self.store.connection.execute('DELETE FROM rules_sources WHERE topic_id=?', (topic,))
                        self.store.connection.execute('DELETE FROM rules_topics WHERE topic_id=?', (topic,))
                    else:
                        # A successful batch can reuse the scratch id for its
                        # real single-source group. Restore that group's NEW phase.
                        self.store.connection.execute("UPDATE rules_topics SET phase='NEW',attempts=0,attempt_reserved=0 WHERE topic_id=?", (topic,))
                    self.store.connection.execute("UPDATE rules_batch_groups SET status='DONE' WHERE batch_id=? AND ordinal=0", (row['batch_id'],))
                    continue
                if state is None: continue
                # Same-topic old-path HOLD owns its retry counter; never reset it.
                if state[0] == 'MEDIA_ONLY':
                    self.store.connection.execute("UPDATE rules_topics SET phase='NEW',attempts=0,attempt_reserved=0 WHERE topic_id=?", (topic,))
                self.store.connection.execute("UPDATE rules_batch_groups SET status='DONE' WHERE batch_id=? AND ordinal=0", (row['batch_id'],))

    def source_followup_for_member(self, message):
        """A restarted worker may dequeue any member before the anchor."""
        with self.store._lock:
            for row in self.store.connection.execute('''SELECT g.plan,g.status,b.fingerprint FROM rules_batch_groups g
                    JOIN rules_batches b ON b.batch_id=g.batch_id
                    WHERE g.batch_id LIKE 'source-followup:%' AND g.ordinal=0 AND g.status='PLANNED' '''):
                plan = json.loads(row['plan'])
                if any((chat,mid) == (message.chat_id,message.message_id) for _,chat,mid in plan['sources']):
                    return plan,row['status'],row['fingerprint']
            return None

    def source_followup_checkpoint(self, message):
        with self.store._lock:
            row = self.store.connection.execute('''SELECT g.plan,g.status,b.fingerprint FROM rules_batch_groups g
                JOIN rules_batches b ON b.batch_id=g.batch_id WHERE g.batch_id=? AND g.ordinal=0''',
                (f'source-followup:{message.chat_id}:{message.message_id}',)).fetchone()
            return (json.loads(row['plan']),row['status'],row['fingerprint']) if row else None

    def commit_source_followup(self, message, topic, snapshot, originals, decision, window_minutes):
        """One SQLite transaction: recheck, claim, add source, journal and replay plan."""
        batch = f'source-followup:{message.chat_id}:{message.message_id}'
        own = f'{message.chat_id}:{message.message_id}'
        with self.store._lock:
            connection = self.store.connection
            connection.execute('BEGIN IMMEDIATE')
            try:
                if (self.topic_for_source_followup(message.chat_id,message.sender_id,window_minutes,message.received_at) != topic
                        or self.topic_snapshot(topic) != snapshot):
                    connection.rollback(); return False
                if any((chat,mid) == (message.chat_id,message.message_id) for _,chat,mid in snapshot['sources']):
                    connection.rollback(); return False
                now = self.store.clock().isoformat()
                ref = originals[-1][0]
                connection.execute('INSERT INTO rules_inflight_topics VALUES(?,?,0)', (topic,'single:'+topic))
                connection.execute('INSERT INTO rules_sources VALUES(?,?,?,?)', (topic,ref,message.chat_id,message.message_id))
                connection.execute('UPDATE rules_topics SET last_at=? WHERE topic_id=?', (now,topic))
                lookup = {i:(m.chat_id,m.message_id) for i,m in originals}
                provenance = {k:[dict(chat_id=lookup[i][0],message_id=lookup[i][1]) for i in v.source_ids] for k,v in decision.present.items()}
                cur = connection.execute('''INSERT INTO rules_decisions(topic_id,recorded_at,state,intent_rule,decision_rule,fingerprint,present_sources)
                    VALUES(?,?,?,?,?,?,?)''', (topic,now,decision.state,decision.intent_rule,decision.rule,decision.fingerprint,json.dumps(provenance,separators=(',',':'))))
                if self.plans_for(decision):
                    from .scenario_plans import record_ready
                    record_ready(connection, cur.lastrowid, decision, provenance, gd2_repro=self.gd2_repro,
                                 project_id=self.project_id)
                plan = dict(topic=topic,state=decision.state,intent=decision.intent,intent_rule=decision.intent_rule,rule=decision.rule,
                            present={k:dict(value=v.value,source_ids=list(v.source_ids)) for k,v in decision.present.items()},
                            questions=list(decision.questions),asked_fields=list(decision.asked_fields),
                            sources=[[i,m.chat_id,m.message_id] for i,m in originals])
                connection.execute('INSERT INTO rules_batches VALUES(?,?,?)', (batch,decision.fingerprint,now))
                connection.execute("INSERT INTO rules_batch_groups VALUES(?,0,?,'PLANNED')", (batch,json.dumps(plan,ensure_ascii=False,separators=(',',':'))))
                connection.execute("UPDATE rules_topics SET status='CLOSED',phase='WAITING',attempts=0,attempt_reserved=0 WHERE topic_id=?", (own,))
                connection.execute("UPDATE rules_batch_groups SET status='DONE' WHERE batch_id=? AND ordinal=0", ('source-followup-confirmation:'+own,))
                replay = creation.deferred_message(connection, message.chat_id, message.message_id)
                if replay is not None and replay['state'] != 'done' and (
                        replay['state'] != 'released' or not creation.consume_deferred(
                            connection, message.chat_id, message.message_id, replay['replay_key'],
                            disposition='source_followup')):
                    connection.rollback()
                    return False
                connection.commit()
                return True
            except BaseException:
                connection.rollback()
                raise

    def source_followup_replays(self):
        with self.store._lock:
            return [json.loads(row[0])['sources'][-1][1:] for row in self.store.connection.execute(
                "SELECT plan FROM rules_batch_groups WHERE batch_id LIKE 'source-followup:%' AND ordinal=0 AND status='PLANNED'")]

    def finish_source_followup(self, message, topic, result):
        with self.store._lock, self.store.connection:
            batch = f'source-followup:{message.chat_id}:{message.message_id}'
            self._finish_source_followup_sql(batch, 0, topic, result)

    def _finish_source_followup_sql(self, batch, ordinal, topic, result, *, expected=None, status='DONE'):
        from dataclasses import asdict

        connection = self.store.connection
        row = connection.execute('SELECT plan,status FROM rules_batch_groups WHERE batch_id=? AND ordinal=?',
                                 (batch, ordinal)).fetchone()
        if row is None or (expected is not None and row['status'] != expected):
            raise ValueError('source followup checkpoint changed')
        plan = json.loads(row['plan'])
        plan['result'] = {name:getattr(result,name) for name in ('decision','tier','case_key','issue_number','issue_url','reason')}
        if result.classification is not None:
            plan['result']['classification'] = asdict(result.classification)
        connection.execute("UPDATE rules_batch_groups SET status=?,plan=? WHERE batch_id=? AND ordinal=?",
                           (status, json.dumps(plan,ensure_ascii=False,separators=(',',':')), batch, ordinal))
        connection.execute("DELETE FROM rules_inflight_topics WHERE topic_id=? AND batch_id=?", (topic,'single:'+topic))

    def record_decision(self, topic_id, decision, confidence=None, *, intake=None):
        with self.store._lock, self.store.connection:
            self._record_decision_sql(topic_id, decision, confidence, intake=intake)

    def _record_decision_sql(self, topic_id, decision, confidence=None, *, intake=None):
        import math
        if confidence is not None and (type(confidence) not in (int,float) or not math.isfinite(confidence) or not 0 <= confidence <= 1): raise ValueError('invalid confidence')
        refs = self.sources(topic_id)
        provenance = {}
        for name, field in decision.present.items():
            if not field.source_ids or any(ref not in refs for ref in field.source_ids): raise ValueError('unknown source ref')
            provenance[name] = [{'chat_id': refs[ref][0], 'message_id': refs[ref][1]} for ref in field.source_ids]
        cur = self.store.connection.execute('''INSERT INTO rules_decisions(topic_id,recorded_at,state,intent_rule,decision_rule,fingerprint,present_sources,confidence)
            VALUES(?,?,?,?,?,?,?,?)''', (topic_id,self.store.clock().isoformat(),decision.state,decision.intent_rule,decision.rule,
                                        decision.fingerprint,json.dumps(provenance,separators=(',',':')),confidence))

        if self.plans_for(decision):
            from .scenario_plans import record_ready
            record_ready(self.store.connection, cur.lastrowid, decision, provenance, intake,
                         gd2_repro=self.gd2_repro, project_id=self.project_id)

    def close(self, topic_id, status):
        if status not in ('CLOSED','EXPIRED','ESCALATED'): raise ValueError('invalid terminal state')
        with self.store._lock, self.store.connection:
            return self.store.connection.execute("""UPDATE rules_topics SET status=?
                WHERE topic_id=? AND status='OPEN' AND phase!='CREATE_CLAIMED'""", (status,topic_id)).rowcount == 1

    def save_batch(self, batch_id, fingerprint, plans, pending_updates=(), *, upcoming_handoffs=()):
        if not upcoming_handoffs:
            with self.store._lock, self.store.connection:
                return self._save_batch_sql(batch_id, fingerprint, plans, pending_updates)
        try:
            with self.store.transaction() as connection:
                stored = [dict(plan) for plan in plans]
                if not self._save_batch_sql(batch_id, fingerprint, stored, pending_updates):
                    return False
                for ordinal, intent, receipts in upcoming_handoffs:
                    if not self._save_upcoming_handoff(connection, batch_id, ordinal, intent,
                                                      stored[ordinal], receipts):
                        raise _CreationHandoffChanged
            for ordinal, _, _, _ in pending_updates:
                plans[ordinal]['pending_snapshot'] = stored[ordinal]['pending_snapshot']
            return True
        except _CreationHandoffChanged:
            return False

    def _save_batch_sql(self, batch_id, fingerprint, plans, pending_updates):
        connection = self.store.connection
        if connection.execute('SELECT 1 FROM rules_batches WHERE batch_id=?', (batch_id,)).fetchone():
            return False
        for ordinal,topic,expected,additions in pending_updates:
            if (creation.active_intent_for_topic(connection, topic) is not None
                    or self.topic_snapshot(topic) != expected):
                return False
        for ordinal,topic,expected,additions in pending_updates:
            for ref,chat_id,message_id in additions:
                connection.execute('INSERT INTO rules_sources VALUES(?,?,?,?)', (topic,ref,chat_id,message_id))
            if additions:
                connection.execute('UPDATE rules_topics SET last_at=? WHERE topic_id=?', (self.store.clock().isoformat(),topic))
            plans[ordinal]['pending_snapshot'] = self.topic_snapshot(topic)
        connection.execute('INSERT INTO rules_batches VALUES(?,?,?)', (batch_id,fingerprint,self.store.clock().isoformat()))
        for ordinal,plan in enumerate(plans):
            connection.execute("INSERT INTO rules_batch_groups VALUES(?,?,?,'PLANNED')",
                (batch_id,ordinal,json.dumps(plan,ensure_ascii=False,separators=(',',':'))))
            for key in plan.get('source_keys', ()):
                replay = creation.deferred_message(connection, *key)
                if replay is not None and replay['state']=='released' and replay['replay_key']==batch_id:
                    if not creation.consume_deferred(connection, *key, batch_id, disposition='batch_checkpoint'):
                        raise RulesHalt('creation replay changed before batch checkpoint')
        return True

    def _save_upcoming_handoff(self, connection, batch_id, ordinal, intent, plan, receipts):
        from .classification_log import record_recent_append_outcome
        from .recent_tickets import upcoming_still_proven
        from .rules_evaluation import _source_evidence_id
        from .store import _to_message

        targets = plan.get('targets', ())
        if len(targets) != 1 or plan.get('pending_topic') or targets[0].get('intent_id') != intent:
            return False
        proof = targets[0]
        members = []
        for receipt in receipts:
            key = receipt.chat_id, receipt.message_id
            row = self.store.get(*key)
            if (row is None or row['reply_to_id'] is not None or row['decision'] not in ('classifying','pending_review')
                    or row['received_at'] != receipt.received_at.isoformat()
                    or receipt.proof != proof or receipt.binding.get('repo') != proof['repo']
                    or not self._has_unassigned_creation_source(connection, *key, row)
                    or creation.deferred_message(connection, *key) is not None):
                return False
            member = _to_message(row)
            if receipt.binding.get('source_digest') != _source_evidence_id(member):
                return False
            members.append(member)
        if not upcoming_still_proven(self.store, proof, members, proof['repo']):
            return False
        for member in members:
            connection.execute("""UPDATE messages SET decision='pending_review',reason='rules_creation_deferred',
                attempts=CASE WHEN attempts>0 AND (decision='classifying' OR reason='rules_extract_pending')
                    THEN attempts-1 ELSE attempts END WHERE chat_id=? AND message_id=?""",
                (member.chat_id, member.message_id))
        if not self._handoff_upcoming_group(connection, batch_id, ordinal, intent, receipts):
            return False
        record_recent_append_outcome(self.store, plan, status='deferred', reason='upcoming_ticket')
        return True

    def save_replay_append(self, batch_id, fingerprint, plan, receipts):
        """Make one proven replay group durable before acknowledging its original bundle."""
        from .recent_tickets import upcoming_replay_target
        from .rules_evaluation import _source_evidence_id
        from .store import _to_message

        keys = [tuple(key) for key in plan.get('source_keys', ())]
        targets = plan.get('targets', ())
        if (not receipts or not keys or len(set(keys))!=len(keys) or plan.get('state')!='APPEND'
                or plan.get('authority')!='decide' or plan.get('pending_topic')
                or plan.get('upcoming_replay') is not True or len(targets)!=1 or targets[0].get('basis')!='recent'):
            return False
        with self.store.transaction() as connection:
            first = receipts[0]
            complete = connection.execute("""SELECT chat_id,message_id FROM rules_creation_deferred
                WHERE intent_id=? AND replay_key=? AND bundle_key=?""",
                (first['intent_id'], batch_id, first['bundle_key'])).fetchall()
            if (not first['bundle_key'] or set(map(tuple,complete))!=set(keys)
                    or {(row['chat_id'],row['message_id']) for row in receipts}!=set(keys)
                    or len(receipts)!=len(keys)
                    or connection.execute('SELECT 1 FROM rules_topics WHERE topic_id=?',(batch_id,)).fetchone()):
                return False
            scope = first['intent_id'], first['repo'], first['bundle_key'], first['proof']
            members = []
            origins = set()
            for key in keys:
                row = self.store.get(*key)
                saved = creation.deferred_message(connection, *key)
                if (row is None or row['decision'] not in ('queued','classifying')
                        or not self._has_unassigned_creation_source(connection, *key, row)
                        or saved is None or saved['state']!='released' or saved['disposition']!='issue'
                        or saved['replay_key']!=batch_id or saved['intent_state']!='done'
                        or tuple(saved[name] for name in ('intent_id','repo','bundle_key','proof'))!=scope):
                    return False
                binding = json.loads(saved['binding'])
                member = _to_message(row)
                if (binding.get('kind')!='upcoming' or binding.get('repo')!=scope[1]
                        or binding.get('source_digest')!=_source_evidence_id(member)):
                    return False
                origins.add((binding['batch_id'], binding['batch_ordinal']))
                members.append(member)
            if len(origins)!=1:
                return False
            origin, index = next(iter(origins))
            original = connection.execute("""SELECT g.plan FROM rules_batch_groups g JOIN rules_batches b USING(batch_id)
                WHERE g.batch_id=? AND g.ordinal=? AND g.status='DONE' AND b.fingerprint=?""",
                (origin,index,fingerprint)).fetchone()
            proof = json.loads(first['proof'])
            if (original is None or _upcoming_batch_keys(connection,origin,index,'DONE')!=set(keys)
                    or json.loads(original['plan']).get('targets')!=[proof]
                    or dict(json.loads(original['plan']), targets=targets, upcoming_replay=True)!=plan
                    or upcoming_replay_target(self.store, proof, members, targets[0]['repo'])!=targets[0]):
                return False
            now = self.store.clock().isoformat()
            connection.execute("""INSERT INTO rules_topics(topic_id,source_chat_id,last_at,status,phase)
                VALUES(?,?,?,'OPEN','HOLD')""", (batch_id, members[0].chat_id, now))
            connection.executemany('INSERT INTO rules_sources VALUES(?,?,?,?)',
                                   ((batch_id, ref, *key) for ref,key in enumerate(keys,1)))
            if not self._save_batch_sql(batch_id, fingerprint, [plan], ()):
                raise RulesHalt('creation replay batch changed during handoff')
            for chat_id,message_id in keys:
                connection.execute("""UPDATE messages SET decision='pending_review',
                    reason='rules_creation_replay_checkpoint' WHERE chat_id=? AND message_id=?""",
                    (chat_id,message_id))
                ack = connection.execute("""UPDATE rules_creation_deferred SET disposition='replay_append'
                    WHERE chat_id=? AND message_id=? AND state='done' AND replay_key=?
                      AND disposition='batch_checkpoint'""", (chat_id,message_id,batch_id))
                if ack.rowcount != 1:
                    raise RulesHalt('creation replay receipt changed during handoff')
            return True

    def fallback_replay_append(self, batch_id, ordinal, child_key, *, reserved=False):
        """Record re-routing only after proving the original APPEND made no reservation."""
        status = 'RESERVED' if reserved else 'PLANNED'
        if child_key != f'{batch_id}:upcoming-fallback:{ordinal}':
            return False
        with self.store.transaction() as connection:
            saved = connection.execute("""SELECT plan FROM rules_batch_groups WHERE batch_id=?
                AND ordinal=? AND status=?""", (batch_id,ordinal,status)).fetchone()
            if saved is None:
                return False
            plan = json.loads(saved['plan'])
            if plan.get('upcoming_fallback_batch') is not None:
                return not reserved and plan['upcoming_fallback_batch']==child_key
            keys = plan.get('source_keys', ())
            if not keys:
                return False
            topic = f'{keys[0][0]}:{min(mid for _,mid in keys)}'
            if not _unposted_upcoming_replay(connection,batch_id,ordinal,topic,keys,plan,
                                             fallback=True,group_required=reserved):
                return False
            plan['upcoming_fallback_batch'] = child_key
            saved = connection.execute("""UPDATE rules_batch_groups SET plan=?,status='PLANNED'
                WHERE batch_id=? AND ordinal=? AND status=?""",
                (json.dumps(plan,ensure_ascii=False,separators=(',',':')),batch_id,ordinal,status)).rowcount == 1
            if saved:
                connection.execute("""UPDATE rules_topics SET status='OPEN',last_at=?
                    WHERE topic_id=? AND status='EXPIRED' AND phase='NEW'""",
                    (self.store.clock().isoformat(),topic))
            return saved

    def batch(self, batch_id):
        with self.store._lock:
            header=self.store.connection.execute('SELECT fingerprint FROM rules_batches WHERE batch_id=?',(batch_id,)).fetchone()
            if header is None: return None
            rows=self.store.connection.execute('SELECT ordinal,plan,status FROM rules_batch_groups WHERE batch_id=? ORDER BY ordinal',(batch_id,)).fetchall()
            return header['fingerprint'], [(r['ordinal'],json.loads(r['plan']),r['status']) for r in rows]

    def restart_parent_pull_batch(self, batch_id, original_keys, fingerprint, *, fallback_suffix):
        """Discard unexecuted decide plans, but never replay a completed or uncertain effect."""
        from .classification_log import supersede_parent_pull

        store = self.store
        with store._lock:
            connection = store.connection
            cached = self.batch(batch_id)
            if cached is None:
                return None
            checkpoints,_ = _creation_checkpoints(connection)
            protected = set()
            for ordinal, plan, status in cached[1]:
                if (batch_id,ordinal) in checkpoints or (status in ('DONE','BLOCKED') and
                        creation.intent_for_batch(connection,batch_id,ordinal) is not None):
                    protected.add(ordinal)
                    continue
                if status == 'RESERVED' and plan.get('pull_claimed'):
                    if not restore_unposted_parent_pull(store, batch_id, ordinal):
                        raise RulesHalt('parent pull has an unresolved reservation; Owner inspection required')
                elif status not in ('PLANNED', 'DONE', 'BLOCKED'):
                    raise RulesHalt('parent pull has an unsettled batch group; Owner inspection required')
            old_fingerprint, groups = self.batch(batch_id)
            if any(status == 'BLOCKED' and ordinal not in protected for ordinal, _, status in groups):
                # Keep the guard checkpoint and let intake reject it as in decide.
                return old_fingerprint, groups
            planned = [(ordinal, plan) for ordinal, plan, status in groups if status == 'PLANNED' and ordinal not in protected]
            if not planned:
                return self.batch(batch_id)
            all_keys = [tuple(key) for _, plan, _ in groups for key in plan['source_keys']]
            if (len(all_keys) != len(set(all_keys)) or set(all_keys) != original_keys
                    or set(self.sources(batch_id).values()) != original_keys):
                raise RulesHalt('parent pull batch membership changed; Owner inspection required')
            with connection:
                children = {}
                discarded = {}
                for ordinal, plan in planned:
                    keys = set(map(tuple, plan['source_keys']))
                    child = plan.get('pull_fallback_batch')
                    if child:
                        if child != f'{batch_id}{fallback_suffix}{ordinal}':
                            raise RulesHalt('parent pull retry binding changed; Owner inspection required')
                        state = connection.execute('SELECT status,phase,attempt_reserved FROM rules_topics WHERE topic_id=?',
                                                   (child,)).fetchone()
                        if state is not None:
                            active_child = connection.execute("""SELECT ordinal,status FROM rules_batch_groups
                                WHERE batch_id=? AND status IN ('REPRO','RESERVED','AMBIGUOUS')""", (child,)).fetchall()
                            if any(status=='AMBIGUOUS' or (child,child_ordinal) not in checkpoints
                                   for child_ordinal,status in active_child):
                                raise RulesHalt('parent pull retry has an unsettled effect; Owner inspection required')
                            child_keys = set(self.sources(child).values())
                            delegated = bool(active_child) or state['status'] != 'OPEN' or tuple(state[1:]) == ('HOLD', 0)
                            if not child_keys <= keys or (delegated and child_keys != keys):
                                raise RulesHalt('parent pull retry membership changed; Owner inspection required')
                            children[ordinal] = delegated
                            if active_child:
                                continue  # No restore/discard of an ordinal durably handed to the child.
                    if ordinal not in children or not children[ordinal]:
                        for key in keys:
                            row = connection.execute("""SELECT decision,case_key,group_key,github_called_at,issue_number,issue_url
                                FROM messages WHERE chat_id=? AND message_id=?""", key).fetchone()
                            if (row is None or row[0] not in ('pending_review', 'queued', 'classifying')
                                    or any(item is not None for item in row[1:])):
                                raise RulesHalt('parent pull source is not safe to retry; Owner inspection required')
                    if keys and plan.get('pulled_keys'):
                        _remove_unposted_pull_topic(connection, keys, old_fingerprint)
                    if plan.get('run_id') is not None and keys:
                        mids = discarded.setdefault(plan['run_id'], set())
                        mids.update(mid for _, mid in keys)
                        mids.update(mid for _, mid in plan.get('pulled_keys', ()))

                # A batch with no completed effects or separately owned retry can use
                # its original grouping path, including regrouping across old ordinals.
                finished = any(status == 'DONE' and plan['source_keys'] for _, plan, status in groups)
                if not finished and not children and not protected:
                    supersede_parent_pull(connection, discarded)
                    connection.execute('DELETE FROM rules_batch_groups WHERE batch_id=?', (batch_id,))
                    connection.execute('DELETE FROM rules_batches WHERE batch_id=?', (batch_id,))
                    connection.execute("""UPDATE rules_topics SET phase='HOLD',attempts=0,attempt_reserved=0
                        WHERE topic_id=? AND status='OPEN'""", (batch_id,))
                    return None

                # Preserve completed ordinals. A durable child already owns its
                # sources and will be swept independently, so don't dispatch it twice.
                for run_id, mids in discarded.items():
                    supersede_parent_pull(connection, [run_id], discarded_ids=mids)
                for ordinal, plan in planned:
                    replacement = dict(source_keys=plan['source_keys'], state=plan['state'], authority='decide')
                    status = 'DONE' if children.get(ordinal) or not plan['source_keys'] else 'PLANNED'
                    if plan['source_keys']:
                        replacement['pull_fallback_batch'] = f'{batch_id}{fallback_suffix}{ordinal}'
                    connection.execute('UPDATE rules_batch_groups SET plan=?,status=? WHERE batch_id=? AND ordinal=?',
                                       (json.dumps(replacement, separators=(',', ':')), status, batch_id, ordinal))
                connection.execute('UPDATE rules_batches SET fingerprint=? WHERE batch_id=?',
                                   (fingerprint, batch_id))
            return self.batch(batch_id)

    def claim_topic(self, topic_id, snapshot):
        with self.store._lock, self.store.connection:
            if (creation.active_intent_for_topic(self.store.connection, topic_id) is not None
                    or self.topic_snapshot(topic_id) != snapshot): return False
            return self.store.connection.execute('INSERT OR IGNORE INTO rules_inflight_topics VALUES(?,?,?)',
                                                 (topic_id,'single:'+topic_id,0)).rowcount == 1

    def release_topic(self, topic_id):
        with self.store._lock, self.store.connection:
            return self.store.connection.execute('DELETE FROM rules_inflight_topics WHERE topic_id=? AND batch_id=?',
                                                 (topic_id,'single:'+topic_id)).rowcount == 1

    def transition_group(self, batch_id, ordinal, old, new, *, topic=None, snapshot=None,
                         intent_id: str | None = None,
                         handoff_receipts: Sequence[creation.DeferredReceipt] = ()) -> bool:
        """Legacy edges commit as before. Intent edges join the caller's transaction."""
        if intent_id is not None:
            with self.store._lock:
                return self._transition_intent_group(batch_id,ordinal,old,new,intent_id,handoff_receipts)
        if handoff_receipts or (old,new) not in {('PLANNED','RESERVED'),('RESERVED','DONE'),('RESERVED','AMBIGUOUS'),('RESERVED','BLOCKED')}:
            raise ValueError('invalid batch transition')
        with self.store._lock,self.store.connection:
            if topic is not None and self.topic_snapshot(topic) != snapshot: return False
            if creation.table_exists(self.store.connection) and creation.intent_for_batch(self.store.connection,batch_id,ordinal):
                return False
            changed = self.store.connection.execute('UPDATE rules_batch_groups SET status=? WHERE batch_id=? AND ordinal=? AND status=?',(new,batch_id,ordinal,old)).rowcount == 1
            if changed and topic is not None:
                self.store.connection.execute('INSERT INTO rules_inflight_topics VALUES(?,?,?)', (topic,batch_id,ordinal))
            if changed and new in ('DONE','BLOCKED'):
                self.store.connection.execute('DELETE FROM rules_inflight_topics WHERE batch_id=? AND ordinal=?', (batch_id,ordinal))
            return changed

    def _transition_intent_group(self,batch_id,ordinal,old,new,intent_id,receipts):
        connection = self.store.connection
        creation.require_transaction(connection)
        if (old,new)==('PLANNED','DONE'):
            return self._handoff_upcoming_group(connection,batch_id,ordinal,intent_id,receipts)
        state = {('PLANNED','REPRO'):'parked', ('REPRO','RESERVED'):'posting',
                 ('RESERVED','DONE'):'done', ('RESERVED','BLOCKED'):'escalated',
                 ('RESERVED','AMBIGUOUS'):'ambiguous'}.get((old,new))
        if state is None or receipts:
            raise ValueError('invalid intent-owned batch transition')
        return connection.execute("""UPDATE rules_batch_groups SET status=?
            WHERE batch_id=? AND ordinal=? AND status=? AND EXISTS (
                SELECT 1 FROM rules_creation_intents i WHERE i.intent_id=? AND i.state=?
                  AND i.batch_id=rules_batch_groups.batch_id AND i.batch_ordinal=rules_batch_groups.ordinal)""",
            (new,batch_id,ordinal,old,intent_id,state)).rowcount == 1

    @staticmethod
    def _handoff_upcoming_group(connection,batch_id,ordinal,intent_id,receipts):
        owner=connection.execute("""SELECT i.source_chat_id,i.repo FROM rules_creation_intents i
            JOIN rules_topics t ON t.topic_id=i.topic_id
            WHERE i.intent_id=? AND i.state IN ('parked','issue_proven')
              AND t.status='OPEN' AND t.phase='CREATE_CLAIMED'""",(intent_id,)).fetchone()
        if owner is None or creation.intent_for_batch(connection,batch_id,ordinal) is not None:
            return False
        members=_upcoming_batch_keys(connection,batch_id,ordinal,'PLANNED')
        if not members or not receipts or {(r.chat_id,r.message_id) for r in receipts} != members or len(receipts)!=len(members):
            return False
        bundle = (receipts[0].bundle_key,receipts[0].replay_key)
        if not all(isinstance(key,str) and key for key in bundle):
            return False
        for receipt in receipts:
            binding=receipt.binding
            if (receipt.chat_id!=owner[0] or (receipt.bundle_key,receipt.replay_key)!=bundle
                or binding.get('kind')!='upcoming' or binding.get('batch_id')!=batch_id
                or type(binding.get('batch_ordinal')) is not int or binding['batch_ordinal']!=ordinal
                or str(binding.get('repo','')).lower()!=owner[1].lower()
                or creation.owned_source(connection,receipt.chat_id,receipt.message_id) is not None
                or not connection.execute("""SELECT 1 FROM messages WHERE chat_id=? AND message_id=?
                    AND decision='pending_review' AND case_key IS NULL AND group_key IS NULL AND github_called_at IS NULL
                    AND issue_number IS NULL AND issue_url IS NULL""",(receipt.chat_id,receipt.message_id)).fetchone()):
                return False
        connection.execute('SAVEPOINT creation_handoff')
        try:
            for receipt in receipts:
                creation.insert_deferred(connection,intent_id,receipt)
            if connection.execute("""UPDATE rules_batch_groups SET status='DONE'
                WHERE batch_id=? AND ordinal=? AND status='PLANNED'""",(batch_id,ordinal)).rowcount!=1:
                connection.execute('ROLLBACK TO creation_handoff')
                return False
        except BaseException:
            connection.execute('ROLLBACK TO creation_handoff')
            raise
        finally:
            connection.execute('RELEASE creation_handoff')
        return True

    def block_planned_batch(self, batch_id, *, settle=None):
        """Settle unstarted groups without touching a reserved or ambiguous effect."""
        with self.store._lock, self.store.connection:
            connection=self.store.connection
            blocked = connection.execute("""UPDATE rules_batch_groups AS g
                SET status='BLOCKED' WHERE batch_id=? AND status='PLANNED'
                  AND NOT EXISTS (SELECT 1 FROM rules_batch_groups
                                  WHERE batch_id=? AND status IN ('REPRO','RESERVED','AMBIGUOUS'))""" +
                _exclude_intent_groups(connection) + " RETURNING ordinal,plan",
                (batch_id,batch_id)).fetchall()
            if settle is not None and blocked:
                settle({row['ordinal']: json.loads(row['plan']) for row in blocked})
            return len(blocked)

    def reserve_attempt(self, topic_id, max_retries):
        if type(max_retries) is not int or max_retries < 0: raise ValueError('invalid retry limit')
        with self.store._lock, self.store.connection:
            row = self.store.connection.execute('SELECT attempts,status,attempt_reserved,phase FROM rules_topics WHERE topic_id=?', (topic_id,)).fetchone()
            if (row is None or row['status'] != 'OPEN' or row['phase']=='CREATE_CLAIMED'
                    or row['attempt_reserved'] or row['attempts'] >= max_retries + 1): return None
            attempt = row['attempts'] + 1
            self.store.connection.execute("UPDATE rules_topics SET attempts=?,attempt_reserved=1,phase='HOLD' WHERE topic_id=?", (attempt,topic_id))
            return attempt

    def finish_attempt(self, topic_id, attempt, *, success=False):
        if type(success) is not bool: raise ValueError('invalid attempt result')
        with self.store._lock, self.store.connection:
            return self.store.connection.execute("UPDATE rules_topics SET attempt_reserved=0,attempts=CASE WHEN ? THEN 0 ELSE attempts END,phase=CASE WHEN ? THEN 'WAITING' ELSE 'HOLD' END WHERE topic_id=? AND attempts=? AND attempt_reserved=1 AND phase!='CREATE_CLAIMED'", (success,success,topic_id,attempt)).rowcount == 1

    def hold_topics(self):
        with self.store._lock:
            return [row['topic_id'] for row in self.store.connection.execute("SELECT topic_id FROM rules_topics WHERE status='OPEN' AND phase='HOLD' AND attempt_reserved=0 ORDER BY last_at")]

    def expire_due(self, expiry_days):
        from datetime import datetime
        from .store import _aware
        with self.store._lock, self.store.connection:
            connection = self.store.connection
            rows = connection.execute("SELECT topic_id,last_at FROM rules_topics WHERE status='OPEN' AND phase NOT IN ('LEGACY_REVIEW','CREATE_CLAIMED')").fetchall()
            expired = [r['topic_id'] for r in rows
                       if self.store.clock() - _aware(datetime.fromisoformat(r['last_at'])) >= timedelta(days=expiry_days)
                       and not self._owns_upcoming_replay_batch(connection, r['topic_id'])
                       and not self._awaits_upcoming_fallback_child(connection, r['topic_id'])]
            for topic in expired:
                connection.execute("UPDATE rules_topics SET status='EXPIRED' WHERE topic_id=? AND status='OPEN'", (topic,))
            return len(expired)

    @staticmethod
    def _owns_upcoming_replay_batch(connection, topic):
        if not topic.startswith('batch:'):
            return False
        saved = connection.execute("""SELECT g.plan FROM rules_batch_groups g JOIN rules_topics t ON t.topic_id=g.batch_id
            WHERE g.batch_id=? AND g.ordinal=0 AND g.status IN ('PLANNED','RESERVED') AND t.phase='HOLD'
              AND t.attempt_reserved=0 AND NOT EXISTS (SELECT 1 FROM rules_batch_groups
                                                       WHERE batch_id=g.batch_id AND ordinal<>0)""",
            (topic,)).fetchone()
        if saved is None:
            return False
        plan = json.loads(saved['plan'])
        if plan.get('upcoming_replay') is not True:
            return False
        keys = {tuple(key) for key in plan['source_keys']}
        sources = {tuple(row) for row in connection.execute(
            'SELECT chat_id,message_id FROM rules_sources WHERE topic_id=?', (topic,))}
        receipts = connection.execute("""SELECT chat_id,message_id,intent_id,bundle_key,state,disposition
            FROM rules_creation_deferred WHERE replay_key=?""", (topic,)).fetchall()
        target = plan['targets'][0]
        return bool(keys and sources==keys=={tuple(row)[:2] for row in receipts}
                    and len({row['bundle_key'] for row in receipts})==1
                    and all(row['bundle_key'] and row['intent_id']==target.get('creation_intent_id')
                            and row['state']=='done' and row['disposition']=='replay_append' for row in receipts))

    @staticmethod
    def _awaits_upcoming_fallback_child(connection, topic):
        """Keep exact unplanned fallback state available across a long restart."""
        if connection.execute("SELECT 1 FROM rules_topics WHERE topic_id=? AND phase IN ('NEW','HOLD')",
                              (topic,)).fetchone() is None:
            return False
        staged = connection.execute("""SELECT DISTINCT g.batch_id,g.plan FROM rules_sources s
            JOIN rules_sources own ON own.chat_id=s.chat_id AND own.message_id=s.message_id
            JOIN rules_batch_groups g ON g.batch_id=own.topic_id AND g.ordinal=0 AND g.status='PLANNED'
            WHERE s.topic_id=? AND own.topic_id<>s.topic_id""", (topic,)).fetchall()
        for row in staged:
            batch_id, plan = row['batch_id'], json.loads(row['plan'])
            child = plan.pop('upcoming_fallback_batch', None)
            if child!=f'{batch_id}:upcoming-fallback:0' or plan.get('upcoming_replay') is not True:
                continue
            keys = plan['source_keys']
            if not keys:
                continue
            group = f'{keys[0][0]}:{min(mid for _,mid in keys)}'
            if topic not in (group,child) or connection.execute(
                    'SELECT 1 FROM rules_batches WHERE batch_id=?', (child,)).fetchone():
                continue
            header = connection.execute("""SELECT status,phase,source_chat_id,attempt_reserved FROM rules_topics
                WHERE topic_id=?""", (child,)).fetchone()
            if header is not None:
                status, phase, chat, reserved = header
                sources = {tuple(source) for source in connection.execute(
                    'SELECT chat_id,message_id FROM rules_sources WHERE topic_id=?', (child,))}
                if (status!='OPEN' or phase not in ('NEW','HOLD') or chat!=keys[0][0] or reserved
                        or not sources or not sources.issubset(map(tuple,keys))
                        or connection.execute('SELECT 1 FROM rules_notices WHERE topic_id=?', (child,)).fetchone()):
                    continue
            if _unposted_upcoming_replay(connection,batch_id,0,group,keys,plan,fallback=True,group_required=False):
                return True
        return False

    def reserve_notice(self, topic_id, ops_chat_id, kind, fields=(), *, max_asks_per_field=1, once=False):
        with self.store._lock, self.store.connection:
            if creation.active_intent_for_topic(self.store.connection, topic_id) is not None:
                return None
            return self._reserve_notice_sql(topic_id, ops_chat_id, kind, fields,
                                            max_asks_per_field=max_asks_per_field, once=once)

    def _reserve_notice_sql(self, topic_id, ops_chat_id, kind, fields=(), *, max_asks_per_field=1, once=False):
        if kind not in ('question','escalation','other','error'): raise ValueError('invalid notice kind')
        if type(max_asks_per_field) is not int or max_asks_per_field <= 0: raise ValueError('invalid ask limit')
        fields = tuple(fields)
        if any(not isinstance(f,str) or not f for f in fields) or len(fields) != len(set(fields)): raise ValueError('invalid question fields')
        row = self.store.connection.execute('SELECT * FROM rules_topics WHERE topic_id=?', (topic_id,)).fetchone()
        if row is None or row['status'] != 'OPEN': return None
        if once and self.store.connection.execute('SELECT 1 FROM rules_notices WHERE topic_id=? AND kind=?',(topic_id,kind)).fetchone(): return None
        asked = json.loads(row['asked'])
        if kind == 'question' and ((not fields and row['fallback_asked']) or any(asked.get(f,0) >= max_asks_per_field for f in fields)): return None
        if kind == 'escalation' and self.store.connection.execute("SELECT 1 FROM rules_notices WHERE topic_id=? AND kind='escalation'", (topic_id,)).fetchone(): return None
        if kind == 'error' and self.store.connection.execute("SELECT 1 FROM rules_notices WHERE topic_id=? AND kind='error'", (topic_id,)).fetchone(): return None
        sequence = self.store.connection.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM rules_notices WHERE topic_id=?', (topic_id,)).fetchone()[0]
        self.store.connection.execute("INSERT INTO rules_notices VALUES(?,?,?,?,'reserved',NULL)", (topic_id,sequence,ops_chat_id,kind))
        if kind == 'question':
            for field in fields: asked[field] = asked.get(field, 0) + 1
            self.store.connection.execute('UPDATE rules_topics SET asked=?,fallback_asked=? WHERE topic_id=?', (json.dumps(asked), int(not fields or row['fallback_asked']), topic_id))
        return sequence

    def finish_notice(self, topic_id, sequence, notice_id):
        status = 'sent' if type(notice_id) is int and notice_id > 0 else 'ambiguous'
        with self.store._lock, self.store.connection:
            row=self.store.connection.execute('SELECT ops_chat_id FROM rules_notices WHERE topic_id=? AND sequence=? AND status=?',(topic_id,sequence,'reserved')).fetchone()
            if row is None: return False
            if status=='sent':
                chat=row[0]
                collision=(self.store.connection.execute('SELECT 1 FROM messages WHERE chat_id=? AND message_id=?',(chat,notice_id)).fetchone()
                    or self.store.connection.execute('SELECT 1 FROM rules_notices WHERE ops_chat_id=? AND notice_id=?',(chat,notice_id)).fetchone()
                    or self.store.connection.execute('SELECT 1 FROM group_notices WHERE chat_id=? AND notice_message_id=?',(chat,notice_id)).fetchone())
                if not collision and self.store.connection.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous_confirmations'").fetchone():
                    collision=self.store.connection.execute('SELECT 1 FROM autonomous_confirmations WHERE chat_id=? AND notice_message_id=?',(chat,notice_id)).fetchone()
                if collision: status='ambiguous'
            return self.store.connection.execute('UPDATE rules_notices SET status=?,notice_id=? WHERE topic_id=? AND sequence=? AND status=?', (status,notice_id if status == 'sent' else None,topic_id,sequence,'reserved')).rowcount == 1

    def bind_reply(self, ops_chat_id, reply_to, message_id, expiry_days):
        if type(reply_to) is not int or type(message_id) is not int or reply_to <= 0 or message_id <= 0: return None
        if type(expiry_days) is not int or expiry_days <= 0: raise ValueError('invalid expiry')
        with self.store._lock, self.store.connection:
            return self._bind_reply(ops_chat_id, reply_to, message_id, expiry_days)

    def accept_ops_message(self, message, expiry_days):
        """Atomically persist an actual question reply and its original Telegram identity."""
        if type(message.reply_to_id) is not int or message.reply_to_id <= 0 or type(message.message_id) is not int or message.message_id <= 0: return False
        if type(expiry_days) is not int or expiry_days <= 0: raise ValueError('invalid expiry')
        with self.store.transaction() as connection:
            if self.store.get(message.chat_id, message.message_id) is not None: return False
            active = self.parked_ops_reply(message.chat_id, message.reply_to_id)
            if active is not None:
                return self._defer_creation_message_sql(connection, message, active, True, None)
            binding = self._bind_reply(message.chat_id, message.reply_to_id, message.message_id, expiry_days)
            return bool(binding and self.store._enqueue_sql(message))

    def rebind_released_ops(self, message, receipt, expiry_days):
        """Re-enter the original ops question only while that exact topic is open."""
        if type(expiry_days) is not int or expiry_days <= 0:
            raise ValueError('invalid expiry')
        with self.store.transaction() as connection:
            saved = creation.deferred_message(connection, message.chat_id, message.message_id)
            if saved is None or saved['state'] != 'released' or saved['replay_key'] != receipt['replay_key']:
                return None
            if json.loads(saved['binding']).get('kind') != 'ops_question':
                return None
            proof = json.loads(saved['proof'] or '{}')
            notice = self._sent_question(message.chat_id, message.reply_to_id)
            current = self.store.get(message.chat_id, message.message_id)
            if (current is None or current['reply_to_id'] != message.reply_to_id
                    or notice is None or notice['topic_id'] != saved['topic_id'] or notice['status'] != 'OPEN'
                    or notice['phase'] == 'CREATE_CLAIMED' or proof.get('notice_id') != message.reply_to_id
                    or proof.get('sequence') != notice['sequence']
                    or connection.execute('SELECT 1 FROM rules_inflight_topics WHERE topic_id=?',
                                          (saved['topic_id'],)).fetchone() is not None):
                return None
            binding = self._bind_reply(message.chat_id, message.reply_to_id, message.message_id, expiry_days)
            if binding is None:
                return None
            if not creation.consume_deferred(connection, message.chat_id, message.message_id,
                    saved['replay_key'], disposition='ops_bound'):
                raise RulesHalt('ops replay receipt changed before binding')
            return binding

    def _sent_question(self, ops_chat_id, notice_id):
        from .rules_ops import _ops_notice_identity

        if not _ops_notice_identity(self.store.connection, ops_chat_id, notice_id):
            return None
        return self._question_notice(ops_chat_id, notice_id)

    def _question_notice(self, ops_chat_id, notice_id):
        return self.store.connection.execute('''SELECT t.topic_id,t.last_at,t.status,t.phase,n.sequence FROM rules_notices n
            JOIN rules_topics t ON t.topic_id=n.topic_id
            WHERE n.ops_chat_id=? AND n.notice_id=? AND n.kind='question' AND n.status='sent' ''',
            (ops_chat_id,notice_id)).fetchone()

    def _bind_reply(self, ops_chat_id, reply_to, message_id, expiry_days):
            row = self._question_notice(ops_chat_id, reply_to)
            if row is None or row['phase']=='CREATE_CLAIMED': return None
            if self.store.connection.execute('SELECT 1 FROM rules_inflight_topics WHERE topic_id=?', (row['topic_id'],)).fetchone():
                self.store.connection.execute('INSERT OR IGNORE INTO rules_deferred_ops VALUES(?,?,?)', (ops_chat_id,message_id,row['topic_id']))
                return row['topic_id'],0
            if row['status'] != 'OPEN': return None
            from .store import _aware
            from datetime import datetime
            if self.store.clock() - _aware(datetime.fromisoformat(row['last_at'])) >= timedelta(days=expiry_days):
                self.store.connection.execute("UPDATE rules_topics SET status='EXPIRED' WHERE topic_id=?", (row['topic_id'],))
                return None
            prior = self.store.connection.execute('SELECT topic_id,ref FROM rules_ops_replies WHERE chat_id=? AND message_id=?', (ops_chat_id,message_id)).fetchone()
            if prior:
                return (prior['topic_id'],prior['ref']) if prior['topic_id'] == row['topic_id'] else None
            ref = self.store.connection.execute('SELECT COALESCE(MAX(ref),0)+1 FROM rules_sources WHERE topic_id=?', (row['topic_id'],)).fetchone()[0]
            self.store.connection.execute('INSERT INTO rules_sources VALUES(?,?,?,?)', (row['topic_id'],ref,ops_chat_id,message_id))
            self.store.connection.execute('INSERT INTO rules_ops_replies VALUES(?,?,?,?)', (ops_chat_id,message_id,row['topic_id'],ref))
            self.store.connection.execute('UPDATE rules_topics SET last_at=? WHERE topic_id=?', (self.store.clock().isoformat(),row['topic_id']))
            return row['topic_id'],ref

def local_binding_blockers(connection,tables=None,limit=1000):
    """Local ownership checks; None streams full history, integers retain report budgets."""
    tables=tables or {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    blockers=[]
    def check(code,sql):
        try:
            if connection.execute(sql).fetchone():blockers.append(code)
        except sqlite3.Error:blockers.append('BINDING_SCHEMA_UNKNOWN')
    _check_creation_relations(connection,tables,check)
    if 'code_repro_runtime' in tables or 'code_repro_jobs' in tables:
        from . import runtime_evidence
        try:
            blockers.extend(runtime_evidence.blockers(connection, limit))
        except sqlite3.Error:
            blockers.append('BINDING_SCHEMA_UNKNOWN')
    if 'rules_sources' in tables:
        cross=("AND NOT EXISTS (SELECT 1 FROM rules_ops_replies o WHERE o.topic_id=s.topic_id AND o.ref=s.ref AND o.chat_id=s.chat_id AND o.message_id=s.message_id)" if 'rules_ops_replies' in tables else '')
        check('ORPHAN_RULES_SOURCE',"""SELECT 1 FROM rules_sources s LEFT JOIN rules_topics t ON t.topic_id=s.topic_id
            LEFT JOIN messages m ON m.chat_id=s.chat_id AND m.message_id=s.message_id
            WHERE t.topic_id IS NULL OR m.message_id IS NULL OR typeof(s.ref)!='integer' OR s.ref<=0
            OR (t.source_chat_id!=s.chat_id """+cross+") LIMIT 1")
    for table in ('rules_deferred_ops','rules_ops_replies'):
        if table not in tables:continue
        check('ORPHAN_OPS_BINDING',f'''SELECT 1 FROM {table} d LEFT JOIN rules_topics t ON t.topic_id=d.topic_id
            LEFT JOIN messages m ON m.chat_id=d.chat_id AND m.message_id=d.message_id
            WHERE t.topic_id IS NULL OR m.message_id IS NULL LIMIT 1''')
    if 'rules_deferred_ops' in tables:
        check('MISMATCH_DEFERRED_NOTICE',"""SELECT 1 FROM rules_deferred_ops d JOIN messages m ON m.chat_id=d.chat_id AND m.message_id=d.message_id
            WHERE NOT EXISTS (SELECT 1 FROM rules_notices n WHERE n.topic_id=d.topic_id AND n.ops_chat_id=d.chat_id AND n.notice_id=m.reply_to_id AND n.kind='question' AND n.status='sent') OR
            (SELECT count(*) FROM rules_notices n WHERE n.ops_chat_id=d.chat_id AND n.notice_id=m.reply_to_id AND n.status='sent')!=1 LIMIT 1""")
    if 'rules_notices' in tables:
        check('ORPHAN_RULES_NOTICE',"""SELECT 1 FROM rules_notices n WHERE NOT EXISTS
            (SELECT 1 FROM rules_topics t WHERE t.topic_id=n.topic_id) OR typeof(n.sequence)!='integer' OR n.sequence<=0
            OR typeof(n.ops_chat_id)!='integer' OR n.ops_chat_id=0 OR (n.status='sent' AND (typeof(n.notice_id)!='integer' OR n.notice_id<=0)) LIMIT 1""")
    if 'rules_ops_replies' in tables:
        check('MISMATCH_OPS_SOURCE','''SELECT 1 FROM rules_ops_replies o WHERE NOT EXISTS
            (SELECT 1 FROM rules_sources s WHERE s.topic_id=o.topic_id AND s.ref=o.ref AND s.chat_id=o.chat_id AND s.message_id=o.message_id) LIMIT 1''')
    if 'rules_inflight_topics' in tables:
        check('ORPHAN_INFLIGHT','''SELECT 1 FROM rules_inflight_topics i LEFT JOIN rules_topics t ON t.topic_id=i.topic_id
            WHERE t.topic_id IS NULL OR (i.batch_id='single:'||i.topic_id AND i.ordinal!=0) OR (i.batch_id!='single:'||i.topic_id AND NOT EXISTS
            (SELECT 1 FROM rules_batch_groups g WHERE g.batch_id=i.batch_id AND g.ordinal=i.ordinal)) LIMIT 1''')
    if 'rules_batch_groups' in tables:
        check('ORPHAN_BATCH_GROUP','''SELECT 1 FROM rules_batch_groups g WHERE NOT EXISTS
            (SELECT 1 FROM rules_batches b WHERE b.batch_id=g.batch_id) LIMIT 1''')
    for table,keys in (('rules_readonly_notices',('chat_id','message_id')),('rules_comments',('chat_id','message_id')),
                       ('rules_lifecycle_questions',('chat_id','source_id')),('rules_lifecycle_answers',('chat_id','source_id'))):
        if table in tables:
            check('ORPHAN_SOURCE_LEDGER',f'''SELECT 1 FROM {table} l WHERE NOT EXISTS
                (SELECT 1 FROM messages m WHERE m.chat_id=l.{keys[0]} AND m.message_id=l.{keys[1]}) LIMIT 1''')
    if 'rules_append_completions' in tables:
        check('ORPHAN_APPEND_COMPLETION','''SELECT 1 FROM rules_append_completions a WHERE NOT EXISTS
            (SELECT 1 FROM rules_comments c WHERE c.chat_id=a.chat_id AND c.message_id=a.message_id AND c.status='done')
            OR NOT EXISTS (SELECT 1 FROM rules_topics t WHERE t.topic_id=a.topic_id) LIMIT 1''')
    if 'rules_lifecycle_questions' in tables:
        check('ORPHAN_LIFECYCLE_QUESTION','''SELECT 1 FROM rules_lifecycle_questions q WHERE NOT EXISTS
            (SELECT 1 FROM rules_topics t WHERE t.topic_id=q.topic_id) OR NOT EXISTS
            (SELECT 1 FROM rules_batch_groups g WHERE g.batch_id=q.batch_id AND g.ordinal=q.ordinal) LIMIT 1''')
    if 'rules_lifecycle_answers' in tables:
        q=("EXISTS (SELECT 1 FROM rules_lifecycle_questions q WHERE q.chat_id=a.chat_id AND q.source_id=a.source_id)" if 'rules_lifecycle_questions' in tables else '0')
        e=("EXISTS (SELECT 1 FROM rules_related_episodes e WHERE e.chat_id=a.chat_id AND e.answer_id=a.answer_id)" if 'rules_related_episodes' in tables else '0')
        check('ORPHAN_LIFECYCLE_ANSWER',f'SELECT 1 FROM rules_lifecycle_answers a WHERE NOT ({q} OR {e}) LIMIT 1')
    if 'rules_related_episodes' in tables:
        check('ORPHAN_RELATED_EPISODE','''SELECT 1 FROM rules_related_episodes e WHERE NOT EXISTS
            (SELECT 1 FROM messages m WHERE m.chat_id=e.chat_id AND m.message_id=e.source_id) OR NOT EXISTS
            (SELECT 1 FROM rules_lifecycle_answers a WHERE a.chat_id=e.chat_id AND a.answer_id=e.answer_id) LIMIT 1''')
    for table in ('rules_legacy_transitions','rules_legacy_releases'):
        if table in tables:
            check('ORPHAN_TRANSITION_RELEASE',f'''SELECT 1 FROM {table} l WHERE NOT EXISTS
                (SELECT 1 FROM messages m WHERE m.chat_id=l.chat_id AND m.message_id=l.message_id) OR NOT EXISTS
                (SELECT 1 FROM rules_sources s JOIN rules_topics t ON t.topic_id=s.topic_id
                 WHERE s.chat_id=l.chat_id AND s.message_id=l.message_id) LIMIT 1''')
    if 'rules_legacy_releases' in tables:
        check('ORPHAN_RELEASE','''SELECT 1 FROM rules_legacy_releases r WHERE NOT EXISTS
            (SELECT 1 FROM rules_legacy_transitions t WHERE t.chat_id=r.chat_id AND t.message_id=r.message_id) LIMIT 1''')
    if 'rules_analysis_review_members' in tables:
        check('ORPHAN_ANALYSIS_MEMBER','''SELECT 1 FROM rules_analysis_review_members m WHERE NOT EXISTS
            (SELECT 1 FROM rules_analysis_reviews r WHERE r.review_id=m.review_id) OR NOT EXISTS
            (SELECT 1 FROM messages s WHERE s.chat_id=m.chat_id AND s.message_id=m.message_id) LIMIT 1''')
    def rows(table,columns):
        try:
            json_columns={'plan','receipt','recurrence_keys','source_keys'}
            selected=','.join(f'CASE WHEN length(CAST({column} AS BLOB))<=262144 THEN {column} ELSE NULL END' if column in json_columns else column for column in columns.split(','))
            if limit is None:
                def stream():
                    try:
                        yield from connection.execute('SELECT '+selected+' FROM '+table)
                    except sqlite3.Error:blockers.append('BINDING_SCHEMA_UNKNOWN')
                return stream()
            result=[];used=0
            for index,row in enumerate(connection.execute('SELECT '+selected+' FROM '+table+' LIMIT ?',(limit+1,))):
                used+=sum(len(v.encode('utf8')) for v in row if isinstance(v,str))
                if index>=limit or used>8*1024*1024:blockers.append('BINDING_VALIDATION_TRUNCATED');break
                result.append(row)
            return result
        except sqlite3.Error:
            blockers.append('BINDING_SCHEMA_UNKNOWN');return []
    def decode(raw):
        from .legacy_preflight import _json
        return _json(raw)
    if 'rules_analysis_reviews' in tables:
        from .rules_analysis import load,source_bindings_valid
        for ident,raw in rows('rules_analysis_reviews','review_id,receipt'):
            try:
                value=decode(raw)
                found=connection.execute('SELECT g.plan,b.fingerprint FROM rules_batch_groups g JOIN rules_batches b ON b.batch_id=g.batch_id WHERE g.batch_id=? AND g.ordinal=?',
                    (value['batch_id'],value['ordinal'])).fetchone()
                if not found or load(connection,decode(found[0]),found[1])!=value or not source_bindings_valid(connection,value):raise ValueError()
            except (ValueError,TypeError,KeyError,IndexError,UnicodeError,sqlite3.Error):blockers.append('ANALYSIS_RECEIPT_MISMATCH')
    if 'rules_related_receipts' in tables:
        plan_hashes={};missing=object()
        if 'rules_batch_groups' in tables:
            for raw, in rows('rules_batch_groups','plan'):
                try:
                    value=decode(raw);sha=hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
                    # Retain only receipt identity evidence, never whole historical plans.
                    plan_hashes[sha]=value.get('source_keys',missing) if isinstance(value,dict) else missing
                except (ValueError,TypeError):blockers.append('MALFORMED_BINDING_RECORD')
        for chat,repo,parent,sha,recurrence,source in rows('rules_related_receipts','chat_id,repo,parent_number,plan_hash,recurrence_keys,source_keys'):
            try:
                keys=decode(source);recurring=decode(recurrence)
                episode=connection.execute('SELECT source_id,answer_id FROM rules_related_episodes WHERE chat_id=? AND repo=? COLLATE NOCASE AND parent_number=?',(chat,repo,parent)).fetchone()
                if keys!=plan_hashes.get(sha,missing) or not recurring or not episode or any(k not in keys for k in recurring):raise ValueError()
            except (ValueError,TypeError,KeyError,sqlite3.Error):blockers.append('RELATED_RECEIPT_MISMATCH')
    blockers.extend(_lifecycle_relation_blockers(connection,tables,full_scan=limit is None))
    return sorted(set(blockers))

def _proven_closed_chat_sources(connection):
    """Recognize the existing completed CHAT checkpoint, never arbitrary closed-topic bindings."""
    from .legacy_preflight import _json
    tables={row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {'rules_batch_groups','rules_batches','rules_topics','rules_sources','rules_decisions'}<=tables:return set()
    recoverable={(batch,ordinal) for batch,ordinal,status in _recoverable_batch_groups(connection) if status=='DONE'}
    proven=set()
    rows=connection.execute("""SELECT g.batch_id,g.ordinal,g.plan,g.status,b.fingerprint FROM rules_batch_groups g
        JOIN rules_batches b ON b.batch_id=g.batch_id WHERE g.status IN ('RESERVED','DONE')""")
    for batch,ordinal,raw,status,fingerprint in rows:
        try:
            plan=_json(raw);snapshot=plan.get('pending_snapshot');topic=plan.get('pending_topic')
            if plan.get('state')!='CHAT' or not topic or not isinstance(snapshot,dict):continue
            if status=='RESERVED' and (batch,ordinal) not in recoverable:continue
            current=connection.execute('SELECT status,last_at,asked,fallback_asked FROM rules_topics WHERE topic_id=?',(topic,)).fetchone()
            sources=[list(row) for row in connection.execute('SELECT ref,chat_id,message_id FROM rules_sources WHERE topic_id=? ORDER BY ref',(topic,))]
            if (not current or current[0]!='CLOSED' or snapshot.get('status')!='OPEN'
                    or sources!=snapshot.get('sources') or tuple(current[1:])!=(snapshot.get('last_at'),snapshot.get('asked'),snapshot.get('fallback_asked'))):continue
            if not connection.execute("SELECT 1 FROM rules_decisions WHERE topic_id=? AND state='CHAT' AND fingerprint=? AND decision_rule=?",(topic,fingerprint,plan['rule'])).fetchone():continue
            keys=plan['source_keys'];members={(chat,mid) for _,chat,mid in sources}
            if not keys or any(tuple(key) not in members or not connection.execute("SELECT 1 FROM messages WHERE chat_id=? AND message_id=? AND decision='chat' AND reason=?",(*key,plan['rule'])).fetchone() for key in keys):continue
            for _,chat,mid in sources:
                row=connection.execute('SELECT decision,github_called_at,issue_number,issue_url FROM messages WHERE chat_id=? AND message_id=?',(chat,mid)).fetchone()
                if row and row[0]=='pending_review' and all(value is None for value in row[1:]):proven.add((chat,mid))
        except (ValueError,TypeError,KeyError,sqlite3.Error):continue
    return proven


def _lifecycle_relation_blockers(connection,tables,*,full_scan=False):
    """Question-backed A/B and direct related episodes have different durable authority proofs."""
    from .legacy_preflight import _json
    blockers=[];questions={}
    if 'rules_lifecycle_questions' in tables:
        try:
            query='''SELECT chat_id,source_id,
                CASE WHEN length(topic_id)<=1000 THEN topic_id END,parent_number,
                CASE WHEN length(repo)<=200 THEN repo END,plan_id,fingerprint,batch_id,ordinal,
                CASE WHEN length(evidence_answer)<=2000 THEN evidence_answer END,
                CASE WHEN length(recurrence_answer)<=2000 THEN recurrence_answer END,
                CASE WHEN length(question)<=2000 THEN question END
                FROM rules_lifecycle_questions'''
            if full_scan:rows=connection.execute(query)
            else:
                rows=connection.execute(query+' LIMIT 1001').fetchall()
                if len(rows)>1000:blockers.append('LIFECYCLE_VALIDATION_TRUNCATED')
                rows=rows[:1000]
            for row in rows:
                chat,source,topic,parent,repo,planid,fp,batch,ordinal,evidence,recurrence,question_text=row
                try:
                    saved=connection.execute('SELECT g.plan,b.fingerprint FROM rules_batch_groups g JOIN rules_batches b ON b.batch_id=g.batch_id WHERE g.batch_id=? AND g.ordinal=?',(batch,ordinal)).fetchone()
                    if not saved:raise ValueError()
                    plan=_json(saved[0]);targets=[p for p in plan.get('targets',[]) if p.get('chat_id')==chat and p.get('reply_message_id')==source]
                    expected_topic=plan.get('pending_topic') or f"{plan['source_keys'][0][0]}:{min(k[1] for k in plan['source_keys'])}"
                    if (plan.get('state') not in ('LIFECYCLE_QUESTION','RELATED') or fp!=saved[1]
                            or planid!=readonly_plan_id(batch,ordinal,fp,plan) or topic!=expected_topic
                            or len(targets)!=1 or targets[0]['number']!=parent
                            or question_text!=plan.get('lifecycle_question') or not isinstance(question_text,str) or not question_text
                            or evidence!=plan.get('lifecycle_evidence_answer') or recurrence!=plan.get('lifecycle_recurrence_answer')
                            or not isinstance(repo,str) or not isinstance(evidence,str) or not evidence or not isinstance(recurrence,str) or not recurrence):raise ValueError()
                    # The plan retains the original Reply target even when the question binds a later episode.
                    # Episode-notice aliases resolve to their durable source, not a synthetic Telegram message.
                    target=targets[0];origin=target.get('recurrence_origin_number',parent)
                    target_source=target.get('target_source_id',target.get('reply_to_id'))
                    original=connection.execute('SELECT issue_number,issue_url FROM messages WHERE chat_id=? AND message_id=?',
                        (chat,target_source)).fetchone()
                    if (not original or original[0]!=origin
                            or original[1]!=f'https://github.com/{repo}/issues/{origin}'):raise ValueError()
                    notice=connection.execute("SELECT kind,status,notice_id,ops_chat_id FROM rules_notices WHERE topic_id=? AND kind='question' AND status='sent'",(topic,)).fetchone()
                    from .ticket_status import sent_notice_identity
                    if notice:
                        from .rules_ops import _ops_notice_identity
                        if not _ops_notice_identity(connection,notice[3],notice[2]):raise ValueError()
                        notice_chat=notice[3]
                    else:
                        notice=connection.execute("SELECT kind,status,notice_message_id FROM group_notices WHERE chat_id=? AND message_id=?",(chat,source)).fetchone()
                        if not notice or notice[0]!='LIFECYCLE_QUESTION' or notice[1]!='sent' or not sent_notice_identity(connection,chat,notice[2]):raise ValueError()
                        notice_chat=chat
                    questions[(chat,source)]=(evidence,recurrence,notice[2],notice_chat)
                except (ValueError,TypeError,KeyError,sqlite3.Error):blockers.append('LIFECYCLE_QUESTION_MISMATCH')
        except sqlite3.Error:blockers.append('BINDING_SCHEMA_UNKNOWN')
    if 'rules_lifecycle_answers' in tables:
        try:
            query='SELECT chat_id,source_id,answer_id,choice FROM rules_lifecycle_answers'
            if full_scan:rows=connection.execute(query)
            else:
                rows=connection.execute(query+' LIMIT 1001').fetchall()
                if len(rows)>1000:blockers.append('LIFECYCLE_VALIDATION_TRUNCATED')
                rows=rows[:1000]
            for chat,source,answer,choice in rows:
                try:
                    if choice not in ('evidence','recurrence'):raise ValueError()
                    question=questions.get((chat,source))
                    answer_chat=question[3] if question else chat
                    message=connection.execute('''SELECT reply_to_id,is_forward,
                        CASE WHEN length(text)<=2000 THEN text END FROM messages WHERE chat_id=? AND message_id=?''',(answer_chat,answer)).fetchone()
                    if not message:raise ValueError()
                    if question:
                        expected=question[0] if choice=='evidence' else question[1]
                        if message[0]!=question[2] or message[1] or not isinstance(message[2],str) or message[2].strip()!=expected:raise ValueError()
                    else:
                        # No question is valid only for host-grounded direct recurrence, bound by its related receipt.
                        if connection.execute('SELECT 1 FROM rules_lifecycle_questions WHERE chat_id=? AND source_id=?',(chat,source)).fetchone():raise ValueError()
                        episode=connection.execute('''SELECT e.parent_number,r.source_keys,r.recurrence_keys FROM rules_related_episodes e
                            JOIN rules_related_receipts r ON r.chat_id=e.chat_id AND r.repo=e.repo COLLATE NOCASE AND r.parent_number=e.parent_number
                            WHERE e.chat_id=? AND e.source_id=? AND e.answer_id=?''',(chat,answer,answer)).fetchone()
                        if choice!='recurrence' or not episode:raise ValueError()
                        keys=_json(episode[1]);recurring=_json(episode[2])
                        if [chat,source] not in keys or [chat,answer] not in recurring:raise ValueError()
                except (ValueError,TypeError,KeyError,sqlite3.Error):blockers.append('LIFECYCLE_ANSWER_MISMATCH')
        except sqlite3.Error:blockers.append('BINDING_SCHEMA_UNKNOWN')
    return blockers


def _check_creation_relations(connection, tables, check):
    """Check identity independently of SQLite foreign_keys and index settings."""
    if 'rules_topics' in tables:
        owner = (f"""NOT EXISTS (SELECT 1 FROM rules_creation_intents i WHERE i.topic_id=t.topic_id
            AND i.state IN {creation.ACTIVE_STATES_SQL})""" if 'rules_creation_intents' in tables else '1')
        check('UNOWNED_CREATION_TOPIC', f"""SELECT 1 FROM rules_topics t
            WHERE t.phase='CREATE_CLAIMED' AND {owner} LIMIT 1""")
    if 'rules_batch_groups' in tables:
        owner = ("""NOT EXISTS (SELECT 1 FROM rules_creation_intents i WHERE i.batch_id=g.batch_id
            AND i.batch_ordinal=g.ordinal AND i.state='parked')""" if 'rules_creation_intents' in tables else '1')
        check('UNOWNED_REPRO_GROUP', f"""SELECT 1 FROM rules_batch_groups g
            WHERE g.status='REPRO' AND {owner} LIMIT 1""")

    if 'rules_creation_intents' in tables and connection.execute('SELECT 1 FROM rules_creation_intents LIMIT 1').fetchone():
        check('INVALID_CREATION_TOPIC', f"""SELECT 1 FROM rules_creation_intents i WHERE NOT EXISTS (
            SELECT 1 FROM rules_topics t JOIN rules_sources s ON s.topic_id=t.topic_id AND s.ref=1
            WHERE t.topic_id=i.topic_id AND t.source_chat_id=i.source_chat_id
              AND s.chat_id=i.source_chat_id AND s.message_id=i.anchor_message_id AND (
                (i.state IN {creation.ACTIVE_STATES_SQL} AND t.status='OPEN' AND t.phase='CREATE_CLAIMED') OR
                (i.state='done' AND t.status='CLOSED' AND t.phase='WAITING') OR
                (i.state='escalated' AND t.status='ESCALATED' AND t.phase='WAITING'))) LIMIT 1""")
        if 'rules_batch_groups' in tables:
            check('INVALID_CREATION_GROUP', """SELECT 1 FROM rules_creation_intents i
                WHERE i.batch_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM rules_batch_groups g WHERE g.batch_id=i.batch_id AND g.ordinal=i.batch_ordinal AND (
                    (i.state='parked' AND g.status='REPRO') OR
                    (i.state IN ('posting','issue_proven') AND g.status='RESERVED') OR
                    (i.state='ambiguous' AND g.status IN ('RESERVED','AMBIGUOUS')) OR
                    (i.state='done' AND g.status='DONE') OR (i.state='escalated' AND g.status='BLOCKED'))) LIMIT 1""")
        else:
            check('INVALID_CREATION_GROUP', 'SELECT 1 FROM rules_creation_intents WHERE batch_id IS NOT NULL LIMIT 1')
        check('MISSING_CREATION_JOB', """SELECT 1 FROM rules_creation_intents i WHERE NOT EXISTS (
            SELECT 1 FROM code_repro_jobs j WHERE j.kind='create' AND j.intent_id=i.intent_id
            AND (i.state='parked' OR j.status='done')) LIMIT 1""")
        check('MISSING_CREATION_ANCHOR', f"""SELECT 1 FROM rules_creation_intents i
            WHERE i.state IN {creation.ACTIVE_STATES_SQL} AND NOT EXISTS (
                SELECT 1 FROM rules_creation_sources s WHERE s.intent_id=i.intent_id AND s.ref=1 AND s.role='current'
                AND s.chat_id=i.source_chat_id AND s.message_id=i.anchor_message_id AND s.owned=1) LIMIT 1""")
    if 'rules_creation_sources' in tables and connection.execute('SELECT 1 FROM rules_creation_sources LIMIT 1').fetchone():
        check('INVALID_CREATION_SOURCE', f"""SELECT 1 FROM rules_creation_sources s
            LEFT JOIN rules_creation_intents i ON i.intent_id=s.intent_id
            LEFT JOIN messages m ON m.chat_id=s.chat_id AND m.message_id=s.message_id
            WHERE i.intent_id IS NULL OR m.message_id IS NULL OR (s.owned=1 AND (
                i.state NOT IN {creation.ACTIVE_STATES_SQL}
                OR NOT EXISTS (SELECT 1 FROM rules_sources r WHERE r.topic_id=i.topic_id AND r.ref=s.ref
                    AND r.chat_id=s.chat_id AND r.message_id=s.message_id)
                OR (s.role!='ops' AND s.chat_id!=i.source_chat_id)
                OR (s.role='ops' AND NOT EXISTS (
                    SELECT 1 FROM rules_ops_replies o JOIN rules_notices n ON n.topic_id=o.topic_id
                    WHERE o.topic_id=i.topic_id AND o.ref=s.ref AND o.chat_id=s.chat_id AND o.message_id=s.message_id
                      AND n.ops_chat_id=s.chat_id AND n.kind='question' AND n.status='sent'
                      AND n.notice_id=m.reply_to_id)))) LIMIT 1""")
    if 'rules_creation_deferred' in tables and connection.execute('SELECT 1 FROM rules_creation_deferred LIMIT 1').fetchone():
        check('INVALID_CREATION_DEFERRED_OWNER', f"""SELECT 1 FROM rules_creation_deferred d
            LEFT JOIN rules_creation_intents i ON i.intent_id=d.intent_id
            LEFT JOIN messages m ON m.chat_id=d.chat_id AND m.message_id=d.message_id
            WHERE i.intent_id IS NULL OR m.message_id IS NULL OR
                (d.state='waiting' AND (i.state NOT IN {creation.ACTIVE_STATES_SQL} OR m.decision!='pending_review')) OR
                (d.state='released' AND m.decision NOT IN ('queued','classifying')) OR
                (d.state IN ('released','done') AND (i.state NOT IN ('done','escalated') OR
                    typeof(d.replay_key)!='text' OR length(d.replay_key)=0)) OR
                (d.state IN ('waiting','released') AND (m.github_called_at IS NOT NULL OR m.issue_number IS NOT NULL
                    OR m.issue_url IS NOT NULL OR m.case_key IS NOT NULL OR m.group_key IS NOT NULL OR EXISTS (
                        SELECT 1 FROM rules_creation_sources s
                        WHERE s.chat_id=d.chat_id AND s.message_id=d.message_id AND s.owned=1))) LIMIT 1""")
    if 'code_repro_jobs' in tables and connection.execute('SELECT 1 FROM code_repro_jobs LIMIT 1').fetchone():
        check('MISMATCH_CREATION_JOB', """SELECT 1 FROM code_repro_jobs j WHERE j.kind='create' AND NOT EXISTS (
            SELECT 1 FROM rules_creation_intents i WHERE i.intent_id=j.intent_id AND i.repo=j.repo COLLATE NOCASE
            AND i.batch_id IS j.batch_id AND i.batch_ordinal IS j.batch_ordinal) LIMIT 1""")
        check('ORPHAN_REPRO_APPEND', """SELECT 1 FROM code_repro_jobs j WHERE j.kind='followup' AND NOT EXISTS (
            SELECT 1 FROM messages m WHERE m.chat_id=j.append_chat_id AND m.message_id=j.append_message_id) LIMIT 1""")
        check('MISSING_REPRO_RUN', """SELECT 1 FROM code_repro_jobs j WHERE j.status='done' AND
            (SELECT count(*) FROM code_repro_runs r WHERE r.job_id=j.job_id)!=1 LIMIT 1""")
        check('MULTIPLE_REPRO_EPOCHS', """SELECT 1 FROM code_repro_jobs WHERE status='running'
            LIMIT 1 OFFSET 1""")
    if 'code_repro_runs' in tables and connection.execute('SELECT 1 FROM code_repro_runs LIMIT 1').fetchone():
        check('INVALID_REPRO_RUN', """SELECT 1 FROM code_repro_runs r WHERE NOT EXISTS (
            SELECT 1 FROM code_repro_jobs j WHERE j.job_id=r.job_id AND j.status='done'
            AND j.worker_epoch=r.worker_epoch AND j.repo=r.repo COLLATE NOCASE
            AND (j.kind='create' OR j.issue_number=r.issue_number)
            AND (r.outcome='worker_crash')=(j.crash_attempts=2)) LIMIT 1""")
    if 'code_repro_tool_calls' in tables and connection.execute('SELECT 1 FROM code_repro_tool_calls LIMIT 1').fetchone():
        check('ORPHAN_REPRO_TOOL_CALL', """SELECT 1 FROM code_repro_tool_calls t WHERE NOT EXISTS (
            SELECT 1 FROM code_repro_jobs j WHERE j.job_id=t.job_id) LIMIT 1""")
