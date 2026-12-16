"""Evidence v2. Only closed labels, verified attachments and code-owned summaries."""
import re

from .evidence_format import (EvidenceContractError, EvidenceTooLarge, evidence_marker,
                              is_creation_summary, update_marker, EVIDENCE_MAX_BYTES)

_TITLE = '## 🔎 Kết quả tái hiện trên Webapp (bot)'
_LABEL = {
    'OBSERVED': 'Đã quan sát thấy hiện tượng trong lần chạy này.',
    'NOT_OBSERVED': 'Chưa quan sát thấy hiện tượng trong lần chạy này.',
    'BLOCKED': 'Không thể hoàn thành các bước tái hiện.',
    'UNKNOWN': 'Chưa đủ dữ liệu để kết luận.',
}
_URL = re.compile(r'https://github\.com/user-attachments/assets/'
                  r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
_FILE = re.compile(r'\{\{file:(?:0|[1-9][0-9]*)\}\}')


def creation_marker(key):
    return evidence_marker(key).replace('tg-evidence:v1:', 'tg-evidence:v2:', 1)


def render(summary, key, verdict, links=(), *, update=False, limit=EVIDENCE_MAX_BYTES):
    if (type(verdict) is not str or verdict not in _LABEL or type(update) is not bool
            or type(limit) is not int or type(links) not in (tuple, list)):
        raise EvidenceContractError('invalid_runtime_evidence')
    marker = update_marker(key) if update else creation_marker(key)
    prefix = ''
    if summary is not None:
        if update or type(summary) is not str or not is_creation_summary(summary, run_id=key):
            raise EvidenceContractError('invalid_creation_summary')
        prefix = summary.removesuffix(evidence_marker(key))
    parts = [_TITLE, _LABEL[verdict]]
    for i, link in enumerate(links, 1):
        if type(link) is not str or not (_URL.fullmatch(link) or _FILE.fullmatch(link)):
            raise EvidenceContractError('invalid_evidence_attachment')
        parts.append(f'![Ảnh {i}]({link})')
    block = prefix + '\n\n'.join([*parts, marker])
    if len(block.encode('utf-8')) > min(limit, EVIDENCE_MAX_BYTES):
        raise EvidenceTooLarge('evidence_too_large')
    return block


def verify(block, run_id, *, update=False):
    try:
        if type(block) is not str or len(block.encode('utf-8')) > EVIDENCE_MAX_BYTES:
            return False
        prefix, sep, rest = block.rpartition(_TITLE + '\n\n')
        if not sep:
            return False
        summary = prefix + evidence_marker(run_id) if prefix else None
        label, *rows, _ = rest.split('\n\n')
        links = tuple(row.partition('](')[2].removesuffix(')') for row in rows)
        verdict = {v: k for k, v in _LABEL.items()}[label]
        return (all(_URL.fullmatch(link) for link in links) and len(set(links)) == len(links)
                and block == render(summary, run_id, verdict, links, update=update))
    except (KeyError, TypeError, ValueError, EvidenceContractError, EvidenceTooLarge):
        return False


def semantic(decision):
    """Use the T3 comparison dimensions only. Paths, hashes and timestamps are not changes."""
    from .editor_receipts import sha, compact
    from .runtime_handoff import Decision
    if type(decision) is not Decision:
        raise EvidenceContractError("invalid_runtime_decision")
    return sha(compact([getattr(decision, k) for k in (
        "module_id", "template", "actor", "environment", "action",
        "verdict", "observation", "reason", "step")]))


def trial(pipeline, key, *, read, topic, issue=None, summary=None, media=None, before=None):
    """Bridge an immutable rehearsal only to a separately authorized offline editor.

    An offline receipt is never a live ticket, a board transition, a release
    grant, or a reason to bypass V1_READY. Obtain the decision, do not re-score.
    """
    from . import editor_receipts as e
    from .runtime_handoff import preview
    from .editor_publish import _outside
    host = pipeline.editor
    e.need(host.rehearsal and key.repo.casefold() == host.repo.casefold() and host.store is pipeline.store)
    store = pipeline.store
    with _outside(pipeline):
        receipt = preview(store, key, read=read)
    e.need(receipt and not receipt.publication and receipt.decision.environment == "fixture")
    e.need(receipt.decision.verdict not in ("BLOCKED","UNKNOWN"))
    with _outside(pipeline):
        checkpoint, runtime = e.runtime_files(store, key, read=read)
    e.need(checkpoint == receipt.checkpoint)
    verdict = {"REPRODUCED":"OBSERVED", "NOT_REPRODUCED":"NOT_OBSERVED"}.get(
        receipt.decision.verdict, receipt.decision.verdict)
    update = receipt.operation == "APPEND"
    e.need((issue is None) == update)
    pairs = tuple(getattr(media, "staged", ())) + runtime
    ordinal = len(pairs) - len(runtime)
    links = ["{{file:%d}}" % n for n in range(ordinal, len(pairs))]
    limit = pipeline.config.code_repro.evidence_max_bytes
    identity = key.job_id if update else key.run_id
    block = render(summary, identity, verdict, links, update=update, limit=limit)
    observation = semantic(receipt.decision)
    if update:
        with store.read_snapshot() as db:
            prev = db.execute("""SELECT * FROM editor_jobs WHERE state='done'
                AND json_extract(data,'$.runtime_observation') IS NOT NULL
                AND json_extract(data,'$.target.repo')=? AND json_extract(data,'$.target.repo_id')=?
                AND (json_extract(data,'$.permalink')=? OR instr(json_extract(data,'$.permalink'),?)=1)
                ORDER BY seq DESC LIMIT 1""", (host.repo, host.repo_id,
                f"https://github.com/{host.repo}/issues/{key.issue_number}",
                f"https://github.com/{host.repo}/issues/{key.issue_number}#issuecomment-")).fetchone()
            if prev:
                import json
                e.need(prev["seal"] == e.Ledger._seal(prev))
                data = json.loads(prev["data"])
                e.need(data["media"] == "verified")
                if data["runtime_observation"] == observation:
                    return None
        e.need(ordinal == 0)
        marker, labels = update_marker(identity), ()
        draft = e.Draft("", "", block)
    else:
        marker, labels = issue.body.partition("\n")[0], tuple(issue.labels)
        with store.read_snapshot() as db:
            row = db.execute("""SELECT source_chat_id,anchor_message_id FROM rules_creation_intents
                WHERE intent_id=? AND topic_id=? AND repo=? AND state='parked'""",
                (key.intent_id,topic,key.repo)).fetchone()
        e.need(row and marker == f"<!-- tg:{row[0]}:{row[1]} -->" and "<!-- tg-evidence" not in issue.body)
        draft = e.Draft(issue.title,issue.body+"\n\n",block)

    def unchanged():
        from .runtime_handoff import _checkpoint
        return _checkpoint(store, key).checkpoint == receipt.checkpoint

    def reserve(body, urls):
        expected = render(summary,identity,verdict,urls[ordinal:],update=update,limit=limit)
        e.need(body == (expected if update else body[:-len(expected)] + expected))
        e.need(verify(expected,identity,update=update))
        return before is None or before(body, urls) is True

    return host.send(pipeline,draft,pairs,key="trial:"+key.job_id,topic=topic,marker=marker,
                     labels=labels,route="evidence" if update else "issue",issue=key.issue_number,
                     check=unchanged,before=reserve,runtime=(checkpoint,observation))
