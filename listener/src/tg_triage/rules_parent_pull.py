"""Parent-pull selection, reservation, context fitting, and settlement for rules-based intake."""
from . import rules
from . import classification_log
from .decision_rules import (
    PARENT_PULL_WINDOW_SECONDS, REPLY_CHAT_RULE, is_link_only, parent_pull_eligible,
    parent_pull_filter_allowed, parent_pull_ready_ids,
)
from . import rules_evaluation


_PARENT_PULL_ASSIGNMENT = ('case_key', 'group_key', 'issue_number', 'issue_url', 'github_called_at')
_PARENT_PULL_UNASSIGNED = ' AND '.join(f'm.{key} IS NULL' for key in _PARENT_PULL_ASSIGNMENT)
_PARENT_PULL_OPEN = """EXISTS (
    SELECT 1 FROM rules_sources s JOIN rules_topics t ON t.topic_id=s.topic_id
    WHERE s.chat_id=m.chat_id AND s.message_id=m.message_id AND t.status='OPEN'
)"""
_NO_PARENT_PULL_CHILD = ':no-parent-pull:'
_NO_PARENT_PULL_RULE = 'rules_parent_pull_no_retry'


def _parent_pull_content_filtered(snapshot, message, *, historical):
    """J1/J3 evaluate text independently of the ordinary prefilter scope."""
    from .decision_rules import has_github_pr_or_issue_link

    text = message.text or ''
    if not historical and has_github_pr_or_issue_link(text):
        return True
    return (snapshot.merge_word_text(text) or snapshot.prefilter_text(text) or is_link_only(text)
            or (historical and snapshot.chat_only_text(text)))


def _pull_parents(pipeline, sources):
    """Read one hop of settled F2 history. This does not claim any messages."""
    from .decision_rules import TEAM_RULE
    from .store import _aware, _to_message

    if not sources or not rules_evaluation._decide_applies(pipeline, sources[0].chat_id):
        return [], {}
    snapshot = pipeline.rules_snapshot
    replies = [m for m in sources if m.reply_to_id is not None and not m.is_forward
               and not rules.COMMAND.match(m.text or '')
               and not _parent_pull_content_filtered(snapshot, m, historical=False)]
    if not replies:
        return [], {}
    chat_replies = rules_evaluation._chat_reply_ids(pipeline, sources)
    banter = rules_evaluation._banter_history(pipeline, sources)
    filters = {m.message_id: rules_evaluation._local_rule(snapshot, [m], banter, chat_replies) for m in sources}
    if any(not parent_pull_filter_allowed(rule) for rule in filters.values()):
        return [], {}
    original_ids = {m.message_id for m in sources}
    pulled = {}
    reply_pulls = {}
    store = pipeline.store
    with store._lock:
        connection = store.connection
        for reply in replies:
            if reply.reply_to_id in original_ids or reply.reply_to_id >= reply.message_id:
                continue
            parent = connection.execute(f"""SELECT m.*, {_PARENT_PULL_OPEN} AS in_open_topic
                FROM messages m WHERE chat_id=? AND message_id=?""", (reply.chat_id, reply.reply_to_id)).fetchone()
            if parent is None:
                continue
            parent_message = _to_message(parent)
            age = (_aware(reply.received_at) - _aware(parent_message.received_at)).total_seconds()
            if not parent_pull_eligible(parent['decision'], parent['reason'], age,
                                        forwarded=parent['is_forward'], open_topic=parent['in_open_topic'],
                                        assigned=any(parent[key] is not None for key in _PARENT_PULL_ASSIGNMENT)):
                continue
            if _parent_pull_content_filtered(snapshot, parent_message, historical=True):
                continue
            topics = connection.execute("""SELECT t.topic_id FROM rules_sources s
                JOIN rules_topics t ON t.topic_id=s.topic_id
                JOIN rules_decisions d ON d.id=(SELECT MAX(id) FROM rules_decisions WHERE topic_id=t.topic_id)
                WHERE s.chat_id=? AND s.message_id=? AND t.source_chat_id=s.chat_id AND t.status='CLOSED'
                    AND d.state='CHAT' AND d.decision_rule=? LIMIT 2""",
                (reply.chat_id, reply.reply_to_id, TEAM_RULE)).fetchall()
            selected = {parent_message.message_id: parent_message}
            if len(topics) == 1 and parent_message.sender_id is not None:
                rows = connection.execute(f"""SELECT m.* FROM rules_sources s JOIN messages m
                    ON m.chat_id=s.chat_id AND m.message_id=s.message_id
                    WHERE s.topic_id=? AND s.chat_id=? AND m.sender_id=?
                        AND m.decision='chat' AND m.reason=? AND m.is_forward=0
                        AND {_PARENT_PULL_UNASSIGNED} AND NOT {_PARENT_PULL_OPEN}""",
                    (topics[0]['topic_id'], reply.chat_id, parent_message.sender_id, TEAM_RULE))
                for row in rows:
                    if row['message_id'] not in original_ids:
                        candidate = _to_message(row)
                        if not _parent_pull_content_filtered(snapshot, candidate, historical=True):
                            selected[candidate.message_id] = candidate
            pulled.update(selected)
            reply_pulls[reply.message_id] = sorted(selected)
    if any(rule == REPLY_CHAT_RULE and mid not in reply_pulls for mid, rule in filters.items()):
        return [], {}
    if len(sources) + len(pulled) > pipeline.config.aggregation.max_messages_per_window:
        return [], {}
    return list(pulled.values()), reply_pulls


