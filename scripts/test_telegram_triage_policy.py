"""Negative tests for documentation drift checks, independent of live services."""
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('policy_checker', Path(__file__).with_name('check-telegram-triage-policy.py'))
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)

class TraceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        source = Path(__file__).resolve().parents[1]
        for folder in ('listener/src/tg_triage', 'listener/prompts', 'listener/tests', 'listener/templates'):
            shutil.copytree(source/folder, self.root/folder, ignore=shutil.ignore_patterns('__pycache__'))
        for path in checker.DECIDE_VERIFICATION + checker.CODE_REPRO_VERIFICATION:
            target = self.root/path
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source/path, target)
        self.policy = self.root/checker.POLICY
        self.policy.parent.mkdir(parents=True)
        self.trace = {'schema': 'telegram-triage-policy/v1', 'owner': 'AlexChu', 'rules': [],
                      'runtime_inventory': {}, 'legacy_documents': [], 'related_documents': []}
        for n in range(1,36):
            self.trace['rules'].append({'id': f'TG-{n:02}',
                'code': [{'path':'listener/src/tg_triage/rules.py', 'symbol':'evaluate'}],
                'tests': [{'path':'listener/tests/test_rules.py', 'symbol':'RulesTests.test_all_commands_are_confident_and_keep_payload'}]})
        for path in checker.inventory_paths(self.root):
            self.trace['runtime_inventory'][path] = checker.normalized_hash(self.root/path)
        self.trace['runtime_fingerprint'] = checker.runtime_fingerprint(self.trace['runtime_inventory'])
        self.headings = [f'### TG-{n:02} Rule' for n in range(1,36)]
        doc = (source/checker.POLICY).read_text(encoding='utf-8')
        start, end = '<!-- gd2-business -->', '<!-- /gd2-business -->'
        self.headings[-1] += '\n' + doc[doc.index(start):doc.index(end)+len(end)]
        self.extra = ''
    def write(self):
        self.policy.write_text('\n'.join(self.headings)+'\n```json telegram-triage-trace\n'+json.dumps(self.trace)+'\n```\n'+self.extra,encoding='utf-8')
    def assert_rejected(self, expected):
        self.write()
        with self.assertRaisesRegex(checker.PolicyError, expected):
            checker.check(self.root)
    def test_valid_and_git_lf_normalization(self):
        p=self.root/'listener/src/tg_triage/rules.py'
        p.write_bytes(p.read_bytes().replace(b'\r\n',b'\n').replace(b'\n',b'\r\n'))
        self.write()
        self.assertEqual(checker.check(self.root)['rules'],35)
    def test_runtime_fingerprint_uses_sorted_paths_normalized_hashes_and_final_newline(self):
        lines = 'listener/a.py ' + '0' * 64 + '\nlistener/z.py ' + 'f' * 64 + '\n'
        self.assertEqual(checker.runtime_fingerprint({'listener/z.py': 'f' * 64, 'listener/a.py': '0' * 64}),
                         hashlib.sha256(lines.encode('utf-8')).hexdigest())
    def test_runtime_fingerprint_drift(self):
        self.trace['runtime_fingerprint'] = '0' * 64
        self.assert_rejected('REVIEW_REQUIRED runtime fingerprint')
    def test_duplicate_heading(self):
        self.headings.append(self.headings[0]); self.assert_rejected('headings')
    def test_missing_tg35_heading(self):
        self.headings.pop(); self.assert_rejected('headings TG-01..TG-35')
    def test_out_of_order_trace_rules(self):
        self.trace['rules'][-1], self.trace['rules'][-2] = self.trace['rules'][-2], self.trace['rules'][-1]
        self.assert_rejected('trace rules TG-01..TG-35')
    def test_missing_rule(self):
        self.trace['rules'].pop(); self.assert_rejected('trace rules')
    def test_duplicate_rule(self):
        self.trace['rules'].append(self.trace['rules'][0]); self.assert_rejected('trace rules')
    def test_missing_symbol(self):
        self.trace['rules'][0]['code'][0]['symbol']='invented'; self.assert_rejected('missing symbol')
    def test_path_escape(self):
        self.trace['rules'][0]['code'][0]['path']='../../outside.py'; self.assert_rejected('escaping')
    def test_windows_absolute_path(self):
        self.trace['rules'][0]['code'][0]['path']='C:/secret.py'; self.assert_rejected('invalid local path')
    def test_hash_drift(self):
        p=self.root/'listener/src/tg_triage/rules.py';p.write_text(p.read_text()+'\n# drift\n')
        self.assert_rejected('REVIEW_REQUIRED runtime hash')
    def test_inventory_drift(self):
        (self.root/'listener/prompts/unreviewed.md').write_text('new')
        self.assert_rejected('REVIEW_REQUIRED runtime inventory')
    def test_decide_verification_drift(self):
        for path in ('scripts/probe-prompt-cache.py', 'listener/tests/test_rules_intake_decide.py',
                     'listener/assistant/assistant-core.json'):
            with self.subTest(path=path):
                file = self.root/path
                original = file.read_bytes()
                file.write_bytes(original + b'\n# drift\n')
                self.assert_rejected('REVIEW_REQUIRED runtime hash')
                file.write_bytes(original)
    def test_template_drift(self):
        p=self.root/'listener/templates/github-ticket/bug.md'
        p.write_text(p.read_text(encoding='utf-8')+'\n',encoding='utf-8')
        self.assert_rejected('REVIEW_REQUIRED runtime hash')
    def test_code_repro_packaged_and_verification_inputs_are_required(self):
        for path in ('listener/assistant/nexora-modules.json', 'listener/pyproject.toml',
                     'listener/prompts/code-repro.md', 'listener/tests/test_published_evidence.py',
                     'scripts/reformat-telegram-issue.py'):
            with self.subTest(path=path):
                p = self.root/path
                original = p.read_bytes()
                p.write_bytes(original + b'\n# drift\n')
                self.assert_rejected('REVIEW_REQUIRED runtime hash')
                p.write_bytes(original)
    def test_broken_link(self):
        self.extra='[broken](missing.md)'; self.assert_rejected('missing or escaping')
    def test_legacy_requires_status_and_source(self):
        self.trace['legacy_documents']=['old.md']; (self.root/'old.md').write_text('old')
        self.assert_rejected('legacy triage status/link')
    def test_missing_code_trace(self):
        self.trace['rules'][0]['code']=[]; self.assert_rejected('missing code trace')
    def test_missing_tests_trace(self):
        self.trace['rules'][0]['tests']=[]; self.assert_rejected('missing tests trace')
    def test_production_function_is_not_a_test(self):
        self.trace['rules'][0]['tests']=[{'path':'listener/src/tg_triage/rules.py','symbol':'command_type'}]
        self.assert_rejected('real test method')
    def test_removed_inventory_entry(self):
        self.trace['runtime_inventory'].pop(next(iter(self.trace['runtime_inventory'])))
        self.assert_rejected('REVIEW_REQUIRED runtime inventory')
    def test_broken_related_document_link(self):
        self.trace['related_documents']=['related.md']
        (self.root/'related.md').write_text('[bad](missing.md)')
        self.assert_rejected('missing or escaping')
    def test_duplicate_trace_block(self):
        self.extra='```json telegram-triage-trace\n{}\n```'; self.assert_rejected('one embedded')

if __name__=='__main__':
    unittest.main()
