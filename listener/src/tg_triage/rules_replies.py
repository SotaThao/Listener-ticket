"""Reply handling, followups, held sources, and ops evaluations for rules-based intake."""
from . import rules_effects
from . import rules_evaluation
from . import rules_lifecycle
from . import rules_ops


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
    if originals is None or rules_evaluation.early_decision(pipeline.rules_snapshot, [message],
            banter_context=kwargs.get('banter_context', ()), chat_replies=kwargs.get('chat_replies', frozenset())):
        return rules_evaluation.evaluate_batch(pipeline.rules_snapshot,pipeline.classifier,[message],**kwargs)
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
    result = rules_evaluation.evaluate_batch(pipeline.rules_snapshot, pipeline.classifier, [scoped],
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
    wait = rules_ops._assistant_wait(pipeline, [message], topic)
    if wait is not None: return wait
    attempt = pending.reserve_attempt(topic, pipeline.rules_snapshot.limits['hold_max_retries'])
    if attempt is None:
        return rules_ops._escalate(pipeline,message,topic)
    pipeline.store.finish(message,Decision('pending_review','rule',case_key=topic,reason='rules_extract_pending'))
    with decision_turn(pipeline, 'rules:' + topic, topic, message.message_id) as turn:
        from . import document_reader, document_processing
        documents=document_reader.read_documents([message],pipeline.attachments.downloader) if message.has_document else []
        if documents: documents=document_processing.prepare(documents,pipeline.classifier)
        images=pipeline._prepared_images.for_messages([message]) if pipeline._prepared_images is not None else {}
        unread=any(document_reader.text_intent(message) and row.get('read_status')!='read' for row in documents)
        context=pipeline.store.autonomous_read_context([message]) if pipeline.rules_snapshot.extensions else ()
        outcome = None if unread else _evaluate_held_source(pipeline,message,topic,originals,images=images,documents=documents,read_context=context,banter_context=rules_evaluation._banter_history(pipeline,[message]),chat_replies=rules_evaluation._chat_reply_ids(pipeline,[message]))
        too_large = outcome is None and rules_ops._too_large(turn)
    if outcome is None and too_large:
        result = rules_ops._request_too_large(pipeline,message,topic,attempt)
        if result is not None:
            pipeline.store.finish(message,result)
            return result
    if outcome is None:
        pending.finish_attempt(topic,attempt)
        pending.record_decision(topic,pipeline.rules_snapshot.evaluate({},rules_evaluation.code_facts([message],extraction_ok=False)))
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
        result = rules_ops._read_only_result(pipeline, message, topic, decision)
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
        rules_ops._resume_source(pipeline,message)
        result=rules_effects._create_single(pipeline,message,topic,decision,document_reads=document_reader.proof(documents))
        pending.finish_attempt(topic,attempt,success=True)
        return result
    if decision.state != 'NEED_INFO':
        raise RuntimeError('rules decision integration incomplete')
    result=Decision('pending_review','rule',case_key=topic,reason=decision.rule)
    pipeline.store.finish(message,result)
    from .pipeline import Plan
    pipeline._acknowledge(Plan(topic,[message],message,'rule','pending_review'))
    rules_ops._question(pipeline,message,topic,decision)
    pending.finish_attempt(topic,attempt,success=True)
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
    lifecycle=rules_lifecycle._lifecycle_answer(pipeline,message)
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
    if not rules_ops._send_ops(pipeline,source,topic,'other',ticket_status.render(snapshot),once=True):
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
                    outcome = rules_evaluation.evaluate_batch(pipeline.rules_snapshot, _FollowupConfirmationProvider(pipeline.classifier, bare),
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
            if text: rules_ops._send_ops(pipeline,source,topic,'other',text,once=True)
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
            for member in members: rules_ops._resume_source(pipeline,member)
            prepared_here = False
            try:
                if pipeline._prepared_images is None and any(m.has_image for m in members) and getattr(pipeline.classifier,'supports_vision',False):
                    pipeline._prepared_images = pipeline.attachments.prepare_images(topic,members)
                    prepared_here = True
                result = rules_effects._create_single(pipeline,source,topic,decision,originals,members=members)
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
            if decision.state == 'NEED_INFO': rules_ops._question(pipeline,source,topic,decision)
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
    wait = rules_ops._assistant_wait(pipeline, [message], topic, ref_sources=originals, anchor=source)
    if wait is not None: return wait
    attempt = pending.reserve_attempt(topic,pipeline.rules_snapshot.limits['hold_max_retries'])
    if attempt is None: return rules_ops._escalate(pipeline,source,topic)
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
        outcome=None if unread else rules_evaluation.evaluate_batch(pipeline.rules_snapshot,pipeline.classifier,model_sources,images=images,documents=documents,
                                                    reply_target_for=lambda _: reply_target,asked_counts=asked,allow_mixed=True,
                                                    topic_id=topic,ref_sources=originals)
        too_large = outcome is None and rules_ops._too_large(turn)
    if outcome is None and too_large:
        result = rules_ops._request_too_large(pipeline,source,topic,attempt)
        if result is not None:
            pipeline.store.finish(message,result)
            return result
    if outcome is None:
        pending.finish_attempt(topic,attempt)
        pending.record_decision(topic,pipeline.rules_snapshot.evaluate({},rules_evaluation.code_facts(model_sources,extraction_ok=False,reply_target=reply_target)))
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
        rules_ops._question(pipeline,source,topic,decision)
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
    for member in source_members: rules_ops._resume_source(pipeline,member)
    result=rules_effects._create_single(pipeline,source,topic,decision,[m for _,m in originals],members=source_members,document_reads=proof)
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
    if attempt is None: return rules_ops._escalate(pipeline,message,topic)
    pipeline.store.finish(message,Decision('pending_review','rule',case_key=topic,reason='rules_extract_pending'))
    with decision_turn(pipeline,'rules:' + topic,topic,message.message_id) as turn:
        from . import document_reader, document_processing
        documents=document_reader.read_documents([message],pipeline.attachments.downloader) if message.has_document else []
        if documents: documents=document_processing.prepare(documents,pipeline.classifier)
        unread=any(document_reader.text_intent(message) and row.get('read_status')!='read' for row in documents)
        images=pipeline._prepared_images.for_messages([message]) if pipeline._prepared_images is not None else {}
        outcome=None if unread else _evaluate_held_source(pipeline,message,topic,originals,images=images,documents=documents,reply_target_for=lambda _: 'ticket_open')
        too_large = outcome is None and rules_ops._too_large(turn)
    if outcome is None and too_large:
        result = rules_ops._request_too_large(pipeline,message,topic,attempt)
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
    if rules_effects._bug_rehearsal(pipeline) and target["type"] == "bug":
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
    rules_effects._finish_comment_proven(pipeline,message.chat_id,message.message_id,number,comment_id)
    if type(comment_id) is not int or comment_id <= 0:
        rules_ops._send_ops(pipeline,message,topic,'error',active().render('group-replies.md','notice.comment_ambiguous'))
        pending.finish_attempt(topic,attempt,success=True)
        pending.close(topic,'ESCALATED')
        result=Decision('error','rule',case_key=topic,reason='comment_ambiguous')
        pipeline.store.finish(message,result)
        return result
    rules_effects._map_append_proven(pipeline,[message],number,expected,target)
    if not rules_ops._send_ops(pipeline,message,topic,'other',active().render('group-replies.md','followup.updated')+'\n'+expected):
        from .rules_pending_store import RulesHalt
        raise RulesHalt('comment notice unavailable; Owner inspection required')
    rules_effects._finish_append(pipeline, message, topic, [message])
    pending.close(topic,'CLOSED'); pending.finish_attempt(topic,attempt,success=True)
    return Decision('followup','rule',case_key=target['case_key'],issue_number=number,issue_url=expected,reason=decision.rule)
