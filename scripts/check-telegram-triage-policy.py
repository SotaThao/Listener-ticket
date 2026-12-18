"""Read-only documentation trace checker; a match is not proof of business semantics."""
import ast
import hashlib
import json
from pathlib import Path
import re
import sys

POLICY = 'Docs/01-product/telegram-triage-noissue_business_261015_v1.0.0.md'
MARKER = 'telegram-triage-trace'
RULE_IDS = tuple(f'TG-{n:02}' for n in range(1, 35))
DECIDE_VERIFICATION = (
    'listener/assistant/assistant-core.json',
    'listener/tests/test_admin_decide.py',
    'listener/tests/test_assistant_contract.py',
    'listener/tests/test_assistant_decide_turn.py',
    'listener/tests/test_assistant_pack_format.py',
    'listener/tests/test_assistant_pack_runtime.py',
    'listener/tests/test_assistant_tools.py',
    'listener/tests/test_classification_log_decide.py',
    'listener/tests/test_eval_assistant_p8.py',
    'listener/tests/test_rules_intake_decide.py',
    'listener/tests/test_router_usage.py',
    'scripts/eval-assistant-p8.py',
    'scripts/build-assistant-pack.py',
    'scripts/probe-prompt-cache.py',
    'scripts/replay-assistant-decide.py',
    'scripts/pr2-assistant-acceptance.py',
    'scripts/router_usage.py',
)
QA_PINS = 'listener/src/tg_triage/gd2_assets.sha256'
CODE_REPRO_VERIFICATION = (
    QA_PINS,
    'listener/assistant/gd2-qa.md',
    'deploy/codegraph-sync/check_projection.py',
    'deploy/codegraph-sync/tg-triage-code-sync.service.d/90-codegraph.conf',
    'deploy/codegraph-sync/tg-triage-codegraph-index.service.d/90-codegraph.conf',
    'deploy/stage_codegraph.py',
    'deploy/test_stage_codegraph.py',
    'listener/tests/test_admin_service.py',
    'listener/tests/test_admin_static.py',
    'listener/tests/test_classification_log.py',
    'listener/assistant/nexora-modules.json',
    'listener/pyproject.toml',
    'listener/tests/fixtures/github_projects_schema.json',
    'listener/tests/test_code_catalog.py',
    'listener/tests/test_code_redact.py',
    'listener/tests/test_code_repro_board.py',
    'listener/tests/test_code_repro_comments.py',
    'listener/tests/test_code_repro_knowledge.py',
    'listener/tests/test_code_repro_mcp_e2e.py',
    'listener/tests/test_code_repro_retrieval.py',
    'listener/tests/test_code_repro_store.py',
    'listener/tests/test_code_repro_trace.py',
    'listener/tests/test_code_repro_turn.py',
    'listener/tests/test_code_repro_worker.py',
    'listener/tests/test_code_sync.py',
    'listener/tests/test_code_sync_linux.py',
    'listener/tests/test_code_tools.py',
    'listener/tests/test_code_tools_git.py',
    'listener/tests/test_codegraph_indexer.py',
    'listener/tests/test_config_cli.py',
    'listener/tests/test_evidence_format.py',
    'listener/tests/test_followup_enrichment.py',
    'listener/tests/test_github_issues.py',
    'listener/tests/test_github_projects.py',
    'listener/tests/test_issue_format.py',
    'listener/tests/test_legacy_preflight.py',
    'listener/tests/test_published_evidence.py',
    'listener/tests/test_repro_app_server.py',
    'listener/tests/test_repro_rpc.py',
    'listener/tests/test_rules_creation_store.py',
    'listener/tests/test_rules_extensions.py',
    'listener/tests/test_rules_pending_store.py',
    'listener/tests/test_ticket_templates.py',
    'scripts/export-published-evidence.py',
    'scripts/nexora-modules/compare_codegraph.py',
    'scripts/reformat-telegram-issue.py',
    'scripts/repro-report.py',
    'scripts/test_reformat_telegram_issue.py',
    'scripts/test_repro_report.py',
    'systemd/tg-triage-code-sync.service',
    'systemd/tg-triage-code-sync.timer',
    'systemd/tg-triage-codegraph-index.service',
)

class PolicyError(ValueError):
    pass

def local_path(root, value):
    if not isinstance(value, str) or not value or '\\' in value or re.match(r'^[A-Za-z]:', value):
        raise PolicyError('invalid local path')
    target = (root / value).resolve()
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        raise PolicyError('missing or escaping local path: ' + value)
    return target

def symbols(path):
    tree = ast.parse(path.read_text(encoding='utf-8-sig'), filename=str(path))
    found = set()
    def walk(nodes, prefix=''):
        for node in nodes:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + node.name
                found.add(name)
                walk(node.body, name + '.')
    walk(tree.body)
    return found

def normalized_hash(path):
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()

def runtime_fingerprint(inventory):
    lines = ''.join(f'{path} {inventory[path]}\n' for path in sorted(inventory))
    return hashlib.sha256(lines.encode('utf-8')).hexdigest()

