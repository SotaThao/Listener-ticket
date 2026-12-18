"""Trusted code facts for the rules-based intake path."""
from . import rules
from . import classification_log
from .decision_rules import (
    CodeFacts, Decision as RuleDecision, PARENT_PULL_WINDOW_SECONDS, REPLY_CHAT_RULE,
    has_team_mention, is_link_only, parent_pull_eligible, parent_pull_filter_allowed, parent_pull_ready_ids,
)


def _direct_closed_evidence(snapshot, members):
    return (len(members)==1 and not members[0].is_forward and not members[0].has_attachment and
            members[0].text.strip() in snapshot.extensions.explicit_evidence)


def _source_evidence_id(message):
    import hashlib, json
    value=dict(vars(message))
    value['received_at']=message.received_at.isoformat()
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')).hexdigest()


def _grounded_lifecycle(value,context,members,documents=()):
    from dataclasses import replace
    from .lifecycle import grounded_recurrence
    text={row['message_id']:row.get('text','') for row in documents if row.get('read_status')=='read'}
    evidence=[replace(m,text=m.text+'\n'+text[m.message_id]) if m.message_id in text else m for m in members]
    return grounded_recurrence(value,context,evidence)


def _lifecycle_originals(pipeline,source,plan):
    from .store import _to_message
    rows=[pipeline.store.get(*key) for key in plan.get('source_keys',[[source.chat_id,source.message_id]])]
    if any(row is None for row in rows): raise ValueError('missing recurrence source')
    originals=[_to_message(row) for row in rows]
    if any(m.chat_id!=source.chat_id or m.is_forward for m in originals): raise ValueError('untrusted recurrence members')
    return originals


def _related_members(pipeline,source,plan):
    originals=_lifecycle_originals(pipeline,source,plan)
    lifecycle=plan.get('lifecycle') or {}
    from .lifecycle import partition_source_roles
    historical,recurring,unknown=partition_source_roles(lifecycle,{m.message_id:m.reply_to_id for m in originals})
    recurrence=[m for m in originals if m.message_id in recurring|unknown]
    if not recurrence: raise ValueError('empty recurrence')
    recurrence.sort(key=lambda m:(m.received_at,m.message_id))
    return originals,recurrence,[m for m in originals if m.message_id in historical]


def _task_grounded(task, members, read_context=(), documents=()):
    import re
    from .analysis_task import projection, render_excerpts, explicit_task
    task=projection(task)
    if task is None: return False
    try:
        render_excerpts(task)
    except ValueError:
        return False
    if len(members)==1 and explicit_task(task,members[0].text,members[0].is_forward):
        return True
    ids={m.message_id for m in members}
    reply_ids={m.reply_to_id for m in members if m.reply_to_id is not None}
    evidence=[m.text for m in members] + [m.text for m in read_context if m.message_id in reply_ids]
    evidence += [row.get('text','') for row in documents if row.get('read_status')=='read' and row.get('message_id') in ids]
    # Match all excerpts within one source. This proves provenance only; the
    # renderer must not represent this as proof of intent or meaning.
    for value in evidence:
        if not isinstance(value,str): continue
        passages=[fragment.strip() for fragment in re.split(r'[.!?;\n]+',value) if fragment.strip()]
        if all(claim in passages for claim in (task['title'],task['work'],*task['acceptance'])):
            return True
    return False


def code_facts(sources, *, seen_image_ids=frozenset(), extraction_ok=True, reply_target='none', document_text_ids=frozenset(), team=True):
    sources = list(sources)
    if not sources or len({m.message_id for m in sources}) != len(sources): raise ValueError('invalid source refs')
    first = sources[0]
    match = rules.COMMAND.match(first.text or '')
    command = '/' + match[1].lower() if match else '∅'
    payload_text = first.text[match.end():].strip() if match else first.text.strip()
    has_text = bool(payload_text or any(m.text.strip() for m in sources[1:]))
    has_media = any(m.has_attachment for m in sources)
    payload = ('none' if not match else 'text' if payload_text else
               'media' if first.has_attachment else 'empty')
    ids = frozenset(m.message_id for m in sources)
    images = frozenset(m.message_id for m in sources if m.has_image)
    text_ids = frozenset(m.message_id for m in sources if m.text.strip()) | frozenset(document_text_ids)
    documents = frozenset(m.message_id for m in sources if m.has_document)
    # readiness.md · team_request T1+T3+T4: own (non-forwarded) messages with a teammate @username;
    # none when any source tags the bot, or for a pending-answer merge / recurrence (team=False).
    mentions = frozenset(m.message_id for m in sources if not m.is_forward and m.text.strip() and has_team_mention(m.text))
    if not team or any(m.mentions_listener for m in sources): mentions = frozenset()
    return CodeFacts(command,payload,'có' if has_text else 'không','true' if extraction_ok else 'false',
                     reply_target,ids,images,frozenset(seen_image_ids),text_ids,documents,mentions,
                     sender_ids={m.message_id: (None if m.is_forward else m.sender_id) for m in sources})


def _banter_history(pipeline, sources):
    """Stored messages just before `sources` in the same group, for readiness.md · banter_only B3.
    Only the local rule reads this; it is not sent to the model unless the extension context already is."""
    try: return tuple(pipeline.store.autonomous_read_context(list(sources)))
    except Exception:   # no history ⇒ the rule simply does not match, but never silently
        import logging
        logging.getLogger(__name__).warning('banter_history_unavailable', exc_info=True)
        return ()


def _chat_reply_ids(pipeline, sources):
    """readiness.md · reply_chat K2: ids of replies with an eligible same-chat parent."""
    from .decision_rules import PREFILTER_RULE
    found = set()
    for source in sources:
        if source.reply_to_id is None: continue
        try: row = pipeline.store.get(source.chat_id, source.reply_to_id)
        except Exception:
            import logging
            logging.getLogger(__name__).warning('reply_chat_lookup_failed', exc_info=True)
            continue
        if row is None or row['is_forward']: continue   # a forwarded message is someone else's content, never settles replies
        reason = row['reason']
        if reason == 'F2' and not has_team_mention(row['text']): reason = None   # K2(a): F2 settles only a message that itself carries the @name
        if reason == PREFILTER_RULE and (row['reply_to_id'] is not None or row['has_image'] or row['has_document']
                                         or rules.COMMAND.match(row['text'])):
            continue
        if pipeline.rules_snapshot.reply_target_settled(row['decision'], reason, row['sender_id'], source.sender_id,
                                                       target_text=row['text'], reply_text=source.text):
            found.add(source.message_id)
    return frozenset(found)


def _split_foreign_images(groups, sources):
    """readiness.md · image_split S1-S4: a bare image never rides along with another person's unrelated message."""
    from .decision_rules import foreign_bare_images
    by_id = {m.message_id: m for m in sources}
    result = []
    for ids, facts in groups:
        members = [by_id[i] for i in ids]
        moved = foreign_bare_images(members) if not ({'task', 'lifecycle'} & set(facts)) else []
        if not moved:
            result.append((ids, facts)); continue
        moved_ids = {m.message_id for m in moved}
        keep = tuple(i for i in ids if i not in moved_ids)
        cleaned = {}
        for name, field in facts.items():
            if name == 'media_ids':
                value = [i for i in field['value'] if i not in moved_ids]
                if value: cleaned[name] = dict(field, value=value)
            elif not set(field['source_ids']) & moved_ids: cleaned[name] = field
        if keep: result.append((keep, cleaned))
        result.extend(((m.message_id,), {}) for m in moved)
    return tuple(result)


def _prefilter_scope(message):
    """readiness.md · prefilter / link_only scope: a new, non-reply, non-command message with no attachment."""
    return message.reply_to_id is None and not message.has_attachment and not rules.COMMAND.match(message.text or '')


def _local_rule(snapshot, members, banter_context=(), chat_replies=frozenset(), *, checks=None):
    """Apply per-message content filters, then the whole-batch reply and banter filters."""
    from .decision_rules import PREFILTER_RULE, LINK_RULE, CHAT_RULE, BANTER_RULE, REPLY_CHAT_RULE, MERGE_RULE, is_link_only
    members = list(members)
    if not members: return None
    def matched(rule, name, match, yes, no):
        if checks is not None:
            checks.append(dict(rule=rule, name=name, match=match, why=yes if match else no))
        return match

    # W1/C1: a forwarded message is someone else's content (often a customer's), never dismissed unread.
    content_filters = (
        (MERGE_RULE, 'chứa từ merge', snapshot.merge_word_text, True),
        (PREFILTER_RULE, 'nhờ review PR/issue', snapshot.prefilter_text, True),
        (LINK_RULE, 'tin chỉ có link', is_link_only, False),
        (CHAT_RULE, 'tin chỉ có từ xã giao', snapshot.chat_only_text, False),
    )
    eligible = [m for m in members if _prefilter_scope(m)]
    by_message = {}
    for rule, name, predicate, allows_forward in content_filters:
        ids = [m.message_id for m in eligible if m.message_id not in by_message
               and (allows_forward or not m.is_forward) and predicate(m.text)]
        by_message.update(dict.fromkeys(ids, rule))
        if checks is not None:
            why = f'tin khớp: {", ".join(map(str, ids))}' if ids else 'không có tin chưa phân loại khớp mẫu'
            checks.append(dict(rule=rule, name=name, match=bool(ids), why=why, message_ids=ids))
        if len(by_message) == len(members):
            return MERGE_RULE if MERGE_RULE in by_message.values() else by_message[members[0].message_id]
    # readiness.md · reply_chat K1-K4: eligible stored CHAT parent and a text reply with no problem word.
    if matched(REPLY_CHAT_RULE, 'trả lời tin đã là CHAT',
               bool(chat_replies) and all(m.message_id in chat_replies and snapshot.reply_chat_match(m, True) for m in members),
               'mọi tin đều trả lời tin CHAT hợp lệ',
               'không phải reply' if all(m.reply_to_id is None for m in members) else 'có reply không đủ điều kiện'):
        return REPLY_CHAT_RULE
    # B1: a message that tags the bot is a direct call, never a joke. B3+B4 look at the group before the first member.
    if matched(BANTER_RULE, 'đùa trong nhóm đang đùa',
               bool(banter_context) and all(_prefilter_scope(m) and not m.is_forward and not m.mentions_listener
                                            and snapshot.banter_text(m.text) for m in members)
               and snapshot.banter_context(min(members, key=lambda m: m.message_id), banter_context),
               'mọi tin đều đùa và nhóm đang đùa', 'tin hoặc bối cảnh không khớp mẫu đùa'):
        return BANTER_RULE
    return None


def early_decision(snapshot, sources, *, prefilter=True, banter_context=(), chat_replies=frozenset()):
    decision, _ = early_decision_trace(snapshot, sources, prefilter=prefilter,
                                       banter_context=banter_context, chat_replies=chat_replies)
    return decision


_FILTER_ROWS = {
    'F1': ('prefilter', 'P4'), 'F2': ('team_request', 'T5'), 'F3': ('link_only', 'W4'),
    'F4': ('chat_only', 'C4'), 'F5': ('banter_only', 'B5'), 'F6': ('reply_chat', 'K4'),
}
_CODE_ONLY_FILTER_ROWS = {'F7': ('merge_word', 'M3')}
_INDEPENDENT_CHECKS = {
    'R1': ('lệnh /question', 'tin dùng lệnh /question', 'không dùng lệnh /question'),
    'R2': ('lệnh không có nội dung', 'lệnh không có nội dung', 'không có lệnh rỗng'),
    'R3': ('ảnh hoặc tệp không chữ', 'chỉ có tệp đính kèm', 'có chữ, có lệnh, là reply hoặc không đính kèm'),
}


def _snapshot_rule_rows(snapshot, *, include_code_only=False):
    tables = snapshot.tables['readiness']
    rows = {row.cells['#']: row for row in tables['decision']}
    filters = _FILTER_ROWS | _CODE_ONLY_FILTER_ROWS if include_code_only else _FILTER_ROWS
    for rule, (table, key) in filters.items():
        row = next((row for row in tables.get(table, ()) if row.cells['#'] == key), None)
        if row is not None:
            rows[rule] = row
    return rows


def _rule_row_text(row):
    if row is None:
        return ''
    # RulesSnapshot stores the loaded Markdown cells, with the delimiters stripped.
    text = '|' + ''.join(f' {value} |' if value else ' |' for value in row.cells.values())
    return text.encode('utf-8')[:2048].decode('utf-8', errors='ignore')


def early_decision_trace(snapshot, sources, *, prefilter=True, banter_context=(),
                         chat_replies=frozenset()) -> tuple[RuleDecision | None, dict]:
    """Record the checks taken along the same short-circuit path as the code decision."""
    sources = list(sources)
    checks = []
    decision = None
    local = _local_rule(snapshot, sources, banter_context, chat_replies, checks=checks) if prefilter else None
    if local is not None:
        decision = snapshot.prefilter_decision(local)
    elif len(sources) == 1:
        result = snapshot.evaluate({}, code_facts(sources, extraction_ok=False))
        rows = snapshot.tables['readiness']['decision']
        row = next((row for row in rows if row.cells['#'] == result.rule), None)
        independent = (row is not None and row.cells['extraction_ok'] == '*' and row.cells['intent'] == '*'
                       and row.cells['cần CÓ tất cả'] == '—' and row.cells['cần CÓ ít nhất một'] == '—'
                       and (sources[0].reply_to_id is None or row.cells['reply_target'] == '*'))
        if independent:
            decision = result
        for rule, (name, yes, no) in _INDEPENDENT_CHECKS.items():
            match = decision is not None and decision.rule == rule
            checks.append(dict(rule=rule, name=name, match=match, why=yes if match else no))
            if match:
                break
    elif sources:
        for rule, (name, _, _) in _INDEPENDENT_CHECKS.items():
            checks.append(dict(rule=rule, name=name, match=False, why='batch nhiều tin'))
    rule = decision.rule if decision is not None else None
    trace = dict(handled_by_code=decision is not None, checks=checks, decided_rule=rule,
                 rule_text=_rule_row_text(_snapshot_rule_rows(snapshot, include_code_only=True).get(rule)) if rule else None,
                 handoff=None if rule else 'assistant',
                 reason=(next(check['why'] for check in checks if check['rule'] == rule)
                         if rule else 'không đủ mẫu cố định để xử lý cả lô, cần hiểu nội dung'))
    return decision, trace


def _intake_trace(pipeline, sources, decide):
    from .assistant_contract import docs_only_enabled
    if decide and docs_only_enabled():
        return None, dict(handled_by_code=False, checks=[], decided_rule=None, rule_text=None,
                          handoff='assistant', reason='DOCS only · Assistant phân loại theo Markdown')
    return early_decision_trace(pipeline.rules_snapshot, sources,
        banter_context=_banter_history(pipeline, sources), chat_replies=_chat_reply_ids(pipeline, sources))


def _decide_applies(pipeline, chat_id):
    settings = getattr(pipeline.config, 'assistant', None)
    return (getattr(settings, 'authority', None) == 'decide'
            and (not settings.decide_chat_ids or chat_id in settings.decide_chat_ids))


def _batch_thread(pipeline, sources, topic):
    return classification_log.find_thread(
        pipeline.store, sources[0].chat_id, topic_id=topic,
        reply_to_ids=tuple(dict.fromkeys(m.reply_to_id for m in sources if m.reply_to_id is not None)))


def evaluate_batch(snapshot, provider, sources, *, images=None, reply_target_for=None, asked_counts=None, allow_mixed=False, documents=None, read_context=(), banter_context=None, chat_replies=frozenset(), confirm_followup=False, topic_id=None, ref_sources=None, retry_fingerprint=None, pending_reply=False, merge_parent=()):
    """Record one rules attempt without changing the evaluation result."""
    sources = list(sources)
    phase = 'followup_confirm' if confirm_followup else 'pending_merge' if allow_mixed else 'extract'
    run_options = {}
    if ref_sources is not None:
        run_options['ref_sources'] = ref_sources
    with classification_log.run(snapshot, sources, images, phase, topic_id=topic_id, **run_options) as attempt:
        from .thinking import CURRENT
        turn = CURRENT.get()
        runtime = getattr(turn.store, 'assistant_runtime', None) if turn is not None else None
        if pending_reply:
            run_options['pending_reply'] = True
        if merge_parent:
            run_options['merge_parent'] = merge_parent
        evaluate = (_evaluate_batch if runtime is None else lambda *a, **kw: runtime.evaluate(
            _evaluate_batch, *a, **kw, topic_id=topic_id, retry_fingerprint=retry_fingerprint, **run_options))
        result = evaluate(snapshot, provider, sources, images=images, reply_target_for=reply_target_for,
            asked_counts=asked_counts, allow_mixed=allow_mixed, documents=documents, read_context=read_context,
            banter_context=banter_context, chat_replies=chat_replies, confirm_followup=confirm_followup)
        if attempt is not None:
            attempt.result = result
        return result


def _evaluate_batch(snapshot, provider, sources, *, images=None, reply_target_for=None, asked_counts=None, allow_mixed=False, documents=None, read_context=(), banter_context=None, chat_replies=frozenset(), confirm_followup=False, extract=None, review=True, proposal_groups=None):
    """Validate every group before returning decisions; None means the whole batch holds."""
    sources = list(sources)
    if not sources: return None
    # A pending-answer merge (allow_mixed) is never short-circuited by the prefilter.
    # banter_only reads the stored group history; callers without it fall back to the model's read context.
    banter_context = read_context if banter_context is None else banter_context
    early = early_decision(snapshot, sources, prefilter=not allow_mixed, banter_context=banter_context, chat_replies=chat_replies)
    if early is not None: return ((tuple(sources),early),)
    from .rules_extraction import split_and_extract
    reviews={}
    try:
        groups = (proposal_groups if proposal_groups is not None else split_and_extract(provider, snapshot, sources, images=images, allow_mixed=allow_mixed, documents=documents, read_context=read_context, review_out=None if confirm_followup else reviews, extract=extract, review=review))
        classification_log.note_proposal(groups, snapshot)
        if groups is None: return None
        if allow_mixed and len(groups) != 1: return None
        if confirm_followup and any('lifecycle' in facts or facts.get('intent', {}).get('value') in ('status', 'analyze')
                                    or (snapshot.extensions and snapshot.extensions.route(facts.get('intent', {}).get('value')))
                                    for _, facts in groups):
            return None
        if not allow_mixed and not reviews: groups = _split_foreign_images(groups, sources)
        owner = {mid: n for n,(ids,_) in enumerate(groups) for mid in ids}
        by_id = {source.message_id:source for source in sources}
        for source in sources:
            target = by_id.get(source.reply_to_id)
            if target is not None and (source.has_image or target.has_image) and owner[source.message_id] != owner[target.message_id]:
                return None
        outcomes = []
        for group_index,(ids, facts) in enumerate(groups):
            members = tuple(source for source in sources if source.message_id in ids)
            if len(members) != len(ids): return None
            local = None if allow_mixed else _local_rule(snapshot, members, banter_context, chat_replies)
            if local is not None:
                # Local filters also apply to groups after the model splits a batch.
                outcomes.append((members, snapshot.prefilter_decision(local)))
                continue
            if snapshot.extensions:
                from .decision_rules import Decision
                from types import MappingProxyType
                intent = facts.get('intent', {})
                selected = snapshot.extensions.route(intent.get('value'))
                if 'task' in facts and selected != 'ANALYZE': return None
                if selected:
                    if 'lifecycle' in facts: return None
                    grounded_sources = {m.message_id for m in members if m.text.strip()}
                    if selected == 'ANALYZE':
                        grounded_sources |= set(images or {}) & set(ids)
                    if ((selected=='STATUS' and len(members)!=1) or not intent.get('source_ids') or
                            not set(intent['source_ids']) <= set(ids) or
                            not set(intent['source_ids']) & grounded_sources or
                            (selected == 'ANALYZE' and 'task' not in facts) or
                            code_facts(members).command != '∅'):
                        return None
                    if selected == 'ANALYZE':
                        if group_index not in reviews: return None
                        members=tuple(sorted(members,key=lambda m:m.message_id))
                    outcomes.append((members, Decision(selected, intent['value'], 'extension',
                        'extension_' + intent['value'], MappingProxyType({}), (), (),
                        snapshot.fingerprint, facts.get('task'), analysis_review=reviews.get(group_index))))
                    continue
            target = reply_target_for(members) if reply_target_for is not None else 'none'
            lifecycle = facts.get('lifecycle')
            if target == 'ticket_closed' and snapshot.extensions:
                reply_ids={m.reply_to_id for m in members if m.reply_to_id is not None}
                trusted_context=[m for m in read_context if m.message_id in reply_ids]
                allowed = set(ids) | {m.message_id for m in trusted_context}
                if lifecycle is None or not set(lifecycle['knownworking_source_ids'] + lifecycle['recurrence_source_ids']) <= allowed:
                    return None
            selected_images = frozenset(set(images or {}) & set(ids))
            doc_ids=frozenset(row['message_id'] for row in documents or () if row.get('read_status')=='read' and row['message_id'] in ids)
            unread_doc_ids=frozenset(row['message_id'] for row in documents or () if row.get('read_status')!='read' and row['message_id'] in ids)
            # A caption and unseen pixels can share one message ID. Restrict
            # only this ambiguous case, without adding a pure-text rule.
            from .decision_rules import normalize
            by_ref={m.message_id:m for m in members}
            grounded={}
            for name,field in facts.items():
                if name == 'lifecycle': continue
                cited=[by_ref[ref] for ref in field['source_ids'] if ref in by_ref]
                ambiguous=(name not in ('intent','media_ids') and cited and
                           all(m.has_image and m.message_id not in selected_images and m.message_id not in doc_ids for m in cited) and
                           any(m.text.strip() for m in cited))
                ambiguous_document=(name not in ('intent','media_ids') and cited and
                                    any(m.message_id in unread_doc_ids for m in cited) and
                                    not any(m.message_id in selected_images for m in cited))
                if not (ambiguous or ambiguous_document) or (normalize(field['value']) and normalize(field['value']) in normalize(' '.join([m.text for m in cited] + [row.get('text','') for row in documents or () if row.get('read_status')=='read' and row.get('message_id') in {m.message_id for m in cited}]))):
                    grounded[name]=field
            # A pending-answer merge (allow_mixed) keeps the open question's topic: team_request never applies.
            evaluated = snapshot.evaluate(grounded, code_facts(
                members, seen_image_ids=selected_images,
                reply_target='ticket_open' if target == 'ticket_closed' else target,
                document_text_ids=doc_ids, team=not allow_mixed), asked_counts)
            if target == 'ticket_closed' and snapshot.extensions and evaluated.state != 'CHAT':
                from dataclasses import replace
                if (lifecycle['kind']=='evidence' and _direct_closed_evidence(snapshot,members)
                        and snapshot.extensions.disposition('evidence')=='APPEND_CLOSED'):
                    evaluated=replace(evaluated,state='APPEND_CLOSED',rule='lifecycle_direct_evidence')
                    outcomes.append((members,evaluated))
                    continue
                if (lifecycle['kind'] in ('unclear', 'reused_success') and not any(m.is_forward for m in members)
                        and snapshot.extensions.disposition(lifecycle['kind'])=='QUESTION'):
                    evaluated=replace(evaluated,state='LIFECYCLE_QUESTION',rule='lifecycle_clarification',lifecycle=lifecycle)
                    outcomes.append((members,evaluated))
                    continue
                # Related episode and clarification need their own durable
                # execution path; never approximate them with an append.
                # A model's label alone is not evidence that the issue never
                # worked. Until host-verifiable provenance establishes that
                # distinction, hold even when the model says "evidence".
                reason='lifecycle_'+lifecycle['kind']+'_pending'
                if lifecycle['kind']=='recurrence':
                    from .lifecycle import grounded_recurrence
                    if (not any(m.is_forward for m in members)
                            and _grounded_lifecycle(lifecycle,trusted_context,members,documents or ())
                            and snapshot.extensions.disposition('recurrence')=='RELATED'):
                        evaluated=replace(evaluated,state='RELATED',rule='lifecycle_direct_recurrence',lifecycle=lifecycle)
                        outcomes.append((members,evaluated))
                        continue
                evaluated = replace(evaluated,state='HOLD',rule=reason)
            if evaluated.state == 'NEED_INFO' and unread_doc_ids:
                return None
            outcomes.append((members,evaluated))
        return tuple(outcomes)
    except Exception:
        return None


def _status_source_reply(pipeline, message):
    if message.reply_to_id is None:
        return False
    with pipeline.store._lock:
        return bool(pipeline.store.connection.execute('''SELECT 1 FROM rules_readonly_notices p
            JOIN rules_sources s ON s.chat_id=p.chat_id AND s.message_id=p.message_id
            JOIN rules_topics t ON t.topic_id=s.topic_id
            JOIN rules_notices n ON n.topic_id=t.topic_id
            WHERE p.chat_id=? AND p.message_id=? AND p.kind='STATUS' AND t.status='OPEN'
            AND n.kind='question' AND n.status='sent' LIMIT 1''',(message.chat_id,message.reply_to_id)).fetchone())


def _defer_parked(pipeline, message, *, sf1=False):
    from .models import Decision

    pending = getattr(pipeline, 'rules_pending', None)
    if pending is None:
        return None
    if message.reply_to_id is not None and message.reply_to_id < message.message_id:
        if message.chat_id == pipeline.config.telegram.ops_chat_id:
            binding = pending.parked_ops_reply(message.chat_id, message.reply_to_id)
        else:
            binding = pending.parked_source_reply(message.chat_id, message.reply_to_id)
    elif sf1:
        binding = pending.parked_source_followup(
            message, pipeline.rules_snapshot.limits['followup_window_minutes'])
    else:
        return None
    if binding is None:
        return None
    row = pipeline.store.get(message.chat_id, message.message_id)
    refund = row['attempts'] if row is not None and row['decision'] == 'classifying' else None
    if pending.defer_creation_message(message, binding, refund_attempt=refund):
        return Decision('pending_review', 'rule', reason='rules_creation_deferred')
    return None


def _sf1_source(message):
    return (message.reply_to_id is None and not message.is_forward and message.sender_id is not None
            and not rules.COMMAND.match(message.text or '') and not message.has_document
            and not code_facts([message]).team_mention_ids)


