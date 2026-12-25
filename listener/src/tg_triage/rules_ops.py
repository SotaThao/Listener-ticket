"""Ops notices, escalations, waits, and read-only outcomes for rules-based intake."""
from . import classification_log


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
