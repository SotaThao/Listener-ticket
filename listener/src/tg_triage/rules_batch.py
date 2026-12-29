"""Batch orchestration, decide turns, guards, and fallbacks for rules-based intake."""
from . import classification_log
from .decision_rules import REPLY_CHAT_RULE
from . import rules_effects
from . import rules_evaluation
from . import rules_lifecycle
from . import rules_ops
from . import rules_parent_pull
from . import rules_replies


def _complete_group_without_effect(store, batch_id, ordinal):
    with store._lock, store.connection:
        store.connection.execute("""UPDATE rules_batch_groups SET status='DONE'
            WHERE batch_id=? AND ordinal=? AND status='PLANNED'""", (batch_id, ordinal))


def _batch_key(sources):
    return f'batch:{sources[0].chat_id}:{min(m.message_id for m in sources)}'


def _process_batch(pipeline, sources, batch_id=None, *, allow_parent_pull=True, parent_selection=None,
                   replay_key=None):
    from .store import _to_message

    key = batch_id or replay_key or _batch_key(sources)
    cached = pipeline.rules_pending.batch(key)
    decide = rules_evaluation._decide_applies(pipeline, sources[0].chat_id)
    early = trace = None
    pulled, reply_pulls = [], {}
    if cached is None and decide:
        early, trace = rules_evaluation._intake_trace(pipeline, sources, decide)
        if (allow_parent_pull and (early is None or early.rule == REPLY_CHAT_RULE)
                and any(m.reply_to_id is not None for m in sources)
                and not rules_parent_pull._parent_pull_disabled(pipeline.store, key)):
            pulled, reply_pulls = parent_selection or rules_parent_pull._pull_parents(pipeline, sources)
            if early is not None and reply_pulls:
                early = None
                trace.update(handled_by_code=False, decided_rule=None, rule_text=None,
                             handoff='assistant', reason='Xét tin cha F2 trước khi áp F6')
    elif cached is not None:
        pull_checkpoint = any(plan.get('pulled_keys') or plan.get('pull_fallback_batch') for _, plan, _ in cached[1])
        child_checkpoint = rules_parent_pull._is_parent_pull_child(key) and any(
            status == 'PLANNED' and plan.get('authority') == 'decide' for _, plan, status in cached[1])
        if not decide and (pull_checkpoint or child_checkpoint):
            cached = pipeline.rules_pending.restart_parent_pull_batch(
                key, {(m.chat_id, m.message_id) for m in sources}, pipeline.rules_snapshot.fingerprint,
                fallback_suffix=rules_parent_pull._NO_PARENT_PULL_CHILD)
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
        def prepare():
            if any(m.has_image for m in expanded) and getattr(pipeline.classifier, 'supports_vision', False):
                pipeline._prepared_images = pipeline.attachments.prepare_images(
                    batch_id or f'{sources[0].chat_id}:{sources[0].message_id}', expanded)

        # The sweep revisits a held batch every few seconds: download only once its retry is due.
        held = batch_id is not None and cached is None and early is None
        if not held:
            prepare()
        return _process_batch_inner(pipeline, sources, batch_id, expanded, reply_pulls, early, trace, key,
                                    prepare=prepare if held else None)
    except rules_parent_pull._RetryWithoutParentPull:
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
    reference = rules_parent_pull._pull_batch_reference(pipeline, original_sources) if reply_pulls else None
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
        if not rules_parent_pull._fit_pulled_batch_context(pipeline.classifier, snapshot, body[0], packet, sources, context,
                                        anchor=anchor, reference=reference, reply_target_ids=reply_target_ids,
                                        recent_candidates=visible_recent_candidates(recent_targets, upcoming_targets)):
            sizes.append(TOO_LARGE)
            body.clear()
        else:
            delivered = {row['message_id'] for row in packet.get('read_only_context', ())}
            context = [message for message in context if message.message_id in delivered]
    thread = rules_evaluation._batch_thread(pipeline, original_sources, batch_id)
    if not body:
        reason = 'too_large' if sizes else 'invalid_packet'
        with classification_log.run(snapshot, sources, images, phase=PHASE_DECIDE,
                                    topic_id=batch_id, code_precheck=trace, log_thread_id=thread) as logged:
            if logged is not None:
                logged.values.update(error_class=reason, error=reason)
        return None, None, reason
    chat_id = sources[0].chat_id
    rows = rules_evaluation._snapshot_rule_rows(snapshot, include_code_only=docs_only_enabled())
    blocks = active().blocks['group-replies.md']
    reads = {row['message_id']: row for row in documents if row.get('read_status') == 'read'}
    proofs = {mid: proof for mid, proof in proofs.items() if proof is not None}
    guard = GuardContext(
        message_ids=frozenset(packet['source_ids']), chat_id=chat_id, gh_repo=pipeline.config.gh_repo,
        reply_targets={mid: (proof['number'], proof['state']) for mid, proof in proofs.items()},
        reply_proofs=proofs, tool_targets={}, rule_ids=frozenset(rows),
        rule_text=lambda rule: rules_evaluation._rule_row_text(rows[rule]),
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
        images_gone=pipeline._prepared_images is not None and pipeline._prepared_images.gone(sources),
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
                 source_digest=rules_evaluation._source_evidence_id(member)), proof, bundle, replay,
        ) for member in members)
        handoffs.append((ordinal, proof['intent_id'], receipts))
    return handoffs


