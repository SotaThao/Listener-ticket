"""Lifecycle target resolution, recurrence guards, and related episodes for rules-based intake."""
from . import rules_effects
from . import rules_evaluation
from . import rules_ops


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
        sent=pipeline.notice_sender(pipeline.config.telegram.ops_chat_id,None,rules_ops._ops_text(source,topic,question))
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
                or not rules_ops._ops_notice_identity(store.connection,pipeline.config.telegram.ops_chat_id,sent)):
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
                or (plan.get('lifecycle_sources') or {}).get(str(source.message_id),plan.get('lifecycle_source_evidence'))!=rules_evaluation._source_evidence_id(source)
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
        if hashes and hashes!={str(row['message_id']):rules_evaluation._source_evidence_id(_to_message(row)) for row in bound if (row['chat_id'],row['message_id'])!=(message.chat_id,message.message_id)}:
            store.finish(message,waiting); return waiting
        return _create_related_episode(pipeline,q,source,message,proof,plan)
    result=rules_effects._append_batch_group(pipeline,q['topic_id'],[source,*context,message],SimpleNamespace(state='APPEND_CLOSED',present={},rule='lifecycle_confirmed_evidence'),plan['targets'],plan.get('document_reads',()),asset_proofs=plan.get('lifecycle_assets'),evidence_plan=plan,plan_origin=(q['batch_id'],q['ordinal']))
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
    if hashes and hashes!={str(m.message_id):rules_evaluation._source_evidence_id(m) for m in originals}:
        raise ValueError('source provenance changed')
    context=[]
    for mid,digest in (plan.get('lifecycle_context') or {}).items():
        row=pipeline.store.get(originals[0].chat_id,int(mid))
        if row is None or rules_evaluation._source_evidence_id(_to_message(row))!=digest: raise ValueError('context provenance changed')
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
                    if row is None or rules_evaluation._source_evidence_id(_to_message(row))!=rules_evaluation._source_evidence_id(message): raise ValueError('source or confirmation changed')
                for mid,digest in (plan.get('lifecycle_sources') or {}).items():
                    row=store.get(originals[0].chat_id,int(mid))
                    if row is None or rules_evaluation._source_evidence_id(_to_message(row))!=digest: raise ValueError('saved source changed')
                for mid,digest in (plan.get('lifecycle_context') or {}).items():
                    row=store.get(originals[0].chat_id,int(mid))
                    if row is None or rules_evaluation._source_evidence_id(_to_message(row))!=digest: raise ValueError('saved context changed')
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
        if not rules_evaluation._grounded_lifecycle(dict(lifecycle,kind='recurrence'),context,originals,docs):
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
        readiness_facts=rules_evaluation.code_facts(recurrence,reply_target='none',team=False,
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
        summary=rules_effects._ready_summary(ready.intent,present)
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
            max_quoted=len(recurrence)+(0 if direct else 1),details=rules_effects._ready_details(present),rule_id=ready.rule,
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
            sent=pipeline.notice_sender(pipeline.config.telegram.ops_chat_id,None,rules_ops._ops_text(source,q['topic_id'],notice_body))
        except Exception:
            sent=None
        if not pipeline.rules_pending.finish_notice(q['topic_id'],sequence,sent) or type(sent) is not int or sent<=0:
            import logging
            logging.getLogger(__name__).warning('Ops related notice outcome unresolved topic=%s',q['topic_id'])
            raise RulesHalt('related episode notice unresolved')
        with store._lock,store.connection:
            notice=store.connection.execute('SELECT kind,status,notice_id FROM rules_notices WHERE topic_id=? AND sequence=?',(q['topic_id'],sequence)).fetchone()
            episode=store.connection.execute('SELECT status,issue_number,issue_url,notice_body FROM rules_related_episodes WHERE chat_id=? AND repo=? AND parent_number=?',(source.chat_id,repo,parent)).fetchone()
            if notice is None or tuple(notice)!=('other','sent',sent) or not rules_ops._ops_notice_identity(store.connection,pipeline.config.telegram.ops_chat_id,sent) or episode is None or tuple(episode)!=('verified',number,url,notice_body):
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
