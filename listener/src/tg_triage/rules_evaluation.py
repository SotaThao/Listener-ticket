"""Local rules, code facts, and batch evaluation for rules-based intake."""
from . import rules
from . import classification_log
from .decision_rules import CodeFacts, Decision as RuleDecision, has_team_mention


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