def _claim_pulled_source(connection, key):
    from .decision_rules import TEAM_RULE
    from .rules_pending_store import PARENT_PULL_CLAIM

    return connection.execute(f"""UPDATE messages AS m SET reason=?
        WHERE m.chat_id=? AND m.message_id=? AND m.decision='chat' AND m.reason=?
            AND m.is_forward=0 AND {_PARENT_PULL_UNASSIGNED} AND NOT {_PARENT_PULL_OPEN}""",
        (PARENT_PULL_CLAIM, *key, TEAM_RULE)).rowcount == 1


def _reserve_pulled_group(store, batch_id, ordinal, plan, topic, first):
    """Claim the historical rows and their topic membership in one transaction."""
    import json

    with store._lock, store.connection:
        connection = store.connection
        if not all(_claim_pulled_source(connection, key) for key in plan['pulled_keys']):
            connection.rollback()
            return False
        cursor = connection.execute("""UPDATE rules_batch_groups SET status='RESERVED',plan=?
            WHERE batch_id=? AND ordinal=? AND status='PLANNED'""",
            (json.dumps(dict(plan, pull_claimed=True), ensure_ascii=False, separators=(',', ':')), batch_id, ordinal))
        if cursor.rowcount != 1:
            connection.rollback()
            return False
        now = store.clock().isoformat()
        anchor = (first.chat_id, first.message_id)
        connection.execute("""INSERT OR IGNORE INTO rules_topics(topic_id,source_chat_id,last_at,status)
            VALUES(?,?,?,'OPEN')""", (topic, first.chat_id, now))
        owner = connection.execute('SELECT source_chat_id,status FROM rules_topics WHERE topic_id=?', (topic,)).fetchone()
        refs = {row[0]: (row[1], row[2]) for row in connection.execute(
            'SELECT ref,chat_id,message_id FROM rules_sources WHERE topic_id=?', (topic,))}
        current = {tuple(key) for key in plan['source_keys']}
        if tuple(owner) != (first.chat_id, 'OPEN') or (refs and (refs.get(1) != anchor or not set(refs.values()) <= current)):
            connection.rollback()
            return False
        keys = current | {tuple(key) for key in plan['pulled_keys']}
        ordered = [anchor, *sorted(keys - {anchor}, key=lambda key: key[1])]
        additions = [key for key in ordered if key not in refs.values()]
        connection.executemany('INSERT INTO rules_sources VALUES(?,?,?,?)',
            [(topic, ref, *key) for ref, key in enumerate(additions, max(refs, default=0) + 1)])
        connection.execute('UPDATE rules_topics SET last_at=? WHERE topic_id=?', (now, topic))
        return True


