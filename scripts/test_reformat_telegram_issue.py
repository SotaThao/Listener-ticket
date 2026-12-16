"""Offline regressions for manual existing-ticket repair, without external writes."""
import copy
import hashlib
import importlib.util
from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import patch

loader = importlib.util.spec_from_file_location('reformatter', Path(__file__).with_name('reformat-telegram-issue.py'))
module = importlib.util.module_from_spec(loader)
loader.loader.exec_module(module)
from tg_triage.evidence_format import EvidenceTooLarge, evidence_marker, render_creation_summary
from tg_triage.published_evidence import PublishedEvidence, snapshot_fields


def fixture():
    return dict(category='task', title='Thiết kế lại bảng Salon information & visibility cho chế độ Chat only',
                summary='Thiết kế lại bảng Salon information & visibility cho chế độ Chat only theo ảnh và caption.',
                sources=[dict(chat_id=-123, message_id=442, received_at='2026-10-15T22:49:00+07:00',
                              sender_name='Người gửi', text='Sau này mình cho chế độ nầy thì mình sẽ design đổi bảng nầy',
                              has_image=True)], images=[['Ảnh nguồn', 'https://example.invalid/442.jpg']],
                details=dict(work='Thiết kế lại bảng Salon information & visibility cho chế độ Chat only.',
                             done=['Có thiết kế mới cho bảng ở chế độ Chat only']))


def published_fixture(*, summary=False):
    block = '### Tái hiện trên code\n\nVị trí Đề mô\r\n````text\r\nbody line\r\n````\n\n' + evidence_marker('fixture-run')
    if summary:
        block = render_creation_summary(None, run_id='fixture-run')
    body = '<!-- tg:-123:442 -->\nOld body\n\n' + block
    snapshot = dict(repo='owner/repo', issue_number=46, body_sha=module.digest(body),
                    **snapshot_fields(body, 'fixture-run', block))
    return body, block, PublishedEvidence.from_snapshot(snapshot)