def process(pipeline, message, start, *, replay_key=None):
    """Partial integration; startup remains blocked until all paths are complete."""
    from .pacing import RELEASED_SOURCES
    deferred = None if replay_key is not None else _defer_parked(pipeline, message)
    if deferred is not None:
        return deferred
    if message.chat_id == pipeline.config.telegram.ops_chat_id:
        return _process_ops_reply(pipeline,message)
    if _status_source_reply(pipeline,message):
        from .models import Decision
        result=Decision('pending_review','rule',reason='status_reply_requires_ops')
        pipeline.store.finish(message,result)
        return result
    guarded=_hold_lifecycle_reply(pipeline,message)
    if guarded is not None:
        return guarded
    if message.reply_to_id is not None:
        with pipeline.store._lock:
            manual=pipeline.store.connection.execute('''SELECT 1 FROM rules_sources s JOIN rules_topics t ON t.topic_id=s.topic_id
                WHERE s.chat_id=? AND s.message_id=? AND t.status='OPEN' AND t.phase='LEGACY_REVIEW' LIMIT 1''',
                (message.chat_id,message.reply_to_id)).fetchone()
        if manual:
            from .models import Decision
            result=Decision('pending_review','rule',reason='legacy_transition_awaiting_release')
            pipeline.store.finish(message,result)
            return result
    released = RELEASED_SOURCES.get() if replay_key is None else ()
    sources=[message]
    deferred_sources = []
    if released:
        for queued in pipeline.store.queued_messages():
            if queued.chat_id == message.chat_id and (queued.chat_id,queued.message_id) in released and queued.message_id != message.message_id:
                deferred = _defer_parked(pipeline, queued)
                if deferred is not None:
                    deferred_sources.append(deferred)
                elif pipeline.store.start_classifying(queued):
                    sources.append(queued)
    sources.sort(key=lambda m:(m.received_at,m.message_id))
    if len(sources) > 1:
        from .store import _to_message
        remaining=list(sources)
        replayed=[]
        for member in sources:
            checkpoint=pipeline.rules_pending.source_followup_for_member(member)
            if checkpoint is None: continue
            linked={(chat,mid) for _,chat,mid in checkpoint[0]['sources']}
            _,chat,mid=checkpoint[0]['sources'][-1]
            anchor=_to_message(pipeline.store.get(chat,mid))
            replayed.append(_complete_source_followup(pipeline,anchor,checkpoint,claim_queued=True))
            remaining=[m for m in remaining if (m.chat_id,m.message_id) not in linked]
        replayed.extend(deferred_sources)
        if not replayed: return _process_batch(pipeline,sources)
        if remaining: replayed.append(_process_batch(pipeline,remaining))
        return replayed[0] if len(replayed)==1 else pipeline._combine('source-followup-replay',replayed)
    checkpoint = pipeline.rules_pending.source_followup_checkpoint(message)
    checkpoint = checkpoint or pipeline.rules_pending.source_followup_for_member(message)
    if checkpoint is not None:
        from .store import _to_message
        _,chat,mid = checkpoint[0]['sources'][-1]
        anchor = _to_message(pipeline.store.get(chat,mid))
        return _complete_source_followup(pipeline, anchor, checkpoint, claim_queued=True)
    decide = _decide_applies(pipeline, message.chat_id)
    decision, trace = _intake_trace(pipeline, [message], decide)
    if decision is not None and decision.rule == REPLY_CHAT_RULE and decide:
        selection = _pull_parents(pipeline, [message])
        if selection[1]:
            result = _process_batch(pipeline, [message], parent_selection=selection, replay_key=replay_key)
            pipeline.rules_pending.finish_source_confirmations()
            return result
    if decision is None or decision.state == 'MEDIA_ONLY':
        # questions.source_followup: single-message hook before extensions route
        # even one source through _process_batch. Multi-source batches stay above.
        if _sf1_source(message):
            deferred = None if replay_key is not None else _defer_parked(pipeline, message, sf1=True)
            if deferred is not None:
                return deferred
            linked = _process_source_followup(pipeline, message)
            if linked is not None: return linked
    if decision is None:
        if decide or pipeline.rules_snapshot.extensions:
            result = _process_batch(pipeline, [message], replay_key=replay_key)
        elif message.reply_to_id is not None:
            result = _process_source_reply(pipeline,message)
        else:
            result = _process_single_pending(pipeline, message)
        pipeline.rules_pending.finish_source_confirmations()
        return result
    from .models import Decision
    topic = f'{message.chat_id}:{message.message_id}'
    pipeline.rules_pending.create(topic, message.chat_id, message.message_id)
    audit = dict(code_precheck=trace, log_thread_id=_batch_thread(pipeline, [message], topic)) if decide else {}
    classification_log.record_decision(pipeline.store, pipeline.rules_snapshot, topic, [message], decision, **audit)
    pipeline.rules_pending.record_decision(topic, decision)
    state = 'chat' if decision.state == 'CHAT' else 'pending_review'
    result = Decision(state, 'rule', case_key=topic, reason=decision.rule)
    pipeline.store.finish(message, result)
    if decision.state == 'CHAT':
        pipeline.rules_pending.close(topic, 'CLOSED')
    pipeline.rules_pending.finish_source_confirmations()
    return result


def _process_single_pending(pipeline, message, *, allow_unmatched_reply=False, held=False):
    """Single-source NEED_INFO path; other paths remain blocked pending integration."""
    if (message.reply_to_id is not None and not allow_unmatched_reply) or message.chat_id == pipeline.config.telegram.ops_chat_id:
        raise RuntimeError('rules reply integration incomplete')
    if message.has_image and getattr(pipeline.classifier,'supports_vision',False):
        pipeline._prepared_images=pipeline.attachments.prepare_images(f'{message.chat_id}:{message.message_id}',[message])
    try:
        return _process_single_with_images(pipeline,message,held=held)
    finally:
        if pipeline._prepared_images is not None:
            pipeline._prepared_images.close()
            pipeline._prepared_images=None


def _held_source_refs(pipeline, message, topic, held):
    runtime = getattr(pipeline, 'assistant_runtime', None)
    if not held or runtime is None or runtime.settings.mode != 'live':
        return None
    pair = (message.chat_id, message.message_id)
    return [(ref, message) for ref, key in pipeline.rules_pending.sources(topic).items() if key == pair]


def _evaluate_held_source(pipeline, message, topic, originals, **kwargs):
    if originals is None or early_decision(pipeline.rules_snapshot, [message],
            banter_context=kwargs.get('banter_context', ()), chat_replies=kwargs.get('chat_replies', frozenset())):
        return evaluate_batch(pipeline.rules_snapshot,pipeline.classifier,[message],**kwargs)
    if not originals:
        return None
    from dataclasses import replace
    from .assistant_extractor import batch_fingerprint
    from .decision_rules import Field
    ref, _ = originals[0]
    scoped = replace(message, message_id=ref)
    images = kwargs.pop('images', None) or {}
    documents = kwargs.pop('documents', None) or ()
    chat_replies = kwargs.pop('chat_replies', ())
    # The sweep changes the extraction ID space. Continue the initial source's retry budget.
    result = evaluate_batch(pipeline.rules_snapshot, pipeline.classifier, [scoped],
        images={ref: images[message.message_id]} if message.message_id in images else {},
        documents=[dict(row,message_id=ref) for row in documents],
        chat_replies={ref} if message.message_id in chat_replies else frozenset(),
        topic_id=topic, ref_sources=originals, retry_fingerprint=batch_fingerprint([message]), **kwargs)
    if result is None:
        return None
    # Single-source sweep executors still take Telegram message IDs.
    decision = result[0][1]
    present = {name: Field(field.value, (message.message_id,) if field.source_ids else ())
               for name, field in decision.present.items()}
    return (((message,), replace(decision, present=present)),)


def _process_single_with_images(pipeline, message, *, held=False):
    from dataclasses import replace
    from .decision_rules import Field
    from .models import Decision
    from .thinking import decision_turn
    topic = f'{message.chat_id}:{message.message_id}'
    pending = pipeline.rules_pending
    pending.create(topic, message.chat_id, message.message_id)
    originals = _held_source_refs(pipeline, message, topic, held)
    wait = _assistant_wait(pipeline, [message], topic)
    if wait is not None: return wait
    attempt = pending.reserve_attempt(topic, pipeline.rules_snapshot.limits['hold_max_retries'])
    if attempt is None:
        return _escalate(pipeline,message,topic)
    pipeline.store.finish(message,Decision('pending_review','rule',case_key=topic,reason='rules_extract_pending'))
    with decision_turn(pipeline, 'rules:' + topic, topic, message.message_id) as turn:
        from . import document_reader, document_processing
        documents=document_reader.read_documents([message],pipeline.attachments.downloader) if message.has_document else []
        if documents: documents=document_processing.prepare(documents,pipeline.classifier)
        images=pipeline._prepared_images.for_messages([message]) if pipeline._prepared_images is not None else {}
        unread=any(document_reader.text_intent(message) and row.get('read_status')!='read' for row in documents)
        context=pipeline.store.autonomous_read_context([message]) if pipeline.rules_snapshot.extensions else ()
        outcome = None if unread else _evaluate_held_source(pipeline,message,topic,originals,images=images,documents=documents,read_context=context,banter_context=_banter_history(pipeline,[message]),chat_replies=_chat_reply_ids(pipeline,[message]))
        too_large = outcome is None and _too_large(turn)
    if outcome is None and too_large:
        result = _request_too_large(pipeline,message,topic,attempt)
        if result is not None:
            pipeline.store.finish(message,result)
            return result
    if outcome is None:
        pending.finish_attempt(topic,attempt)
        pending.record_decision(topic,pipeline.rules_snapshot.evaluate({},code_facts([message],extraction_ok=False)))
        result=Decision('pending_review','rule',case_key=topic,reason='rules_hold')
        pipeline.store.finish(message,result)
        return result
    _,decision = outcome[0]
    refs = {pair:ref for ref,pair in pending.sources(topic).items()}
    present = {name:Field(field.value,tuple(refs[(message.chat_id,mid)] for mid in field.source_ids))
               for name,field in decision.present.items()}
    journal = replace(decision, present=present)
    intake = None
    if decision.state == 'READY':
        if pending.plans_for(journal):
            from .scenario_plans import intake_binding
            with pending.store._lock:
                intake = intake_binding(pending.store.connection, topic, journal,
                                        pending.sources(topic).__getitem__)
        from .rules_creation_flow import park_ready_creation
        parked = park_ready_creation(pipeline, message, topic, journal, caller='single', intake=intake,
                                     members=[message], document_reads=document_reader.proof(documents),
                                     attempt=attempt)
        if parked is not None:
            if parked.reason == 'rules_pending_changed':
                pending.finish_attempt(topic, attempt)
            return parked
    pending.record_decision(topic,journal,intake=intake)
    if decision.state in ('ANALYZE', 'STATUS'):
        from .pipeline import Plan
        pipeline._acknowledge(Plan(topic,[message],message,'rule','pending_review'))
        result = _read_only_result(pipeline, message, topic, decision)
        if result.decision=='pending_review':
            pipeline.store.finish(message,result)
            pending.finish_attempt(topic,attempt)
            return result
        pending.close(topic, 'CLOSED')
        pending.finish_attempt(topic, attempt, success=True)
        return result
    if decision.state == 'CHAT':
        result=Decision('chat','rule',case_key=topic,reason=decision.rule)
        pipeline.store.finish(message,result)
        pending.close(topic,'CLOSED')
        pending.finish_attempt(topic,attempt,success=True)
        return result
    if decision.state == 'READY':
        _resume_source(pipeline,message)
        result=_create_single(pipeline,message,topic,decision,document_reads=document_reader.proof(documents))
        pending.finish_attempt(topic,attempt,success=True)
        return result
    if decision.state != 'NEED_INFO':
        raise RuntimeError('rules decision integration incomplete')
    result=Decision('pending_review','rule',case_key=topic,reason=decision.rule)
    pipeline.store.finish(message,result)
    from .pipeline import Plan
    pipeline._acknowledge(Plan(topic,[message],message,'rule','pending_review'))
    _question(pipeline,message,topic,decision)
    pending.finish_attempt(topic,attempt,success=True)
    return result


def _ops_notice_identity(connection, chat_id, notice_id):
    if type(notice_id) is not int or notice_id <= 0:
        return False
    if connection.execute("SELECT count(*) FROM rules_notices WHERE ops_chat_id=? AND notice_id=? AND status='sent'", (chat_id, notice_id)).fetchone()[0] != 1:
        return False
    if connection.execute('SELECT 1 FROM group_notices WHERE chat_id=? AND notice_message_id=?',(chat_id,notice_id)).fetchone():
        return False
    if connection.execute("SELECT 1 FROM sqlite_master WHERE name='autonomous_confirmations'").fetchone() and connection.execute('SELECT 1 FROM autonomous_confirmations WHERE chat_id=? AND notice_message_id=?',(chat_id,notice_id)).fetchone():
        return False
    return not connection.execute('SELECT 1 FROM messages WHERE chat_id=? AND message_id=?', (chat_id, notice_id)).fetchone()


def _read_only_result(pipeline, source, topic, decision, *, plan_id=None, evidence_plan=None, evidence_origin=None):
    """Render validated analysis or re-read host status; no issue write authority."""
    import hashlib
    from . import analysis_task, ticket_status
    from .models import Decision
    if decision.state == 'ANALYZE':
        body = (analysis_task.render(decision.task) if evidence_plan and evidence_plan.get('analysis_review') or analysis_task.explicit_task(decision.task,source.text,source.is_forward)
                else analysis_task.render_excerpts(decision.task))
        reason = 'semantic_analyze'
    elif decision.state == 'STATUS':
        status_snapshot = ticket_status.resolve(pipeline.store, [source], pipeline.config.gh_repo)
        body = ('Anh/Chị reply tin này với mã tin gốc cần kiểm tra trạng thái nhé.'
                if status_snapshot['state']=='missing_target' else ticket_status.render(status_snapshot))
        reason = 'semantic_status'
    else:
        raise ValueError('unsupported read-only result')
    result = Decision('chat', 'rule', case_key=topic, reason=reason)
    notice_kind = 'question' if decision.state == 'STATUS' and status_snapshot['state']=='missing_target' else 'other'
    if pipeline.config.mode != 'dry-run' and pipeline.notice_sender is None:
        import logging
        logging.getLogger(__name__).warning('Ops read-only notice unavailable topic=%s', topic)
        return Decision('pending_review','rule',case_key=topic,reason='readonly_notice_unavailable')
    if pipeline.config.mode != 'dry-run' and plan_id is None:
        return Decision('pending_review','rule',case_key=topic,reason='readonly_plan_missing')
    if decision.state=='ANALYZE' and evidence_plan and evidence_plan.get('analysis_review'):
        from .rules_analysis import validate
        if not validate(pipeline,evidence_plan,evidence_origin):
            return Decision('pending_review','rule',case_key=topic,reason='rules_analysis_evidence_changed')
    reviewed=decision.state=='ANALYZE' and evidence_plan and evidence_plan.get('analysis_review')
    if not reviewed:
        pipeline.store.finish(source,result)
    elif pipeline.config.mode=='dry-run':
        from .rules_analysis import finish_members
        with pipeline.store._lock,pipeline.store.connection:finish_members(pipeline.store,evidence_plan,result)
    if pipeline.config.mode != 'dry-run':
        from .rules_pending_store import RulesHalt
        store=pipeline.store
        with store._lock, store.connection:
            if decision.state=='ANALYZE' and evidence_plan and evidence_plan.get('analysis_review'):
                from .rules_analysis import metadata_valid
                if not metadata_valid(pipeline,evidence_plan,evidence_origin):
                    raise RulesHalt('analysis evidence changed before notice reservation')
            existing=(store.connection.execute('SELECT 1 FROM rules_readonly_notices WHERE chat_id=? AND message_id=?',(source.chat_id,source.message_id)).fetchone()
                      or store.connection.execute('SELECT 1 FROM group_notices WHERE chat_id=? AND message_id=?',(source.chat_id,source.message_id)).fetchone())
            if existing:
                return Decision('pending_review','rule',case_key=topic,reason='readonly_notice_conflict')
            sequence=store.connection.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM rules_notices WHERE topic_id=?',(topic,)).fetchone()[0]
            store.connection.execute("INSERT INTO rules_notices VALUES(?,?,?,?,'reserved',NULL)",
                (topic,sequence,pipeline.config.telegram.ops_chat_id,notice_kind))
            store.connection.execute('INSERT INTO rules_readonly_notices VALUES(?,?,?,?,?,?)',
                (source.chat_id,source.message_id,decision.state,plan_id,hashlib.sha256(body.encode('utf-8')).hexdigest(),body))
        try:
            sent=pipeline.notice_sender(pipeline.config.telegram.ops_chat_id,None,_ops_text(source,topic,body))
        except Exception:
            sent=None
        status='sent' if type(sent) is int and sent>0 else 'failed'
        try:
            if reviewed and status=='sent':
                from .rules_analysis import metadata_valid,finish_members
                with store._lock,store.connection:
                    proof=store.connection.execute('SELECT kind,plan_id,body_hash,body FROM rules_readonly_notices WHERE chat_id=? AND message_id=?',
                        (source.chat_id,source.message_id)).fetchone()
                    changed=store.connection.execute("UPDATE rules_notices SET status='sent',notice_id=? WHERE topic_id=? AND sequence=? AND status='reserved'",
                        (sent,topic,sequence))
                    valid=(changed.rowcount==1 and proof is not None and tuple(proof)==('ANALYZE',plan_id,hashlib.sha256(body.encode('utf-8')).hexdigest(),body)
                        and metadata_valid(pipeline,evidence_plan,evidence_origin)
                        and _ops_notice_identity(store.connection,pipeline.config.telegram.ops_chat_id,sent))
                    if valid:finish_members(store,evidence_plan,result)
                if not valid:raise RulesHalt('analysis confirmation proof changed; sent receipt retained')
            else:
                if not pipeline.rules_pending.finish_notice(topic,sequence,sent):
                    raise RulesHalt('read-only notice receipt changed')
        except Exception as error:
            raise RulesHalt('read-only notice outcome unresolved; Owner inspection required') from error
        if status!='sent':
            import logging
            logging.getLogger(__name__).warning('Ops read-only notice outcome unresolved topic=%s', topic)
            raise RulesHalt('read-only notice outcome unresolved; Owner inspection required')
        try:
            with store._lock:
                notice=store.connection.execute('''SELECT n.kind,n.status,n.notice_id,
                    p.kind,p.plan_id,p.body_hash,p.body FROM rules_notices n JOIN rules_readonly_notices p
                    ON p.chat_id=? AND p.message_id=?
                    WHERE n.topic_id=? AND n.sequence=?''',(source.chat_id,source.message_id,topic,sequence)).fetchone()
        except Exception as error:
            raise RulesHalt('read-only notice outcome unresolved; Owner inspection required') from error
        expected=(notice_kind,'sent',sent,decision.state,plan_id,hashlib.sha256(body.encode('utf-8')).hexdigest(),body)
        if notice is None or tuple(notice)!=expected or not _ops_notice_identity(store.connection,pipeline.config.telegram.ops_chat_id,sent):
            raise RulesHalt('read-only notice outcome unresolved; Owner inspection required')
    return result


def _send_lifecycle_question(pipeline, source, topic, target, question, plan_id, batch_id, ordinal):
    """Reserve the exact group question before sending, retaining reply authority."""
    from .models import Decision
    from .rules_pending_store import RulesHalt
    result=Decision('pending_review','rule',case_key=topic,reason='lifecycle_question_sent')
    if pipeline.config.mode=='dry-run':
        return Decision('pending_review','rule',case_key=topic,reason='lifecycle_question_dry_run')
    if pipeline.notice_sender is None:
        import logging
        logging.getLogger(__name__).warning('Ops lifecycle question unavailable topic=%s', topic)
        return Decision('pending_review','rule',case_key=topic,reason='lifecycle_question_unavailable')
    if _resolve_lifecycle_target(pipeline,source,target)!=target or target['state']!='closed':
        return Decision('pending_review','rule',case_key=topic,reason='lifecycle_lookup_failed')
    store=pipeline.store
    store.finish(source,result)
    with store._lock,store.connection:
        if store.connection.execute('SELECT 1 FROM rules_lifecycle_questions WHERE chat_id=? AND source_id=?',(source.chat_id,source.message_id)).fetchone():
            return Decision('pending_review','rule',case_key=topic,reason='lifecycle_notice_conflict')
        sequence=store.connection.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM rules_notices WHERE topic_id=?',(topic,)).fetchone()[0]
        store.connection.execute("INSERT INTO rules_notices VALUES(?,?,?,'question','reserved',NULL)",
            (topic,sequence,pipeline.config.telegram.ops_chat_id))
        choices=pipeline.rules_snapshot.extensions.clarification
        store.connection.execute('INSERT INTO rules_lifecycle_questions VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
            (source.chat_id,source.message_id,topic,target['number'],pipeline.config.gh_repo,plan_id,question,
             pipeline.rules_snapshot.fingerprint,choices['evidence_answer'],choices['recurrence_answer'],batch_id,ordinal))
        store.connection.execute("UPDATE rules_topics SET phase='WAITING' WHERE topic_id=? AND status='OPEN'",(topic,))
    try:
        sent=pipeline.notice_sender(pipeline.config.telegram.ops_chat_id,None,_ops_text(source,topic,question))
    except Exception:
        sent=None
    try:
        if not pipeline.rules_pending.finish_notice(topic,sequence,sent):
            raise RulesHalt('lifecycle question receipt changed')
        with store._lock:
            row=store.connection.execute('''SELECT n.kind,n.status,n.notice_id,q.topic_id,q.parent_number,q.repo,q.plan_id,q.question,q.fingerprint,q.evidence_answer,q.recurrence_answer,q.batch_id,q.ordinal
                FROM rules_notices n JOIN rules_lifecycle_questions q ON q.topic_id=n.topic_id
                WHERE n.topic_id=? AND n.sequence=? AND q.chat_id=? AND q.source_id=?''',(topic,sequence,source.chat_id,source.message_id)).fetchone()
        if (row is None or tuple(row)!=
                ('question','sent',sent,topic,target['number'],pipeline.config.gh_repo,plan_id,question,
                 pipeline.rules_snapshot.fingerprint,choices['evidence_answer'],choices['recurrence_answer'],batch_id,ordinal)
                or not _ops_notice_identity(store.connection,pipeline.config.telegram.ops_chat_id,sent)):
            import logging
            logging.getLogger(__name__).warning('Ops lifecycle question outcome unresolved topic=%s',topic)
            raise RulesHalt('lifecycle question outcome unresolved; Owner inspection required')
    except RulesHalt:
        raise
    except Exception as error:
        raise RulesHalt('lifecycle question outcome unresolved; Owner inspection required') from error
    return result


def _lifecycle_answer(pipeline,message):
    previous=pipeline._prepared_images
    try:
        return _lifecycle_answer_inner(pipeline,message)
    finally:
        if pipeline._prepared_images is not previous:
            if pipeline._prepared_images is not None: pipeline._prepared_images.close()
            pipeline._prepared_images=previous


