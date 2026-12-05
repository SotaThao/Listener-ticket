"""Preview or PATCH an existing ticket using the daemon's canonical renderer.

Input is a reviewed JSON source export, not arbitrary Markdown. This command
never opens Telegram/SQLite, creates an issue, or changes source associations.
"""
import argparse
import json
from dataclasses import replace
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'listener' / 'src'))
from tg_triage.issue_format import format_issue
from tg_triage.models import Classification, IncomingMessage
from tg_triage.evidence_format import compose_body
from tg_triage.published_evidence import PublishedEvidence, checked_suffix, digest, valid_target
from tg_triage.ticket_templates import active


def render(spec, *, receipt=None):
    """Only reviewed fields enter format_issue; missing details still use the type template."""
    sources = spec['sources']
    if not isinstance(sources, list) or not sources:
        raise ValueError('At least one reviewed source is required')
    messages = []
    for source in sources:
        values = dict(source)
        values['received_at'] = datetime.fromisoformat(values['received_at'])
        if values['received_at'].tzinfo is None:
            raise ValueError('Source timestamp must include timezone')
        messages.append(IncomingMessage(**values))
    messages.sort(key=lambda m: (m.received_at, m.message_id))
    if len({m.chat_id for m in messages}) != 1 or len({m.message_id for m in messages}) != len(messages):
        raise ValueError('Sources must be distinct messages in one chat')
    category = spec['category']
    if category not in ('bug', 'task', 'feedback'):
        raise ValueError('A reviewed ticket category is required')
    first = messages[0]
    if receipt is not None:
        first = next((message for message in messages if
                      f'<!-- tg:{message.chat_id}:{message.message_id} -->' == receipt.source_marker), None)
        if first is None:
            raise ValueError('Published Evidence source marker is absent from the reviewed sources')
    # Confidence is required by the existing record validator; manual rendering
    # explicitly omits model/confidence claims from provenance.
    classification = Classification(category, 1.0, spec['title'], spec['summary'], 'medium')
    return format_issue(first, classification, 'manual', False,
                        case_messages=messages, images=spec.get('images', ()),
                        documents=spec.get('documents', ()), details=spec.get('details') or {})


def gh(arguments, payload=None):
    result = subprocess.run(['gh', 'api', *arguments],
                            input=None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        raise RuntimeError('GitHub request failed; read back the issue before retrying')
    return json.loads(result.stdout)


def _target(repo, number):
    if not valid_target(repo,number):
        raise ValueError('Invalid existing issue target')
    return f'https://github.com/{repo}/issues/{number}'


def _scope(value, repo, number, marker):
    return (type(value.get('number')) is int and value['number'] == number and 'pull_request' not in value
            and isinstance(value.get('html_url'), str) and value['html_url'].casefold() == _target(repo, number).casefold()
            and isinstance(value.get('body'), str) and value['body'].partition('\n')[0] == marker)


def preview_existing(repo, number, issue, current_body, receipt=None, *, expected_sha=None):
    _target(repo, number)
    marker = issue.body.partition('\n')[0]
    if (type(current_body) is not str or current_body.partition('\n')[0] != marker
            or expected_sha is not None and digest(current_body) != expected_sha):
        raise ValueError('Reviewed current issue body differs from its marker or SHA')
    if receipt is None:
        checked_suffix(current_body)
        checked_suffix(issue.body)
        body = compose_body(issue.body, None)
    else:
        receipt.binding(repo, number, marker)
        receipt.verify_body(current_body)
        body = receipt.append_to(issue.body)
    return replace(issue, body=body)


def update_existing(repo, number, issue, expected_sha, request=gh, *, receipt=None, recovery=False):
    _target(repo, number)
    if not re.fullmatch(r'[0-9a-f]{64}', expected_sha or ''):
        raise ValueError('Expected current body SHA-256 is required')
    endpoint = f'repos/{repo}/issues/{number}'
    before = request([endpoint, '--method', 'GET'])
    marker = issue.body.partition('\n')[0]
    if not _scope(before, repo, number, marker):
        raise ValueError('Existing issue source marker mismatch')
    # Preserve unrelated user labels while replacing only the triage type/status labels.
    owned = {'bug', 'task', 'feature', 'question', 'feedback', 'needs-human', 'triage', 'source:telegram'}
    if recovery:
        if receipt is not None:
            receipt.binding(repo, number, marker)
            if receipt.body_sha != expected_sha:
                raise ValueError('Recovered issue does not match the reviewed Evidence receipt')
            receipt.verify_body(before['body'], current=False)
            issue = replace(issue, body=receipt.append_to(issue.body))
        else:
            checked_suffix(before['body'])
            checked_suffix(issue.body)
            issue = replace(issue, body=compose_body(issue.body, None))
        labels = {item['name'] for item in before['labels'] if item['name'] in owned}
        if before['body'] != issue.body or before['title'] != issue.title or labels != set(issue.labels):
            raise ValueError('Existing issue does not match the reviewed reformat outcome')
        return _verified(before, issue)
    if digest(before['body']) != expected_sha:
        raise ValueError('Issue changed since preview; review again')
    issue = preview_existing(repo, number, issue, before['body'], receipt, expected_sha=expected_sha)
    labels = [item['name'] for item in before['labels'] if item['name'] not in owned]
    labels.extend(issue.labels)
    payload = dict(title=issue.title, body=issue.body, labels=labels)
    if any(before[key] != payload[key] for key in ('title', 'body')) or set(labels) != {x['name'] for x in before['labels']}:
        if receipt is not None:
            receipt.require_summary_for_write()
        request([endpoint, '--method', 'PATCH', '--input', '-'], payload)
    after = request([endpoint, '--method', 'GET'])
    if (not _scope(after, repo, number, marker) or after.get('title') != issue.title or after.get('body') != issue.body
            or {x['name'] for x in after['labels']} != set(labels)):
        raise RuntimeError('Readback mismatch; inspect existing issue without creating a replacement')
    return _verified(after, issue)


def _verified(value, issue):
    return dict(number=value['number'], url=value['html_url'], body_sha256=digest(issue.body),
                github_create_calls=0, status='verified')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true')
    mode.add_argument('--recover', action='store_true', help='Read back a previously reviewed reformat without PATCH')
    parser.add_argument('--repo')
    parser.add_argument('--issue', type=int)
    parser.add_argument('--expected-body-sha256')
    parser.add_argument('--current-body', type=Path, help='Reviewed copy of the current GitHub body for offline preview')
    args = parser.parse_args()
    spec = json.loads(args.input.read_text(encoding='utf-8-sig'))
    receipt = PublishedEvidence.from_record(spec['published_evidence']) if 'published_evidence' in spec else None
    issue = render(spec,receipt=receipt)
    preview = issue
    if args.current_body:
        preview = preview_existing(args.repo or '', args.issue, issue, args.current_body.read_bytes().decode('utf-8'),
                                   receipt, expected_sha=args.expected_body_sha256)
    elif receipt is not None:
        parser.error('--current-body is required with a published Evidence receipt')
    elif not (args.apply or args.recover) and (args.repo is not None or args.issue is not None):
        parser.error('--current-body is required for a targeted offline preview')
    payload = dict(title=preview.title, body=preview.body, labels=list(preview.labels),
                   templates_fingerprint=active().fingerprint)
    if args.output:
        args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    if args.apply or args.recover:
        result = update_existing(args.repo or '', args.issue, issue, args.expected_body_sha256,
                                 receipt=receipt, recovery=args.recover)
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