class ReformatTests(unittest.TestCase):
    def test_context_uses_canonical_task_and_manual_provenance(self):
        issue = module.render(fixture())
        self.assertEqual([line for line in issue.body.splitlines() if line.startswith('### ')],
                         ['### 1. Tóm tắt', '### 2. Việc cần làm',
                          '### 3. Minh họa / Evidence (đầu vào)', '### 4. Xong khi'])
        task_body = module.active().render('task.md', 'body', {'done': [], 'questions': []})
        dod_line = next(line for line in task_body.splitlines() if line.startswith('- [ ] '))
        self.assertIn(dod_line, issue.body)
        self.assertIn(fixture()['sources'][0]['text'], issue.body)
        self.assertIn('https://example.invalid/442.jpg', issue.body)
        self.assertIn('xác nhận thủ công', issue.body)
        self.assertNotIn('confidence', issue.body)

    def test_missing_details_cannot_fall_back_to_legacy_template(self):
        spec = fixture(); spec.pop('details')
        body = module.render(spec).body
        self.assertIn('### 2. Việc cần làm', body)
        self.assertIn('### 4. Xong khi', body)
        self.assertIn('Việc cần làm là gì?', body)

    def test_preview_does_not_contact_github(self):
        with patch.object(module, 'gh', side_effect=AssertionError('External call')):
            module.render(fixture())

    def test_source_scope_rejects_duplicates_or_other_chat(self):
        for mode in ('duplicate', 'other_chat'):
            spec = fixture(); other = dict(spec['sources'][0])
            if mode == 'other_chat': other.update(chat_id=-456, message_id=443)
            spec['sources'].append(other)
            with self.assertRaises(ValueError): module.render(spec)

    def test_patch_existing_only_and_preserve_unrelated_labels(self):
        issue = module.render(fixture()); original = '<!-- tg:-123:442 -->\nOld body'
        calls = []; current = dict(number=46, title='Old', body=original,
                                   labels=[dict(name='needs-human'), dict(name='owner-label')],
                                   html_url='https://github.com/owner/repo/issues/46')
        def request(args, payload=None):
            calls.append(args)
            if payload: current.update(payload, labels=[dict(name=x) for x in payload['labels']])
            return copy.deepcopy(current)
        result = module.update_existing('owner/repo', 46, issue, hashlib.sha256(original.encode()).hexdigest(), request)
        self.assertEqual(result['github_create_calls'], 0)
        self.assertEqual([a[2] for a in calls], ['GET', 'PATCH', 'GET'])
        self.assertTrue(all(a[0] == 'repos/owner/repo/issues/46' for a in calls))
        self.assertEqual({x['name'] for x in current['labels']}, {'owner-label', 'task', 'triage', 'source:telegram'})

    def test_changed_body_or_wrong_source_never_patch(self):
        issue = module.render(fixture())
        for body in ('<!-- tg:-123:443 -->\nOld', '<!-- tg:-123:442 -->\nChanged'):
            calls = []
            def request(args, payload=None):
                calls.append(args)
                return dict(number=46, title='Old', body=body, labels=[])
            with self.assertRaises(ValueError):
                module.update_existing('owner/repo', 46, issue, '0' * 64, request)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][2], 'GET')

    def test_already_rendered_issue_is_read_only(self):
        issue = module.render(fixture()); calls = []
        def request(args, payload=None):
            calls.append(args)
            return dict(number=46, title=issue.title, body=issue.body,
                        labels=[dict(name=x) for x in issue.labels], html_url='https://github.com/owner/repo/issues/46')
        module.update_existing('owner/repo', 46, issue, hashlib.sha256(issue.body.encode()).hexdigest(), request)
        self.assertEqual([a[2] for a in calls], ['GET', 'GET'])

    def test_wrong_number_or_pull_request_never_patch(self):
        issue = module.render(fixture())
        for metadata in (dict(number=47), dict(number=46, pull_request={})):
            calls = []
            def request(args, payload=None):
                calls.append(args)
                return dict(body=issue.body, **metadata)
            with self.assertRaises(ValueError):
                module.update_existing('owner/repo', 46, issue, hashlib.sha256(issue.body.encode()).hexdigest(), request)
            self.assertEqual([a[2] for a in calls], ['GET'])

    def test_preview_patch_and_recovery_preserve_exact_bytes(self):
        original, block, receipt = published_fixture(summary=True)
        base = module.render(fixture())
        preview = module.preview_existing('owner/repo', 46, base, original, receipt)
        self.assertEqual(preview.body.encode('utf-8'), (base.body + '\n\n' + block).encode('utf-8'))
        calls = []
        current = dict(number=46, title='Old', body=original, labels=[dict(name='owner-label')],
                       html_url='https://github.com/owner/repo/issues/46')
        def request(args, payload=None):
            calls.append(args[2])
            if payload:
                current.update(payload, labels=[dict(name=label) for label in payload['labels']])
            return copy.deepcopy(current)
        result = module.update_existing('owner/repo', 46, base, receipt.body_sha, request, receipt=receipt)
        self.assertEqual(calls, ['GET', 'PATCH', 'GET'])
        self.assertEqual(current['body'].encode('utf-8'), preview.body.encode('utf-8'))
        self.assertEqual(result['body_sha256'], module.digest(preview.body))
        calls.clear()
        recovered = module.update_existing('owner/repo', 46, base, receipt.body_sha, request,
                                           receipt=receipt, recovery=True)
        self.assertEqual(calls, ['GET'])
        self.assertEqual(recovered, result)

    def test_historical_evidence_can_be_read_but_never_sent_in_a_patch(self):
        original, block, receipt = published_fixture()
        base = module.render(fixture())
        preview = module.preview_existing('owner/repo', 46, base, original, receipt)
        self.assertTrue(preview.body.endswith(block))
        calls = []
        current = dict(number=46, title=base.title, body=preview.body,
                       labels=[dict(name=name) for name in base.labels],
                       html_url='https://github.com/owner/repo/issues/46')

        def request(args, payload=None):
            calls.append(args[2])
            self.assertIsNone(payload)
            return current

        module.update_existing('owner/repo', 46, base, receipt.body_sha, request, receipt=receipt, recovery=True)
        self.assertEqual(calls, ['GET'])
        calls.clear()
        current['labels'] = [dict(name='needs-human')]
        current_proof = replace(receipt, body_sha=module.digest(preview.body))
        with self.assertRaises(ValueError):
            module.update_existing('owner/repo', 46, base, current_proof.body_sha, request, receipt=current_proof)
        self.assertEqual(calls, ['GET'])

    def test_preview_keeps_receipt_anchor_when_a_pulled_source_is_older(self):
        original, _, receipt = published_fixture()
        spec = fixture()
        spec['sources'].append(dict(spec['sources'][0], message_id=400,
                                    received_at='2026-10-15T21:00:00+07:00'))
        self.assertTrue(module.render(spec).body.startswith('<!-- tg:-123:400 -->\n'))
        base = module.render(spec, receipt=receipt)
        preview = module.preview_existing('owner/repo', 46, base, original, receipt)
        self.assertTrue(preview.body.startswith('<!-- tg:-123:442 -->\n'))
        receipt.verify_body(preview.body, current=False)

    def test_missing_or_edited_evidence_and_wrong_issue_never_patch(self):
        original, block, receipt = published_fixture()
        base = module.render(fixture())
        for body, proof, url in (
            (original, None, 'https://github.com/owner/repo/issues/46'),
            (original.replace('body line', 'manual line'), receipt, 'https://github.com/owner/repo/issues/46'),
            (original, receipt, 'https://github.com/another/repo/issues/46'),
            (original, replace(receipt, issue_number=45), 'https://github.com/owner/repo/issues/46'),
        ):
            with self.subTest(proof=proof is not None, url=url):
                calls = []
                def request(args, payload=None):
                    calls.append(args[2])
                    return dict(number=46, title='Old', body=body, html_url=url, labels=[])
                with self.assertRaises(ValueError):
                    module.update_existing('owner/repo', 46, base, module.digest(body), request, receipt=proof)
                self.assertEqual(calls, ['GET'])
        with self.assertRaises(ValueError):
            PublishedEvidence.from_record(dict(receipt.to_record(), evidence_block=block+'\n'))
        with self.assertRaises(EvidenceTooLarge):
            module.preview_existing('owner/repo', 46, replace(base, body=base.body+'x'*65536), original, receipt)


if __name__ == '__main__':
    unittest.main()