def _lifecycle_answer_inner(pipeline,message):
    """Process only a bound ops reply to a sent lifecycle question."""
    if message.chat_id != pipeline.config.telegram.ops_chat_id or message.reply_to_id is None or not pipeline.rules_snapshot.extensions:
        return None
    from .models import Decision
    from .rules_pending_store import RulesHalt
    from .store import _to_message
    from types import SimpleNamespace
    store=pipeline.store
    with store._lock:
        matches=store.connection.execute('''SELECT q.* FROM rules_lifecycle_questions q JOIN rules_notices n
            ON n.topic_id=q.topic_id
            JOIN rules_topics t ON t.topic_id=q.topic_id AND t.status='OPEN'
            JOIN rules_ops_replies r ON r.topic_id=q.topic_id AND r.chat_id=? AND r.message_id=?
            WHERE n.ops_chat_id=? AND n.notice_id=? AND n.kind='question' AND n.status='sent' ''',
            (message.chat_id,message.message_id,message.chat_id,message.reply_to_id)).fetchall()
        count=store.connection.execute("SELECT count(*) FROM rules_notices WHERE ops_chat_id=? AND notice_id=? AND status='sent'",(message.chat_id,message.reply_to_id)).fetchone()[0]
        local_collision=store.connection.execute('SELECT 1 FROM messages WHERE chat_id=? AND message_id=?',(message.chat_id,message.reply_to_id)).fetchone()
    if not matches: return None
    if len(matches)!=1 or count!=1 or local_collision:
        waiting=Decision('pending_review','rule',reason='lifecycle_notice_ambiguous')
        store.finish(message,waiting)
        return waiting
    q=matches[0]
    choices=pipeline.rules_snapshot.extensions.clarification
    waiting=Decision('pending_review','rule',case_key=q['topic_id'],reason='lifecycle_answer_unresolved')
    if (message.is_forward or message.has_attachment or q['repo']!=pipeline.config.gh_repo
            or q['fingerprint']!=pipeline.rules_snapshot.fingerprint
            or q['evidence_answer']!=choices['evidence_answer'] or q['recurrence_answer']!=choices['recurrence_answer']
            or q['question']!=choices['question']
            or message.message_id<=message.reply_to_id
            or message.text.strip() not in (choices['evidence_answer'],choices['recurrence_answer'])):
        pipeline.rules_pending.add_source(q['topic_id'],message.chat_id,message.message_id)
        store.finish(message,waiting)
        return waiting
    source_row=store.get(q['chat_id'],q['source_id'])
    if source_row is None:
        store.finish(message,waiting); return waiting
    source=_to_message(source_row)
    from .store import _aware
    if _aware(message.received_at)<_aware(source.received_at):
        store.finish(message,waiting); return waiting
    from .rules_pending_store import readonly_plan_id
    import json
    with store._lock:
        planned=store.connection.execute('''SELECT g.plan,g.status,b.fingerprint FROM rules_batch_groups g
            JOIN rules_batches b ON b.batch_id=g.batch_id WHERE g.batch_id=? AND g.ordinal=?''',(q['batch_id'],q['ordinal'])).fetchone()
    try:
        plan=json.loads(planned['plan']) if planned else None
        if (not planned or planned['status']!='DONE' or planned['fingerprint']!=q['fingerprint']
                or readonly_plan_id(q['batch_id'],q['ordinal'],q['fingerprint'],plan)!=q['plan_id']
                or plan.get('state') not in ('LIFECYCLE_QUESTION','RELATED') or [q['chat_id'],q['source_id']] not in plan.get('source_keys',())
                or any(key[0]!=q['chat_id'] for key in plan.get('source_keys',()))
                or (plan.get('lifecycle_sources') or {}).get(str(source.message_id),plan.get('lifecycle_source_evidence'))!=_source_evidence_id(source)
                or plan.get('lifecycle_question')!=q['question'] or plan.get('lifecycle_evidence_answer')!=q['evidence_answer']
                or plan.get('lifecycle_recurrence_answer')!=q['recurrence_answer']):
            raise ValueError('question plan mismatch')
    except (TypeError,ValueError,KeyError):
        pipeline.rules_pending.add_source(q['topic_id'],message.chat_id,message.message_id)
        store.finish(message,waiting); return waiting
    try:
        expected=next(p for p in plan.get('targets',()) if p['reply_message_id']==source.message_id)
        proof=_resolve_lifecycle_target(pipeline,source,expected)
    except Exception:
        proof=None
    if not proof or proof['state']!='closed' or proof['number']!=q['parent_number'] or proof not in plan.get('targets',()):
        pipeline.rules_pending.add_source(q['topic_id'],message.chat_id,message.message_id)
        store.finish(message,waiting); return waiting
    choice='evidence' if message.text.strip()==choices['evidence_answer'] else 'recurrence'
    try:
        originals=_lifecycle_originals(pipeline,source,plan)
        docs,context=_validate_saved_lifecycle_evidence(pipeline,q['topic_id'],plan,originals)
        if choice=='recurrence': _validate_recurrence_roles(plan,originals,context,docs)
    except Exception:
        store.finish(message,waiting); return waiting
    with store._lock,store.connection:
        topic_state=store.connection.execute("SELECT status FROM rules_topics WHERE topic_id=?",(q['topic_id'],)).fetchone()
        if topic_state is None or topic_state['status']!='OPEN':
            store.finish(message,waiting)
            return waiting
        inserted=store.connection.execute("INSERT OR IGNORE INTO rules_lifecycle_answers VALUES(?,?,?,?,'reserved')",
            (q['chat_id'],q['source_id'],message.message_id,choice)).rowcount
    if not inserted:
        store.finish(message,waiting); return waiting
    with store._lock:
        bound=store.connection.execute('''SELECT m.* FROM rules_sources s JOIN messages m
            ON m.chat_id=s.chat_id AND m.message_id=s.message_id WHERE s.topic_id=? ORDER BY s.ref''',(q['topic_id'],)).fetchall()
        member_count=store.connection.execute('SELECT count(*) FROM rules_sources WHERE topic_id=?',(q['topic_id'],)).fetchone()[0]
    context=[_to_message(row) for row in bound if (row['chat_id'],row['message_id']) not in ((source.chat_id,source.message_id),(message.chat_id,message.message_id))]
    # An explicit A can append additional text as evidence, but it cannot
    # authorize media, forwarded instructions or unrelated conversation.
    # Recurrence still requires its own fresh success proof and holds context.
    planned_keys={tuple(key) for key in plan['source_keys']}
    extras=[m for m in context if (m.chat_id,m.message_id) not in planned_keys]
    supported_context=(choice=='evidence' and member_count==len(bound) and len(extras)<=8 and
        all(m.chat_id==source.chat_id and source.message_id<m.message_id and
            m.reply_to_id==source.message_id and not m.is_forward and not m.has_attachment and
            m.text.strip().startswith(choices['evidence_context_prefix']+' ') and
            m.text.strip()[len(choices['evidence_context_prefix']):].strip()
            for m in extras))
    exact_members=(member_count==len(bound) and {(r['chat_id'],r['message_id']) for r in bound}.issuperset(
        {(source.chat_id,source.message_id),(message.chat_id,message.message_id)}))
    original_members={(r['chat_id'],r['message_id']) for r in bound if (r['chat_id'],r['message_id'])!=(message.chat_id,message.message_id)}
    exact_members=exact_members and planned_keys<=original_members and all(_aware(message.received_at)>=_aware(_to_message(row).received_at) for row in bound)
    if not exact_members or (member_count!=len(planned_keys)+1 and not supported_context):
        with store._lock,store.connection:
            changed=store.connection.execute("UPDATE rules_lifecycle_answers SET status='awaiting_context' WHERE chat_id=? AND source_id=? AND answer_id=? AND status='reserved'",(q['chat_id'],q['source_id'],message.message_id)).rowcount
        if changed!=1: raise RulesHalt('lifecycle answer outcome unresolved; Owner inspection required')
        store.finish(message,waiting)
        return waiting
    if choice=='recurrence':
        hashes=plan.get('lifecycle_sources')
        if hashes and hashes!={str(row['message_id']):_source_evidence_id(_to_message(row)) for row in bound if (row['chat_id'],row['message_id'])!=(message.chat_id,message.message_id)}:
            store.finish(message,waiting); return waiting
        return _create_related_episode(pipeline,q,source,message,proof,plan)
    result=_append_batch_group(pipeline,q['topic_id'],[source,*context,message],SimpleNamespace(state='APPEND_CLOSED',present={},rule='lifecycle_confirmed_evidence'),plan['targets'],plan.get('document_reads',()),asset_proofs=plan.get('lifecycle_assets'),evidence_plan=plan,plan_origin=(q['batch_id'],q['ordinal']))
    if (getattr(pipeline,'bug_live',None) is not None and result.decision=='pending_review'
            and result.reason in ('bug_scope','bug_target_changed','bug_unchanged')):
        # Canary refusals happen before any external write: this answer is certainly
        # consumed with no effect, so close it instead of halting the canary process.
        with store._lock,store.connection:
            changed=store.connection.execute("UPDATE rules_lifecycle_answers SET status='done' WHERE chat_id=? AND source_id=? AND answer_id=? AND status='reserved'",(q['chat_id'],q['source_id'],message.message_id)).rowcount
        if changed!=1: raise RulesHalt('lifecycle answer outcome unresolved; Owner inspection required')
        store.finish(message,result)
        return result
    if result.decision!='followup':
        raise RulesHalt('lifecycle answer outcome unresolved; Owner inspection required')
    with store._lock,store.connection:
        changed=store.connection.execute("UPDATE rules_lifecycle_answers SET status='done' WHERE chat_id=? AND source_id=? AND answer_id=? AND status='reserved'",(q['chat_id'],q['source_id'],message.message_id)).rowcount
    if changed!=1: raise RulesHalt('lifecycle answer outcome unresolved; Owner inspection required')
    return result


def _stored_recurrence_lineage(connection,chat_id,repo,number,owned_reservation=None):
    """Follow only verified same-chat episode edges; never guess a latest target."""
    chain=[]; seen={number}
    for _ in range(40):
        rows=connection.execute("""SELECT chat_id,source_id AS anchor,answer_id,issue_number,status FROM rules_related_episodes
            WHERE repo=? COLLATE NOCASE AND parent_number=?""",(repo,number)).fetchall()
        legacy=connection.execute("""SELECT e.chat_id,e.anchor_message_id AS anchor,e.issue_number FROM followup_episodes e
            JOIN followup_roots r ON r.root_key=e.parent_root_key
            WHERE e.repo=? COLLATE NOCASE AND r.issue_number=?""",(repo,number)).fetchall()
        if not rows and not legacy: return chain
        if len(rows)+len(legacy)!=1: raise ValueError('ambiguous episode successor')
        edge=rows[0] if rows else legacy[0]
        if (rows and len(rows)==1 and not legacy and owned_reservation is not None
                and (number,edge['anchor'],edge['answer_id'])==owned_reservation
                and edge['chat_id']==chat_id and edge['status']=='reserved' and edge['issue_number'] is None): return chain
        if edge['chat_id']!=chat_id or rows and edge['status']!='done': raise ValueError('unresolved episode successor')
        child=edge['issue_number']; anchor=edge['anchor']
        if type(child) is not int or child<=0 or child in seen: raise ValueError('invalid episode lineage')
        source=connection.execute('SELECT decision,issue_number,issue_url FROM messages WHERE chat_id=? AND message_id=?',(chat_id,anchor)).fetchone()
        if (not source or source['decision'] not in ('issue','followup') or source['issue_number']!=child
                or source['issue_url']!=f'https://github.com/{repo}/issues/{child}'): raise ValueError('invalid episode source')
        chain.append({'number':child,'source_id':anchor}); seen.add(child); number=child
    raise ValueError('episode lineage limit')


def _resolve_lifecycle_target(pipeline,message,expected,owned_reservation=None):
    """A recurrence question may bind a verified latest descendant of the Reply."""
    proof=_resolve_reply_target(pipeline,message)
    if not expected.get('recurrence_origin_number'): return proof
    if not proof or proof['number']!=expected['recurrence_origin_number']: return None
    with pipeline.store._lock:
        chain=_stored_recurrence_lineage(pipeline.store.connection,message.chat_id,pipeline.config.gh_repo,proof['number'],owned_reservation)
    if not chain: return None
    latest=chain[-1]; number=latest['number']
    observed=pipeline.github.lifecycle_snapshot(number)
    if (observed.get('number')!=number or observed.get('repo','').casefold()!=pipeline.config.gh_repo.casefold()
            or observed.get('state')!='closed' or not observed.get('observed_at')
            or not isinstance(observed.get('updated_at'),str) or not observed['updated_at'].strip()): return None
    return dict(proof,number=number,state='closed',updated_at=observed['updated_at'],
        recurrence_origin_number=proof['number'],recurrence_parent_source_id=latest['source_id'])


def _recurrence_predecessor(pipeline,source,parent):
    """Validate report chronology against both durable episode lineages."""
    from .store import _aware
    from datetime import datetime
    store=pipeline.store; repo=pipeline.config.gh_repo
    with store._lock:
        origins=store.connection.execute("""SELECT chat_id,source_id AS anchor,status FROM rules_related_episodes
            WHERE repo=? COLLATE NOCASE AND issue_number=?""",(repo,parent)).fetchall()
        legacy=store.connection.execute("""SELECT chat_id,anchor_message_id AS anchor,created_at FROM followup_episodes
            WHERE repo=? COLLATE NOCASE AND issue_number=?""",(repo,parent)).fetchall()
        if len(origins)+len(legacy)>1: raise ValueError('ambiguous episode lineage')
        for origin in [*origins,*legacy]:
            row=store.get(origin['chat_id'],origin['anchor'])
            if (origin['chat_id']!=source.chat_id or row is None or row['issue_number']!=parent
                    or row['issue_url']!=f'https://github.com/{repo}/issues/{parent}'
                    or source.message_id<=origin['anchor']
                    or _aware(source.received_at)<_aware(datetime.fromisoformat(row['received_at']))):
                raise ValueError('report predates latest episode')
        if origins and origins[0]['status']!='done': raise ValueError('episode unresolved')
        if legacy and _aware(source.received_at)<_aware(datetime.fromisoformat(legacy[0]['created_at'])):
            raise ValueError('report predates verified legacy episode')
    return bool(origins or legacy)


def _direct_related_episode(pipeline,source,topic,plan,batch_id,ordinal):
    """Use the existing episode reservation for directly grounded evidence."""
    from .models import Decision
    from .rules_pending_store import readonly_plan_id
    store=pipeline.store
    proof=plan['targets'][0]
    from .store import _to_message
    source=_to_message(store.get(source.chat_id,proof['reply_message_id']))
    originals,recurrence,historical=_related_members(pipeline,source,plan)
    answer=recurrence[0]
    parent=proof['number']
    with store._lock:
        successor=store.connection.execute('SELECT 1 FROM rules_related_episodes WHERE repo=? COLLATE NOCASE AND parent_number=?',
            (pipeline.config.gh_repo,parent)).fetchone()
        legacy_successor=store.connection.execute("""SELECT 1 FROM followup_episodes e JOIN followup_roots r
            ON r.root_key=e.parent_root_key WHERE r.issue_number=? AND e.repo=? COLLATE NOCASE LIMIT 1""",
            (parent,pipeline.config.gh_repo)).fetchone()
    try:
        predecessor=_recurrence_predecessor(pipeline,source,parent)
    except (ValueError,TypeError):
        return Decision('pending_review','rule',case_key=topic,reason='lifecycle_chronology_unavailable')
    # Receipt time dates the report, not an event described retrospectively.
    # The existing bound A/B question is the only host-verifiable assertion
    # that success happened AFTER the latest episode; arbitrary prose is not.
    if successor or legacy_successor or predecessor:
        if successor or legacy_successor:
            import json
            updated=[]
            try:
                for target in plan['targets']:
                    original_source=_to_message(store.get(target['chat_id'],target['reply_message_id']))
                    latest=_resolve_lifecycle_target(pipeline,original_source,dict(target,recurrence_origin_number=target['number']))
                    if latest is None: raise ValueError('latest episode unavailable')
                    updated.append(latest)
                with store._lock,store.connection:
                    row=store.connection.execute("SELECT plan FROM rules_batch_groups WHERE batch_id=? AND ordinal=? AND status='RESERVED'",(batch_id,ordinal)).fetchone()
                    if row is None or json.loads(row[0])!=plan: raise ValueError('question plan changed')
                    plan['targets']=updated
                    store.connection.execute('UPDATE rules_batch_groups SET plan=? WHERE batch_id=? AND ordinal=?',
                        (json.dumps(plan,ensure_ascii=False,separators=(',',':')),batch_id,ordinal))
                proof=updated[0]
            except (ValueError,TypeError):
                return Decision('pending_review','rule',case_key=topic,reason='lifecycle_latest_episode_unavailable')
        if pipeline.rules_snapshot.extensions.disposition('reused_success')!='QUESTION':
            return Decision('pending_review','rule',case_key=topic,reason='lifecycle_reused_success_pending')
        return _send_lifecycle_question(pipeline,source,topic,proof,
            pipeline.rules_snapshot.extensions.clarification['question'],
            readonly_plan_id(batch_id,ordinal,pipeline.rules_snapshot.fingerprint,plan),batch_id,ordinal)
    with store._lock,store.connection:
        inserted=store.connection.execute("INSERT OR IGNORE INTO rules_lifecycle_answers VALUES(?,?,?,?,'reserved')",
            (source.chat_id,source.message_id,answer.message_id,'recurrence')).rowcount
    if not inserted:
        return Decision('pending_review','rule',case_key=topic,reason='lifecycle_recurrence_pending')
    return _create_related_episode(pipeline,{'topic_id':topic,'parent_number':parent,'batch_id':batch_id,'ordinal':ordinal},source,answer,proof,plan,direct=True)


def _validate_saved_lifecycle_evidence(pipeline,topic,plan,originals,*,owned_reservation=None,fresh_assets=False,check_targets=True):
    """Validate host snapshots for either clarification answer before any write."""
    from . import document_reader
    from .store import _to_message
    import hashlib
    hashes=plan.get('lifecycle_sources')
    if hashes and hashes!={str(m.message_id):_source_evidence_id(m) for m in originals}:
        raise ValueError('source provenance changed')
    context=[]
    for mid,digest in (plan.get('lifecycle_context') or {}).items():
        row=pipeline.store.get(originals[0].chat_id,int(mid))
        if row is None or _source_evidence_id(_to_message(row))!=digest: raise ValueError('context provenance changed')
        context.append(_to_message(row))
    if check_targets:
        for target in plan.get('targets',()):
            authority=next((m for m in originals if (m.chat_id,m.message_id)==(target['chat_id'],target['reply_message_id'])),None)
            if authority is None or _resolve_lifecycle_target(pipeline,authority,target,owned_reservation)!=target:
                raise ValueError('saved lifecycle target changed')
    docs=[]
    if any(m.has_document for m in originals):
        stored=plan.get('document_reads')
        if not stored: raise ValueError('document proof missing')
        docs=document_reader.read_documents(originals,pipeline.attachments.downloader)
        if (not document_reader.valid_proof(stored,originals)
                or document_reader.proof(docs)!=[{k:v for k,v in row.items() if k!='processing'} for row in stored]):
            raise ValueError('document provenance changed')
    inspection=pipeline._prepared_images; owned=None
    try:
        if plan.get('lifecycle_pixels'):
            if fresh_assets:
                owned=pipeline.attachments.prepare_images(topic,originals);inspection=owned
            elif inspection is None:
                pipeline._prepared_images=pipeline.attachments.prepare_images(topic,originals);inspection=pipeline._prepared_images
            pixels=inspection.for_messages(originals)
            if plan['lifecycle_pixels']!={str(mid):hashlib.sha256(path.read_bytes()).hexdigest() for mid,path in pixels.items()}:
                raise ValueError('pixel provenance changed')
        if any(m.has_attachment for m in originals):
            expected=plan.get('lifecycle_assets')
            if not isinstance(expected,dict) or any(value is None for value in expected.values()):
                raise ValueError('attachment proof missing')
            actual=pipeline.attachments.capture_proof(topic,originals,prepared=inspection if not fresh_assets or owned is not None else None,
                document_reads=plan.get('document_reads',()))
            if actual!=expected or any(value is None for value in actual.values()): raise ValueError('attachment bytes changed')
    finally:
        if owned is not None:owned.close()
    return docs,context