def _defer_pull_group_without_parents(store, batch_id, ordinal, plan):
    import json

    child_batch = f'{batch_id}{_NO_PARENT_PULL_CHILD}{ordinal}'
    replacement = dict(plan, pulled_keys=[], pull_fallback_batch=child_batch)
    with store._lock, store.connection:
        updated = store.connection.execute("""UPDATE rules_batch_groups SET plan=?
            WHERE batch_id=? AND ordinal=? AND status='PLANNED'""",
            (json.dumps(replacement, ensure_ascii=False, separators=(',', ':')), batch_id, ordinal))
        if updated.rowcount != 1:
            return None
        if plan.get('run_id') is not None:
            classification_log.supersede_parent_pull(store.connection, [plan['run_id']],
                discarded_ids={mid for _, mid in [*plan['pulled_keys'], *plan['source_keys']]})
        return child_batch


class _RetryWithoutParentPull(Exception):
    """Discard the speculative turn before persisting any executable group."""


def _is_parent_pull_child(batch_id):
    prefix, _, ordinal = batch_id.rpartition(_NO_PARENT_PULL_CHILD)
    return bool(prefix) and ordinal.isdecimal()


def _parent_pull_disabled(store, batch_id):
    # A group-only retry is already durably named by its parent checkpoint.
    if _is_parent_pull_child(batch_id):
        return True
    with store._lock:
        if store.connection.execute('SELECT 1 FROM rules_topics WHERE topic_id=?', (batch_id,)).fetchone() is None:
            return False
        return store.connection.execute("""SELECT 1 FROM rules_decisions
            WHERE topic_id=? AND decision_rule=? LIMIT 1""", (batch_id, _NO_PARENT_PULL_RULE)).fetchone() is not None


def _retry_without_parent_pull(store, batch_id, fingerprint, *, attempt=None, audit_after=None):
    # The speculative turn must not spend an ordinary classification attempt.
    # Journal the opt-out with the refund so an admission hold or restart can't pull again.
    with store._lock, store.connection:
        connection = store.connection
        if attempt is not None:
            connection.execute("""UPDATE rules_topics SET attempt_reserved=0,attempts=attempts-1
                WHERE topic_id=? AND attempt_reserved=1 AND attempts=?""", (batch_id, attempt))
        connection.execute("""INSERT INTO rules_decisions
            (topic_id,recorded_at,state,intent_rule,decision_rule,fingerprint,present_sources)
            VALUES (?,?,'HOLD','parent_pull',?,?,'{}')""",
            (batch_id, store.clock().isoformat(), _NO_PARENT_PULL_RULE, fingerprint))
        if audit_after is not None:
            classification_log.supersede_parent_pull(connection,
                classification_log.parent_pull_runs(connection, batch_id, audit_after))
    raise _RetryWithoutParentPull


def _batch_read_context(pipeline, expanded, originals, reply_pulls):
    if not pipeline.rules_snapshot.extensions:
        return (), frozenset()
    if not reply_pulls:
        return pipeline.store.autonomous_read_context(expanded), frozenset()
    from datetime import timedelta
    from .store import _aware, _to_message

    used = {m.message_id for m in expanded}
    window = timedelta(seconds=PARENT_PULL_WINDOW_SECONDS)

    def is_prior(message, anchor):
        return (message.message_id not in used and message.chat_id == anchor.chat_id
                and message.message_id < anchor.message_id
                and _aware(message.received_at) <= _aware(anchor.received_at))

    store = pipeline.store
    # Keep ordinary history and explicit reply targets without an age cutoff.
    # The 24 h cap applies to the extra history added by the pull.
    recent = {m.message_id: m for m in store.autonomous_read_context(originals) if m.message_id not in used}
    exact = {}
    for reply in originals:
        if reply.reply_to_id is not None:
            target = store.group_notice_reply_target(reply.chat_id, reply.reply_to_id)
            row = store.get(reply.chat_id, target)
            if row is not None and is_prior(message := _to_message(row), reply):
                exact[message.message_id] = message
        if reply.message_id in reply_pulls and reply.reply_to_id is not None:
            # Pulling a parent must not hide the conversation between it and the Reply.
            for message in store.autonomous_read_context([reply]):
                if (message.message_id > reply.reply_to_id and is_prior(message, reply)
                        and _aware(reply.received_at) - _aware(message.received_at) <= window):
                    recent[message.message_id] = message
    rows = [recent[mid] for mid in sorted(recent) if mid not in exact] + list(exact.values())
    return rows[-8:], frozenset(exact)