def _replay_append_fallback(pipeline, batch_id, ordinal, plan, topic, members):
    targets = plan.get('targets', ())
    if not plan.get('upcoming_replay') or len(targets) != 1 or not targets[0].get('creation_intent_id'):
        return None
    snapshot = pipeline.rules_pending.topic_snapshot(topic)
    try:
        usable = (snapshot is None or snapshot['status'] == 'OPEN') and rules_effects._append_target_current(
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
    rules_ops._escalate(pipeline, sources[0], batch_id)
    return result


def _process_batch_inner(pipeline, sources, batch_id, expanded, reply_pulls, early, trace, checkpoint_id=None,
                         *, prepare=None):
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
        result=(Decision('pending_review','rule',reason='status_reply_requires_ops') if rules_replies._status_source_reply(pipeline,member) else None)
        if result is not None: pipeline.store.finish(member,result)
        result=result or (rules_lifecycle._lifecycle_answer(pipeline,member) if batch_id is None else None) or rules_lifecycle._hold_lifecycle_reply(pipeline,member)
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
        decide = rules_evaluation._decide_applies(pipeline, sources[0].chat_id)
        if not decide:
            early = trace = None
        chat_replies = rules_evaluation._chat_reply_ids(pipeline, sources)
        f6_ids = {m.message_id for m in sources if m.message_id in reply_pulls and m.message_id in chat_replies
                  and snapshot.reply_chat_match(m, True)}
        attempt = audit_after = None

        def retry_without_pull():
            rules_parent_pull._retry_without_parent_pull(pipeline.store, batch_id, snapshot.fingerprint,
                                       attempt=attempt, audit_after=audit_after)

        wait_options = {'original_sources': sources} if reply_pulls else {}
        if f6_ids:
            wait_options['on_unavailable'] = retry_without_pull
        wait = rules_ops._assistant_wait(pipeline, expanded, batch_id, **wait_options) if early is None else None
        if wait is not None: return wait
        if prepare is not None: prepare()
        attempt=pending.reserve_attempt(batch_id,pipeline.rules_snapshot.limits['hold_max_retries'])
        if attempt is None: return rules_ops._escalate(pipeline,sources[0],batch_id)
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
                        proofs[m.message_id]=None if pending_bindings[m.message_id] else rules_lifecycle._resolve_reply_target(pipeline,m)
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
                    proofs[m.message_id]=None if binding else rules_lifecycle._resolve_reply_target(pipeline,m)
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
                        proofs.update((m.message_id, rules_lifecycle._resolve_reply_target(pipeline, m)) for m in external)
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
            context, reply_target_ids = rules_parent_pull._batch_read_context(pipeline, expanded, sources, reply_pulls)
            outcome = None
            if decide and early is not None:
                groups = ((tuple(sources), early),)
                with classification_log.run(snapshot, sources, images, topic_id=batch_id, code_precheck=trace,
                                            log_thread_id=rules_evaluation._batch_thread(pipeline, sources, batch_id)) as logged:
                    if logged is not None:
                        logged.result = groups
            elif decide:
                decide_plans, run_id, outcome = _decide_batch(
                    pipeline, expanded, batch_id, proofs, documents, images, context, trace,
                    original_sources=sources, reply_pulls=reply_pulls, reply_target_ids=reply_target_ids)
                guard = _guard_reason(pipeline.store, run_id) if outcome == 'guard' else None
                if reply_pulls and (outcome == 'too_large' or guard in ('guard_coverage', 'guard_image_split')
                        or rules_ops._too_large(turn) or (outcome != 'done' and (
                            f6_ids or _decide_request_too_large(pipeline.store, run_id)))):
                    retry_without_pull()
                if decide_plans is not None and reply_pulls:
                    partition = ((plan['state'], [mid for _, mid in plan['source_keys']]) for plan in decide_plans)
                    if rules_parent_pull._parent_pull_needs_originals(partition, reply_pulls, f6_ids):
                        retry_without_pull()
                    for plan in decide_plans:
                        rules_parent_pull._prune_decide_pull(plan, reply_pulls, pulled_ids)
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
                    return rules_ops._assistant_wait(pipeline, expanded, batch_id, force=True, **wait_options)
                elif outcome == 'model_error':
                    pending.finish_attempt(batch_id, attempt)
                    if attempt >= snapshot.limits['hold_max_retries']:
                        return rules_ops._escalate(pipeline, sources[0], batch_id)
                    return (rules_ops._assistant_wait(pipeline, expanded, batch_id, **wait_options)
                            or Decision('pending_review', 'rule', case_key=batch_id, reason='rules_hold'))
            else:
                groups=None if unread else rules_evaluation.evaluate_batch(
                    pipeline.rules_snapshot, pipeline.classifier, sources, images=images, documents=documents,
                    reply_target_for=reply_target, read_context=context, banter_context=rules_evaluation._banter_history(pipeline,sources),
                    chat_replies=chat_replies, pending_reply=pending_reply)
            too_large=outcome == 'too_large' or (groups is None and not unread and rules_ops._too_large(turn))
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
                    merged=rules_evaluation.evaluate_batch(pipeline.rules_snapshot,pipeline.classifier,scoped,images=scoped_images,asked_counts=asked,allow_mixed=True,
                                          topic_id=topic,ref_sources=originals,merge_parent=sources if pending_reply else ())
                    if merged is None or len(merged)!=1:
                        too_large=too_large or (merged is None and rules_ops._too_large(turn))
                        groups=None; break
                    pending_groups[index]=(topic,merged[0][1],tuple(m.message_id for m in members if pending_bindings.get(m.message_id)),snapshot,additions)
        if groups is None and decide_plans is None:
            if too_large:
                if reply_pulls:
                    retry_without_pull()
                result=rules_ops._request_too_large(pipeline,sources[0],batch_id,attempt)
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
                lifecycle_sources=({str(m.message_id):rules_evaluation._source_evidence_id(m) for m in members} if decision.state in ('RELATED','LIFECYCLE_QUESTION') else None),
                lifecycle_pixels=({str(mid):__import__('hashlib').sha256(path.read_bytes()).hexdigest() for mid,path in images.items()
                    if mid in {m.message_id for m in members}} if decision.state in ('RELATED','LIFECYCLE_QUESTION') else None),
                lifecycle_context=({str(m.message_id):rules_evaluation._source_evidence_id(m) for m in context
                    if m.message_id in {item.reply_to_id for item in members}} if decision.state in ('RELATED','LIFECYCLE_QUESTION') else None),
                lifecycle_question=(pipeline.rules_snapshot.extensions.clarification['question'] if decision.state in ('LIFECYCLE_QUESTION','RELATED') else None),
                lifecycle_evidence_answer=(pipeline.rules_snapshot.extensions.clarification['evidence_answer'] if decision.state in ('LIFECYCLE_QUESTION','RELATED') else None),
                lifecycle_recurrence_answer=(pipeline.rules_snapshot.extensions.clarification['recurrence_answer'] if decision.state in ('LIFECYCLE_QUESTION','RELATED') else None),
                lifecycle_source_evidence=(rules_evaluation._source_evidence_id(members[0]) if decision.state in ('LIFECYCLE_QUESTION','RELATED') else None),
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
                    or plan.get('lifecycle_source_evidence')!=rules_evaluation._source_evidence_id(current[0])
                    or plan.get('lifecycle_context')!={str(m.message_id):rules_evaluation._source_evidence_id(m) for m in context}
                    or plan.get('lifecycle_sources')!={str(m.message_id):rules_evaluation._source_evidence_id(m) for m in current}):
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
                    or not rules_evaluation._grounded_lifecycle(plan.get('lifecycle'),context,current,docs)):
                return Decision('pending_review','rule',case_key=batch_id,reason='lifecycle_recurrence_pending')
        if plan.get('state')=='APPEND_CLOSED':
            from .store import _to_message
            if (plan.get('rule')!='lifecycle_direct_evidence' or plan.get('pending_topic')
                    or len(plan.get('targets',()))!=1
                    or not rules_evaluation._direct_closed_evidence(pipeline.rules_snapshot,[_to_message(row) for row in rows])):
                return Decision('pending_review','rule',case_key=batch_id,reason='lifecycle_evidence_pending')
        if plan.get('state')=='LIFECYCLE_QUESTION':
            from .store import _to_message
            if (plan.get('pending_topic') or not plan.get('targets') or len({p['number'] for p in plan['targets']})!=1
                    or plan.get('lifecycle_question')!=pipeline.rules_snapshot.extensions.clarification['question']
                    or plan.get('lifecycle_source_evidence')!=rules_evaluation._source_evidence_id(_to_message(rows[0]))
                    or plan.get('lifecycle_sources') and plan['lifecycle_sources']!={str(row['message_id']):rules_evaluation._source_evidence_id(_to_message(row)) for row in rows}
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
                elif not rules_evaluation._task_grounded(plan.get('task'),source_members,context,evidence_docs):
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
                    if rules_lifecycle._resolve_lifecycle_target(pipeline,_to_message(row),expected.get(row['message_id']) or {}) != expected.get(row['message_id']):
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
                    fallback = rules_parent_pull._defer_pull_group_without_parents(pipeline.store, batch_id, ordinal, plan)
                    pulled_keys = ()
                    if fallback is None:
                        results.append(Decision('pending_review', 'rule', case_key=batch_id, reason='rules_pending_changed'))
                        continue
                else:
                    results.append(parked)
                    continue
        if pulled_keys:
            rows = [pipeline.store.get(*key) for key in pulled_keys]
            if all(row is not None for row in rows) and rules_parent_pull._reserve_pulled_group(
                    pipeline.store, batch_id, ordinal, plan, topic, first):
                members = sorted([*members, *map(_to_message, rows)], key=lambda m: m.message_id)
            else:
                fallback = rules_parent_pull._defer_pull_group_without_parents(pipeline.store, batch_id, ordinal, plan)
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
            result=rules_lifecycle._direct_related_episode(pipeline,first,topic,plan,batch_id,ordinal)
            if result.decision=='pending_review' and result.reason!='lifecycle_question_sent':
                pipeline.store.finish(first,result)
                pending.transition_group(batch_id,ordinal,'RESERVED','BLOCKED')
                results.append(result)
                continue
        elif decision.state=='LIFECYCLE_QUESTION':
            from .rules_pending_store import readonly_plan_id
            authority=next(m for m in members if m.message_id==plan['targets'][0]['reply_message_id'])
            result=rules_lifecycle._send_lifecycle_question(pipeline,authority,topic,plan['targets'][0],plan['lifecycle_question'],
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
            result=rules_ops._read_only_result(pipeline,first,topic,decision,plan_id=readonly_plan_id(batch_id,ordinal,fingerprint,plan),evidence_plan=plan,evidence_origin=(batch_id,ordinal))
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
                    rules_ops._resume_source(pipeline,member)
            options = {'related': plan.get('related'), 'refs': plan.get('refs', ())} if plan.get('authority') == 'decide' else {}
            if pulled_keys:
                options['pulled_keys'] = pulled_keys
            try:
                result=rules_effects._create_single(pipeline,first,topic,decision,evidence_messages=originals if plan.get('pending_topic') else None,
                                      members=source_members,document_reads=plan.get('document_reads',()), **options)
            except Exception:
                if pulled_keys:
                    from .rules_pending_store import RulesHalt, restore_unposted_parent_pull
                    if restore_unposted_parent_pull(pipeline.store, batch_id, ordinal):
                        raise RulesHalt('pre-POST parent pull interrupted; batch can resume after restart') from None
                raise
        elif decision.state in ('APPEND','APPEND_CLOSED'):
            options = {'decide_plan': plan} if plan.get('authority') == 'decide' else {}
            result=rules_effects._append_batch_group(pipeline,topic,members,decision,plan['targets'],plan.get('document_reads',()), **options)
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
                    rules_ops._question(pipeline, first, topic, replace(decision, questions=(block,),
                                                              asked_fields=tuple(dict.fromkeys(decision.asked_fields))),
                              candidate_numbers=plan.get('question_candidate_numbers', ()))
                else:
                    pipeline._acknowledge(Plan(topic,members,first,'rule','pending_review'))
                    rules_ops._question(pipeline,first,topic,decision)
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
    rules_effects._link_decide_tickets(pipeline.store, settled_plans)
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
