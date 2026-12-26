"""Ticket creation, batch appends, ready summaries, and audit linking for rules-based intake."""
from . import classification_log
from . import rules_lifecycle
from . import rules_ops
from . import rules_parent_pull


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
        current=rules_lifecycle._resolve_lifecycle_target(pipeline,authority,proof)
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
                unchanged = rules_lifecycle._resolve_lifecycle_target(pipeline,target_source,target_proof) == target_proof
            if not unchanged:
                from .rules_pending_store import RulesHalt
                if recent:
                    classification_log.record_recent_append_outcome(
                        pipeline.store, decide_plan, status='blocked', reason='recent_target_changed_before_comment')
                raise RulesHalt('comment target changed after attachment processing; Owner inspection required')
        if evidence_plan is not None:
            rules_lifecycle._prewrite_lifecycle_guard(pipeline,topic,evidence_plan,members,plan_origin,question_answer=True)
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
        rules_ops._send_ops(pipeline,authority,topic,'error',active().render('group-replies.md','notice.comment_ambiguous'))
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
    if not rules_ops._send_ops(pipeline,authority,topic,'other',active().render('group-replies.md','followup.updated')+'\n'+expected):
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


def _ready_action(intent, present):
    if intent == 'task':
        return 'work'
    if intent == 'bug':
        return 'observed'
    return 'proposal' if 'proposal' in present and present['proposal'].value.strip() else 'problem'


def _ready_summary(intent, present):
    """Owner 2026-11-05 ("Áp cả hai"): one readable sentence, not '; '-joined facts.

    task: <work> — <object> · bug: <object>: <observed> · feedback: <proposal|problem>[ — <object>].
    A missing part is dropped; an empty result falls back to the old joined values.
    """
    value=lambda name: ' '.join(present[name].value.split()) if name in present else ''
    obj, action = value('object'), value(_ready_action(intent, present))
    parts, sep = ((obj, action), ': ') if intent == 'bug' else ((action, obj), ' — ')
    text=sep.join(part for part in parts if part)
    if not text:
        text='; '.join(present[name].value for name in ('object','observed','work','problem','proposal') if name in present)
    return text[:200]


def _ready_classification(intent, present):
    from .issue_format import redact_public_ticket_text, ticket_headline
    from .models import Classification

    def fact(name):
        return redact_public_ticket_text(present[name].value) if name in present else ""

    summary = _ready_summary(intent, present)
    action = fact(_ready_action(intent, present))
    title = ticket_headline(action, subject=fact('object'), bug=intent == 'bug')
    return Classification(intent, 1.0, title or ticket_headline(redact_public_ticket_text(summary)), summary, 'medium')


def _bug_rehearsal(pipeline):
    """Legacy rehearsal drill retired."""
    return False


def _create_single(pipeline, source, topic, decision, evidence_messages=None, members=None, document_reads=(), *, related=None, refs=(), pulled_keys=()):
    from dataclasses import replace
    from .pipeline import Plan
    from . import group_notices
    values = [decision.present[name].value for name in ('object','observed','work','problem','proposal') if name in decision.present]
    if not values or decision.intent not in ('bug','task','feedback'): raise ValueError('invalid ready facts')
    from .issue_format import plain_present
    present = plain_present(decision.present)  # stored facts are already sanitized; format_issue sanitizes again
    classification = _ready_classification(decision.intent, present)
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
        rules_parent_pull._settle_parent_pull(pipeline.store, source, topic, case, group, members, pulled_keys, result)
    result=replace(result,reaction_chat_id=source.chat_id,
                   reaction_targets=((source.chat_id,source.message_id),) if result.issue_number is not None else ())
    pipeline.store.close_case(case,result,0)
    text = group_notices.notice_text(result,(),pipeline.config.gh_repo)
    if text: rules_ops._send_ops(pipeline,source,topic,'other',text)
    if result.issue_number:
        from .gd2_intake import handoff
        handoff(pipeline, topic, source, result.issue_number)
        pipeline.rules_pending.close(topic,'CLOSED')
    return result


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
