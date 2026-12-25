"""Protect the exact T3 publication through preview, refresh and offline export."""

from contextlib import closing
from dataclasses import asdict, replace
import importlib.util
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from tg_triage import code_repro_store as jobs, evidence_format, followups, rules_creation_flow
from tg_triage.decision_rules import Decision, Field
from tg_triage.github_issues import GitHubConflict, GitHubIssues
from tg_triage.issue_format import Issue, sanitize
from tg_triage.pipeline import Pipeline
from tg_triage.published_evidence import (PublishedEvidenceError, compose_creation_body, digest,
                                         prove_snapshot, snapshot_fields)
from tg_triage.store import Store
from tests import test_evidence_format, test_rules_bootstrap
from tests.helpers import NOW, config, message
from tests.test_followup_enrichment import IssueAPI, projection


def _export_module():
    path = Path(__file__).resolve().parents[2] / 'scripts' / 'export-published-evidence.py'
    spec = importlib.util.spec_from_file_location('export_published_evidence', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CreationCompactionTests(TestCase):
    def evidence(self):
        fixture = test_evidence_format.EvidenceTests()
        fixture.setUp()
        result = fixture.validate(test_evidence_format.raw_result() | {
            "excerpts": [dict(target="be", path=test_evidence_format.PATH, **{"from": 1, "to": 2})],
        })
        full = fixture.render(result, read_excerpt=lambda *args: ["### Ảnh hưởng", "synthetic excerpt"])
        return result, fixture.pins, full, fixture.render(result)

    def test_full_primary_body_keeps_exact_compact_evidence_receipt(self):
        result, pins, full, _ = self.evidence()
        summary = evidence_format.render_creation_summary(asdict(result), run_id='fixture-1')
        source = message(42)
        marker = f"<!-- tg:{source.chat_id}:42 -->"
        base = marker + "\n" + "a" * (evidence_format.BODY_MAX_CHARS - len(marker) - len(summary) - 3)
        original = Issue("Fixture", base, [])
        intent = dict(run_id="fixture-1", evidence=full, evidence_sha=digest(full),
                      run_result=json.dumps(asdict(result)), run_pins=json.dumps({k: asdict(v) for k, v in pins.items()}))
        plan = dict(intent="bug", present={"object": asdict(Field("POS", (1,))),
                                         "observed": asdict(Field("kẹt giấy", (1,)))},
                    related=(), refs={}, rule="R9")
        with patch.object(rules_creation_flow, "format_issue", return_value=original) as formatter:
            _, _, issue, published = rules_creation_flow._issue_plan(
                intent, plan, [source], source_evidence_allowed=True, private_chat=True)
        formatter.assert_called_once()
        self.assertEqual(len(issue.body), evidence_format.BODY_MAX_CHARS)
        self.assertEqual(issue.body, base + "\n\n" + summary)
        self.assertEqual(published["evidence_block"], summary)
        self.assertEqual(published["evidence_sha"], digest(summary))
        self.assertEqual(rules_creation_flow._body_receipt(issue, source, published), {
            "sha": digest(issue.body), "marker": marker, "labels": [],
            "evidence_run_id": "fixture-1", "evidence_sha": digest(summary),
        })

    def test_resumed_run_respects_current_evidence_byte_cap(self):
        result, pins, full, _ = self.evidence()
        source = message(42)
        intent = dict(run_id='fixture-1', evidence=full, evidence_sha=digest(full),
                      run_result=json.dumps(asdict(result)), run_pins=json.dumps({k: asdict(v) for k, v in pins.items()}))
        plan = dict(intent='bug', present={'object': asdict(Field('POS', (1,))),
                                         'observed': asdict(Field('kẹt giấy', (1,)))}, related=(), refs={}, rule='R9')
        base = Issue('Fixture', f'<!-- tg:{source.chat_id}:42 -->\nBug fixture', [])
        with patch.object(rules_creation_flow, 'format_issue', return_value=base):
            _, _, issue, receipt = rules_creation_flow._issue_plan(intent, plan, [source], evidence_max_bytes=1)
        self.assertEqual(issue, base)
        self.assertEqual(receipt, {})

    def test_stored_facts_are_not_escaped_twice_in_the_ticket(self):
        # The assistant guard stores `sanitize(...)`; the plan keeps that text and format_issue sanitizes again.
        source = message(42)
        stored = {"object": Field(sanitize("POS > Thẻ quà tặng", inline=True), (1,)),
                  "observed": Field(sanitize("kẹt giấy & treo", inline=True), (1,))}
        self.assertEqual(stored["object"].value, "POS &gt; Thẻ quà tặng")
        plan = dict(intent="bug", present={name: asdict(field) for name, field in stored.items()},
                    related=(), refs={}, rule="R9")
        before = json.dumps(plan, sort_keys=True)
        classification, details, issue, _ = rules_creation_flow._issue_plan(
            dict(run_id="fixture-1"), plan, [source], preview=True, include_evidence=False)
        self.assertEqual(before, json.dumps(plan, sort_keys=True))  # the stored plan (and its SHA) is untouched
        self.assertEqual(issue.title, "[bug] POS > Thẻ quà tặng: kẹt giấy & treo")
        self.assertEqual(classification.summary, "POS > Thẻ quà tặng: kẹt giấy & treo")
        self.assertEqual(details["actual"], "kẹt giấy & treo")
        self.assertIn("POS &gt; Thẻ quà tặng: kẹt giấy &amp; treo", issue.body)
        self.assertNotIn("&amp;gt;", issue.body)
        self.assertNotIn("&amp;amp;", issue.body)

    def test_title_from_stored_facts_still_blocks_mention_and_reference(self):
        stored = {"object": Field(sanitize("@admin #123", inline=True), (1,)),
                  "observed": Field(sanitize("lỗi", inline=True), (1,))}
        plan = dict(intent="bug", present={name: asdict(field) for name, field in stored.items()},
                    related=(), refs={}, rule="R9")
        _, _, issue, _ = rules_creation_flow._issue_plan(
            dict(run_id="fixture-1"), plan, [message(42)], preview=True, include_evidence=False)
        self.assertEqual(issue.title, "[bug] @\u200badmin #\u200b123: lỗi")

    def test_create_single_hands_the_issue_renderer_plain_facts(self):
        from tg_triage import rules_effects, rules_ops
        from tg_triage.models import Decision as Outcome
        source = message(42)
        decision = Decision("READY", "bug", "I2", "R9", present={
            "object": Field(sanitize("POS > Thẻ quà tặng", inline=True), (1,)),
            "observed": Field(sanitize("kẹt giấy", inline=True), (1,))},
            questions=(), asked_fields=(), fingerprint="fixture")
        plans = []
        pipeline = Mock()
        pipeline.store.autonomy_case.return_value = ("case", "group", [source])
        pipeline._run.side_effect = lambda plan, case: plans.append(plan) or Outcome("pending_review", "rule")
        with patch.object(rules_ops, "_send_ops"):
            rules_effects._create_single(pipeline, source, "topic", decision)
        [plan] = plans
        self.assertEqual(plan.classification.summary, "POS > Thẻ quà tặng: kẹt giấy")
        self.assertEqual(plan.details["actual"], "kẹt giấy")
        self.assertEqual(decision.present["object"].value, "POS &gt; Thẻ quà tặng")  # stored decision untouched

    def test_minimal_base_can_also_use_compact_evidence(self):
        _, _, full, compact = self.evidence()
        marker = "<!-- tg:-1001234567890:42 -->"
        full_base = marker + "\n" + "a" * evidence_format.BODY_MAX_CHARS
        minimal = full_base[:evidence_format.BODY_MAX_CHARS - len(compact) - 2]
        body, receipt = compose_creation_body(full_base, full, "fixture-1", minimal_base=lambda: minimal)
        self.assertEqual(body, minimal + "\n\n" + compact)
        self.assertEqual(receipt["evidence_block"], compact)

    def test_unrecognized_layout_cannot_lose_a_section(self):
        _, _, full, compact = self.evidence()
        custom = full.replace("### Trích dẫn", "### Custom excerpt")
        base = "<!-- tg:-1001234567890:42 -->\n"
        base += "a" * (evidence_format.BODY_MAX_CHARS - len(base) - len(compact) - 2)
        with self.assertRaises(evidence_format.EvidenceTooLarge):
            compose_creation_body(base, custom, "fixture-1")
        for heading in ('## Operator note', '  ### Operator note', '<h2>Operator note</h2>'):
            altered = full.replace('### Còn thiếu / cần kiểm', heading + '\nDetails\n\n### Còn thiếu / cần kiểm')
            with self.subTest(heading=heading), self.assertRaises(evidence_format.EvidenceTooLarge):
                compose_creation_body(base, altered, "fixture-1")


class PublishedEvidenceTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = Store(self.root / 'fixture.sqlite', clock=lambda: NOW)
        self.addCleanup(self.store.close)
        base = config('live')
        self.config = replace(base, decision_rules_enabled=True, autonomous_enabled=True,
                              telegram=replace(base.telegram, ops_chat_id=-1009876543210),
                              code_repro=replace(base.code_repro, enabled=True))
        snapshot = test_rules_bootstrap.RulesBootstrapTests.snapshot(self)
        self.api = IssueAPI()
        self.github = GitHubIssues(self.config.gh_repo, 'fixture-token', opener=self.api)
        self.pipeline = Pipeline(self.config, self.store, Mock(), self.github, rules_snapshot=snapshot,
                                 notice_sender=Mock(return_value=501))
        self.source = message(42, text='POS kẹt giấy', sender_id=12)
        self.topic = f'{self.source.chat_id}:{self.source.message_id}'
        ready = Decision('READY', 'bug', 'I2', 'R9',
                         {'object': Field('POS', (1,)), 'observed': Field('kẹt giấy', (1,))},
                         (), (), snapshot.fingerprint)
        self.assertTrue(self.store.start_classifying(self.source))
        self.assertEqual(rules_creation_flow.park_ready_creation(self.pipeline, self.source, self.topic, ready,
                         caller='single', members=[self.source]).reason, 'rules_repro_parked')
        self.worker_evidence = 'Worker-only fixture excerpt\n\n' + evidence_format.evidence_marker('fixture-run')
        with self.store.transaction() as connection:
            job = jobs.claim_next_job(connection, worker_epoch='fixture', now=NOW)
            conclusion = dict(contract=evidence_format.CONTRACT, conclusion='matched', confidence='high',
                              platform='be', searched_scope='modules')
            terminal = jobs.TerminalRun('fixture-run', 'ok', result=conclusion, evidence=self.worker_evidence)
            self.assertTrue(jobs.finish_job(connection, job['job_id'], 'fixture', terminal, now=NOW))
        self.assertEqual(rules_creation_flow.resume_creation(self.pipeline).issue_number, 47)

    def managed(self):
        root = dict(self.store.connection.execute('SELECT * FROM followup_roots').fetchone())
        return root, json.loads(root['context_state'])['managed_snapshot']

    def test_publication_records_exact_posted_block_and_exports_offline(self):
        root, snapshot = self.managed()
        proof = prove_snapshot(self.store.connection, root, snapshot)
        self.assertNotEqual(proof.evidence_block, self.worker_evidence)
        self.assertNotIn('Worker-only', self.api.issue['body'])
        self.assertEqual(proof.body_sha, digest(self.api.issue['body']))
        proof.verify_body(self.api.issue['body'])
        body, issue = self.store.connection.execute('SELECT body_receipt,issue_receipt FROM rules_creation_intents').fetchone()
        self.assertEqual([json.loads(row)['evidence_sha'] for row in (body, issue)], [proof.evidence_sha] * 2)
        copy = self.root / 'review-copy.sqlite'
        with closing(sqlite3.connect(copy)) as destination:
            self.store.connection.backup(destination)
        original = copy.read_bytes()
        export = _export_module().export_published_evidence(copy, self.config.gh_repo, 47)
        self.assertEqual(export, {'published_evidence': proof.to_record()})
        self.assertEqual(copy.read_bytes(), original)
        with self.assertRaises(PublishedEvidenceError):
            _export_module().export_published_evidence(copy, 'other/repo', 47)

    def test_materialized_refresh_retains_receipt_and_exact_suffix(self):
        root, snapshot = self.managed()
        proof = prove_snapshot(self.store.connection, root, snapshot)
        reply = message(43, text='Lỗi vẫn còn trên web app', sender_id=12, reply_to_id=42)
        self.store.enqueue(reply)
        self.store.enqueue_followup(reply, root)
        job, = self.store.pending_followups()
        root, originals, reply, _ = self.store.followup_context(job)
        analysis = projection(key_message_ids=[42, 43])
        payload = dict(number=47, analysis=analysis, reply_id=43, expected_sha=snapshot['body_sha'],
                       expected_title=snapshot['title'], expected_labels=snapshot['owned_labels'], materialized=False)
        self.store.save_followup_plan(job, {'action':'update'}, [('refresh', payload)])
        op, = self.store.followup_operations(job)
        payload = followups._materialize_update(self.pipeline, job, root, originals, reply, op, payload)
        op, = self.store.followup_operations(job)
        trimmed = dict(payload, body=payload['body'].replace(proof.evidence_block, ''))
        trimmed['new_snapshot'] = dict(trimmed['new_snapshot'], body_sha=digest(trimmed['body']))
        with self.assertRaises(PublishedEvidenceError):
            self.store.managed_refresh_evidence(job, trimmed, self.config.gh_repo, check_candidate=True)
        _, _, ready = self.store.managed_refresh_evidence(job, payload, self.config.gh_repo, check_candidate=True)
        self.assertEqual(ready, proof)
        self.assertTrue(self.store.reserve_followup_operation(job, op['ordinal'], limit=10))
        result = self.github.refresh_issue(47, proof.body_sha, snapshot['title'], proof.source_marker,
                     Issue(payload['title'], payload['body'], tuple(payload['labels'])),
                     expected_labels=payload['expected_labels'], expected_evidence=ready)
        self.store.finish_followup_operation(job, op, result)
        updated = prove_snapshot(self.store.connection, *self.managed())
        self.assertEqual(updated, replace(proof, body_sha=digest(self.api.issue['body'])))
        self.assertEqual(updated.evidence_block.encode('utf-8'), proof.evidence_block.encode('utf-8'))
        self.assertEqual(self.api.patches, 1)

    def test_historical_evidence_verifies_but_cannot_be_refreshed(self):
        root, snapshot = self.managed()
        original = prove_snapshot(self.store.connection, root, snapshot)
        rich = original.evidence_block.replace('> Kết luận', '```\nfixture source\n```\n\n> Kết luận')
        body = self.api.issue['body'].replace(original.evidence_block, rich)
        proof = replace(original, evidence_block=rich, evidence_sha=digest(rich), body_sha=digest(body))
        proof.verify_body(body)
        self.api.issue['body'] = body
        title, labels = self.api.issue['title'], tuple(self.api.issue['labels'])
        with self.assertRaises(GitHubConflict):
            self.github.refresh_issue(47, proof.body_sha, title, proof.source_marker,
                                      Issue(title + ' updated', body, labels), expected_labels=labels,
                                      expected_evidence=proof)
        self.assertEqual(self.api.patches, 0)

        receipt_fields = snapshot_fields(body, proof.evidence_run_id, rich)
        snapshot.update(receipt_fields, body_sha=proof.body_sha)
        state = json.loads(root['context_state'])
        state['managed_snapshot'] = snapshot
        with self.store.transaction() as connection:
            connection.execute('UPDATE followup_roots SET context_state=?', (json.dumps(state),))
            for key in ('body_receipt', 'issue_receipt'):
                value = json.loads(connection.execute(f'SELECT {key} FROM rules_creation_intents').fetchone()[0])
                value['evidence_sha'] = proof.evidence_sha
                if key == 'body_receipt':
                    value['sha'] = proof.body_sha
                connection.execute(f'UPDATE rules_creation_intents SET {key}=?', (json.dumps(value),))
        job = {'root_key': root['root_key']}
        payload = dict(expected_sha=proof.body_sha, expected_title=title, number=47,
                       expected_labels=snapshot['owned_labels'])
        with self.assertRaises(PublishedEvidenceError):
            self.store.managed_refresh_evidence(job, payload, self.config.gh_repo)
        _, _, verified = self.store.managed_refresh_evidence(job, payload, self.config.gh_repo, for_write=False)
        self.assertEqual(verified, proof)

    def test_marked_old_body_without_receipt_or_with_manual_edit_cannot_patch(self):
        root, snapshot = self.managed()
        proof = prove_snapshot(self.store.connection, root, snapshot)
        body = self.api.issue['body']
        title = self.api.issue['title']
        issue = Issue(title, body, tuple(self.api.issue['labels']))
        for new_body, expected in ((body, None), (body.replace(proof.evidence_block, ''), proof)):
            with self.subTest(receipt=expected is not None):
                with self.assertRaises(GitHubConflict):
                    self.github.refresh_issue(47, digest(body), title, proof.source_marker,
                        replace(issue, body=new_body), expected_labels=issue.labels, expected_evidence=expected)
                self.assertEqual(self.api.patches, 0)
        self.api.issue['body'] = body.replace(proof.evidence_block, 'Edited\n' + proof.evidence_block)
        with self.assertRaises(GitHubConflict):
            self.github.refresh_issue(47, digest(self.api.issue['body']), title, proof.source_marker, issue,
                                      expected_labels=issue.labels, expected_evidence=proof)
        self.assertEqual(self.api.patches, 0)
        fake = dict(snapshot, evidence_block='Manual\n' + proof.evidence_block,
                    evidence_sha=digest('Manual\n' + proof.evidence_block))
        with self.assertRaises(PublishedEvidenceError):
            prove_snapshot(self.store.connection, root, fake)
