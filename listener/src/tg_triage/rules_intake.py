"""Trusted code facts for the rules-based intake path."""
from . import rules
from . import classification_log
from .decision_rules import REPLY_CHAT_RULE
from . import rules_batch
from . import rules_evaluation
from . import rules_lifecycle
from . import rules_ops
from . import rules_parent_pull
from . import rules_replies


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
            and not rules_evaluation.code_facts([message]).team_mention_ids)


def process(pipeline, message, start, *, replay_key=None):
    """Partial integration; startup remains blocked until all paths are complete."""
    from .pacing import RELEASED_SOURCES
    deferred = None if replay_key is not None else _defer_parked(pipeline, message)
    if deferred is not None:
        return deferred
    if message.chat_id == pipeline.config.telegram.ops_chat_id:
        return rules_replies._process_ops_reply(pipeline,message)
    if rules_replies._status_source_reply(pipeline,message):
        from .models import Decision
        result=Decision('pending_review','rule',reason='status_reply_requires_ops')
        pipeline.store.finish(message,result)
        return result
    guarded=rules_lifecycle._hold_lifecycle_reply(pipeline,message)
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
            replayed.append(rules_replies._complete_source_followup(pipeline,anchor,checkpoint,claim_queued=True))
            remaining=[m for m in remaining if (m.chat_id,m.message_id) not in linked]
        replayed.extend(deferred_sources)
        if not replayed: return rules_batch._process_batch(pipeline,sources)
        if remaining: replayed.append(rules_batch._process_batch(pipeline,remaining))
        return replayed[0] if len(replayed)==1 else pipeline._combine('source-followup-replay',replayed)
    checkpoint = pipeline.rules_pending.source_followup_checkpoint(message)
    checkpoint = checkpoint or pipeline.rules_pending.source_followup_for_member(message)
    if checkpoint is not None:
        from .store import _to_message
        _,chat,mid = checkpoint[0]['sources'][-1]
        anchor = _to_message(pipeline.store.get(chat,mid))
        return rules_replies._complete_source_followup(pipeline, anchor, checkpoint, claim_queued=True)
    decide = rules_evaluation._decide_applies(pipeline, message.chat_id)
    decision, trace = rules_evaluation._intake_trace(pipeline, [message], decide)
    if decision is not None and decision.rule == REPLY_CHAT_RULE and decide:
        selection = rules_parent_pull._pull_parents(pipeline, [message])
        if selection[1]:
            result = rules_batch._process_batch(pipeline, [message], parent_selection=selection, replay_key=replay_key)
            pipeline.rules_pending.finish_source_confirmations()
            return result
    if decision is None or decision.state == 'MEDIA_ONLY':
        # questions.source_followup: single-message hook before extensions route
        # even one source through _process_batch. Multi-source batches stay above.
        if _sf1_source(message):
            deferred = None if replay_key is not None else _defer_parked(pipeline, message, sf1=True)
            if deferred is not None:
                return deferred
            linked = rules_replies._process_source_followup(pipeline, message)
            if linked is not None: return linked
    if decision is None:
        if decide or pipeline.rules_snapshot.extensions:
            result = rules_batch._process_batch(pipeline, [message], replay_key=replay_key)
        elif message.reply_to_id is not None:
            result = rules_replies._process_source_reply(pipeline,message)
        else:
            result = rules_replies._process_single_pending(pipeline, message)
        pipeline.rules_pending.finish_source_confirmations()
        return result
    from .models import Decision
    topic = f'{message.chat_id}:{message.message_id}'
    pipeline.rules_pending.create(topic, message.chat_id, message.message_id)
    audit = dict(code_precheck=trace, log_thread_id=rules_evaluation._batch_thread(pipeline, [message], topic)) if decide else {}
    classification_log.record_decision(pipeline.store, pipeline.rules_snapshot, topic, [message], decision, **audit)
    pipeline.rules_pending.record_decision(topic, decision)
    state = 'chat' if decision.state == 'CHAT' else 'pending_review'
    result = Decision(state, 'rule', case_key=topic, reason=decision.rule)
    pipeline.store.finish(message, result)
    if decision.state == 'CHAT':
        pipeline.rules_pending.close(topic, 'CLOSED')
    pipeline.rules_pending.finish_source_confirmations()
    return result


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
                result = rules_batch._process_batch(pipeline, members, replay_key)
            elif store.start_creation_replay(receipts):
                if chat == telegram.ops_chat_id:
                    pending.rebind_released_ops(members[0], receipts[0],
                                                pipeline.rules_snapshot.limits['pending_expiry_days'])
                kind = json.loads(receipts[0]['binding'])['kind']
                if kind == 'upcoming':
                    result = rules_batch._process_batch(pipeline, members, replay_key=replay_key)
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
            result=rules_batch._process_batch(pipeline,[_to_message(row) for row in rows],topic)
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
                rules_ops._send_ops(pipeline,_to_message(anchor),topic,'error',active().render('group-replies.md','notice.comment_ambiguous'))
            pending.close(topic,'CLOSED' if comment_status=='done' else 'ESCALATED')
            continue
        if anchor['github_called_at'] is not None:
            # A POST was reserved: never call the model or POST again after a crash.
            from .ticket_templates import active
            rules_ops._send_ops(pipeline,_to_message(anchor),topic,'error',active().render('group-replies.md','notice.error'))
            pending.close(topic,'ESCALATED')
            continue
        row=pipeline.store.get(*pairs[-1])
        if row is None: continue
        message=_to_message(row)
        pending.release_source_confirmation(message)
        result=(rules_replies._process_ops_reply(pipeline,message) if message.chat_id == pipeline.config.telegram.ops_chat_id
                else rules_batch._process_batch(pipeline,[message]) if pipeline.rules_snapshot.extensions
                else rules_replies._process_source_reply(pipeline,message,held=True) if message.reply_to_id is not None
                else rules_replies._process_single_pending(pipeline,message,held=True))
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
            results.append(rules_replies._complete_source_followup(pipeline,message,checkpoint))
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