def _pull_batch_reference(pipeline, originals):
    """Reuse ordinary sender references and mood from the unchanged batch."""
    import json
    from .rules_extraction import partition_and_extract

    context = pipeline.store.autonomous_read_context(originals) if pipeline.rules_snapshot.extensions else ()
    body = []
    # This reference is build-only. The expanded packet is budgeted below.
    partition_and_extract(pipeline.classifier, pipeline.rules_snapshot, originals,
                          read_context=context, body_out=body, limit=float('inf'))
    return json.loads(body[0]['messages'][1]['content']) if body else {}


def _fit_pulled_batch_context(provider, snapshot, body, packet, sources, context, *, anchor, reference, reply_target_ids,
                              recent_candidates):
    """Fit trusted context projections into the existing bounded extraction body."""
    import json
    from .document_reader import request_fits
    from .store import _aware
    from .thinking import LOCAL_REQUEST_BUDGET_BYTES

    system, user = body['messages']
    kind = type(user['content'])
    limit = getattr(provider, 'request_budget_bytes', LOCAL_REQUEST_BUDGET_BYTES)
    if not reply_target_ids <= {message.message_id for message in context}:
        return False
    context_rows = packet.get('read_only_context', [])
    mood = reference.get('group_mood')
    ordinary_refs = {row['message_id']: row['sender_ref']
                     for row in reference.get('sources', []) + reference.get('read_only_context', [])}
    def sender_key(message):
        return (message.chat_id, message.sender_id if type(message.sender_id) is int else ('unknown', message.message_id))
    refs = {sender_key(m): ordinary_refs[m.message_id] for m in [*sources, *context]
            if m.message_id in ordinary_refs}
    next_ref = max((int(ref[1:]) for ref in ordinary_refs.values()), default=0) + 1

    def sender_ref(message):
        nonlocal next_ref
        key = sender_key(message)
        ref = refs.get(key)
        if ref is None:
            ref = f's{next_ref}'
            next_ref += 1
            refs[key] = ref
        return ref

    for message, row in zip(sources, packet['sources']):
        row['sender_ref'] = sender_ref(message)
    for message in context:
        text = (provider._ingress_source_text(message.text) if getattr(provider, '_ingress_cloud_view', False)
                else message.text)
        item = dict(message_id=message.message_id, sender_ref=sender_ref(message), reply_to_id=message.reply_to_id,
                    is_forward=message.is_forward, text=text[:700], text_truncated=len(text) > 700,
                    pixels_available=False, has_image=message.has_image)
        if mood is not None:
            item['min_ago'] = max(0, int((_aware(anchor.received_at) - _aware(message.received_at)).total_seconds() // 60))
            if snapshot.banter_text(message.text):
                item['laugh'] = True
        context_rows.append(item)
    if mood is not None:
        packet['group_mood'] = mood

    # Decide adds the shortlist later. Charge its wire projection here without
    # adding anything to the packet forwarded to the assistant runtime.
    budget_packet = (dict(packet, decision_context={'recent_ticket_candidates': recent_candidates})
                     if recent_candidates else packet)

    def render_user():
        user['content'] = kind(json.dumps(budget_packet, ensure_ascii=False, separators=(',', ':')))

    render_user()
    # Like the ordinary packer, remove optional teaching before losing evidence.
    intro, encoded = system['content'].split('\n', 1)
    teaching = json.loads(encoded)
    while not request_fits(body, limit) and teaching['examples']:
        teaching['examples'].pop()
        system['content'] = intro + '\n' + json.dumps(teaching, ensure_ascii=False, separators=(',', ':'))
    while not request_fits(body, limit) and context_rows:
        if context_rows[0]['message_id'] in reply_target_ids:
            return False
        context_rows.pop(0)
        render_user()
    # If the mood alone prevents fit, keep it and reject this optional pull.
    return request_fits(body, limit)


def _parent_pull_needs_originals(groups, reply_pulls, f6_ids):
    """Return whether the speculative partition separated a pull or would displace F6."""
    ownership = {mid: (ordinal, state) for ordinal, (state, ids) in enumerate(groups) for mid in ids}
    return any(
        reply not in ownership or any(ownership.get(mid) != ownership[reply] for mid in pulled)
        or (reply in f6_ids and ownership[reply][1] != 'READY')
        for reply, pulled in reply_pulls.items()
    )


def _prune_decide_pull(plan, reply_pulls, pulled_ids):
    ids = {mid for _, mid in plan['source_keys']}
    kept = parent_pull_ready_ids(plan['state'], ids, reply_pulls)
    plan['pulled_keys'] = [key for key in plan['source_keys'] if key[1] in kept]
    plan['source_keys'] = [key for key in plan['source_keys'] if key[1] not in pulled_ids]
    dropped = (ids & pulled_ids) - kept
    if dropped:
        # Keep the assistant's group identity for audit only. Execution and
        # recovery must use source_keys, which excludes the released parents.
        if plan['state'] == 'APPEND' and any(target.get('basis') == 'recent' for target in plan['targets']):
            plan['classified_message_ids'] = sorted(ids)
        present = {name: field for name, field in plan['present'].items()
                   if dropped.isdisjoint(field['source_ids'])}
        if plan['state'] == 'READY' and len(present) != len(plan['present']):
            plan.update(state='HOLD', rule='rules_parent_pull_split', present={}, pulled_keys=[])
        else:
            plan['present'] = present
    effective_ids = {mid for _, mid in plan['source_keys'] + plan['pulled_keys']}
    plan['document_reads'] = [row for row in plan['document_reads'] if row['message_id'] in effective_ids]


def _settle_parent_pull(store, source, topic, case, group, members, keys, result):
    with store._lock, store.connection:
        _settle_parent_pull_sql(store, source, topic, case, group, members, keys, result)


def _settle_parent_pull_sql(store, source, topic, case, group, members, keys, result):
    from .rules_pending_store import PARENT_PULL_CLAIM, RulesHalt, retain_ambiguous_parent_pull, release_parent_pull_rows

    connection = store.connection
    row = store.get(source.chat_id, source.message_id)
    if row is None:
        raise RulesHalt('parent pull anchor missing; Owner inspection required')
    if result.issue_number is None:
        if row['github_called_at'] is None:
            release_parent_pull_rows(connection, topic, keys)
        else:
            retain_ambiguous_parent_pull(connection, keys)
        return
    if (row['decision'] != 'issue' or row['issue_number'] != result.issue_number
            or row['github_called_at'] is None or row['issue_url'] != result.issue_url):
        raise RulesHalt('parent pull ticket outcome could not be verified')
    fields = ('decision', 'tier', 'type', 'confidence', 'title', 'summary', 'priority', 'issue_number',
              'issue_url', 'error', 'processed_at', 'latency_ms', 'reason', 'model_reason')
    updates = ','.join(f'{field}=?' for field in fields)
    for key in keys:
        changed = connection.execute(f"""UPDATE messages AS m SET case_key=?,group_key=?,{updates}
            WHERE m.chat_id=? AND m.message_id=? AND m.decision='chat' AND m.reason=?
            AND {_PARENT_PULL_UNASSIGNED}""",
            (case, group, *(row[field] for field in fields), *key, PARENT_PULL_CLAIM))
        if changed.rowcount != 1:
            raise RulesHalt('parent pull claim changed after issue creation')
    connection.execute('UPDATE groups SET message_count=? WHERE group_key=?', (len(members), group))
    connection.execute('UPDATE cases SET message_count=?,last_message_at=? WHERE case_key=?',
        (len(members), max(m.received_at for m in members).isoformat(), case))
    store.project_topics(source.chat_id, case)