def inventory_paths(root):
    paths = set(DECIDE_VERIFICATION + CODE_REPRO_VERIFICATION)
    for folder, pattern in (
        ('listener/src/tg_triage', '*.py'),
        ('listener/src/tg_triage/admin_static', '**/*'),
        ('listener/prompts', '*.md'),
        ('listener/templates', '**/*.md'),
    ):
        paths.update(p.relative_to(root).as_posix() for p in (root / folder).glob(pattern) if p.is_file())
    return sorted(paths)

def gd2_instructions(root, text):
    """Build the two trusted prompt assets without passing the full Business DOCS to a model."""
    start, end = '<!-- gd2-business -->', '<!-- /gd2-business -->'
    if text.count(start) != 1 or text.count(end) != 1 or not text.index(start) < text.index(end):
        raise PolicyError('expected a single TG-34 business excerpt')
    excerpt = text.split(start)[1].split(end)[0].strip().encode('utf-8')
    role = 'listener/assistant/gd2-qa.md'
    files = {'receipts/TG-34.md': excerpt, role: local_path(root, role).read_text(encoding='utf-8').encode()}
    try:
        rows = local_path(root, QA_PINS).read_text(encoding="utf-8").splitlines()
        pins = {name: sha for sha, name in (row.split("  ") for row in rows)}
        if (len(rows) != len(pins) or pins.keys() != {*files, 'receipts/SKILLS.sha256'}
                or not all(re.fullmatch(r'[a-f0-9]{64}', sha) for sha in pins.values())):
            raise PolicyError('invalid GĐ2 asset pins')
        for name, data in files.items():
            if not data or pins[name] != hashlib.sha256(data).hexdigest():
                raise PolicyError('GĐ2 instruction digest mismatch for ' + name)
    except ValueError as error:
        raise PolicyError('invalid GĐ2 instructions') from error
    return files


def check(root, policy=POLICY):
    root = Path(root).resolve()
    doc = local_path(root, policy)
    text = doc.read_text(encoding='utf-8')
    blocks = re.findall(r'```json ' + MARKER + r'\n(.*?)\n```', text, re.S)
    if len(blocks) != 1:
        raise PolicyError('expected one embedded trace block')
    try:
        trace = json.loads(blocks[0])
    except ValueError as exc:
        raise PolicyError('invalid trace JSON') from exc
    if trace.get('schema') != 'telegram-triage-policy/v1' or trace.get('owner') != 'AlexChu':
        raise PolicyError('invalid schema or owner')
    headings = tuple(re.findall(r'^### (TG-\d{2})\b', text, re.M))
    rules = trace.get('rules', [])
    ids = tuple(rule.get('id') for rule in rules)
    if headings != RULE_IDS:
        raise PolicyError('expected contiguous rule headings TG-01..TG-34 in order')
    if ids != RULE_IDS:
        raise PolicyError('expected contiguous trace rules TG-01..TG-34 in order')
    gd2_instructions(root, text)
    cache = {}
    for rule in rules:
        for kind in ('code', 'tests'):
            refs = rule.get(kind, [])
            if not refs:
                raise PolicyError('missing ' + kind + ' trace: ' + rule['id'])
            for ref in refs:
                path = local_path(root, ref['path'])
                if kind == 'tests' and (not ref['path'].startswith('listener/tests/test_') or not ref['symbol'].split('.')[-1].startswith('test_')):
                    raise PolicyError('test reference must target a real test method')
                if path.suffix != '.py':
                    raise PolicyError('symbol target must be Python')
                if path not in cache:
                    cache[path] = symbols(path)
                if ref['symbol'] not in cache[path]:
                    raise PolicyError('missing symbol: ' + ref['symbol'])
        for prompt in rule.get('prompts', []):
            local_path(root, prompt)
    inventory = trace.get('runtime_inventory', {})
    if set(inventory) != set(inventory_paths(root)):
        raise PolicyError('REVIEW_REQUIRED runtime inventory changed')
    for path, digest in inventory.items():
        if normalized_hash(local_path(root, path)) != digest:
            raise PolicyError('REVIEW_REQUIRED runtime hash mismatch: ' + path)
    if trace.get('runtime_fingerprint') != runtime_fingerprint(inventory):
        raise PolicyError('REVIEW_REQUIRED runtime fingerprint mismatch')
    for path in trace.get('legacy_documents', []):
        old = local_path(root, path).read_text(encoding='utf-8')
        if '<!-- telegram-triage-historical -->' not in old or Path(policy).name not in old:
            raise PolicyError('legacy triage status/link missing: ' + path)
    linked_docs = [doc] + [local_path(root, p) for p in trace.get('related_documents', [])]
    for linked in linked_docs:
        for value in re.findall(r'\]\(([^)]+)\)', linked.read_text(encoding='utf-8')):
            if re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', value) or value.startswith('#'):
                continue
            value = value.split('#', 1)[0]
            if not value:
                continue
            local_path(root, (linked.parent/value).relative_to(root).as_posix())
    return {'status': 'PASS', 'rules': len(rules), 'runtime_files': len(inventory),
            'meaning': 'Trace, local links and reviewed bytes match; human semantic review remains required.'}

if __name__ == '__main__':
    try:
        print(json.dumps(check(Path(__file__).resolve().parents[1]), ensure_ascii=False))
    except (PolicyError, KeyError, TypeError, SyntaxError, ValueError) as exc:
        print('FAIL: ' + str(exc), file=sys.stderr)
        sys.exit(1)