def _prewrite_lifecycle_guard(pipeline,topic,plan,members,plan_origin,*,owned_reservation=None,require_roles=False,question_answer=False):
    """Reload all authority after waits; no DB lock is held during I/O or POST."""
    from .rules_pending_store import RulesHalt
    from .store import _to_message
    import json,hashlib
    store=pipeline.store
    try:
        # Always reconstruct from SQLite, never validate stale Message objects.
        with store._lock:
            originals=[]
            for key in plan['source_keys']:
                row=store.get(*key)
                if row is None: raise ValueError('source missing')
                originals.append(_to_message(row))
        docs,context=_validate_saved_lifecycle_evidence(pipeline,topic,plan,originals,owned_reservation=owned_reservation,fresh_assets=True,check_targets=False)
        if require_roles: _validate_recurrence_roles(plan,originals,context,docs)
        # Trusted target GET is the last external read after all file waits.
        for target in plan['targets']:
            row=store.get(target['chat_id'],target['reply_message_id'])
            if row is None or _resolve_lifecycle_target(pipeline,_to_message(row),target,owned_reservation)!=target:
                raise ValueError('target changed during proof reads')
        # Document/download/trusted-GET checks can wait. Finish with an atomic
        # metadata/plan/reservation read, then release SQLite before the POST.
        with store._lock:
            try:
                store.connection.execute('BEGIN IMMEDIATE')
                stored=store.connection.execute("""SELECT g.plan,g.status,b.fingerprint FROM rules_batch_groups g
                    JOIN rules_batches b ON b.batch_id=g.batch_id WHERE g.batch_id=? AND g.ordinal=?""",plan_origin).fetchone()
                if (not stored or stored['status']!=('DONE' if question_answer else 'RESERVED') or json.loads(stored['plan'])!=plan
                        or stored['fingerprint']!=pipeline.rules_snapshot.fingerprint): raise ValueError('saved plan changed')
                bound_topic=store.connection.execute('SELECT status,source_chat_id,phase FROM rules_topics WHERE topic_id=?',(topic,)).fetchone()
                if (not bound_topic or bound_topic['status']!='OPEN' or bound_topic['source_chat_id']!=originals[0].chat_id
                        or bound_topic['phase']=='LEGACY_REVIEW'): raise ValueError('bound topic is no longer active')
                if not question_answer:
                    batch_topic=store.connection.execute('SELECT status FROM rules_topics WHERE topic_id=?',(plan_origin[0],)).fetchone()
                    if not batch_topic or batch_topic['status']!='OPEN': raise ValueError('batch topic is no longer active')
                expected={tuple(key) for key in plan['source_keys']} | {(m.chat_id,m.message_id) for m in members}
                actual={tuple(row) for row in store.connection.execute('SELECT chat_id,message_id FROM rules_sources WHERE topic_id=?',(topic,))}
                if actual!=expected: raise ValueError('source membership changed')
                for message in members:
                    row=store.get(message.chat_id,message.message_id)
                    if row is None or _source_evidence_id(_to_message(row))!=_source_evidence_id(message): raise ValueError('source or confirmation changed')
                for mid,digest in (plan.get('lifecycle_sources') or {}).items():
                    row=store.get(originals[0].chat_id,int(mid))
                    if row is None or _source_evidence_id(_to_message(row))!=digest: raise ValueError('saved source changed')
                for mid,digest in (plan.get('lifecycle_context') or {}).items():
                    row=store.get(originals[0].chat_id,int(mid))
                    if row is None or _source_evidence_id(_to_message(row))!=digest: raise ValueError('saved context changed')
                authority=plan['targets'][0]
                from .lifecycle import partition_source_roles
                _,recurring,unknown=partition_source_roles(plan.get('lifecycle'),{m.message_id:m.reply_to_id for m in originals})
                if require_roles and unknown: raise ValueError('source roles changed')
                original_keys={(m.chat_id,m.message_id) for m in originals}
                recurring_keys={(m.chat_id,m.message_id) for m in originals if m.message_id in recurring}
                for message in members:
                    row=store.get(message.chat_id,message.message_id)
                    if any(row[field] is not None for field in ('issue_number','issue_url','case_key','group_key')):
                        raise ValueError('source ownership changed')
                    reserved=owned_reservation is not None and (message.chat_id,message.message_id) in recurring_keys and (message.chat_id,message.message_id) in original_keys
                    if (reserved and (row['decision']!='pending' or not row['github_called_at'])
                            or not reserved and (row['github_called_at'] is not None or row['decision'] not in ('pending_review','classifying','queued'))):
                        raise ValueError('source reservation changed')
                if question_answer:
                    from .rules_pending_store import readonly_plan_id
                    question=store.connection.execute('SELECT parent_number,repo,plan_id,fingerprint,question FROM rules_lifecycle_questions WHERE chat_id=? AND source_id=?',
                        (authority['chat_id'],authority['reply_message_id'])).fetchone()
                    expected_question=(authority['number'],pipeline.config.gh_repo,readonly_plan_id(*plan_origin,pipeline.rules_snapshot.fingerprint,plan),
                        pipeline.rules_snapshot.fingerprint,plan['lifecycle_question'])
                    question_notice=store.connection.execute("SELECT kind,status,notice_id FROM rules_notices WHERE topic_id=? AND ops_chat_id=? AND notice_id=? AND kind='question'",
                        (topic,members[-1].chat_id,members[-1].reply_to_id)).fetchone()
                    if (not question or tuple(question)!=expected_question or not question_notice
                            or tuple(question_notice)!=('question','sent',members[-1].reply_to_id)
                            or store.connection.execute("SELECT count(*) FROM rules_notices WHERE ops_chat_id=? AND notice_id=? AND status='sent'",(members[-1].chat_id,members[-1].reply_to_id)).fetchone()[0]!=1
                            or store.get(members[-1].chat_id,members[-1].reply_to_id) is not None):
                        raise ValueError('question authority changed')
                answer=store.connection.execute('SELECT choice,status,answer_id FROM rules_lifecycle_answers WHERE chat_id=? AND source_id=?',
                    (authority['chat_id'],authority['reply_message_id'])).fetchone()
                expected_answer=(('recurrence','reserved',owned_reservation[2]) if owned_reservation is not None
                    else ('evidence','reserved',members[-1].message_id))
                if not answer or tuple(answer)!=expected_answer: raise ValueError('confirmation reservation changed')
                if owned_reservation is not None:
                    parent,anchor,notice=owned_reservation
                    operation=store.connection.execute('SELECT source_id,answer_id,status FROM rules_related_episodes WHERE chat_id=? AND repo=? AND parent_number=?',
                        (originals[0].chat_id,pipeline.config.gh_repo,parent)).fetchone()
                    receipt=store.connection.execute('SELECT plan_hash,recurrence_keys,source_keys FROM rules_related_receipts WHERE chat_id=? AND repo=? AND parent_number=?',
                        (originals[0].chat_id,pipeline.config.gh_repo,parent)).fetchone()
                    digest=hashlib.sha256(json.dumps(plan,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf8')).hexdigest()
                    if (not operation or tuple(operation)!=(anchor,notice,'reserved') or not receipt or receipt[0]!=digest
                            or json.loads(receipt[1])!=[[m.chat_id,m.message_id] for m in sorted(originals,key=lambda m:(m.received_at,m.message_id)) if m.message_id in recurring]
                            or json.loads(receipt[2])!=plan['source_keys']):
                        raise ValueError('related reservation changed')
                else:
                    authority=plan['targets'][0]
                    operation=store.connection.execute('SELECT repo,issue_number,status FROM rules_comments WHERE chat_id=? AND message_id=?',
                        (authority['chat_id'],authority['reply_message_id'])).fetchone()
                    if not operation or tuple(operation)!=(pipeline.config.gh_repo,authority['number'],'reserved'):
                        raise ValueError('comment reservation changed')
                store.connection.commit()
            except Exception:
                if store.connection.in_transaction: store.connection.rollback()
                raise
    except Exception as error:
        if isinstance(error,RulesHalt): raise
        raise RulesHalt('saved lifecycle evidence changed or unavailable before POST; reservation retained') from None


def _validate_recurrence_roles(plan,originals,context,docs):
    """B resolves event timing, not an unproved source-role partition."""
    lifecycle=plan.get('lifecycle')
    if lifecycle and (lifecycle.get('knownworking_source_ids') or lifecycle.get('recurrence_source_ids')):
        if not _grounded_lifecycle(dict(lifecycle,kind='recurrence'),context,originals,docs):
            raise ValueError('source roles ungrounded')
    elif len(originals)!=1:
        raise ValueError('batch source roles remain uncertain')
    from .lifecycle import partition_source_roles
    _,_,unknown=partition_source_roles(lifecycle,{m.message_id:m.reply_to_id for m in originals})
    if unknown: raise ValueError('uncited source role has no proven Reply binding')


def _create_related_episode(pipeline,q,source,answer,proof,plan,*,direct=False):
    """Recheck all supplied evidence before the shared related reservation."""
    from .models import Decision
    from .rules_pending_store import RulesHalt
    previous=pipeline._prepared_images
    try:
        originals,_,_=_related_members(pipeline,source,plan)
        docs,context=_validate_saved_lifecycle_evidence(pipeline,q['topic_id'],plan,originals)
        _validate_recurrence_roles(plan,originals,context,docs)
        return _create_related_episode_inner(pipeline,q,source,answer,proof,plan,direct=direct)
    except Exception as error:
        if isinstance(error,RulesHalt):raise
        with pipeline.store._lock,pipeline.store.connection:
            pipeline.store.connection.execute("UPDATE rules_lifecycle_answers SET status='awaiting_recurrence' WHERE chat_id=? AND source_id=? AND answer_id=? AND status='reserved'",
                (source.chat_id,source.message_id,answer.message_id))
        result=Decision('pending_review','rule',case_key=q['topic_id'],reason='lifecycle_recurrence_evidence_changed')
        pipeline.store.finish(answer,result)
        return result
    finally:
        if pipeline._prepared_images is not previous:
            if pipeline._prepared_images is not None: pipeline._prepared_images.close()
            pipeline._prepared_images=previous


def _create_related_episode_inner(pipeline,q,source,answer,proof,plan,*,direct=False):
    """Create the first explicitly confirmed recurrence with readback and no replay."""
    from dataclasses import replace
    from .models import Classification, Decision
    from .issue_format import format_issue, plain_present
    from .followups import _recurrence_body
    from .rules_pending_store import RulesHalt
    from .ticket_templates import active
    store=pipeline.store; repo=pipeline.config.gh_repo; parent=q['parent_number']
    originals,recurrence,historical=_related_members(pipeline,source,plan)
    anchor=recurrence[0]
    notice_source=anchor if direct else answer
    recurrence_ids={m.message_id for m in recurrence}
    all_members=originals if direct else [*originals,answer]
    def defer():
        with store._lock,store.connection:
            changed=store.connection.execute("UPDATE rules_lifecycle_answers SET status='awaiting_recurrence' WHERE chat_id=? AND source_id=? AND answer_id=? AND status='reserved'",(source.chat_id,source.message_id,answer.message_id)).rowcount
        if changed!=1: raise RulesHalt('recurrence answer outcome unresolved; Owner inspection required')
        result=Decision('pending_review','rule',case_key=q['topic_id'],reason='lifecycle_recurrence_answer_pending')
        store.finish(answer,result)
        return result
    if pipeline.config.mode!='dry-run' and pipeline.notice_sender is None:
        import logging
        logging.getLogger(__name__).warning('Ops related notice unavailable topic=%s',q['topic_id'])
    if (pipeline.rules_snapshot.extensions.disposition('recurrence')!='RELATED' or pipeline.config.mode=='dry-run'
            or pipeline.notice_sender is None or not any(m.text.strip() or m.has_attachment for m in recurrence)):
        return defer()
    try:
        facts={name:field for name,field in plan['present'].items() if set(field['source_ids'])<=recurrence_ids}
        facts['intent']={'value':plan['intent'],'source_ids':[anchor.message_id]}
        # The recurrence re-check is a ticket_open-scoped decision: team_request (T1) never applies.
        readiness_facts=code_facts(recurrence,reply_target='none',team=False,
            seen_image_ids=frozenset(int(mid) for mid in (plan.get('lifecycle_pixels') or {}) if int(mid) in recurrence_ids),
            document_text_ids=frozenset(row['message_id'] for row in plan.get('document_reads',()) if row.get('read_status')=='read' and row['message_id'] in recurrence_ids))
        # A bound B is an explicit textual confirmation, but its ops message ID
        # must never enter the source-ID namespace or serve as field evidence.
        if not direct:
            readiness_facts=replace(readiness_facts,text='có')
        ready=pipeline.rules_snapshot.evaluate(facts,readiness_facts)
        if ready.state!='READY' or ready.intent not in ('bug','task','feedback'):
            return defer()
        values=[ready.present[name].value for name in ('object','observed','work','problem','proposal') if name in ready.present]
        if not values: return defer()
        present=plain_present(ready.present)
        summary=_ready_summary(ready.intent,present)
        classification=Classification(ready.intent,1.0,summary[:80],summary,'medium')
    except (ValueError,KeyError,TypeError):
        return defer()
    try:
        if _resolve_lifecycle_target(pipeline,source,proof)!=proof: return defer()
        for target in plan.get('targets',()):
            authority=next(m for m in originals if m.message_id==target['reply_message_id'])
            if _resolve_lifecycle_target(pipeline,authority,target)!=target: return defer()
        from .store import _aware
        from datetime import datetime
        target_row=store.get(source.chat_id,proof.get('recurrence_parent_source_id',proof.get('target_source_id',proof['reply_to_id'])))
        if target_row is None: return defer()
        for member in recurrence:
            if (member.message_id<=target_row['message_id'] or _aware(member.received_at)<_aware(datetime.fromisoformat(target_row['received_at']))): return defer()
            _recurrence_predecessor(pipeline,member,parent)
        if _recurrence_predecessor(pipeline,source,parent) and direct: return defer()
    except Exception:
        return defer()
    with store._lock:
        try:
            store.connection.execute('BEGIN IMMEDIATE')
            try:
                boundary=_recurrence_predecessor(pipeline,source,parent)
            except (ValueError,TypeError):
                store.connection.rollback()
                return defer()
            if boundary and direct:
                store.connection.rollback()
                return defer()
            # Existing legacy episodes or operations make this deliberately
            # narrow first-episode path ineligible; never reuse old success.
            prior=store.connection.execute('''SELECT 1 FROM followup_episodes e JOIN followup_roots r
                ON r.root_key=e.parent_root_key WHERE r.issue_number=? AND e.repo=? COLLATE NOCASE LIMIT 1''',(parent,repo)).fetchone()
            prior_op=store.connection.execute('''SELECT 1 FROM followup_operations o JOIN followup_jobs j ON j.id=o.job_id
                JOIN followup_roots r ON r.root_key=j.root_key WHERE r.issue_number=?
                AND o.kind='related_create' LIMIT 1''',(parent,)).fetchone()
            existing=store.connection.execute('SELECT 1 FROM rules_related_episodes WHERE repo=? COLLATE NOCASE AND parent_number=?',(repo,parent)).fetchone()
            notice=store.connection.execute("SELECT 1 FROM rules_notices WHERE topic_id=? AND kind='other'",(q['topic_id'],)).fetchone()
            members=store.connection.execute('SELECT count(*) FROM rules_sources WHERE topic_id=?',(q['topic_id'],)).fetchone()[0]
            source_states=[store.connection.execute('SELECT decision,github_called_at,case_key,group_key FROM messages WHERE chat_id=? AND message_id=?',(m.chat_id,m.message_id)).fetchone() for m in originals]
            if (prior or prior_op or existing or notice or members!=len(all_members) or any(row is None or tuple(row)!=('pending_review',None,None,None) for row in source_states)
                    or store.count_recent_issues()>=pipeline.config.max_issues_per_hour):
                store.connection.rollback()
                return defer()
            store.connection.execute("INSERT INTO rules_related_episodes(chat_id,repo,parent_number,source_id,answer_id,status) VALUES(?,?,?,?,?,'reserved')",
                (source.chat_id,repo,parent,anchor.message_id,notice_source.message_id))
            import hashlib,json
            plan_hash=hashlib.sha256(json.dumps(plan,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf8')).hexdigest()
            store.connection.execute('INSERT INTO rules_related_receipts VALUES(?,?,?,?,?,?)',
                (source.chat_id,repo,parent,plan_hash,json.dumps([[m.chat_id,m.message_id] for m in recurrence]),json.dumps(plan['source_keys'])))
            for member in recurrence:
                changed=store.connection.execute("UPDATE messages SET decision='pending',github_called_at=? WHERE chat_id=? AND message_id=? AND decision='pending_review' AND github_called_at IS NULL",
                    (store.clock().isoformat(),member.chat_id,member.message_id)).rowcount
                if changed!=1: raise RulesHalt('recurrence reservation changed')
            store.connection.commit()
        except Exception as error:
            if store.connection.in_transaction: store.connection.rollback()
            raise RulesHalt('recurrence reservation unresolved; Owner inspection required') from error
    try:
        found=pipeline._images(q['topic_id'],recurrence,live=True,
            document_reads=[row for row in plan.get('document_reads',()) if row['message_id'] in recurrence_ids],asset_proofs=plan.get('lifecycle_assets')) if any(m.has_attachment for m in recurrence) else None
        # Upload may wait: re-read target and latest boundary immediately before POST.
        if _resolve_lifecycle_target(pipeline,source,proof,(parent,anchor.message_id,notice_source.message_id))!=proof:
            raise RulesHalt('related target changed after attachment processing')
        if _recurrence_predecessor(pipeline,source,parent) and direct:
            raise RulesHalt('related predecessor changed after attachment processing')
        issue=format_issue(anchor,classification,'rule',False,pipeline.config.ollama.model,
            case_messages=recurrence if direct else [*recurrence,answer],key_message_keys=tuple((m.chat_id,m.message_id) for m in recurrence),
            max_quoted=len(recurrence)+(0 if direct else 1),details=_ready_details(present),rule_id=ready.rule,
            images=found.images if found else (),documents=found.documents if found else (),notes=found.notes if found else ())
        issue=replace(issue,body=_recurrence_body(issue.body,f'https://github.com/{repo}/issues/{parent}'))
        from .editor_publish import create
        def guard():
            _prewrite_lifecycle_guard(pipeline,q['topic_id'],plan,all_members,(q['batch_id'],q['ordinal']),
            owned_reservation=(parent,anchor.message_id,notice_source.message_id),require_roles=True,question_answer=not direct)
            return True
        guard()
        number,_,issue=create(pipeline,found,issue,q['topic_id'],route="n9",check=guard)
        if type(number) is not int or number<=0 or pipeline.github.verify_created_issue(number,issue)!=number:
            raise ValueError('related issue readback not verified')
        url=f'https://github.com/{repo}/issues/{number}'
        notice_body=active().render('group-replies.md','followup.recurrence')+'\n'+url
        with store._lock,store.connection:
            changed=store.connection.execute("UPDATE rules_related_episodes SET status='verified',issue_number=?,issue_url=?,notice_body=? WHERE chat_id=? AND repo=? AND parent_number=? AND status='reserved'",
                (number,url,notice_body,source.chat_id,repo,parent)).rowcount
            if changed!=1: raise RulesHalt('related issue ledger changed')
            sequence=store.connection.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM rules_notices WHERE topic_id=?',(q['topic_id'],)).fetchone()[0]
            store.connection.execute("INSERT INTO rules_notices VALUES(?,?,?,'other','reserved',NULL)",
                (q['topic_id'],sequence,pipeline.config.telegram.ops_chat_id))
        try:
            sent=pipeline.notice_sender(pipeline.config.telegram.ops_chat_id,None,_ops_text(source,q['topic_id'],notice_body))
        except Exception:
            sent=None
        if not pipeline.rules_pending.finish_notice(q['topic_id'],sequence,sent) or type(sent) is not int or sent<=0:
            import logging
            logging.getLogger(__name__).warning('Ops related notice outcome unresolved topic=%s',q['topic_id'])
            raise RulesHalt('related episode notice unresolved')
        with store._lock,store.connection:
            notice=store.connection.execute('SELECT kind,status,notice_id FROM rules_notices WHERE topic_id=? AND sequence=?',(q['topic_id'],sequence)).fetchone()
            episode=store.connection.execute('SELECT status,issue_number,issue_url,notice_body FROM rules_related_episodes WHERE chat_id=? AND repo=? AND parent_number=?',(source.chat_id,repo,parent)).fetchone()
            if notice is None or tuple(notice)!=('other','sent',sent) or not _ops_notice_identity(store.connection,pipeline.config.telegram.ops_chat_id,sent) or episode is None or tuple(episode)!=('verified',number,url,notice_body):
                raise RulesHalt('related episode notice unresolved')
            mappings=[(m,'issue' if (m.chat_id,m.message_id)==(anchor.chat_id,anchor.message_id) else 'followup',number,url) for m in recurrence]
            mappings += [(m,'followup',parent,f'https://github.com/{repo}/issues/{parent}') for m in historical]
            if not direct: mappings.append((answer,'followup',number,url))
            for item,state,target_number,target_url in mappings:
                changed=store.connection.execute("UPDATE messages SET decision=?,tier='rule',issue_number=?,issue_url=?,reason='lifecycle_related_episode' WHERE chat_id=? AND message_id=?",
                    (state,target_number,target_url,item.chat_id,item.message_id)).rowcount
                mapped=store.connection.execute('SELECT decision,issue_number,issue_url,reason FROM messages WHERE chat_id=? AND message_id=?',(item.chat_id,item.message_id)).fetchone()
                if changed!=1 or mapped is None or tuple(mapped)!=(state,target_number,target_url,'lifecycle_related_episode'):
                    raise RulesHalt('related source mapping unresolved')
            if store.connection.execute("UPDATE rules_related_episodes SET status='done' WHERE chat_id=? AND repo=? AND parent_number=? AND status='verified'",(source.chat_id,repo,parent)).rowcount!=1:
                raise RulesHalt('related issue ledger changed')
            if store.connection.execute("UPDATE rules_lifecycle_answers SET status='done' WHERE chat_id=? AND source_id=? AND answer_id=? AND status='reserved'",(source.chat_id,source.message_id,answer.message_id)).rowcount!=1:
                raise RulesHalt('recurrence answer ledger changed')
            if store.connection.execute("UPDATE rules_topics SET status='CLOSED' WHERE topic_id=? AND status='OPEN'",(q['topic_id'],)).rowcount!=1:
                raise RulesHalt('related topic completion unresolved')
        return Decision('issue','rule',case_key=q['topic_id'],issue_number=number,issue_url=url,reason='lifecycle_related_episode')
    except Exception as error:
        raise RulesHalt('related episode outcome unresolved; Owner inspection required') from error


def _hold_lifecycle_reply(pipeline,message):
    """Never reclassify descendants of an unresolved closed-ticket episode."""
    if message.reply_to_id is None or not pipeline.rules_snapshot.extensions: return None
    from .models import Decision
    store=pipeline.store
    with store._lock:
        row=store.connection.execute('''SELECT DISTINCT q.topic_id,t.status FROM rules_lifecycle_questions q
            JOIN rules_topics t ON t.topic_id=q.topic_id
            LEFT JOIN rules_sources s ON s.topic_id=q.topic_id AND s.chat_id=q.chat_id
            LEFT JOIN group_notices n ON n.chat_id=q.chat_id AND n.message_id=q.source_id AND n.status='sent'
            WHERE q.chat_id=? AND ((t.status='OPEN' AND s.message_id=?) OR n.notice_message_id=?)''',
            (message.chat_id,message.reply_to_id,message.reply_to_id)).fetchall()
        parent=store.get(message.chat_id,message.reply_to_id) if not row else None
    if not row and not (parent and parent['decision']=='pending_review' and
                        isinstance(parent['reason'],str) and parent['reason'].startswith('lifecycle_')):
        return None
    topic=row[0]['topic_id'] if len(row)==1 else None
    if topic is not None and row[0]['status']=='OPEN':
        pipeline.rules_pending.add_source(topic,message.chat_id,message.message_id)
    result=Decision('pending_review','rule',case_key=topic,reason='lifecycle_reply_awaiting_resolution')
    store.finish(message,result)
    return result


_PARENT_PULL_ASSIGNMENT = ('case_key', 'group_key', 'issue_number', 'issue_url', 'github_called_at')
_PARENT_PULL_UNASSIGNED = ' AND '.join(f'm.{key} IS NULL' for key in _PARENT_PULL_ASSIGNMENT)
_PARENT_PULL_OPEN = """EXISTS (
    SELECT 1 FROM rules_sources s JOIN rules_topics t ON t.topic_id=s.topic_id
    WHERE s.chat_id=m.chat_id AND s.message_id=m.message_id AND t.status='OPEN'
)"""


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

    if not sources or not _decide_applies(pipeline, sources[0].chat_id):
        return [], {}
    snapshot = pipeline.rules_snapshot
    replies = [m for m in sources if m.reply_to_id is not None and not m.is_forward
               and not rules.COMMAND.match(m.text or '')
               and not _parent_pull_content_filtered(snapshot, m, historical=False)]
    if not replies:
        return [], {}
    chat_replies = _chat_reply_ids(pipeline, sources)
    banter = _banter_history(pipeline, sources)
    filters = {m.message_id: _local_rule(snapshot, [m], banter, chat_replies) for m in sources}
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


_NO_PARENT_PULL_CHILD = ':no-parent-pull:'
_NO_PARENT_PULL_RULE = 'rules_parent_pull_no_retry'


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


def _complete_group_without_effect(store, batch_id, ordinal):
    with store._lock, store.connection:
        store.connection.execute("""UPDATE rules_batch_groups SET status='DONE'
            WHERE batch_id=? AND ordinal=? AND status='PLANNED'""", (batch_id, ordinal))


def _batch_key(sources):
    return f'batch:{sources[0].chat_id}:{min(m.message_id for m in sources)}'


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


def _process_batch(pipeline, sources, batch_id=None, *, allow_parent_pull=True, parent_selection=None,
                   replay_key=None):
    from .store import _to_message

    key = batch_id or replay_key or _batch_key(sources)
    cached = pipeline.rules_pending.batch(key)
    decide = _decide_applies(pipeline, sources[0].chat_id)
    early = trace = None
    pulled, reply_pulls = [], {}
    if cached is None and decide:
        early, trace = _intake_trace(pipeline, sources, decide)
        if (allow_parent_pull and (early is None or early.rule == REPLY_CHAT_RULE)
                and any(m.reply_to_id is not None for m in sources)
                and not _parent_pull_disabled(pipeline.store, key)):
            pulled, reply_pulls = parent_selection or _pull_parents(pipeline, sources)
            if early is not None and reply_pulls:
                early = None
                trace.update(handled_by_code=False, decided_rule=None, rule_text=None,
                             handoff='assistant', reason='Xét tin cha F2 trước khi áp F6')
    elif cached is not None:
        pull_checkpoint = any(plan.get('pulled_keys') or plan.get('pull_fallback_batch') for _, plan, _ in cached[1])
        child_checkpoint = _is_parent_pull_child(key) and any(
            status == 'PLANNED' and plan.get('authority') == 'decide' for _, plan, status in cached[1])
        if not decide and (pull_checkpoint or child_checkpoint):
            cached = pipeline.rules_pending.restart_parent_pull_batch(
                key, {(m.chat_id, m.message_id) for m in sources}, pipeline.rules_snapshot.fingerprint,
                fallback_suffix=_NO_PARENT_PULL_CHILD)
        elif decide and any((plan.get('pulled_keys') or plan.get('pull_fallback_batch'))
                            and plan.get('authority') != 'decide' for _, plan, _ in cached[1]):
            from .models import Decision
            return Decision('pending_review', 'rule', case_key=key, reason='rules_authority_changed')
        # New-source membership remains stable. The saved plan owns the historical sources for replay.
        if decide:
            pulled = [_to_message(row) for _, plan, status in cached[1] if status == 'PLANNED'
                      for source_key in plan.get('pulled_keys', ())
                      if (row := pipeline.store.get(*source_key)) is not None]
    expanded = sorted([*sources, *pulled], key=lambda m: m.message_id) if pulled else sources
    previous_images = pipeline._prepared_images
    pipeline._prepared_images = None
    try:
        if any(m.has_image for m in expanded) and getattr(pipeline.classifier, 'supports_vision', False):
            pipeline._prepared_images = pipeline.attachments.prepare_images(
                batch_id or f'{sources[0].chat_id}:{sources[0].message_id}', expanded)
        return _process_batch_inner(pipeline, sources, batch_id, expanded, reply_pulls, early, trace, key)
    except _RetryWithoutParentPull:
        pass
    finally:
        if pipeline._prepared_images is not None:
            pipeline._prepared_images.close()
        pipeline._prepared_images = previous_images
    return _process_batch(pipeline, sources, batch_id, allow_parent_pull=False, replay_key=replay_key)


def _hold_rule(snapshot, rule):
    from dataclasses import replace
    return replace(snapshot.prefilter_decision(), state='HOLD', rule=rule)


def _guard_reason(store, run_id):
    """R5 returns a coarse outcome. The run carries the failing guard's ID."""
    import json
    from .assistant_contract import GUARDS
    with store._lock:
        row = store.connection.execute(
            'SELECT decision_rule,error_class,outcomes_json FROM classification_runs WHERE run_id=?',
            (run_id,)).fetchone()
    if row:
        for reason in (row['decision_rule'], row['error_class']):
            if reason in GUARDS or reason == 'listener_empty_issue':
                return reason
        try:
            for group in json.loads(row['outcomes_json'] or '[]'):
                for violation in group.get('violations', ()):
                    if violation.get('guard') in GUARDS:
                        return violation['guard']
        except (TypeError, ValueError, AttributeError):
            pass
    return 'guard_unknown'


def _decide_request_too_large(store, run_id):
    if run_id is None:
        return False
    with store._lock:
        return store.connection.execute("""SELECT 1 FROM classification_runs WHERE run_id=? AND error_class='too_large'
            UNION ALL SELECT 1 FROM classification_model_calls WHERE run_id=? AND error_class='too_large' LIMIT 1""",
            (run_id, run_id)).fetchone() is not None


def _decide_batch(pipeline, sources, batch_id, proofs, documents, images, context, trace, *,
                  original_sources, reply_pulls, reply_target_ids):
    import json
    import time
    from dataclasses import replace
    from .assistant_contract import GuardContext, PHASE_DECIDE, docs_only_enabled, to_plan
    from .assistant_extractor import batch_fingerprint, visible_recent_candidates
    from .recent_tickets import candidates
    from .rules_creation_store import deferred_message
    from .rules_extraction import TOO_LARGE, partition_and_extract
    from .ticket_templates import active

    snapshot = pipeline.rules_snapshot
    runtime = getattr(pipeline, 'assistant_runtime', None)
    if runtime is None:
        return None, None, 'infra'
    body = []
    sizes = []
    reference = _pull_batch_reference(pipeline, original_sources) if reply_pulls else None
    # The normal extractor accepts history only before every source. Pulled
    # evidence predates some legitimate context, so project that history separately.
    partition_and_extract(pipeline.classifier, snapshot, sources, images=images,
                          documents=documents, read_context=() if reply_pulls else context,
                          body_out=body, size_out=sizes)
    packet = json.loads(body[0]['messages'][1]['content']) if body else None
    repro_enabled = getattr(getattr(pipeline.config, 'code_repro', None), 'enabled', False)
    include_upcoming = repro_enabled
    if include_upcoming:
        with pipeline.store._lock:
            include_upcoming = not any(deferred_message(
                pipeline.store.connection, message.chat_id, message.message_id) for message in original_sources)
    ticket_candidates = candidates(pipeline.store, original_sources, pipeline.config.gh_repo,
                                   include_upcoming=include_upcoming) if body else ()
    recent_targets = {row['number']: row for row in ticket_candidates if row.get('kind') != 'upcoming'}
    upcoming_targets = {row['candidate_id']: row for row in ticket_candidates if row.get('kind') == 'upcoming'}
    if body and reply_pulls:
        packet['parent_pull'] = reply_pulls
        anchor = min(original_sources, key=lambda m: m.message_id)
        if not _fit_pulled_batch_context(pipeline.classifier, snapshot, body[0], packet, sources, context,
                                        anchor=anchor, reference=reference, reply_target_ids=reply_target_ids,
                                        recent_candidates=visible_recent_candidates(recent_targets, upcoming_targets)):
            sizes.append(TOO_LARGE)
            body.clear()
        else:
            delivered = {row['message_id'] for row in packet.get('read_only_context', ())}
            context = [message for message in context if message.message_id in delivered]
    thread = _batch_thread(pipeline, original_sources, batch_id)
    if not body:
        reason = 'too_large' if sizes else 'invalid_packet'
        with classification_log.run(snapshot, sources, images, phase=PHASE_DECIDE,
                                    topic_id=batch_id, code_precheck=trace, log_thread_id=thread) as logged:
            if logged is not None:
                logged.values.update(error_class=reason, error=reason)
        return None, None, reason
    chat_id = sources[0].chat_id
    rows = _snapshot_rule_rows(snapshot, include_code_only=docs_only_enabled())
    blocks = active().blocks['group-replies.md']
    reads = {row['message_id']: row for row in documents if row.get('read_status') == 'read'}
    proofs = {mid: proof for mid, proof in proofs.items() if proof is not None}
    guard = GuardContext(
        message_ids=frozenset(packet['source_ids']), chat_id=chat_id, gh_repo=pipeline.config.gh_repo,
        reply_targets={mid: (proof['number'], proof['state']) for mid, proof in proofs.items()},
        reply_proofs=proofs, tool_targets={}, rule_ids=frozenset(rows),
        rule_text=lambda rule: _rule_row_text(rows[rule]),
        question_block_ids=frozenset(block for block in blocks if block.startswith(('ask.', 'question.'))),
        max_value_chars=snapshot.limits['max_value_chars'],
        max_fields_per_ask=snapshot.limits['max_fields_per_ask'],
        append_confidence=pipeline.config.assistant.append_confidence,
        seen_image_ids=frozenset(packet['images_order']), read_document_ids=frozenset(reads),
        document_reads=reads,
        recent_targets=recent_targets,
        upcoming_targets=upcoming_targets,
        upcoming_enabled=repro_enabled,
    )
    deadline = getattr(runtime, 'clock', time.monotonic)() + pipeline.config.assistant.turn_deadline_s
    data = dict(packet, images=images, documents=documents, read_context=context)
    decisions, run_id, outcome = runtime.decide(dict(
        sources=tuple(sources), snapshot=snapshot, data=data, fingerprint=batch_fingerprint(sources),
        id_space='message', topic_id=batch_id, chat_id=chat_id, guard_ctx=guard,
        code_precheck=trace, log_thread_id=thread, deadline=deadline,
    ))
    if outcome == 'model_error' and _decide_request_too_large(pipeline.store, run_id):
        return None, run_id, 'too_large'
    if outcome != 'done' or not decisions:
        return None, run_id, outcome
    return [to_plan(replace(group, run_id=run_id), rules_fingerprint=snapshot.fingerprint)
            for group in decisions], run_id, outcome


def _upcoming_handoffs(pipeline, batch_id, plans):
    import hashlib
    from .recent_tickets import upcoming_still_proven
    from .rules_creation_store import DeferredReceipt
    from .store import _to_message

    handoffs = []
    for ordinal, plan in enumerate(plans):
        targets = plan.get('targets', ())
        if len(targets) != 1 or targets[0].get('basis') != 'upcoming':
            continue
        proof = targets[0]
        members = [_to_message(pipeline.store.get(*key)) for key in plan['source_keys']]
        if not upcoming_still_proven(pipeline.store, proof, members, pipeline.config.gh_repo):
            plan['upcoming_fallback_batch'] = f'{batch_id}:upcoming-fallback:{ordinal}'
            continue
        bundle = hashlib.sha256(f'{batch_id}\0{ordinal}\0{proof["intent_id"]}'.encode()).hexdigest()
        replay = f'{_batch_key(members)}:replay:{bundle}'
        receipts = tuple(DeferredReceipt(
            member.chat_id, member.message_id, member.received_at,
            dict(kind='upcoming', batch_id=batch_id, batch_ordinal=ordinal, repo=pipeline.config.gh_repo,
                 source_digest=_source_evidence_id(member)), proof, bundle, replay,
        ) for member in members)
        handoffs.append((ordinal, proof['intent_id'], receipts))
    return handoffs


def _replay_append_fallback(pipeline, batch_id, ordinal, plan, topic, members):
    targets = plan.get('targets', ())
    if not plan.get('upcoming_replay') or len(targets) != 1 or not targets[0].get('creation_intent_id'):
        return None
    snapshot = pipeline.rules_pending.topic_snapshot(topic)
    try:
        usable = (snapshot is None or snapshot['status'] == 'OPEN') and _append_target_current(
            pipeline, targets[0], members)
    except Exception:
        usable = False
    if usable:
        return None
    return _save_replay_append_fallback(pipeline, batch_id, ordinal)


def _save_replay_append_fallback(pipeline, batch_id, ordinal, *, reserved=False):
    from .rules_pending_store import RulesHalt

    child = f'{batch_id}:upcoming-fallback:{ordinal}'
    if not pipeline.rules_pending.fallback_replay_append(batch_id, ordinal, child, reserved=reserved):
        raise RulesHalt('creation replay append plan changed; Owner inspection required')
    return child


def _run_upcoming_fallback(pipeline, batch_id, ordinal, child, members):
    from .models import Decision

    result = _process_batch(pipeline, members, replay_key=child)
    if result is None:
        return Decision('pending_review', 'rule', case_key=batch_id, reason='rules_creation_replay_pending')
    if result.reason != 'rules_pending_changed':
        _complete_group_without_effect(pipeline.store, batch_id, ordinal)
    return result


def _reject_decide_plan(pipeline, sources, batch_id, reason):
    from .models import Decision
    from .rules_creation_store import owned_source
    from .store import _to_message

    pending = pipeline.rules_pending
    guard = reason if reason.startswith('guard_') else 'guard_' + reason
    result = Decision('pending_review', 'rule', case_key=batch_id, reason=guard)

    def settle(blocked_plans):
        connection = pipeline.store.connection
        _, groups = pending.batch(batch_id)
        done = {tuple(key) for _, plan, status in groups if status == 'DONE' for key in plan['source_keys']}
        keys = {tuple(key) for plan in blocked_plans.values() for key in plan['source_keys']} - done
        for key in keys:
            row = pipeline.store.get(*key)
            if (row is not None and row['decision'] in ('queued', 'classifying', 'pending_review')
                    and row['case_key'] is None and row['github_called_at'] is None
                    and owned_source(connection, *key) is None
                    and connection.execute("""SELECT 1 FROM rules_creation_deferred
                        WHERE chat_id=? AND message_id=? AND state IN ('waiting','released')""", key).fetchone() is None):
                pipeline.store._finish_message_sql(_to_message(row), result)
        protected_runs = {plan.get('run_id') for ordinal, plan, _ in groups if ordinal not in blocked_plans}
        blocked_runs = {plan.get('run_id') for plan in blocked_plans.values()} - protected_runs - {None}
        connection.executemany("""UPDATE classification_runs SET final_state='HOLD',decision_rule=?,error_class=?
            WHERE run_id=? AND topic_id=? AND code_precheck_json IS NOT NULL""",
            ((guard, guard, run, batch_id) for run in blocked_runs))

    if not pending.block_planned_batch(batch_id, settle=settle):
        return Decision('pending_review', 'rule', case_key=batch_id, reason=reason)
    pending.record_decision(batch_id, _hold_rule(pipeline.rules_snapshot, guard))
    with pipeline.store._lock, pipeline.store.connection:
        pipeline.store.connection.execute('UPDATE rules_topics SET attempt_reserved=0 WHERE topic_id=?', (batch_id,))
    _escalate(pipeline, sources[0], batch_id)
    return result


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


def _process_batch_inner(pipeline, sources, batch_id, expanded, reply_pulls, early, trace, checkpoint_id=None):
    from .assistant_contract import DEFAULT_QUESTION_BLOCK, guard_provenance
    from .models import Decision
    from .rules_creation_store import owned_source
    from .thinking import decision_turn
    pending=pipeline.rules_pending
    checkpoint_id = checkpoint_id or batch_id or _batch_key(sources)
    cached = pending.batch(checkpoint_id)
    preflight_sources = sources
    if cached is not None:
        planned, protected = set(), set()
        for _, plan, status in cached[1]:
            (planned if status == 'PLANNED' else protected).update(map(tuple, plan['source_keys']))
        with pipeline.store._lock:
            connection = pipeline.store.connection
            preflight_sources = [member for member in sources
                if (key := (member.chat_id, member.message_id)) in planned
                and key not in protected and owned_source(connection, *key) is None]
    handled=[]; remaining=[]
    for member in preflight_sources:
        result=(Decision('pending_review','rule',reason='status_reply_requires_ops') if _status_source_reply(pipeline,member) else None)
        if result is not None: pipeline.store.finish(member,result)
        result=result or (_lifecycle_answer(pipeline,member) if batch_id is None else None) or _hold_lifecycle_reply(pipeline,member)
        if result is None: remaining.append(member)
        else: handled.append(result)
    if handled:
        if batch_id is not None or cached is not None:
            return Decision('pending_review','rule',case_key=checkpoint_id,reason='lifecycle_reply_awaiting_resolution')
        if remaining:
            handled.append(_process_batch(pipeline,remaining))
        return handled[0] if len(handled)==1 else pipeline._combine('lifecycle-batch',handled)
    with pipeline.store._lock:
        blocked=any(m.reply_to_id is not None and pipeline.store.connection.execute('''SELECT 1 FROM rules_sources s
            JOIN rules_topics t ON t.topic_id=s.topic_id WHERE s.chat_id=? AND s.message_id=?
            AND t.status='OPEN' AND t.phase='LEGACY_REVIEW' LIMIT 1''',(m.chat_id,m.reply_to_id)).fetchone() for m in preflight_sources)
    if blocked:
        result=Decision('pending_review','rule',reason='legacy_transition_awaiting_release')
        for m in preflight_sources: pipeline.store.finish(m,result)
        return result
    ids={m.message_id for m in expanded}
    pulled_ids=frozenset(ids - {m.message_id for m in sources})
    external=[m for m in sources if m.reply_to_id is not None and m.reply_to_id not in ids]
    batch_id = checkpoint_id
    if cached is None:
        from .rules_analysis import has_binding
        if has_binding(pipeline.store.connection,[(m.chat_id,m.message_id) for m in sources]):
            return Decision('pending_review','rule',case_key=batch_id,reason='rules_analysis_orphaned_receipt')
        pending.create(batch_id,sources[0].chat_id,sources[0].message_id)
        for source in sources[1:]: pending.add_source(batch_id,source.chat_id,source.message_id)
        snapshot = pipeline.rules_snapshot
        decide = _decide_applies(pipeline, sources[0].chat_id)
        if not decide:
            early = trace = None
        chat_replies = _chat_reply_ids(pipeline, sources)
        f6_ids = {m.message_id for m in sources if m.message_id in reply_pulls and m.message_id in chat_replies
                  and snapshot.reply_chat_match(m, True)}
        attempt = audit_after = None

        def retry_without_pull():
            _retry_without_parent_pull(pipeline.store, batch_id, snapshot.fingerprint,
                                       attempt=attempt, audit_after=audit_after)

        wait_options = {'original_sources': sources} if reply_pulls else {}
        if f6_ids:
            wait_options['on_unavailable'] = retry_without_pull
        wait = _assistant_wait(pipeline, expanded, batch_id, **wait_options) if early is None else None
        if wait is not None: return wait
        attempt=pending.reserve_attempt(batch_id,pipeline.rules_snapshot.limits['hold_max_retries'])
        if attempt is None: return _escalate(pipeline,sources[0],batch_id)
        for source in sources:
            pipeline.store.finish(source,Decision('pending_review','rule',case_key=batch_id,reason='rules_extract_pending'))
        too_large=False
        decide_plans = None
        if reply_pulls:
            with pipeline.store._lock:
                audit_after = classification_log.parent_pull_checkpoint(pipeline.store.connection)

        with decision_turn(pipeline,'rules:' + batch_id,batch_id,sources[0].message_id) as turn:
            pending_bindings={}
            proofs={}
            if not decide and not snapshot.extensions:
                try:
                    for m in external:
                        pending_bindings[m.message_id]=pending.topic_for_source_reply(m.chat_id,m.reply_to_id,
                            pipeline.rules_snapshot.limits['pending_expiry_days'])
                        proofs[m.message_id]=None if pending_bindings[m.message_id] else _resolve_reply_target(pipeline,m)
                except Exception:
                    pending.finish_attempt(batch_id,attempt)
                    return Decision('pending_review','rule',case_key=batch_id,reason='lifecycle_lookup_failed')
                if any(proof and proof['state']=='closed' for proof in proofs.values()):
                    pending.finish_attempt(batch_id,attempt,success=True)
                    return Decision('pending_review','rule',case_key=batch_id,reason='closed_target_not_supported')
            def reply_target(members):
                for m in members:
                    if m not in external or m.message_id in pending_bindings: continue
                    binding=pending.topic_for_source_reply(m.chat_id,m.reply_to_id,
                        pipeline.rules_snapshot.limits['pending_expiry_days'])
                    pending_bindings[m.message_id]=binding
                    proofs[m.message_id]=None if binding else _resolve_reply_target(pipeline,m)
                targets={proofs[m.message_id]['number'] for m in members if proofs.get(m.message_id)}
                if len(targets)>1: raise ValueError('conflicting reply targets')
                states={proofs[m.message_id]['state'] for m in members if proofs.get(m.message_id)}
                if len(states)>1: raise ValueError('conflicting lifecycle states')
                return ('ticket_closed' if states=={'closed'} else 'ticket_open') if targets else 'none'
            pending_reply = False
            if decide and early is None:
                try:
                    for member in external:
                        pending_bindings[member.message_id] = pending.topic_for_source_reply(
                            member.chat_id, member.reply_to_id, snapshot.limits['pending_expiry_days'])
                    if not any(pending_bindings.values()):
                        proofs.update((m.message_id, _resolve_reply_target(pipeline, m)) for m in external)
                    else:
                        # Keep the message-to-topic_ref merge on the rules executor.
                        pending_reply = True
                        pending_bindings.clear()
                        decide = False
                except Exception:
                    pending.finish_attempt(batch_id, attempt)
                    return Decision('pending_review', 'rule', case_key=batch_id, reason='lifecycle_lookup_failed')
                if not decide and reply_pulls:
                    retry_without_pull()
            from . import document_reader, document_processing
            documents=[] if early is not None else document_reader.read_documents(expanded,pipeline.attachments.downloader)
            if documents: documents=document_processing.prepare(documents,pipeline.classifier)
            by_id={m.message_id:m for m in expanded}
            unread=any(document_reader.text_intent(by_id[row['message_id']]) and row.get('read_status')!='read' for row in documents)
            images=pipeline._prepared_images.for_messages(expanded) if pipeline._prepared_images is not None else {}
            context, reply_target_ids = _batch_read_context(pipeline, expanded, sources, reply_pulls)
            outcome = None
            if decide and early is not None:
                groups = ((tuple(sources), early),)
                with classification_log.run(snapshot, sources, images, topic_id=batch_id, code_precheck=trace,
                                            log_thread_id=_batch_thread(pipeline, sources, batch_id)) as logged:
                    if logged is not None:
                        logged.result = groups
            elif decide:
                decide_plans, run_id, outcome = _decide_batch(
                    pipeline, expanded, batch_id, proofs, documents, images, context, trace,
                    original_sources=sources, reply_pulls=reply_pulls, reply_target_ids=reply_target_ids)
                guard = _guard_reason(pipeline.store, run_id) if outcome == 'guard' else None
                if reply_pulls and (outcome == 'too_large' or guard in ('guard_coverage', 'guard_image_split')
                        or _too_large(turn) or (outcome != 'done' and (
                            f6_ids or _decide_request_too_large(pipeline.store, run_id)))):
                    retry_without_pull()
                if decide_plans is not None and reply_pulls:
                    partition = ((plan['state'], [mid for _, mid in plan['source_keys']]) for plan in decide_plans)
                    if _parent_pull_needs_originals(partition, reply_pulls, f6_ids):
                        retry_without_pull()
                    for plan in decide_plans:
                        _prune_decide_pull(plan, reply_pulls, pulled_ids)
                    if any(plan['rule'] == 'rules_parent_pull_split' for plan in decide_plans):
                        retry_without_pull()
                groups = None
                if outcome == 'guard':
                    groups = ((tuple(sources), _hold_rule(snapshot, guard)),)
                elif outcome == 'invalid_packet':
                    groups = ((tuple(sources), _hold_rule(snapshot, 'guard_invalid_packet')),)
                elif outcome == 'infra':
                    with pipeline.store._lock, pipeline.store.connection:
                        pipeline.store.connection.execute('''UPDATE rules_topics SET attempt_reserved=0,attempts=attempts-1
                            WHERE topic_id=? AND attempt_reserved=1 AND attempts=?''', (batch_id, attempt))
                    return _assistant_wait(pipeline, expanded, batch_id, force=True, **wait_options)
                elif outcome == 'model_error':
                    pending.finish_attempt(batch_id, attempt)
                    if attempt >= snapshot.limits['hold_max_retries']:
                        return _escalate(pipeline, sources[0], batch_id)
                    return (_assistant_wait(pipeline, expanded, batch_id, **wait_options)
                            or Decision('pending_review', 'rule', case_key=batch_id, reason='rules_hold'))
            else:
                groups=None if unread else evaluate_batch(
                    pipeline.rules_snapshot, pipeline.classifier, sources, images=images, documents=documents,
                    reply_target_for=reply_target, read_context=context, banter_context=_banter_history(pipeline,sources),
                    chat_replies=chat_replies, pending_reply=pending_reply)
            too_large=outcome == 'too_large' or (groups is None and not unread and _too_large(turn))
            pending_groups={}
            if groups is not None:
                from dataclasses import replace
                from .store import _to_message
                bound_groups=[(index,members,{pending_bindings[m.message_id][0] for m in members if pending_bindings.get(m.message_id)})
                              for index,(members,_) in enumerate(groups)]
                bound_groups=[item for item in bound_groups if item[2]]
                if len(bound_groups)>1 or any(len(bound)!=1 for _,_,bound in bound_groups):
                    groups=None
                if groups is not None and bound_groups:
                    _,_,bound=bound_groups[0]
                    history=[pipeline.store.get(*pair) for pair in pending.sources(next(iter(bound))).values()]
                    if any(row is None or row['has_document'] for row in history): groups=None
            if groups is not None:
                for index,(members,_) in enumerate(groups):
                    bound={pending_bindings[m.message_id][0] for m in members if pending_bindings.get(m.message_id)}
                    if not bound: continue
                    if len(bound)!=1 or pending_groups:
                        groups=None; break  # One ordinary turn cannot safely re-extract multiple pending topics.
                    topic=next(iter(bound))
                    snapshot=pending.topic_snapshot(topic)
                    if snapshot is None or snapshot['status'] != 'OPEN': groups=None; break
                    refs={ref:(chat_id,message_id) for ref,chat_id,message_id in snapshot['sources']}
                    additions=[]
                    for member in members:
                        pair=(member.chat_id,member.message_id)
                        if pair not in refs.values():
                            ref=max(refs,default=0)+1
                            refs[ref]=pair
                            additions.append((ref,*pair))
                    rows=[(ref,pipeline.store.get(*pair)) for ref,pair in sorted(refs.items())]
                    if any(row is None for _,row in rows): groups=None; break
                    originals=[(ref,_to_message(row)) for ref,row in rows]
                    if any(m.has_document for _,m in originals): groups=None; break
                    lookup={(m.chat_id,m.message_id):ref for ref,m in originals}
                    scoped=[replace(m,message_id=ref,reply_to_id=lookup.get((m.chat_id,m.reply_to_id))) for ref,m in originals]
                    asked=next(pending_bindings[m.message_id][1] for m in members if pending_bindings.get(m.message_id))
                    scoped_images={}
                    if any(m.has_image for _,m in originals) and getattr(pipeline.classifier,'supports_vision',False):
                        actual={(m.chat_id,m.message_id):m for m in expanded}
                        actual.update({(m.chat_id,m.message_id):m for _,m in originals})
                        if pipeline._prepared_images is not None: pipeline._prepared_images.close()
                        pipeline._prepared_images=pipeline.attachments.prepare_images(batch_id,list(actual.values()))
                        scoped_images={lookup[(m.chat_id,m.message_id)]:path for m,path in pipeline._prepared_images.accepted
                                       if (m.chat_id,m.message_id) in lookup}
                    merged=evaluate_batch(pipeline.rules_snapshot,pipeline.classifier,scoped,images=scoped_images,asked_counts=asked,allow_mixed=True,
                                          topic_id=topic,ref_sources=originals,merge_parent=sources if pending_reply else ())
                    if merged is None or len(merged)!=1:
                        too_large=too_large or (merged is None and _too_large(turn))
                        groups=None; break
                    pending_groups[index]=(topic,merged[0][1],tuple(m.message_id for m in members if pending_bindings.get(m.message_id)),snapshot,additions)
        if groups is None and decide_plans is None:
            if too_large:
                if reply_pulls:
                    retry_without_pull()
                result=_request_too_large(pipeline,sources[0],batch_id,attempt)
                if result is not None: return result
            pending.finish_attempt(batch_id,attempt)
            return Decision('pending_review','rule',case_key=batch_id,reason='rules_hold')
        owner={m.message_id:i for i,(members,_) in enumerate(groups or ()) for m in members}
        if not decide and any(m.reply_to_id in owner and owner[m.message_id] != owner[m.reply_to_id]
               and groups[owner[m.message_id]][1].state not in ('ANALYZE','STATUS') for m in sources):
            pending.finish_attempt(batch_id,attempt)
            return Decision('pending_review','rule',case_key=batch_id,reason='rules_reply_partition_conflict')
        plans=decide_plans if decide_plans is not None else []
        for index,(members,decision) in enumerate(groups or ()):
            if not members:
                plans.append(dict(source_keys=[], state=decision.state))
                continue
            pending_group=pending_groups.get(index)
            if pending_group: decision=pending_group[1]
            if decision.state not in ('READY','APPEND','APPEND_CLOSED','NEED_INFO','CHAT','MEDIA_ONLY','ANALYZE','STATUS','HOLD','LIFECYCLE_QUESTION','RELATED'):
                pending.finish_attempt(batch_id,attempt)
                return Decision('pending_review','rule',case_key=batch_id,reason='rules_unsupported')
            assets=None
            if decision.state in ('RELATED','LIFECYCLE_QUESTION'):
                from dataclasses import replace
                if len(members)>pipeline.config.aggregation.max_messages_per_window:
                    decision=replace(decision,state='HOLD',rule='lifecycle_attachment_evidence_unavailable')
                else:
                    try:
                        assets=pipeline.attachments.capture_proof(batch_id,members,prepared=pipeline._prepared_images,
                            document_reads=document_reader.proof([row for row in documents if row['message_id'] in {m.message_id for m in members}]))
                        if any(value is None for value in assets.values()):raise ValueError('attachment unavailable')
                    except Exception:
                        assets=None
                        decision=replace(decision,state='HOLD',rule='lifecycle_attachment_evidence_unavailable')
            from .rules_analysis import persist as persist_analysis_review
            plans.append(dict(source_keys=[[m.chat_id,m.message_id] for m in members],state=decision.state,
                intent=decision.intent,intent_rule=decision.intent_rule,rule=decision.rule,
                present={k:{'value':v.value,'source_ids':list(v.source_ids)} for k,v in decision.present.items()},
                questions=list(decision.questions),asked_fields=list(decision.asked_fields),
                task=decision.task, analysis_review=(persist_analysis_review(pipeline.store,dict(decision.analysis_review,batch_id=batch_id,ordinal=index)) if decision.analysis_review else None),
                analysis_origin=([batch_id,index] if decision.analysis_review else None),
                lifecycle=decision.lifecycle,lifecycle_assets=assets,
                lifecycle_sources=({str(m.message_id):_source_evidence_id(m) for m in members} if decision.state in ('RELATED','LIFECYCLE_QUESTION') else None),
                lifecycle_pixels=({str(mid):__import__('hashlib').sha256(path.read_bytes()).hexdigest() for mid,path in images.items()
                    if mid in {m.message_id for m in members}} if decision.state in ('RELATED','LIFECYCLE_QUESTION') else None),
                lifecycle_context=({str(m.message_id):_source_evidence_id(m) for m in context
                    if m.message_id in {item.reply_to_id for item in members}} if decision.state in ('RELATED','LIFECYCLE_QUESTION') else None),
                lifecycle_question=(pipeline.rules_snapshot.extensions.clarification['question'] if decision.state in ('LIFECYCLE_QUESTION','RELATED') else None),
                lifecycle_evidence_answer=(pipeline.rules_snapshot.extensions.clarification['evidence_answer'] if decision.state in ('LIFECYCLE_QUESTION','RELATED') else None),
                lifecycle_recurrence_answer=(pipeline.rules_snapshot.extensions.clarification['recurrence_answer'] if decision.state in ('LIFECYCLE_QUESTION','RELATED') else None),
                lifecycle_source_evidence=(_source_evidence_id(members[0]) if decision.state in ('LIFECYCLE_QUESTION','RELATED') else None),
                targets=[] if decide else [proofs[m.message_id] for m in members if proofs.get(m.message_id)],
                pending_topic=pending_group[0] if pending_group else None,
                pending_reply_ids=list(pending_group[2]) if pending_group else [],
                document_reads=document_reader.proof(sorted([row for row in documents if row['message_id'] in {m.message_id for m in members}],key=lambda row:row['message_id']) if decision.analysis_review else [row for row in documents if row['message_id'] in {m.message_id for m in members}])))
            if decide:
                plans[-1].update(authority='decide', rule_text=trace['rule_text'])
        updates=[(index,group[0],group[3],group[4]) for index,group in pending_groups.items()]
        try:
            with pipeline.store._lock:
                handoffs = _upcoming_handoffs(pipeline, batch_id, plans) if decide else []
                saved = pending.save_batch(batch_id, pipeline.rules_snapshot.fingerprint, plans, updates,
                                           upcoming_handoffs=handoffs) if handoffs else pending.save_batch(
                    batch_id, pipeline.rules_snapshot.fingerprint, plans, updates)
        except Exception:
            if decide:
                pending.finish_attempt(batch_id, attempt)
            raise
        if not saved:
            pending.finish_attempt(batch_id,attempt)
            return Decision('pending_review','rule',case_key=batch_id,reason='rules_pending_changed')
        cached=pending.batch(batch_id)
    fingerprint,plans=cached
    from .rules_creation_store import intent_for_batch
    with pipeline.store._lock:
        intent_ordinals = {ordinal for ordinal, _, status in plans
                           if status in ('REPRO', 'RESERVED', 'BLOCKED', 'DONE')
                           and intent_for_batch(pipeline.store.connection, batch_id, ordinal) is not None}
    decide_batch = bool(plans) and all(plan.get('authority') == 'decide' for _, plan, _ in plans)

    def reject(reason):
        if decide_batch:
            return _reject_decide_plan(pipeline, sources, batch_id, reason)
        return Decision('pending_review', 'rule', case_key=batch_id, reason=reason)

    fingerprint_changed = fingerprint != pipeline.rules_snapshot.fingerprint
    if fingerprint_changed and not decide_batch:
        return reject('rules_fingerprint_changed')
    if any(status=='BLOCKED' and ordinal not in intent_ordinals for ordinal, _, status in plans):
        return reject('rules_batch_blocked')
    if any(status in ('RESERVED','AMBIGUOUS') and ordinal not in intent_ordinals
           for ordinal, _, status in plans):
        for ordinal,_,status in plans:
            if status == 'RESERVED' and ordinal not in intent_ordinals:
                pending.transition_group(batch_id,ordinal,'RESERVED','AMBIGUOUS')
        return Decision('pending_review','rule',case_key=batch_id,reason='rules_batch_ambiguous')
    if fingerprint_changed:
        return reject('rules_fingerprint_changed')
    all_keys=[tuple(key) for _,plan,_ in plans for key in plan['source_keys']]
    if len(all_keys)!=len(set(all_keys)) or set(all_keys)!=set(pending.sources(batch_id).values()):
        return reject('rules_partition_changed')
    pulled_keys = [tuple(key) for _, plan, _ in plans for key in plan.get('pulled_keys', ())]
    if len(pulled_keys) != len(set(pulled_keys)) or not set(all_keys).isdisjoint(pulled_keys):
        return reject('rules_partition_changed')
    for ordinal,plan,status in plans:
        if status != 'PLANNED': continue
        if not plan['source_keys']:
            # No current sources belong to this group. It has no write to reserve or recover.
            _complete_group_without_effect(pipeline.store, batch_id, ordinal)
            continue
        if plan.get('pull_fallback_batch') or plan.get('upcoming_fallback_batch'):
            continue
        rows=[pipeline.store.get(*key) for key in plan['source_keys']]
        ids={key[1] for key in plan['source_keys']}
        if any(row is None for row in rows):
            return reject('rules_authority_changed')
        if plan.get('pulled_keys') and (plan['state'] != 'READY' or plan.get('pending_topic')
                or any(chat_id != rows[0]['chat_id'] for chat_id, _ in plan['pulled_keys'])):
            return reject('rules_authority_changed')
        if plan.get('authority') == 'decide':
            if guard_provenance(plan['state'], None):
                return reject('guard_provenance')
            if not rows or len({row['chat_id'] for row in rows}) != 1 or plan.get('pending_topic'):
                return reject('rules_authority_changed')
        if plan.get('state')=='RELATED':
            from .store import _to_message
            from .lifecycle import grounded_recurrence
            current=[_to_message(row) for row in rows]
            context=pipeline.store.autonomous_read_context(current)
            context=[m for m in context if m.message_id in {item.reply_to_id for item in current}]
            if (any(m.is_forward for m in current) or plan.get('pending_topic')
                    or not plan.get('targets') or len({p['number'] for p in plan['targets']})!=1 or plan.get('rule')!='lifecycle_direct_recurrence'
                    or plan.get('lifecycle_source_evidence')!=_source_evidence_id(current[0])
                    or plan.get('lifecycle_context')!={str(m.message_id):_source_evidence_id(m) for m in context}
                    or plan.get('lifecycle_sources')!={str(m.message_id):_source_evidence_id(m) for m in current}):
                return Decision('pending_review','rule',case_key=batch_id,reason='lifecycle_recurrence_pending')
            from . import document_reader
            docs=document_reader.read_documents(current,pipeline.attachments.downloader) if plan.get('document_reads') else []
            stored=plan.get('document_reads',())
            if (stored and (not document_reader.valid_proof(stored,current)
                    or document_reader.proof(docs)!=[{k:v for k,v in row.items() if k!='processing'} for row in stored])):
                return Decision('pending_review','rule',case_key=batch_id,reason='rules_document_provenance_changed')
            pixels=pipeline._prepared_images.for_messages(current) if pipeline._prepared_images is not None else {}
            import hashlib
            if (plan.get('lifecycle_pixels')!={str(mid):hashlib.sha256(path.read_bytes()).hexdigest() for mid,path in pixels.items()}
                    or not _grounded_lifecycle(plan.get('lifecycle'),context,current,docs)):
                return Decision('pending_review','rule',case_key=batch_id,reason='lifecycle_recurrence_pending')
        if plan.get('state')=='APPEND_CLOSED':
            from .store import _to_message
            if (plan.get('rule')!='lifecycle_direct_evidence' or plan.get('pending_topic')
                    or len(plan.get('targets',()))!=1
                    or not _direct_closed_evidence(pipeline.rules_snapshot,[_to_message(row) for row in rows])):
                return Decision('pending_review','rule',case_key=batch_id,reason='lifecycle_evidence_pending')
        if plan.get('state')=='LIFECYCLE_QUESTION':
            from .store import _to_message
            if (plan.get('pending_topic') or not plan.get('targets') or len({p['number'] for p in plan['targets']})!=1
                    or plan.get('lifecycle_question')!=pipeline.rules_snapshot.extensions.clarification['question']
                    or plan.get('lifecycle_source_evidence')!=_source_evidence_id(_to_message(rows[0]))
                    or plan.get('lifecycle_sources') and plan['lifecycle_sources']!={str(row['message_id']):_source_evidence_id(_to_message(row)) for row in rows}
                    or plan.get('lifecycle_evidence_answer')!=pipeline.rules_snapshot.extensions.clarification['evidence_answer']
                    or plan.get('lifecycle_recurrence_answer')!=pipeline.rules_snapshot.extensions.clarification['recurrence_answer']):
                return reject('rules_authority_changed')
        if plan['state'] in ('ANALYZE','STATUS'):
            from .analysis_task import valid_task
            if ((len(rows)!=1 and (plan['state']=='STATUS' or not plan.get('analysis_review'))) or plan.get('pending_topic') or plan.get('targets') or
                    (plan['state']=='ANALYZE' and not valid_task(plan.get('task'))) or
                    (plan['state']=='STATUS' and plan.get('task') is not None)):
                return reject('rules_authority_changed')
            if plan['state']=='ANALYZE':
                from .rules_analysis import has_binding
                if not plan.get('analysis_review') and has_binding(pipeline.store.connection,plan['source_keys']):
                    return Decision('pending_review','rule',case_key=batch_id,reason='rules_analysis_receipt_missing')
                from .store import _to_message
                from . import document_reader
                source_members=[_to_message(row) for row in rows]
                context=pipeline.store.autonomous_read_context(source_members)
                evidence_docs=[]
                if plan.get('document_reads'):
                    # Re-read the file rather than trusting cached model text.
                    evidence_docs=document_reader.read_documents(source_members,pipeline.attachments.downloader)
                    stored=plan['document_reads']
                    raw_proof=[{k:v for k,v in row.items() if k!='processing'} for row in stored]
                    if (not document_reader.valid_proof(stored,source_members)
                            or not document_reader.valid_contents(evidence_docs)
                            or document_reader.proof(evidence_docs)!=raw_proof):
                        return Decision('pending_review','rule',case_key=batch_id,reason='rules_document_provenance_changed')
                if plan.get('analysis_review'):
                    from .rules_analysis import validate
                    if not validate(pipeline,plan):
                        return Decision('pending_review','rule',case_key=batch_id,reason='rules_analysis_evidence_changed')
                elif not _task_grounded(plan.get('task'),source_members,context,evidence_docs):
                    return Decision('pending_review','rule',case_key=batch_id,reason='rules_task_ungrounded')
            continue
        for reply_id in plan.get('pending_reply_ids',()):
            row=next((row for row in rows if row['message_id']==reply_id),None)
            binding=(pending.topic_for_source_reply(row['chat_id'],row['reply_to_id'],pipeline.rules_snapshot.limits['pending_expiry_days']) if row is not None else None)
            if binding is None or binding[0] != plan.get('pending_topic'):
                return reject('rules_authority_changed')
        if plan.get('authority') == 'decide':
            # Decide APPEND rechecks only its selected proofs before writing.
            if plan['state'] == 'APPEND' and not plan.get('targets'):
                return reject('guard_target')
            continue
        from .store import _to_message
        try:
            expected={p['reply_message_id']:p for p in plan.get('targets',())}
            for row in rows:
                if row['reply_to_id'] is not None and row['reply_to_id'] not in ids:
                    if _resolve_lifecycle_target(pipeline,_to_message(row),expected.get(row['message_id']) or {}) != expected.get(row['message_id']):
                        return Decision('pending_review','rule',case_key=batch_id,reason='rules_authority_changed')
        except Exception:
            return Decision('pending_review','rule',case_key=batch_id,reason='lifecycle_lookup_failed')
    from .decision_rules import Decision as RuleDecision, Field
    from .store import _to_message
    from .pipeline import Plan
    results=[]
    for ordinal,plan,status in plans:
        if status in ('DONE', 'REPRO') or ordinal in intent_ordinals or not plan['source_keys']:
            continue
        members=[]
        for chat_id,message_id in plan['source_keys']:
            row=pipeline.store.get(chat_id,message_id)
            if row is None: return Decision('pending_review','rule',case_key=batch_id,reason='rules_source_missing')
            members.append(_to_message(row))
        member_ids={m.message_id for m in members}
        if not members or any(m.chat_id != members[0].chat_id for m in members):
            return Decision('pending_review','rule',case_key=batch_id,reason='rules_authority_changed')
        first=min(members,key=lambda m:m.message_id); topic=plan.get('pending_topic') or f'{first.chat_id}:{first.message_id}'
        child = plan.get('upcoming_fallback_batch') or _replay_append_fallback(
            pipeline, batch_id, ordinal, plan, topic, members)
        if child:
            results.append(_run_upcoming_fallback(pipeline, batch_id, ordinal, child, members))
            continue
        pulled_keys = plan.get('pulled_keys', ())
        fallback = plan.get('pull_fallback_batch')
        intake = None
        if not fallback and plan['state'] == 'READY':
            from .rules_creation_flow import ParentPullConflict, park_ready_creation, should_park
            ready = RuleDecision(plan['state'], plan['intent'], plan['intent_rule'], plan['rule'],
                {key: Field(value['value'], tuple(value['source_ids'])) for key, value in plan['present'].items()},
                tuple(plan['questions']), tuple(plan['asked_fields']), fingerprint)
            if pending.plans_for(ready):
                from .scenario_plans import intake_binding
                with pending.store._lock:
                    source_key = (pending.sources(topic).__getitem__ if plan.get("pending_topic")
                                  else lambda mid: (first.chat_id, mid))
                    intake = intake_binding(pending.store.connection, topic, ready, source_key)
            if should_park(pipeline, ready):
                snapshot = plan.get('pending_snapshot') if plan.get('pending_topic') else None
                originals = members
                if plan.get('pending_topic'):
                    rows = [pipeline.store.get(*pair) for _, pair in sorted(pending.sources(topic).items())]
                    if any(row is None for row in rows):
                        return Decision('pending_review','rule',case_key=batch_id,reason='rules_source_missing')
                    originals = list(map(_to_message, rows))
                    first = originals[0]
                    members = [member for member in originals if member.chat_id == first.chat_id]
                historical = [pipeline.store.get(*key) for key in pulled_keys]
                try:
                    if any(row is None for row in historical):
                        raise ParentPullConflict
                    parked = park_ready_creation(pipeline, first, topic, ready, caller='batch', intake=intake,
                        members=members, originals=[*originals, *map(_to_message, historical)],
                        batch=(batch_id, ordinal), snapshot=snapshot, pulled_keys=pulled_keys,
                        document_reads=plan.get('document_reads', ()), related=plan.get('related'),
                        refs=plan.get('refs', ()))
                except ParentPullConflict:
                    fallback = _defer_pull_group_without_parents(pipeline.store, batch_id, ordinal, plan)
                    pulled_keys = ()
                    if fallback is None:
                        results.append(Decision('pending_review', 'rule', case_key=batch_id, reason='rules_pending_changed'))
                        continue
                else:
                    results.append(parked)
                    continue
        if pulled_keys:
            rows = [pipeline.store.get(*key) for key in pulled_keys]
            if all(row is not None for row in rows) and _reserve_pulled_group(
                    pipeline.store, batch_id, ordinal, plan, topic, first):
                members = sorted([*members, *map(_to_message, rows)], key=lambda m: m.message_id)
            else:
                fallback = _defer_pull_group_without_parents(pipeline.store, batch_id, ordinal, plan)
                if fallback is None:
                    results.append(Decision('pending_review', 'rule', case_key=batch_id, reason='rules_pending_changed'))
                    continue
        if fallback:
            results.append(_process_batch(pipeline, members, fallback, allow_parent_pull=False))
            _complete_group_without_effect(pipeline.store, batch_id, ordinal)
            continue
        if plan.get('pending_topic'):
            rows=[pipeline.store.get(*pair) for _,pair in sorted(pending.sources(topic).items())]
            if any(row is None for row in rows): return Decision('pending_review','rule',case_key=batch_id,reason='rules_source_missing')
            originals=[_to_message(row) for row in rows]
            first=originals[0]
            source_members=[m for m in originals if m.chat_id==first.chat_id]
        else:
            if not pulled_keys:
                pending.create(topic,first.chat_id,first.message_id)
                for member in members:
                    if member.message_id != first.message_id: pending.add_source(topic,member.chat_id,member.message_id)
            originals=members
            source_members=members
        decision=RuleDecision(plan['state'],plan['intent'],plan['intent_rule'],plan['rule'],
            {k:Field(v['value'],tuple(v['source_ids'])) for k,v in plan['present'].items()},
            tuple(plan['questions']),tuple(plan['asked_fields']),fingerprint,plan.get('task'))
        claimed=bool(pulled_keys) or (pending.transition_group(batch_id,ordinal,'PLANNED','RESERVED',topic=topic,snapshot=plan['pending_snapshot'])
                 if plan.get('pending_topic') else pending.transition_group(batch_id,ordinal,'PLANNED','RESERVED'))
        if not claimed:
            return Decision('pending_review','rule',case_key=batch_id,reason='rules_pending_changed')
        if plan.get('pending_topic'):
            pending.record_decision(topic,decision,intake=intake)
        else:
            refs={pair:ref for ref,pair in pending.sources(topic).items()}
            from dataclasses import replace
            journal={k:Field(v.value,tuple(refs[(first.chat_id,mid)] for mid in v.source_ids)) for k,v in decision.present.items()}
            pending.record_decision(topic,replace(decision,present=journal),intake=intake)
        if decision.state=='RELATED':
            result=_direct_related_episode(pipeline,first,topic,plan,batch_id,ordinal)
            if result.decision=='pending_review' and result.reason!='lifecycle_question_sent':
                pipeline.store.finish(first,result)
                pending.transition_group(batch_id,ordinal,'RESERVED','BLOCKED')
                results.append(result)
                continue
        elif decision.state=='LIFECYCLE_QUESTION':
            from .rules_pending_store import readonly_plan_id
            authority=next(m for m in members if m.message_id==plan['targets'][0]['reply_message_id'])
            result=_send_lifecycle_question(pipeline,authority,topic,plan['targets'][0],plan['lifecycle_question'],
                readonly_plan_id(batch_id,ordinal,fingerprint,plan),batch_id,ordinal)
            if result.reason!='lifecycle_question_sent':
                pipeline.store.finish(first,result)
                pending.transition_group(batch_id,ordinal,'RESERVED','BLOCKED')
                results.append(result)
                continue
        elif decision.state in ('ANALYZE','STATUS'):
            from .rules_pending_store import readonly_plan_id
            for member in source_members:
                pipeline._acknowledge(Plan(topic,[member],member,'rule','pending_review'))
            result=_read_only_result(pipeline,first,topic,decision,plan_id=readonly_plan_id(batch_id,ordinal,fingerprint,plan),evidence_plan=plan,evidence_origin=(batch_id,ordinal))
            if result.decision=='pending_review':
                pipeline.store.finish(first,result)
                pending.transition_group(batch_id,ordinal,'RESERVED','BLOCKED')
                results.append(result)
                continue
            from . import ticket_status
            if decision.state!='STATUS' or ticket_status.resolve(pipeline.store,[first],pipeline.config.gh_repo)['state']!='missing_target':
                pending.close(topic,'CLOSED')
        elif decision.state == 'READY':
            historical = set(map(tuple, pulled_keys))
            for member in source_members:
                if (member.chat_id, member.message_id) not in historical:
                    _resume_source(pipeline,member)
            options = {'related': plan.get('related'), 'refs': plan.get('refs', ())} if plan.get('authority') == 'decide' else {}
            if pulled_keys:
                options['pulled_keys'] = pulled_keys
            try:
                result=_create_single(pipeline,first,topic,decision,evidence_messages=originals if plan.get('pending_topic') else None,
                                      members=source_members,document_reads=plan.get('document_reads',()), **options)
            except Exception:
                if pulled_keys:
                    from .rules_pending_store import RulesHalt, restore_unposted_parent_pull
                    if restore_unposted_parent_pull(pipeline.store, batch_id, ordinal):
                        raise RulesHalt('pre-POST parent pull interrupted; batch can resume after restart') from None
                raise
        elif decision.state in ('APPEND','APPEND_CLOSED'):
            options = {'decide_plan': plan} if plan.get('authority') == 'decide' else {}
            result=_append_batch_group(pipeline,topic,members,decision,plan['targets'],plan.get('document_reads',()), **options)
            if plan.get('upcoming_replay') and result.reason in (
                    'recent_target_unavailable', 'upcoming_topic_unavailable'):
                child = _save_replay_append_fallback(pipeline, batch_id, ordinal, reserved=True)
                results.append(_run_upcoming_fallback(pipeline, batch_id, ordinal, child, members))
                continue
            if result.decision=='pending_review':
                for member in members: pipeline.store.finish(member,result)
                pending.transition_group(batch_id,ordinal,'RESERVED','BLOCKED')
                results.append(result)
                continue
            if plan.get('run_id') is not None and result.decision == 'followup':
                thread = classification_log.find_thread(pipeline.store, first.chat_id, ticket_ref=result.issue_number)
                if thread is not None:
                    classification_log.set_thread(pipeline.store, plan['run_id'], thread)
        else:
            state='chat' if decision.state=='CHAT' else 'pending_review'
            result=Decision(state,'rule',case_key=topic,reason=decision.rule)
            for member in members: pipeline.store.finish(member,result)
            if decision.state=='NEED_INFO':
                if plan.get('authority') == 'decide':
                    block = plan.get('question_block') or DEFAULT_QUESTION_BLOCK
                    _question(pipeline, first, topic, replace(decision, questions=(block,),
                                                              asked_fields=tuple(dict.fromkeys(decision.asked_fields))),
                              candidate_numbers=plan.get('question_candidate_numbers', ()))
                else:
                    pipeline._acknowledge(Plan(topic,members,first,'rule','pending_review'))
                    _question(pipeline,first,topic,decision)
            if decision.state=='CHAT': pending.close(topic,'CLOSED')
            if decision.state=='HOLD' and decision.rule.startswith('lifecycle_'):
                # Do not let a later reply reclassify a held closed-issue
                # episode as an unrelated READY ticket.
                pending.close(topic,'ESCALATED')
        if result.decision == 'error':
            pending.transition_group(batch_id,ordinal,'RESERVED','AMBIGUOUS')
            from .rules_pending_store import RulesHalt
            raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
        pending.transition_group(batch_id,ordinal,'RESERVED','DONE')
        results.append(result)
        if pending.unresolved_ambiguity():
            from .rules_pending_store import RulesHalt
            raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
    # Completing a cached batch never calls the model again.
    _, settled_plans = pending.batch(batch_id)
    _link_decide_tickets(pipeline.store, settled_plans)
    blocked=any(status=='BLOCKED' for _,_,status in settled_plans)
    has_planned = any(status == 'PLANNED' for _, _, status in settled_plans)
    with pipeline.store._lock,pipeline.store.connection:
        if has_planned:
            pipeline.store.connection.execute("UPDATE rules_topics SET attempt_reserved=0,phase='HOLD' WHERE topic_id=? AND status='OPEN'", (batch_id,))
        else:
            pipeline.store.connection.execute("UPDATE rules_topics SET attempt_reserved=0,phase='WAITING',attempts=0 WHERE topic_id=?",(batch_id,))
    if not has_planned:
        pending.close(batch_id,'ESCALATED' if blocked else 'CLOSED')
    return pipeline._combine(batch_id,results) if results else Decision('chat','rule',case_key=batch_id,reason='rules_batch_complete')


def _link_decide_tickets(store, plans):
    """Link completed decide groups to their issue using the existing ticket_ref URL format."""
    import logging
    run_ids = {plan['run_id'] for _, plan, _ in plans if plan.get('run_id') is not None}
    if not run_ids:
        return
    try:
        with store._lock, store.connection:
            for run_id in run_ids:
                urls = set()
                for _, plan, status in plans:
                    if (status != 'DONE' or plan.get('pull_fallback_batch') or plan.get('upcoming_fallback_batch')
                            or any(proof.get('basis') == 'upcoming' for proof in plan.get('targets', ()))
                            or plan.get('run_id') != run_id
                            or plan['state'] not in ('READY', 'APPEND', 'APPEND_CLOSED')):
                        continue
                    for key in plan['source_keys']:
                        row = store.get(*key)
                        if row is not None and row['issue_url']:
                            urls.add(row['issue_url'])
                if len(urls) == 1:
                    store.connection.execute('UPDATE classification_runs SET ticket_ref=? WHERE run_id=? AND ticket_ref IS NULL',
                                             (urls.pop(), run_id))
    except Exception:
        logging.getLogger(__name__).warning('Decide ticket audit link unavailable', exc_info=True)


def _resolve_reply_target(pipeline,message):
    if message.reply_to_id is not None and message.message_id<=message.reply_to_id:
        raise ValueError('reply precedes its target')
    row=pipeline.store.get(message.chat_id,message.reply_to_id)
    alias=None
    with pipeline.store._lock:
        aliases=pipeline.store.connection.execute('''SELECT e.answer_id FROM group_notices n JOIN rules_related_episodes e
            ON e.chat_id=n.chat_id AND e.answer_id=n.message_id
            WHERE n.chat_id=? AND n.notice_message_id=? AND n.kind='LIFECYCLE_EPISODE'
              AND n.status='sent' AND e.status='done' ''',(message.chat_id,message.reply_to_id)).fetchall()
        count=pipeline.store.connection.execute("SELECT count(*) FROM group_notices WHERE chat_id=? AND notice_message_id=? AND status='sent'",(message.chat_id,message.reply_to_id)).fetchone()[0]
        if aliases and (len(aliases)!=1 or count!=1 or row is not None or
                        message.reply_to_id<=aliases[0]['answer_id'] or message.message_id<=message.reply_to_id):
            raise ValueError('ambiguous episode notice')
        alias=aliases[0] if aliases else None
    if alias is not None:
        row=pipeline.store.get(message.chat_id,alias['answer_id'])
    if (row is not None and row['decision']=='pending_review' and
            isinstance(row['reason'],str) and row['reason'].startswith('lifecycle_')):
        raise ValueError('closed lifecycle is awaiting reconciliation')
    if row is not None:
        from .store import _aware
        from datetime import datetime
        if _aware(datetime.fromisoformat(row['received_at']))>_aware(message.received_at):
            raise ValueError('reply report predates its target')
    number=row['issue_number'] if row is not None else None
    if (row is None or type(number) is not int or number <= 0 or row['decision'] not in ('issue','followup')
            or row['issue_url'] != f'https://github.com/{pipeline.config.gh_repo}/issues/{number}'):
        return None
    observed=pipeline.github.lifecycle_snapshot(number)
    if (observed.get('number')!=number or observed.get('repo','').casefold()!=pipeline.config.gh_repo.casefold()
            or observed.get('state') not in ('open','closed') or not observed.get('observed_at') or
            (observed.get('state')=='closed' and (not isinstance(observed.get('updated_at'),str) or not observed['updated_at'].strip()))):
        raise ValueError('invalid lifecycle')
    proof={'chat_id':message.chat_id,'reply_message_id':message.message_id,'reply_to_id':message.reply_to_id,
            'number':number,'state':observed['state']}
    if observed['state']=='closed': proof['updated_at']=observed['updated_at']
    if alias is not None: proof['target_source_id']=alias['answer_id']
    return proof


def _finish_comment_proven(pipeline, chat_id, message_id, number, comment_id):
    from .rules_pending_store import RulesHalt
    try:
        changed=pipeline.rules_pending.finish_comment(chat_id,message_id,comment_id)
        with pipeline.store._lock:
            row=pipeline.store.connection.execute('SELECT repo,issue_number,status,result FROM rules_comments WHERE chat_id=? AND message_id=?',(chat_id,message_id)).fetchone()
        success=type(comment_id) is int and comment_id>0
        expected=(pipeline.config.gh_repo,number,'done' if success else 'ambiguous',comment_id if success else None)
        if not changed or row is None or tuple(row)!=expected:
            raise RulesHalt('comment outcome unresolved; Owner inspection required')
    except RulesHalt:
        raise
    except Exception as error:
        raise RulesHalt('comment outcome unresolved; Owner inspection required') from error


def _append_target_current(pipeline, proof, members):
    if proof['basis'] == 'recent':
        from .recent_tickets import still_proven
        if not still_proven(pipeline.store, proof, members, pipeline.config.gh_repo):
            return False
    elif proof['basis'] == 'search':
        with pipeline.store._lock:
            unfinished = pipeline.store.connection.execute("""SELECT 1 FROM rules_creation_intents
                WHERE repo=? COLLATE NOCASE AND state IN ('issue_proven','ambiguous')
                  AND json_extract(issue_receipt,'$.number')=? LIMIT 1""",
                (pipeline.config.gh_repo, proof['number'])).fetchone()
        if unfinished:
            return False
    observed = pipeline.github.lifecycle_snapshot(proof['number'])
    return (observed.get('number') == proof['number']
            and observed.get('repo', '').casefold() == pipeline.config.gh_repo.casefold()
            and observed.get('state') == proof['state'] and bool(observed.get('observed_at')))


def _related_lines(related, refs):
    numbers = [related, *(ref['number'] for ref in refs)]
    return [f'Related to #{number}' for number in dict.fromkeys(numbers) if type(number) is int and number > 0]


def _append_batch_group(pipeline,topic,members,decision,proofs,document_reads,*,asset_proofs=None,evidence_plan=None,plan_origin=None,decide_plan=None):
    from .models import Decision
    from .pipeline import Plan
    from .followups import _enrichment_comment, _source_body
    from .issue_format import telegram_link
    from .ticket_templates import active
    if not proofs or len({p['number'] for p in proofs}) != 1: raise ValueError('invalid append target')
    proof=proofs[0]; number=proof['number']
    expected_state = 'closed' if decision.state == 'APPEND_CLOSED' else 'open'
    inferred = decide_plan is not None and len(proofs) == 1 and proof.get('basis') in ('search', 'recent')
    recent = inferred and proof['basis'] == 'recent'
    if inferred:
        authority = min(members, key=lambda m: m.message_id)
        try:
            valid = expected_state == proof['state'] and _append_target_current(pipeline, proof, members)
        except Exception:
            valid = False
    else:
        authority=next(m for m in members if (m.chat_id,m.message_id)==(proof['chat_id'],proof['reply_message_id']))
        current=_resolve_lifecycle_target(pipeline,authority,proof)
        valid = current == proof and current['state'] == expected_state
    if not valid:
        reason = 'recent_target_unavailable' if recent else 'lifecycle_lookup_failed'
        if recent:
            classification_log.record_recent_append_outcome(
                pipeline.store, decide_plan, status='blocked', reason=reason)
        return Decision('pending_review','rule',case_key=topic,reason=reason)
    if pipeline.config.mode=='dry-run':
        result=Decision('chat','rule',case_key=topic,reason='dry_run_append')
        for member in members: pipeline.store.finish(member,result)
        return result
    canary = getattr(pipeline, "bug_live", None)
    runtime = None
    if canary is not None:
        def current_issue():
            snap = pipeline.github.lifecycle_snapshot(number)
            if (snap.get("repo") != pipeline.config.gh_repo or snap.get("number") != number
                    or snap.get("state") != "open" or not snap.get("observed_at") or not snap.get("updated_at")):
                raise ValueError("Bug scope changed")
            return snap["updated_at"]

        if (inferred or expected_state != "open" or len(members) != 1 or not authority.reply_to_id
                or getattr(decision, "intent", None) not in (None, "bug")):
            return Decision("pending_review","rule",case_key=topic,reason="bug_scope")
        try:
            updated = current_issue()
            reason, runtime = canary.prepare(pipeline, topic, authority, number=number)
            if current_issue() != updated:
                raise ValueError("Bug target changed")
        except Exception:
            return Decision("pending_review","rule",case_key=topic,reason="bug_target_changed")
        if runtime is None:
            return Decision("pending_review","rule",case_key=topic,reason=reason)
    pipeline._acknowledge(Plan(topic,members,authority,'rule','issue'))
    reservation = {'require_open': True} if decide_plan and decide_plan.get('upcoming_replay') else {}
    if not pipeline.rules_pending.reserve_comment(authority.chat_id, authority.message_id,
                                                  pipeline.config.gh_repo, number, topic, **reservation):
        if reservation:
            return Decision('pending_review', 'rule', case_key=topic, reason='upcoming_topic_unavailable')
        return Decision('error','rule',case_key=topic,reason='comment_reserved')
    summary=(authority.text if decision.state=='APPEND_CLOSED' else
             '; '.join(field.value for field in decision.present.values()) or authority.text)
    body=_enrichment_comment(summary,'\n'.join(m.text for m in members),telegram_link(authority))
    for member in members:
        link=telegram_link(member)
        if member is not authority and link: body=_source_body(body,link)
    found=pipeline._images(topic,members,live=True,document_reads=document_reads,asset_proofs=asset_proofs) if any(m.has_attachment for m in members) else None
    if found:
        body += ''.join('\n\n!['+alt+']('+url+')' for alt,url in found.images)
        body += ''.join('\n\n['+name+']('+url+')' for name,url in found.documents)
        body += ''.join('\n\n'+note for note in found.notes)
    if decide_plan is not None:
        body += ''.join('\n\n' + line for line in _related_lines(decide_plan.get('related'), decide_plan.get('refs', ())))
    from .editor_publish import comment
    def guard():
        if canary is not None and current_issue() != updated:
            raise ValueError("Bug target changed")
        for target_proof in proofs:
            if inferred:
                try:
                    unchanged = _append_target_current(pipeline, target_proof, members)
                except Exception:
                    unchanged = False
            else:
                target_source=next(m for m in members if (m.chat_id,m.message_id)==(target_proof['chat_id'],target_proof['reply_message_id']))
                unchanged = _resolve_lifecycle_target(pipeline,target_source,target_proof) == target_proof
            if not unchanged:
                from .rules_pending_store import RulesHalt
                if recent:
                    classification_log.record_recent_append_outcome(
                        pipeline.store, decide_plan, status='blocked', reason='recent_target_changed_before_comment')
                raise RulesHalt('comment target changed after attachment processing; Owner inspection required')
        if evidence_plan is not None:
            _prewrite_lifecycle_guard(pipeline,topic,evidence_plan,members,plan_origin,question_answer=True)
        return True
    guard()
    try:
        comment_id = (runtime.append(pipeline, body, topic, authority, guard) if runtime is not None else
                      comment(pipeline,found,number,body,topic,authority,check=guard))
    except Exception: comment_id=None
    _finish_comment_proven(pipeline,authority.chat_id,authority.message_id,number,comment_id)
    if type(comment_id) is not int or comment_id<=0:
        if recent:
            classification_log.record_recent_append_outcome(
                pipeline.store, decide_plan, status='ambiguous', reason='comment_ambiguous')
        _send_ops(pipeline,authority,topic,'error',active().render('group-replies.md','notice.comment_ambiguous'))
        return Decision('error','rule',case_key=topic,reason='comment_ambiguous')
    expected=f'https://github.com/{pipeline.config.gh_repo}/issues/{number}'
    title = None
    if inferred:
        with pipeline.store._lock:
            target = pipeline.store.connection.execute('''SELECT case_key,group_key,title FROM messages
                WHERE chat_id=? AND issue_number=? AND issue_url=? AND decision IN ('issue','followup')
                ORDER BY message_id LIMIT 1''', (authority.chat_id, number, expected)).fetchone()
        if target is None:
            target = {'case_key': topic, 'group_key': topic}
        elif recent:
            title = target['title']
    else:
        target=pipeline.store.get(authority.chat_id,proof.get('recurrence_parent_source_id',proof.get('target_source_id',authority.reply_to_id)))
    _map_append_proven(pipeline,members,number,expected,target,title=title)
    if recent:
        classification_log.record_recent_append_outcome(
            pipeline.store, decide_plan, status='appended', reason=decision.rule, ticket_ref=expected)
    if not _send_ops(pipeline,authority,topic,'other',active().render('group-replies.md','followup.updated')+'\n'+expected):
        from .rules_pending_store import RulesHalt
        raise RulesHalt('comment notice unavailable; Owner inspection required')
    _finish_append(pipeline, authority, topic, members)
    pipeline.rules_pending.close(topic,'CLOSED')
    return Decision('followup','rule',case_key=target['case_key'],issue_number=number,issue_url=expected,reason=decision.rule)


def _finish_append(pipeline, authority, topic, members):
    if (pipeline.config.mode == 'live' and pipeline.config.code_repro.enabled
            and not pipeline.rules_pending.gd2_repro and getattr(pipeline, "bug_live", None) is None):
        pipeline.rules_pending.finish_append(
            authority.chat_id, authority.message_id, topic,
            repro_sources=tuple((member.chat_id, member.message_id) for member in members),
            ops_chat_id=pipeline.config.telegram.ops_chat_id)
    elif pipeline.rules_pending.scenario_plans:
        pipeline.rules_pending.finish_append(authority.chat_id, authority.message_id, topic,
                                             ops_chat_id=pipeline.config.telegram.ops_chat_id,
                                             scenario_sources=tuple((m.chat_id, m.message_id) for m in members))
        from .gd2_intake import handoff
        handoff(pipeline, topic, authority)
    else:
        pipeline.rules_pending.finish_append(authority.chat_id, authority.message_id, topic)


def _map_append_proven(pipeline,members,number,expected,target,*,title=None):
    from .rules_pending_store import RulesHalt
    try:
        with pipeline.store._lock,pipeline.store.connection:
            for member in members:
                changed=pipeline.store.connection.execute("""UPDATE messages SET decision='followup',issue_number=?,
                    issue_url=?,case_key=?,group_key=?,title=COALESCE(?,title) WHERE chat_id=? AND message_id=?""",
                    (number,expected,target['case_key'],target['group_key'],title,member.chat_id,member.message_id)).rowcount
                mapped=pipeline.store.connection.execute('SELECT decision,issue_number,issue_url,case_key,group_key FROM messages WHERE chat_id=? AND message_id=?',(member.chat_id,member.message_id)).fetchone()
                if changed!=1 or mapped is None or tuple(mapped)!=('followup',number,expected,target['case_key'],target['group_key']):
                    raise RulesHalt('comment mapping unresolved; Owner inspection required')
    except RulesHalt:
        raise
    except Exception as error:
        raise RulesHalt('comment mapping unresolved; Owner inspection required') from error


# Rules facts (facts.md) -> type-template detail keys (models.DETAIL_STRING_KEYS).
# Live 2026-11-05: without this, a READY ticket rendered "(chưa có thông tin)" and
# asked for `work` that R10 had already required. `object` has no template slot.
_READY_DETAIL_KEYS = (('work','work'),('observed','actual'),('expected','expected'),
                      ('problem','problem'),('proposal','proposal'))


def _ready_details(present):
    return {detail: present[fact].value for fact,detail in _READY_DETAIL_KEYS if fact in present}


def _ready_summary(intent, present):
    """Owner 2026-11-05 ("Áp cả hai"): one readable sentence, not '; '-joined facts.

    task: <work> — <object> · bug: <object>: <observed> · feedback: <proposal|problem>[ — <object>].
    A missing part is dropped; an empty result falls back to the old joined values.
    """
    value=lambda name: ' '.join(present[name].value.split()) if name in present else ''
    obj=value('object')
    if intent=='task': parts,sep=(value('work'),obj),' — '
    elif intent=='bug': parts,sep=(obj,value('observed')),': '
    else: parts,sep=(value('proposal') or value('problem'),obj),' — '
    text=sep.join(part for part in parts if part)
    if not text:
        text='; '.join(present[name].value for name in ('object','observed','work','problem','proposal') if name in present)
    return text[:200]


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


def _bug_rehearsal(pipeline):
    """Only an explicitly installed, typed capability activates the rehearsal."""
    from .bug_trial import BugTrial
    return type(getattr(pipeline, "bug_trial", None)) is BugTrial


def _create_single(pipeline, source, topic, decision, evidence_messages=None, members=None, document_reads=(), *, related=None, refs=(), pulled_keys=()):
    from dataclasses import replace
    from .models import Classification
    from .pipeline import Plan
    from . import group_notices
    values = [decision.present[name].value for name in ('object','observed','work','problem','proposal') if name in decision.present]
    if not values or decision.intent not in ('bug','task','feedback'): raise ValueError('invalid ready facts')
    from .issue_format import plain_present
    present = plain_present(decision.present)  # stored facts are already sanitized; format_issue sanitizes again
    summary = _ready_summary(decision.intent,present)
    classification = Classification(decision.intent,1.0,summary[:80],summary,'medium')
    members = list(members or [source])
    pulled = set(map(tuple, pulled_keys))
    current = [m for m in members if (m.chat_id, m.message_id) not in pulled]
    case, group, assigned = pipeline.store.autonomy_case(current)
    if not pulled:
        members = assigned
    plan = Plan(group,members,source,'rule','issue',classification,typed=True,reason=decision.rule,
                key_ids=tuple(m.message_id for m in members) if evidence_messages is None else (),
                evidence_messages=tuple(evidence_messages) if evidence_messages is not None else None,
                document_reads=tuple(document_reads),details=_ready_details(present),rule_id=decision.rule)
    lines = _related_lines(related, refs)
    if lines:
        # Add trusted references to the normal issue renderer's evidence notes
        # without changing the shared renderer or the stored source messages.
        from copy import copy
        pipeline = copy(pipeline)
        collect = pipeline._images

        def collect_with_refs(*args, **kwargs):
            found = collect(*args, **kwargs)
            return replace(found, notes=[*found.notes, *lines])

        pipeline._images = collect_with_refs
    # The editor releases the Pipeline lock. Keep per-ticket callbacks and binding private.
    from copy import copy
    pipeline = copy(pipeline)
    pipeline._editor_topic = topic
    if _bug_rehearsal(pipeline) and decision.intent == "bug":
        from .models import Decision
        reason, trial = ("trial_scope", None)
        if len(members) == 1 and not pulled and not evidence_messages:
            reason, trial = pipeline.bug_trial.prepare(pipeline, topic, source)
        if reason:
            result = Decision("pending_review", "rule", case_key=case, reason=reason)
            pipeline.store.finish(source, result)
            pipeline.store.close_case(case, result, 0)
            return result
        pipeline._trial_evidence = trial
    sender = pipeline.notice_sender
    pipeline.notice_sender = None
    pipeline._rules_warning_sender = sender
    try: result = pipeline._run(plan,case)
    finally:
        pipeline.notice_sender = sender
        pipeline._rules_warning_sender = None
    if pulled:
        _settle_parent_pull(pipeline.store, source, topic, case, group, members, pulled_keys, result)
    result=replace(result,reaction_chat_id=source.chat_id,
                   reaction_targets=((source.chat_id,source.message_id),) if result.issue_number is not None else ())
    pipeline.store.close_case(case,result,0)
    text = group_notices.notice_text(result,(),pipeline.config.gh_repo)
    if text: _send_ops(pipeline,source,topic,'other',text)
    if result.issue_number:
        from .gd2_intake import handoff
        handoff(pipeline, topic, source, result.issue_number)
        pipeline.rules_pending.close(topic,'CLOSED')
    return result


def _process_ops_reply(pipeline, message):
    from dataclasses import replace
    from .models import Decision
    from .store import _to_message
    from .thinking import decision_turn
    pending = pipeline.rules_pending
    if pending.is_deferred_ops_reply(message.chat_id,message.message_id):
        result=Decision('pending_review','rule',reason='rules_reply_deferred_during_effect')
        pipeline.store.finish(message,result)
        return result
    binding = pending.topic_for_ops_reply(message.chat_id,message.message_id)
    if binding is None:
        pipeline.store.finish(message,Decision('chat','rule',reason='unbound_ops_reply'))
        return Decision('chat','rule',reason='unbound_ops_reply')
    lifecycle=_lifecycle_answer(pipeline,message)
    if lifecycle is not None:
        return lifecycle
    status=_status_ops_answer(pipeline,message,binding[0])
    if status is not None:
        return status
    return _process_existing_topic(pipeline,message,*binding,is_ops=True)


def _status_ops_answer(pipeline, message, topic):
    import hashlib
    import json
    from dataclasses import replace
    from . import ticket_status
    from .models import Decision
    from .store import _to_message
    store=pipeline.store
    with store._lock:
        proof=store.connection.execute('''SELECT p.chat_id,p.message_id,p.plan_id,p.body_hash,p.body FROM rules_readonly_notices p
            JOIN rules_sources s ON s.chat_id=p.chat_id AND s.message_id=p.message_id
            JOIN rules_notices n ON n.topic_id=s.topic_id
            WHERE s.topic_id=? AND p.kind='STATUS' AND n.kind='question' AND n.status='sent'
            AND n.ops_chat_id=? AND n.notice_id=?''',(topic,message.chat_id,message.reply_to_id)).fetchall()
    if not proof: return None
    waiting=Decision('pending_review','rule',case_key=topic,reason='status_target_unresolved')
    if len(proof)!=1 or message.is_forward or message.has_attachment or not message.text.strip().isascii() or not message.text.strip().isdigit():
        store.finish(message,waiting); return waiting
    receipt=proof[0]
    from .rules_pending_store import readonly_plan_id
    with store._lock:
        batches=store.connection.execute('''SELECT g.batch_id,g.ordinal,g.plan,g.status,b.fingerprint FROM rules_batch_groups g
            JOIN rules_batches b ON b.batch_id=g.batch_id WHERE g.status='DONE' ''').fetchall()
    valid=False
    try:
        for batch in batches:
            plan=json.loads(batch['plan'])
            if (plan.get('state')=='STATUS' and [receipt['chat_id'],receipt['message_id']] in plan.get('source_keys',())
                    and batch['fingerprint']==pipeline.rules_snapshot.fingerprint
                    and readonly_plan_id(batch['batch_id'],batch['ordinal'],batch['fingerprint'],plan)==receipt['plan_id']):
                if valid: raise ValueError('ambiguous status plan')
                valid=True
        valid=valid and hashlib.sha256(receipt['body'].encode('utf8')).hexdigest()==receipt['body_hash']
    except (TypeError,ValueError,KeyError):
        valid=False
    if not valid:
        store.finish(message,waiting); return waiting
    source_row=store.get(receipt['chat_id'],receipt['message_id'])
    if source_row is None:
        store.finish(message,waiting); return waiting
    source=_to_message(source_row)
    target=int(message.text.strip())
    snapshot=ticket_status.resolve(store,[replace(source,reply_to_id=target)],pipeline.config.gh_repo)
    if snapshot['state'] in ('unavailable','missing_target'):
        store.finish(message,waiting); return waiting
    if not _send_ops(pipeline,source,topic,'other',ticket_status.render(snapshot),once=True):
        store.finish(message,waiting); return waiting
    result=Decision('chat','rule',case_key=topic,reason='status_target_processed')
    store.finish(message,result)
    pipeline.rules_pending.close(topic,'CLOSED')
    return result


class _FollowupConfirmationProvider:
    """Observe the successful provider projection, including cloud/local fallback."""
    def __init__(self, provider, bare_ids):
        self.provider, self.bare_ids = provider, bare_ids

    def __getattr__(self, name):
        return getattr(self.provider, name)

    def _ask(self, body, parse, attempts):
        result = self.provider._ask(body, parse, attempts=attempts)
        return self.accept_extraction(body, result)

    def accept_extraction(self, body, result):
        import json
        actual = body.get('_evidence_view') or dict(messages=body['messages'])
        users = [m for m in actual['messages'] if m.get('role') == 'user']
        if len(users) != 1: return None
        packet = json.loads(users[0]['content'])
        order = packet.get('images_order', [])
        if not self.bare_ids <= set(order) or len(users[0].get('images', [])) != len(order): return None
        return result


def _process_source_followup(pipeline, message):
    """Speculative IO owns only the new message's HOLD checkpoint."""
    from dataclasses import replace
    from .store import _to_message
    from .thinking import decision_turn
    pending = pipeline.rules_pending
    window = pipeline.rules_snapshot.limits['followup_window_minutes']
    with pipeline.store._lock:
        topic = pending.topic_for_source_followup(message.chat_id, message.sender_id, window, message.received_at)
        if topic is None: return None
        snapshot = pending.topic_snapshot(topic)
        if any((chat, mid) == (message.chat_id, message.message_id) for _, chat, mid in snapshot['sources']):
            return None  # Only the durable checkpoint may replay an already committed link.
        originals = []
        for ref, chat_id, message_id in snapshot['sources']:
            row = pipeline.store.get(chat_id, message_id)
            if row is None: return None
            originals.append((ref, _to_message(row)))
        originals.append((max(ref for ref, _ in originals) + 1, message))
    attempt = pending.prepare_source_followup(message, pipeline.rules_snapshot.limits['hold_max_retries'], pipeline.rules_snapshot.fingerprint)
    if attempt is None: return None
    own = f'{message.chat_id}:{message.message_id}'
    outcome = None
    try:
        try:
            actuals = [m for _, m in originals]
            lookup = {(m.chat_id,m.message_id):ref for ref,m in originals}
            model_sources = [replace(m,message_id=ref,reply_to_id=lookup.get((m.chat_id,m.reply_to_id))) for ref,m in originals]
            bare = {ref for ref,m in originals if m.has_image and not m.text.strip()}
            if any(m.has_image for m in actuals) and getattr(pipeline.classifier, 'supports_vision', False):
                pipeline._prepared_images = pipeline.attachments.prepare_images(topic, actuals)
            images = {lookup[(m.chat_id,m.message_id)]:path for m,path in pipeline._prepared_images.accepted} if pipeline._prepared_images else {}
            if not bare or (getattr(pipeline.classifier, 'supports_vision', False) and bare <= set(images)):
                import json
                with decision_turn(pipeline, 'rules:followup:' + own, topic, message.message_id):
                    outcome = evaluate_batch(pipeline.rules_snapshot, _FollowupConfirmationProvider(pipeline.classifier, bare),
                                             model_sources, images=images, asked_counts=json.loads(snapshot['asked']),
                                             allow_mixed=True, confirm_followup=True, topic_id=topic, ref_sources=originals)
        except Exception:
            outcome = None
        if (outcome is None or len(outcome) != 1
                or {m.message_id for m in outcome[0][0]} != {ref for ref, _ in originals}
                or outcome[0][1].state not in ('READY','NEED_INFO','CHAT','MEDIA_ONLY')):
            pending.release_source_confirmation(message)
            return None
        if not pending.commit_source_followup(message, topic, snapshot, originals, outcome[0][1], window):
            pending.release_source_confirmation(message)
            return None
        return _complete_source_followup(pipeline, message, pending.source_followup_checkpoint(message))
    finally:
        if pipeline._prepared_images is not None:
            pipeline._prepared_images.close()
            pipeline._prepared_images = None


def _complete_source_followup(pipeline, message, checkpoint, *, claim_queued=False):
    from .rules_pending_store import RulesHalt
    try:
        return _complete_source_followup_inner(pipeline,message,checkpoint,claim_queued=claim_queued)
    except RulesHalt:
        raise
    except Exception as error:
        # Match the ordinary RESERVED batch boundary without making a clean
        # process death unrecoverable. BaseException still leaves PLANNED intact.
        try:
            pipeline.store.fail_message(message,type(error).__name__)
        finally:
            raise RulesHalt('source-followup completion failed; Owner inspection required') from error


def _complete_source_followup_inner(pipeline, message, checkpoint, *, claim_queued=False):
    """Replay committed facts, never another extraction or duplicate source append."""
    from .models import Decision
    from .decision_rules import Decision as RuleDecision, Field
    from .store import _to_message
    from .rules_pending_store import RulesHalt
    pending = pipeline.rules_pending
    plan, status, fingerprint = checkpoint
    topic = plan['topic']
    row = pipeline.store.get(message.chat_id,message.message_id)
    from .rules_creation_flow import _existing_result, park_ready_creation, should_park
    from .rules_creation_store import intent_for_batch
    batch = f'source-followup:{message.chat_id}:{message.message_id}'
    with pipeline.store._lock:
        owner = intent_for_batch(pipeline.store.connection, batch, 0)
    if owner is not None:
        return _existing_result(owner)
    if status == 'DONE':
        from .models import Classification
        value = dict(plan['result'])
        if 'classification' in value: value['classification'] = Classification(**value['classification'])
        result = Decision(**value)
        if row['decision'] == 'classifying': pipeline.store.finish(message,result)
        return result
    if fingerprint != pipeline.rules_snapshot.fingerprint:
        raise RulesHalt('followup checkpoint fingerprint changed; Owner inspection required')
    if pending.topic_snapshot(topic)['sources'] != plan['sources']:
        raise RulesHalt('followup checkpoint sources changed; Owner inspection required')
    decision = RuleDecision(plan['state'],plan['intent'],plan['intent_rule'],plan['rule'],
                            {k:Field(v['value'],tuple(v['source_ids'])) for k,v in plan['present'].items()},
                            tuple(plan['questions']),tuple(plan['asked_fields']),fingerprint)
    originals = [_to_message(pipeline.store.get(chat,mid)) for _,chat,mid in plan['sources']]
    if any(pipeline.store.get(m.chat_id,m.message_id)['decision'] == 'error' for m in originals):
        raise RulesHalt('followup member is quarantined; Owner inspection required')
    source = originals[0]
    root = pipeline.store.get(source.chat_id, source.message_id)
    root_has_issue = root['decision'] == 'issue' and root['issue_number'] is not None
    if should_park(pipeline, decision) and not root_has_issue:
        return park_ready_creation(pipeline, source, topic, decision, caller='source_followup',
                                   members=[m for m in originals if m.chat_id == source.chat_id],
                                   originals=originals, batch=(batch, 0), snapshot=pending.topic_snapshot(topic),
                                   record_decision=False)
    if claim_queued:
        # Pipeline.process holds the same lock as sweep. The worker now owns the
        # whole committed group, even when restart dequeued its first member.
        for member in originals:
            if pipeline.store.get(member.chat_id,member.message_id)['decision'] == 'queued':
                if not pipeline.store.start_classifying(member): raise RuntimeError('followup queued source unavailable')
    source = originals[0]
    # Internal claims are cleared on startup. Reinstall this checkpoint's claim
    # before effects; all external reservations retain their normal no-retry rule.
    with pipeline.store._lock, pipeline.store.connection:
        claim = pipeline.store.connection.execute('SELECT batch_id FROM rules_inflight_topics WHERE topic_id=?',(topic,)).fetchone()
        if claim and claim[0] != 'single:'+topic: raise RulesHalt('followup effect already claimed')
        pipeline.store.connection.execute('INSERT OR IGNORE INTO rules_inflight_topics VALUES(?,?,0)',(topic,'single:'+topic))
    if decision.state == 'READY':
        root = pipeline.store.get(source.chat_id,source.message_id)
        if root['issue_number'] is not None and root['decision'] == 'issue':
            from . import group_notices
            result = Decision('issue','rule',case_key=topic,issue_number=root['issue_number'],issue_url=root['issue_url'],reason=decision.rule)
            text = group_notices.notice_text(result,(),pipeline.config.gh_repo)
            if text: _send_ops(pipeline,source,topic,'other',text,once=True)
            if row['decision'] in ('queued','classifying','pending_review'):
                pipeline.store.finish(message,result)
            pending.close(topic,'CLOSED')
        else:
            members = [m for m in originals if m.chat_id == source.chat_id]
            # Rebuild only an unposted local case after interruption. A GitHub
            # reservation, even without a result, is never cleared or retried.
            with pipeline.store._lock, pipeline.store.connection:
                cases = {pipeline.store.get(m.chat_id,m.message_id)['case_key'] for m in members} - {None}
                for case in cases:
                    rows = pipeline.store.connection.execute('SELECT chat_id,message_id,github_called_at FROM messages WHERE case_key=?',(case,)).fetchall()
                    if {tuple(r)[:2] for r in rows} != {(m.chat_id,m.message_id) for m in members} or any(r['github_called_at'] for r in rows):
                        raise RulesHalt('followup case has unresolved reservation')
                    if pipeline.store.connection.execute('SELECT 1 FROM groups WHERE case_key=? AND github_called_at IS NOT NULL',(case,)).fetchone():
                        raise RulesHalt('followup group has unresolved reservation')
                    pipeline.store.connection.execute('DELETE FROM groups WHERE case_key=?',(case,))
                    pipeline.store.connection.execute('DELETE FROM cases WHERE case_key=?',(case,))
                    pipeline.store.connection.execute("UPDATE messages SET case_key=NULL,group_key=NULL,decision='classifying' WHERE case_key=?",(case,))
            for member in members: _resume_source(pipeline,member)
            prepared_here = False
            try:
                if pipeline._prepared_images is None and any(m.has_image for m in members) and getattr(pipeline.classifier,'supports_vision',False):
                    pipeline._prepared_images = pipeline.attachments.prepare_images(topic,members)
                    prepared_here = True
                result = _create_single(pipeline,source,topic,decision,originals,members=members)
            finally:
                if prepared_here:
                    pipeline._prepared_images.close(); pipeline._prepared_images = None
            if result.decision == 'error': raise RulesHalt('unresolved followup effect; Owner inspection required')
    else:
        result = Decision('chat' if decision.state == 'CHAT' else 'pending_review','rule',case_key=topic,reason=decision.rule)
        if decision.state == 'CHAT':
            for member in originals: pipeline.store.finish(member,result)
            pending.close(topic,'CLOSED')
        else:
            pipeline.store.finish(message,result)
            if decision.state == 'NEED_INFO': _question(pipeline,source,topic,decision)
    pending.finish_source_followup(message,topic,result)
    return result


def _process_existing_topic(pipeline,message,topic,asked,*,is_ops):
    from .models import Decision
    from .store import _to_message
    pending=pipeline.rules_pending
    if not is_ops and pending.add_source(topic,message.chat_id,message.message_id) is None:
        return Decision('pending_review','rule',case_key=topic,reason='pending_closed')
    snapshot = pending.topic_snapshot(topic)
    if snapshot is None or snapshot['status'] != 'OPEN': return Decision('pending_review','rule',case_key=topic,reason='pending_closed')
    refs = {ref:(chat_id,message_id) for ref,chat_id,message_id in snapshot['sources']}
    originals=[]
    for ref,(chat_id,message_id) in sorted(refs.items()):
        row = pipeline.store.get(chat_id,message_id)
        if row is None: raise RuntimeError('rules source missing')
        originals.append((ref,_to_message(row)))
    if not originals:
        raise RuntimeError('rules ops source missing')
    actuals=[m for _,m in originals]
    if any(m.has_image for m in actuals) and getattr(pipeline.classifier,'supports_vision',False):
        pipeline._prepared_images=pipeline.attachments.prepare_images(topic,actuals)
    try:
        return _process_ops_evaluate(pipeline,message,topic,asked,originals,snapshot,is_ops=is_ops)
    finally:
        if pipeline._prepared_images is not None:
            pipeline._prepared_images.close()
            pipeline._prepared_images=None


def _process_ops_evaluate(pipeline,message,topic,asked,originals,snapshot,*,is_ops):
    from dataclasses import replace
    from .models import Decision
    from .thinking import decision_turn
    pending=pipeline.rules_pending
    source = originals[0][1]
    lookup = {(m.chat_id,m.message_id):ref for ref,m in originals}
    model_sources = [replace(m,message_id=ref,reply_to_id=lookup.get((m.chat_id,m.reply_to_id))) for ref,m in originals]
    wait = _assistant_wait(pipeline, [message], topic, ref_sources=originals, anchor=source)
    if wait is not None: return wait
    attempt = pending.reserve_attempt(topic,pipeline.rules_snapshot.limits['hold_max_retries'])
    if attempt is None: return _escalate(pipeline,source,topic)
    pipeline.store.finish(message,Decision('pending_review','rule',case_key=topic,reason='rules_extract_pending'))
    with decision_turn(pipeline,'rules:' + topic,topic,message.message_id) as turn:
        from . import document_reader, document_processing
        doc_sources=[(ref,m) for ref,m in originals if m.has_document]
        raw_docs=document_reader.read_documents([m for _,m in doc_sources],pipeline.attachments.downloader)
        documents=[dict(row,message_id=ref) for row,(ref,_) in zip(raw_docs,doc_sources)]
        if documents: documents=document_processing.prepare(documents,pipeline.classifier)
        unread=any(document_reader.text_intent(m) and row.get('read_status')!='read' for row,(_,m) in zip(documents,doc_sources))
        proof=document_reader.proof(documents)
        provenance={ref:m for ref,m in doc_sources}
        proof=[dict(row,message_id=provenance[row['message_id']].message_id,chat_id=provenance[row['message_id']].chat_id) for row in proof]
        pair_to_ref={(m.chat_id,m.message_id):ref for ref,m in originals}
        images={pair_to_ref[(m.chat_id,m.message_id)]:path for m,path in pipeline._prepared_images.accepted} if pipeline._prepared_images is not None else {}
        reply_target='bot_question' if is_ops else 'none'
        outcome=None if unread else evaluate_batch(pipeline.rules_snapshot,pipeline.classifier,model_sources,images=images,documents=documents,
                                                    reply_target_for=lambda _: reply_target,asked_counts=asked,allow_mixed=True,
                                                    topic_id=topic,ref_sources=originals)
        too_large = outcome is None and _too_large(turn)
    if outcome is None and too_large:
        result = _request_too_large(pipeline,source,topic,attempt)
        if result is not None:
            pipeline.store.finish(message,result)
            return result
    if outcome is None:
        pending.finish_attempt(topic,attempt)
        pending.record_decision(topic,pipeline.rules_snapshot.evaluate({},code_facts(model_sources,extraction_ok=False,reply_target=reply_target)))
        result=Decision('pending_review','rule',case_key=topic,reason='rules_hold')
        pipeline.store.finish(message,result)
        return result
    _,decision=outcome[0]
    if decision.state == 'READY':
        from .rules_creation_flow import park_ready_creation
        actuals = [m for _, m in originals]
        parked = park_ready_creation(pipeline, source, topic, decision, caller='ops',
                                     members=[m for m in actuals if m.chat_id == source.chat_id],
                                     originals=actuals, snapshot=snapshot, document_reads=proof,
                                     attempt=attempt, ops_message=message if is_ops else None)
        if parked is not None:
            if parked.reason == 'rules_pending_changed':
                pending.finish_attempt(topic, attempt)
            return parked
    if not pending.claim_topic(topic,snapshot):
        pending.finish_attempt(topic,attempt,success=True)
        result=Decision('pending_review','rule',case_key=topic,reason='rules_pending_changed')
        pipeline.store.finish(message,result)
        return result
    pending.record_decision(topic,decision)
    if decision.state == 'NEED_INFO':
        result=Decision('pending_review','rule',case_key=topic,reason=decision.rule)
        pipeline.store.finish(message,result)
        _question(pipeline,source,topic,decision)
        pending.release_topic(topic)
        pending.finish_attempt(topic,attempt,success=True)
        return result
    if decision.state == 'CHAT':
        result=Decision('chat','rule',case_key=topic,reason=decision.rule)
        pipeline.store.finish(message,result); pending.close(topic,'CLOSED')
        pending.release_topic(topic)
        pending.finish_attempt(topic,attempt,success=True)
        return result
    if decision.state == 'MEDIA_ONLY':
        result=Decision('pending_review','rule',case_key=topic,reason=decision.rule)
        pipeline.store.finish(message,result)
        pending.release_topic(topic)
        pending.finish_attempt(topic,attempt,success=True)
        return result
    if decision.state != 'READY': raise RuntimeError('rules decision integration incomplete')
    source_members=[m for _,m in originals if m.chat_id==source.chat_id]
    for member in source_members: _resume_source(pipeline,member)
    result=_create_single(pipeline,source,topic,decision,[m for _,m in originals],members=source_members,document_reads=proof)
    if result.decision == 'error':
        from .rules_pending_store import RulesHalt
        raise RulesHalt('unresolved ambiguous operation; Owner inspection required')
    if not pending.release_topic(topic):
        from .rules_pending_store import RulesHalt
        raise RulesHalt('pending effect claim unresolved; Owner inspection required')
    pipeline.store.finish(message,Decision('chat','rule',case_key=topic,reason='rules_reply_processed'))
    pending.finish_attempt(topic,attempt,success=True)
    return result


def _process_source_reply(pipeline,message,*,held=False):
    """Only an exact same-chat, repository-bound issue can be an APPEND target."""
    from dataclasses import replace
    from .decision_rules import Field
    from .models import Decision
    from .thinking import decision_turn
    binding=pipeline.rules_pending.topic_for_source_reply(message.chat_id,message.reply_to_id,pipeline.rules_snapshot.limits['pending_expiry_days'])
    if binding is not None:
        return _process_existing_topic(pipeline,message,*binding,is_ops=False)
    if message.has_image and getattr(pipeline.classifier,'supports_vision',False):
        pipeline._prepared_images=pipeline.attachments.prepare_images(f'{message.chat_id}:{message.message_id}',[message])
    try:
        return _process_source_reply_inner(pipeline,message,held=held)
    finally:
        if pipeline._prepared_images is not None:
            pipeline._prepared_images.close()
            pipeline._prepared_images=None


def _process_source_reply_inner(pipeline,message,*,held=False):
    from dataclasses import replace
    from .decision_rules import Field
    from .models import Decision
    from .thinking import decision_turn
    target=pipeline.store.get(message.chat_id,message.reply_to_id)
    number=target['issue_number'] if target is not None else None
    expected=f'https://github.com/{pipeline.config.gh_repo}/issues/{number}'
    if (target is None or type(number) is not int or number<=0 or target['issue_url']!=expected
            or target['decision'] not in ('issue','followup')):
        return _process_single_with_images(pipeline,message,held=held)
    topic=f'{message.chat_id}:{message.message_id}'; pending=pipeline.rules_pending
    pending.create(topic,message.chat_id,message.message_id)
    try:
        lifecycle=pipeline.github.lifecycle_snapshot(number)
        if (lifecycle.get('number')!=number or lifecycle.get('repo','').casefold()!=pipeline.config.gh_repo.casefold()
                or lifecycle.get('state') not in ('open','closed') or not lifecycle.get('observed_at')):
            raise ValueError('invalid lifecycle')
    except Exception:
        result=Decision('pending_review','rule',case_key=topic,reason='lifecycle_lookup_failed')
        pipeline.store.finish(message,result)
        return result
    if lifecycle['state']=='closed':
        result=Decision('pending_review','rule',case_key=topic,reason='closed_target_not_supported')
        pipeline.store.finish(message,result)
        return result
    originals = _held_source_refs(pipeline, message, topic, held)
    attempt=pending.reserve_attempt(topic,pipeline.rules_snapshot.limits['hold_max_retries'])
    if attempt is None: return _escalate(pipeline,message,topic)
    pipeline.store.finish(message,Decision('pending_review','rule',case_key=topic,reason='rules_extract_pending'))
    with decision_turn(pipeline,'rules:' + topic,topic,message.message_id) as turn:
        from . import document_reader, document_processing
        documents=document_reader.read_documents([message],pipeline.attachments.downloader) if message.has_document else []
        if documents: documents=document_processing.prepare(documents,pipeline.classifier)
        unread=any(document_reader.text_intent(message) and row.get('read_status')!='read' for row in documents)
        images=pipeline._prepared_images.for_messages([message]) if pipeline._prepared_images is not None else {}
        outcome=None if unread else _evaluate_held_source(pipeline,message,topic,originals,images=images,documents=documents,reply_target_for=lambda _: 'ticket_open')
        too_large = outcome is None and _too_large(turn)
    if outcome is None and too_large:
        result = _request_too_large(pipeline,message,topic,attempt)
        if result is not None:
            pipeline.store.finish(message,result)
            return result
    if outcome is None:
        pending.finish_attempt(topic,attempt)
        result=Decision('pending_review','rule',case_key=topic,reason='rules_hold')
        pipeline.store.finish(message,result)
        return result
    _,decision=outcome[0]
    refs={pair:ref for ref,pair in pending.sources(topic).items()}
    present={k:Field(v.value,tuple(refs[(message.chat_id,mid)] for mid in v.source_ids)) for k,v in decision.present.items()}
    pending.record_decision(topic,replace(decision,present=present))
    if decision.state in ('ANALYZE', 'STATUS'):
        # Reply-specific read-only routing must run before lifecycle GET and
        # pending binding; until then do not send a misleading status.
        pending.finish_attempt(topic,attempt,success=True)
        result=Decision('pending_review','rule',case_key=topic,reason='rules_readonly_reply_pending')
        pipeline.store.finish(message,result)
        return result
    if decision.state == 'CHAT':
        result=Decision('chat','rule',case_key=topic,reason=decision.rule)
        pipeline.store.finish(message,result); pending.close(topic,'CLOSED'); pending.finish_attempt(topic,attempt,success=True)
        return result
    if decision.state != 'APPEND': raise RuntimeError('rules reply decision integration incomplete')
    try:
        latest=pipeline.github.lifecycle_snapshot(number)
        if (latest.get('number')!=number or latest.get('repo','').casefold()!=pipeline.config.gh_repo.casefold() or latest.get('state')!='open' or not latest.get('observed_at')):
            raise ValueError('lifecycle changed')
    except Exception:
        pending.finish_attempt(topic,attempt,success=True)
        result=Decision('pending_review','rule',case_key=topic,reason='lifecycle_lookup_failed')
        pipeline.store.finish(message,result)
        return result
    if pipeline.config.mode == 'dry-run':
        pending.finish_attempt(topic,attempt,success=True); pending.close(topic,'CLOSED')
        result=Decision('chat','rule',case_key=topic,reason='dry_run_append')
        pipeline.store.finish(message,result)
        return result
    from .pipeline import Plan
    trial = None
    if _bug_rehearsal(pipeline) and target["type"] == "bug":
        reason, trial = ("trial_target_unverified", None)
        if latest.get("updated_at") and decision.intent in (None, "bug"):
            reason, trial = pipeline.bug_trial.prepare(pipeline, topic, message, number=number)
        if trial:
            try:
                fresh = pipeline.github.lifecycle_snapshot(number)
                if any(fresh.get(k) != latest[k] for k in ("number", "repo", "state", "updated_at")):
                    reason = "trial_target_unverified"
            except Exception:
                reason = "trial_target_unverified"
        if reason:
            pending.finish_attempt(topic, attempt, success=True)
            result = Decision("pending_review", "rule", case_key=topic, reason=reason)
            pipeline.store.finish(message, result)
            return result
    if getattr(pipeline, "bug_live", None) is not None:
        # Canary: this route supplies no measured evidence, so the read-only host can never post.
        # That is a certain non-write: no reservation, no `comment_ambiguous`, no escalation.
        pending.finish_attempt(topic, attempt, success=True)
        result = Decision("pending_review", "rule", case_key=topic, reason="bug_scope")
        pipeline.store.finish(message, result)
        return result
    pipeline._acknowledge(Plan(topic,[message],message,'rule','issue'))
    if not pending.reserve_comment(message.chat_id,message.message_id,pipeline.config.gh_repo,number,topic):
        return Decision('pending_review','rule',case_key=topic,reason='comment_reserved')
    from .followups import _enrichment_comment
    from .issue_format import telegram_link
    from .ticket_templates import active
    summary='; '.join(field.value for field in decision.present.values()) or message.text
    body=_enrichment_comment(summary,message.text,telegram_link(message))
    found=pipeline._images(topic,[message],live=True,document_reads=document_reader.proof(documents)) if message.has_attachment else None
    if found is not None:
        body += ''.join('\n\n!['+alt+']('+url+')' for alt,url in found.images)
        body += ''.join('\n\n['+name+']('+url+')' for name,url in found.documents)
        body += ''.join('\n\n'+note for note in found.notes)
    from .editor_publish import comment
    def guard():
        observed = pipeline.github.lifecycle_snapshot(number)
        return (observed.get("number") == number and observed.get("state") == "open"
                and observed.get("repo", "").casefold() == pipeline.config.gh_repo.casefold()
                and observed.get("updated_at") == latest.get("updated_at"))
    try:
        if trial is None:
            comment_id=comment(pipeline,found,number,body,topic,message,check=guard)
        else:
            from . import editor_receipts as receipts
            lead = (message.chat_id, message.message_id)
            key = receipts.sha(receipts.compact(["append", *lead, number]))
            marker = "<!-- tg-append:" + key + " -->"
            comment_id = trial.publish(pipeline, "", body + "\n\n" + marker, topic=topic, lead=lead,
                                       key=key, marker=marker, issue=number, route="append", check=guard).comment
    except Exception: comment_id=None
    _finish_comment_proven(pipeline,message.chat_id,message.message_id,number,comment_id)
    if type(comment_id) is not int or comment_id <= 0:
        _send_ops(pipeline,message,topic,'error',active().render('group-replies.md','notice.comment_ambiguous'))
        pending.finish_attempt(topic,attempt,success=True)
        pending.close(topic,'ESCALATED')
        result=Decision('error','rule',case_key=topic,reason='comment_ambiguous')
        pipeline.store.finish(message,result)
        return result
    _map_append_proven(pipeline,[message],number,expected,target)
    if not _send_ops(pipeline,message,topic,'other',active().render('group-replies.md','followup.updated')+'\n'+expected):
        from .rules_pending_store import RulesHalt
        raise RulesHalt('comment notice unavailable; Owner inspection required')
    _finish_append(pipeline, message, topic, [message])
    pending.close(topic,'CLOSED'); pending.finish_attempt(topic,attempt,success=True)
    return Decision('followup','rule',case_key=target['case_key'],issue_number=number,issue_url=expected,reason=decision.rule)


def _resume_source(pipeline, source):
    with pipeline.store._lock,pipeline.store.connection:
        row=pipeline.store.connection.execute('SELECT decision,github_called_at,case_key FROM messages WHERE chat_id=? AND message_id=?', (source.chat_id,source.message_id)).fetchone()
        if row is None or row['github_called_at'] is not None or row['case_key'] is not None: raise RuntimeError('rules source no longer available')
        if row['decision'] == 'pending_review':
            pipeline.store.connection.execute("UPDATE messages SET decision='classifying' WHERE chat_id=? AND message_id=?", (source.chat_id,source.message_id))
        elif row['decision'] != 'classifying': raise RuntimeError('rules source no longer available')


def _too_large(turn):
    return turn is not None and turn.reason == 'rules_request_too_large'


def _request_too_large(pipeline, source, topic, attempt):
    """The batch can never fit one model call: tell the Owner now (ops group only), no retry loop."""
    from .models import Decision
    from .ticket_templates import active
    from .thinking import LOCAL_REQUEST_BUDGET_BYTES
    if pipeline.config.mode != 'dry-run' and pipeline.notice_sender is None: return None
    text=active().render('group-replies.md','notice.request_too_large',
        {'limit_bytes':str(getattr(pipeline.classifier,'request_budget_bytes',LOCAL_REQUEST_BUDGET_BYTES))})
    sent=_send_ops(pipeline,source,topic,'escalation',text)
    if not sent and pipeline.config.mode != 'dry-run': return None
    pipeline.rules_pending.finish_attempt(topic,attempt,success=True)
    pipeline.rules_pending.close(topic,'ESCALATED')
    return Decision('pending_review','rule',case_key=topic,reason='rules_request_too_large')


def _escalate(pipeline, source, topic):
    from .models import Decision
    from .ticket_templates import active
    if pipeline.config.mode != 'dry-run' and pipeline.notice_sender is None: return None
    text=active().render('group-replies.md','notice.hold_escalated',{'retry_count':str(pipeline.rules_snapshot.limits['hold_max_retries'])})
    attempted = _send_ops(pipeline,source,topic,'escalation',text)
    if attempted or pipeline.config.mode == 'dry-run':
        pipeline.rules_pending.close(topic,'ESCALATED')
    else:
        return None
    return Decision('pending_review','rule',case_key=topic,reason='rules_hold_escalated')


def _replay_upcoming_plan(pipeline, receipts, members):
    import json
    from .recent_tickets import upcoming_replay_target

    receipt = receipts[0]
    if receipt['disposition'] != 'issue':
        return None
    binding = json.loads(receipt['binding'])
    if binding['kind'] != 'upcoming':
        return None
    saved = pipeline.rules_pending.batch(binding['batch_id'])
    if saved is None or saved[0] != pipeline.rules_snapshot.fingerprint:
        return None
    original = next((plan for ordinal, plan, status in saved[1]
                     if ordinal == binding['batch_ordinal'] and status == 'DONE'), None)
    if original is None or {tuple(key) for key in original['source_keys']} != {
            (message.chat_id, message.message_id) for message in members}:
        return None
    proof = json.loads(receipt['proof'])
    if original.get('targets') != [proof]:
        return None
    target = upcoming_replay_target(pipeline.store, proof, members, pipeline.config.gh_repo)
    return dict(original, targets=[target], upcoming_replay=True) if target is not None else None


def _replay_creation_deferred(pipeline, exclude_chat_ids):
    import json
    import logging
    from .models import Decision
    from .rules_creation_store import deferred_message, released_deferred
    from .rules_pending_store import RulesHalt
    from .store import _to_message

    store, pending = pipeline.store, pipeline.rules_pending
    with store._lock:
        batches = {}
        for receipt in released_deferred(store.connection):
            batches.setdefault(receipt['replay_key'], []).append(receipt)
    results = []
    for replay_key, receipts in batches.items():
        chat = receipts[0]['chat_id']
        telegram = pipeline.config.telegram
        if chat in exclude_chat_ids or (chat != telegram.ops_chat_id and not
                (telegram.listen_all_groups or chat in telegram.chat_ids)):
            continue
        members = [_to_message(store.get(receipt['chat_id'], receipt['message_id'])) for receipt in receipts]
        member_keys = {(member.chat_id, member.message_id) for member in members}
        with store._lock:
            blocked = any(
                parent is not None and parent['state'] in ('waiting', 'released')
                for member in members if member.reply_to_id is not None
                and (chat, member.reply_to_id) not in member_keys
                for parent in [deferred_message(store.connection, chat, member.reply_to_id)])
        if blocked:
            continue
        try:
            plan = _replay_upcoming_plan(pipeline, receipts, members)
            if plan is not None and pending.save_replay_append(
                    replay_key, pipeline.rules_snapshot.fingerprint, plan, receipts):
                result = _process_batch(pipeline, members, replay_key)
            elif store.start_creation_replay(receipts):
                if chat == telegram.ops_chat_id:
                    pending.rebind_released_ops(members[0], receipts[0],
                                                pipeline.rules_snapshot.limits['pending_expiry_days'])
                kind = json.loads(receipts[0]['binding'])['kind']
                if kind == 'upcoming':
                    result = _process_batch(pipeline, members, replay_key=replay_key)
                else:
                    result = process(pipeline, members[0], pipeline.timer(), replay_key=replay_key)
            else:
                continue
            if pending.unresolved_ambiguity():
                raise RulesHalt('creation replay has an ambiguous effect; Owner inspection required')
        except RulesHalt:
            raise
        except Exception as error:
            if pending.unresolved_ambiguity():
                raise RulesHalt('creation replay has an ambiguous effect; Owner inspection required') from None
            logging.getLogger(__name__).error('Creation replay failed chat_id=%s exception=%s',
                                              chat, type(error).__name__)
            result = Decision('error', 'rule', reason='rules_creation_replay_failed')
        if result is not None:
            with store.transaction() as connection:
                for member in members:
                    receipt = deferred_message(connection, member.chat_id, member.message_id)
                    if receipt is not None and receipt['state'] == 'released':
                        store._finish_message_sql(member, result)
            results.append(result)
    return results


def sweep(pipeline, *, exclude_chat_ids=frozenset(), aged_intent_id=None):
    classification_log.maintain(pipeline.store, config=pipeline.config)
    from .rules_creation_flow import resume_creation
    from .store import _to_message
    from .rules_pending_store import RulesHalt
    pending=pipeline.rules_pending
    result = resume_creation(pipeline, exclude_chat_ids=exclude_chat_ids, aged_intent_id=aged_intent_id)
    results = [result] if result is not None else []
    if aged_intent_id is not None:
        return results
    pending.finish_source_confirmations()
    pending.expire_due(pipeline.rules_snapshot.limits['pending_expiry_days'])
    for topic in pending.hold_topics():
        refs=pending.sources(topic)
        if not refs: continue
        pairs=[pair for _,pair in sorted(refs.items())]
        if pairs[0][0] in exclude_chat_ids: continue
        if topic.startswith('batch:'):
            rows=[pipeline.store.get(*pair) for pair in pairs]
            if any(row is None for row in rows): continue
            result=_process_batch(pipeline,[_to_message(row) for row in rows],topic)
            if result is not None: results.append(result)
            pending.finish_source_confirmations()
            continue
        anchor=pipeline.store.get(*pairs[0])
        if anchor is None: continue
        comment_status=pending.comment_status(*pairs[0])
        if comment_status is not None:
            if pending.unresolved_ambiguity():
                from .rules_pending_store import RulesHalt
                raise RulesHalt('append completion unresolved; Owner inspection required')
            if comment_status!='done':
                from .ticket_templates import active
                _send_ops(pipeline,_to_message(anchor),topic,'error',active().render('group-replies.md','notice.comment_ambiguous'))
            pending.close(topic,'CLOSED' if comment_status=='done' else 'ESCALATED')
            continue
        if anchor['github_called_at'] is not None:
            # A POST was reserved: never call the model or POST again after a crash.
            from .ticket_templates import active
            _send_ops(pipeline,_to_message(anchor),topic,'error',active().render('group-replies.md','notice.error'))
            pending.close(topic,'ESCALATED')
            continue
        row=pipeline.store.get(*pairs[-1])
        if row is None: continue
        message=_to_message(row)
        pending.release_source_confirmation(message)
        result=(_process_ops_reply(pipeline,message) if message.chat_id == pipeline.config.telegram.ops_chat_id
                else _process_batch(pipeline,[message]) if pipeline.rules_snapshot.extensions
                else _process_source_reply(pipeline,message,held=True) if message.reply_to_id is not None
                else _process_single_pending(pipeline,message,held=True))
        if message.reply_to_id is not None and pipeline.rules_snapshot.extensions and result is not None and result.decision != 'pending_review':
            pending.close(topic,'CLOSED')
        if result is not None: results.append(result)
        pending.finish_source_confirmations()
    # Preserve the original expiry -> HOLD order. Replays are independent work;
    # queued members belong to the worker, which shares Pipeline's lock here.
    for chat_id,message_id in pending.source_followup_replays():
        if chat_id in exclude_chat_ids: continue
        try:
            message = _to_message(pipeline.store.get(chat_id,message_id))
            checkpoint = pending.source_followup_checkpoint(message)
            states=[pipeline.store.get(chat,mid)['decision'] for _,chat,mid in checkpoint[0]['sources']]
            if 'queued' in states and 'error' not in states: continue
            results.append(_complete_source_followup(pipeline,message,checkpoint))
        except RulesHalt:
            raise
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Source followup replay deferred chat_id=%s message_id=%s',chat_id,message_id)
    results.extend(_replay_creation_deferred(pipeline, exclude_chat_ids))
    runtime = getattr(pipeline, 'assistant_runtime', None)
    if runtime is not None and runtime.settings.mode == 'shadow':
        runtime.publish()
        runtime.drain()
    return results


def _assistant_wait(pipeline, sources, topic, *, force=False, ref_sources=None, anchor=None,
                    original_sources=None, on_unavailable=None):
    """Admission before reserving a foreground attempt; disabled flow is untouched."""
    runtime = getattr(pipeline, 'assistant_runtime', None)
    waiting = getattr(runtime, 'waiting', None)
    if waiting is not None and getattr(getattr(runtime, 'settings', None), 'mode', None) == 'live':
        options = {}
        if ref_sources is not None:
            options['fingerprint'] = classification_log.topic_fingerprint(
                topic, ((ref, m.chat_id, m.message_id) for ref, m in ref_sources))
        status, due = waiting(sources, admit=False, **options)
    elif force:
        status, due = None, False
    else:
        return None
    if status != 'ESCALATED' and not force and (status == 'DONE' or due): return None
    if on_unavailable is not None:
        on_unavailable()  # Speculative pull falls back before any hold or escalation is written.
    current = sources if original_sources is None else original_sources
    if status == 'ESCALATED': return _escalate(pipeline, anchor or current[0], topic)
    from .models import Decision
    result = Decision('pending_review', 'rule', case_key=topic, reason='rules_hold')
    with pipeline.store._lock, pipeline.store.connection:
        pipeline.store.connection.execute("UPDATE rules_topics SET phase='HOLD' WHERE topic_id=? AND status='OPEN' AND phase='NEW' AND attempt_reserved=0", (topic,))
    for source in current: pipeline.store.finish(source, result)
    return result


def _question(pipeline, source, topic, decision, *, candidate_numbers=()):
    from .ticket_templates import active
    if pipeline.config.mode == 'dry-run': return
    templates = active()

    def render(block):
        if block == 'question.recent_ticket':
            from .recent_tickets import MAX_CANDIDATES
            from .rules_pending_store import RulesHalt
            if (not isinstance(candidate_numbers, (tuple, list)) or not 1 <= len(candidate_numbers) <= MAX_CANDIDATES
                    or any(type(number) is not int or number <= 0 for number in candidate_numbers)):
                raise RulesHalt('ticket clarification requires a verified shortlist')
            numbers = ', '.join(f'#{number}' for number in candidate_numbers)
            return templates.render('group-replies.md', block, {'ticket_numbers': numbers})
        return templates.render('group-replies.md', block)

    text = '\n'.join(render(block) for block in decision.questions)
    _send_ops(pipeline,source,topic,'question',text,decision.asked_fields)


def attachment_halt_warning(pipeline, messages):
    """Best effort one-time warning; never turn an unknown result into a retry."""
    from .store import _to_message
    from .ticket_templates import active
    from .rules_pending_store import RulesHalt
    topic=None; anchor=None
    for message in messages:
        binding=pipeline.rules_pending.topic_for_source_reply(message.chat_id,message.message_id,
                            pipeline.rules_snapshot.limits['pending_expiry_days'])
        if binding:
            topic=binding[0]
            refs=pipeline.rules_pending.sources(topic)
            pair=refs.get(1)
            anchor=pipeline.store.get(*pair) if pair else None
            if anchor: break
    if not anchor: return
    sender=pipeline.notice_sender
    if sender is None: pipeline.notice_sender=getattr(pipeline,'_rules_warning_sender',None)
    try:
        _send_ops(pipeline,_to_message(anchor),topic,'error',active().render('group-replies.md','notice.attachment_ambiguous'))
    except RulesHalt:
        pass  # The notice reservation itself remains unknown and blocks restart.
    finally:
        pipeline.notice_sender=sender


def _ops_text(source, topic, body):
    from . import group_notices
    from .issue_format import telegram_link
    from .ticket_templates import active
    link = telegram_link(source)
    if not link: link = f'(group thường, không có link) · mã tin {source.message_id}'
    templates=active()
    header = templates.render('group-replies.md','ops.header',{
        'source_chat_name':group_notices.clean_question(source.chat_title or 'không rõ nhóm'),
        'source_link':link,'topic_id':group_notices.clean_question(topic),
        'sender_name':group_notices.clean_question(source.sender_name)})
    return header + '\n' + body


def _send_ops(pipeline, source, topic, kind, body, fields=(), *, once=False):
    import logging
    if pipeline.config.mode == 'dry-run': return False
    if pipeline.notice_sender is None:
        logging.getLogger(__name__).warning('Ops notice unavailable: sender missing topic=%s', topic)
        return False
    text = _ops_text(source, topic, body)
    sequence = pipeline.rules_pending.reserve_notice(topic,pipeline.config.telegram.ops_chat_id,kind,fields,
                 max_asks_per_field=pipeline.rules_snapshot.limits['max_asks_per_field'],once=once)
    if sequence is None:
        logging.getLogger(__name__).warning('Ops notice not reserved topic=%s kind=%s', topic, kind)
        return False
    return _send_reserved_ops(pipeline, topic, kind, pipeline.config.telegram.ops_chat_id, sequence, text)


def _send_reserved_ops(pipeline, topic, kind, ops_chat, sequence, text):
    """Send exactly one notice whose reservation has already been committed."""
    import logging
    try: notice_id = pipeline.notice_sender(ops_chat,None,text)
    except Exception: notice_id = None
    from .rules_pending_store import RulesHalt
    try: recorded = pipeline.rules_pending.finish_notice(topic,sequence,notice_id)
    except Exception:
        logging.getLogger(__name__).warning('Ops notice receipt unresolved topic=%s kind=%s', topic, kind)
        raise RulesHalt('notice outcome is unresolved; Owner inspection required') from None
    with pipeline.store._lock:
        if not recorded or not _ops_notice_identity(pipeline.store.connection,ops_chat,notice_id):
            logging.getLogger(__name__).warning('Ops notice outcome unresolved topic=%s kind=%s', topic, kind)
            raise RulesHalt('notice outcome is unresolved; Owner inspection required')
    return True
