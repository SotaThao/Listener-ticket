"""Microbig-only review and private patches. The only GitHub write is an Owner-requested issue closure."""
import base64
from datetime import datetime
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time
import urllib.request

from tg_triage import manual_tickets, microbig_models
from tg_triage.manual_tickets import ACTOR, GEN, GROUP, REPO, RID

ROOT = Path('/var/lib/agentfleet/tg')
SOURCE = ROOT / 'projects' / GEN / 'triage.sqlite3'
STATE = Path('/var/lib/microbig-review')
DELIVERY = Path('/var/lib/microbig-delivery')
FOLDERS = Path('/data/agentfleet/gd2/projects') / str(RID) / GEN
# The only file an approved fix may add without being named in the proposal.
# What an approved plan may change. Scripts that hold the deployment token or change accounts and published data stay out.
EDITABLE = re.compile(r'(?:src|worker|content|public/styles|tests-unit|migrations)/[a-zA-Z0-9_./()\[\]-]+\.(?:tsx?|jsx?|css|html|json|sql)'
                      r'|(?:scripts|tests)/[a-zA-Z0-9_./-]+\.(?:mjs|ts)|package\.json|next\.config\.mjs')
GUARDED = re.compile(r'scripts/(?:prototype/published|content-[^/]+|staff-bootstrap|lib/db)\.mjs')
NEW_TEST = re.compile(r'tests-unit/[A-Za-z0-9_.-]{1,80}\.test\.mjs')
# Invisible characters can make a diff read differently from what it does.
INVISIBLE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]')
WEB = 'https://github.com/' + REPO
API = 'https://api.github.com/repos/' + REPO
HASH = re.compile('[0-9a-f]{40}')
TYPES = {'task', 'bug', 'feedback', 'feature', 'question'}
CLOSED_SYNC_SECONDS = 300
CLOSED_SYNC_LIMIT = 20
CLOSABLE_STATES = frozenset((
    'new', 'waiting-gd2', 'retry', 'waiting-model', 'model-blocked',
    'awaiting-approval', 'gd2-unclear', 'needs-human', 'stale', 'execution-failed',
))
CLOSURE_REASONS = frozenset(('completed', 'not_planned', 'duplicate'))
SQL = """
SELECT f.issue_number, f.source_message_id, m.type
FROM followup_roots f
JOIN messages m ON m.chat_id=f.chat_id AND m.message_id=f.source_message_id
 AND m.issue_number=f.issue_number AND m.case_key=f.case_key AND m.group_key=f.group_key
JOIN cases c ON c.chat_id=f.chat_id AND c.case_key=f.case_key
JOIN groups g ON g.chat_id=f.chat_id AND g.case_key=f.case_key AND g.group_key=f.group_key
 AND g.issue_number=f.issue_number
WHERE f.chat_id=? AND f.issue_number>? AND f.source_message_id>0
 AND g.status='done' AND c.status='done'
 AND m.decision='issue' AND g.decision='issue'
 AND m.github_called_at IS NOT NULL AND g.github_called_at IS NOT NULL
 AND m.issue_url=(?||'/issues/'||f.issue_number) AND m.issue_url=g.issue_url
 AND EXISTS (SELECT 1 FROM groups first_group WHERE first_group.case_key=c.case_key
     AND first_group.chat_id=c.chat_id AND first_group.issue_number=c.issue_number
     AND first_group.issue_url=c.issue_url AND first_group.status='done')
 AND NOT EXISTS (SELECT 1 FROM followup_roots z WHERE z.issue_number=f.issue_number AND z.root_key!=f.root_key)
ORDER BY f.issue_number
"""

def need(condition):
    if not condition:
        raise ValueError('invalid or incomplete proof')

def route(records):
    item, = [p for p in records['projects'] if p['id'] == RID]
    need(item['mode'] == 'live' and item['repo'] == REPO and item['groups'] == [GROUP]
         and item['generation'] == GEN and item['token'])
    return item['token']

def token():
    # A replaced file remains mounted for this oneshot, but no longer has a directory entry.
    with (ROOT / 'project-routes.json').open('rb') as stream:
        data = json.load(stream)
        stat = os.fstat(stream.fileno())
        need(stat.st_nlink == 1 and stat.st_uid == os.getuid() and not stat.st_mode & 0o077)
        return route(data)

def primary(issue):
    if issue['body'].startswith('<!-- admin:'):
        return issue['title'], manual_tickets.primary(issue['body'])
    from tg_triage.gd2_section import split_section
    return issue['title'], split_section(issue['body'])[0].replace('\r\n','\n').rstrip()

def candidates(floor):
    uri = SOURCE.as_uri() + '?mode=ro'
    db = sqlite3.connect(uri, uri=True, timeout=.4)
    try:
        db.execute('PRAGMA query_only=ON')
        telegram = db.execute(SQL, (GROUP, floor, WEB)).fetchall()
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admin_tickets'").fetchone():
            blocked = {n for (n,) in db.execute("SELECT number FROM admin_tickets WHERE number>?", (floor,)) if n is not None}
            telegram = [row for row in telegram if row[0] not in blocked]
        manual = [(r['number'], r['request_id'], r) for r in manual_tickets.rows(db, confirmed_only=False)
                  if r['number'] > floor and r['generation'] == GEN and r['project_id'] == str(RID)]
        # Neither source may authorize an issue number that collides between Telegram and Admin.
        return sorted(telegram + manual, key=lambda r: r[0])
    finally:
        db.close()

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None

def get(path):
    return request(path)

def close_issue(number):
    return request('/issues/' + str(number), close=True)

def request(path, *, close=False):
    data = json.dumps(dict(state='closed', state_reason='not_planned')).encode() if close else None
    req = urllib.request.Request(API + path, data=data, headers={'Authorization': 'Bearer ' + token(),
        'Accept': 'application/vnd.github+json', 'User-Agent': 'microbig-review',
        'Content-Type': 'application/json'}, method='PATCH' if close else 'GET')
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    with op.open(req, timeout=12) as stream:
        data = stream.read(4_000_001)
        need(len(data) <= 4_000_000)
        return json.loads(data)

def identity():
    repo = get('')
    need(repo['id'] == RID and repo['full_name'] == REPO and not repo['archived'])

def check_issue(root, issue, *, closing=False):
    number, message, kind = root
    if isinstance(kind, dict):
        need(kind['number'] == number and kind['request_id'] == message
             and manual_tickets.check_issue(kind, issue, allow_closed=True))
        return issue['state']
    labels = {v['name'] for v in issue['labels']}
    need(kind in TYPES and type(issue['number']) is int and issue['number'] == number
         and type(issue['id']) is int and issue['id'] > 0
         and issue['html_url'] == WEB + '/issues/' + str(number)
         and issue['repository_url'] == API and 'pull_request' not in issue
         and issue['user']['id'] == ACTOR)
    if issue['state'] == 'closed':
        return 'closed'
    if 'needs-human' in labels and not closing:
        return 'needs-human'
    body = issue.get('body') or ''
    need(issue['state'] == 'open' and {'source:telegram', kind} <= labels
         and type(body) is str and body.splitlines()[:1] == [f'<!-- tg:{GROUP}:{message} -->'])
    return 'open'

def atomic(path, data):
    tmp = path.with_suffix('.tmp')
    with tmp.open('wb') as f:
        if os.name == 'posix':
            os.fchmod(f.fileno(), 0o600)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    if os.name == 'posix':
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

def save(path, doc):
    atomic(path, (json.dumps(doc, ensure_ascii=False, indent=2) + '\n').encode())

def load(path):
    return json.loads(path.read_bytes())

def init():
    marker = STATE / 'start.json'
    if marker.exists():
        print('Already initialized', load(marker)['floor'])
        return
    need(not any(STATE.glob('issue-*.json')))
    identity()
    old = candidates(0)
    newest = get('/issues?state=all&sort=created&direction=desc&per_page=100')
    need(newest and all(x['repository_url'] == API for x in newest))
    floor = max([x[0] for x in old] + [x['number'] for x in newest])
    save(marker, dict(repo=RID, generation=GEN, group=GROUP, floor=floor, installed=int(time.time())))
    print('Baseline', floor, 'existing roots', len(old))

def clean(text):
    from tg_triage.code_redact import redact_text
    return redact_text(re.sub(r'[\x00-\x09\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]', '', text))


def parse_iso(value):
    if type(value) is not str or not value:
        return 0
    try:
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return 0
    if dt.tzinfo is None:
        return 0
    ts = int(dt.timestamp())
    return ts if 0 < ts <= 9999999999 else 0


def closure_prs(number):
    events = get(f'/issues/{number}/timeline?per_page=100')
    need(isinstance(events, list))
    found = {}
    for ev in events:
        if not isinstance(ev, dict) or ev.get('event') != 'cross-referenced':
            continue
        source = ev.get('source')
        issue = source.get('issue') if isinstance(source, dict) else None
        if not isinstance(issue, dict):
            continue
        user = issue.get('user')
        repo = issue.get('repository')
        pr = issue.get('pull_request')
        pr_num = issue.get('number')
        if (not isinstance(user, dict) or type(user.get('id')) is not int or user['id'] != ACTOR
                or not isinstance(repo, dict) or type(repo.get('id')) is not int or repo['id'] != RID
                or not isinstance(pr, dict) or type(pr_num) is not int or pr_num <= 0):
            continue
        merged_at = parse_iso(pr.get('merged_at'))
        if not merged_at:
            continue
        title = clean(issue['title'][:240]) if type(issue.get('title')) is str else ''
        found[pr_num] = dict(number=pr_num, title=title, merged_at=merged_at)
    return sorted(found.values(), key=lambda p: (p['merged_at'], p['number']))[:5]


def build_closure(issue):
    reason = issue.get('state_reason')
    reason = reason if type(reason) is str and reason in CLOSURE_REASONS else ''
    return dict(at=parse_iso(issue.get('closed_at')), reason=reason, prs=closure_prs(issue['number']))


def record_closed(root, doc, dest, issue):
    n = root[0]
    need(check_issue(root, issue) == 'closed')
    need(issue['id'] == doc.get('issue_id', issue['id']))
    closure = build_closure(issue)
    if cancelling(n) or (dest.exists() and decision_for(dest, n)):
        return None
    now = int(time.time())
    doc.update(
        state='closed',
        issue_id=issue['id'],
        title=doc.get('title') or clean(issue['title'][:240]),
        closure=closure,
        updated_at=max(doc.get('updated_at', 0), closure['at'], now),
    )
    save(dest, doc)
    return 'closed'


def valid_root(root, floor):
    n, message, source = root
    if type(n) is not int or n <= floor:
        return False
    if isinstance(source, dict):
        return (source['number'] == n and source['request_id'] == message and source['status'] in ('confirm', 'mine')
                and source['generation'] == GEN and source['project_id'] == str(RID))
    return type(message) is int and message > 0


def sync_closed(rows, floor):
    """The followed tickets that are not among GitHub's open issues, newest first. Each is still read before it is closed here.

    Nothing is remembered but the time: a ticket missed in one pass, for any reason, is found again in the next.
    """
    wanted = []
    for root in rows:
        n = root[0]
        if not valid_root(root, floor) or cancelling(n):
            continue
        dest = STATE / f'issue-{n}.json'
        try:
            doc = load(dest) if dest.exists() else dict(state='new')
        except (OSError, ValueError, TypeError):
            continue
        state = doc.get('state') if isinstance(doc, dict) else None
        if state in CLOSABLE_STATES or state == 'closed' and 'closure' not in doc:
            wanted.append(n)
    if not wanted:
        return set()
    now = int(time.time())
    sync_path = STATE / 'closed-sync.json'
    try:
        checked_at = load(sync_path)['checked_at'] if sync_path.exists() else 0
        if type(checked_at) is int and 0 <= now - checked_at < CLOSED_SYNC_SECONDS:
            return set()
    except (OSError, ValueError, KeyError, TypeError):
        pass
    # Written first: a GitHub that does not answer is not asked every minute either.
    save(sync_path, dict(checked_at=now))
    try:
        identity()
        items = get('/issues?state=open&per_page=100')
        need(isinstance(items, list))
        opened = {item['number'] for item in items}
    except (OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError) as exc:
        print('closed sync unavailable', type(exc).__name__)
        return set()
    return set(sorted((n for n in wanted if n not in opened), reverse=True)[:CLOSED_SYNC_LIMIT])


def source_index(head=None):
    """The files the Agent may read at main, or at the commit a reviewed patch was made for."""
    from tg_triage.code_redact import is_denied
    head = head or get('/commits/main')['sha']
    need(HASH.fullmatch(head))
    tree = get('/git/trees/' + head + '?recursive=1')
    need(not tree['truncated'])
    files = {f['path']: f['sha'] for f in tree['tree']
             if f['type'] == 'blob' and f['mode'] in ('100644', '100755') and 0 < f['size'] <= 120000
             and HASH.fullmatch(f['sha']) and not is_denied(f['path'])
             and EDITABLE.fullmatch(f['path']) and not GUARDED.fullmatch(f['path'])}
    need(0 < len(files) < 2000)
    return head, files

def verified_blob(sha):
    item = get('/git/blobs/' + sha)
    need(item['encoding'] == 'base64' and item['sha'] == sha)
    data = base64.b64decode(item['content'])
    need(0 < len(data) <= 120000 and b'\x00' not in data)
    need(hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest() == sha)
    return data


KINDS = {'title','text','button','photo','tabs','row','field','badge'}

def validated(plan, files):
    def text(value, limit=1200):
        need(isinstance(value,str) and value.strip() and len(value)<=limit)
        return clean(value.strip())
    need(type(plan) is dict and set(plan)=={'summary','findings','proposed','checks','questions','ui','screen','layout'})
    result={'summary':text(plan['summary']), 'ui':plan['ui'], 'layout':[], 'findings':[], 'screen':''}
    for key in ('proposed','checks','questions'):
        values=plan[key]
        need(type(values) is list and len(values)<=12 and (values or key=='questions'))
        result[key]=[text(v) for v in values]
    need(type(plan['findings']) is list and 1<=len(plan['findings'])<=10)
    for f in plan['findings']:
        need(f['path'] in files)
        result['findings'].append(dict(path=f['path'],observation=text(f['observation'])))
    need(type(plan['ui']) is bool and type(plan['layout']) is list)
    if plan['ui']:
        result['screen']=text(plan['screen'],120)
        need(2<=len(plan['layout'])<=8)
        for el in plan['layout']:
            need(el['kind'] in KINDS)
            result['layout'].append(dict(kind=el['kind'],label=text(el['label'],100),detail=text(el['detail'],200)))
    else:
        need(not plan['layout'])
    return result

class Stale(Exception):
    """An approval is bound to a specific issue, report and main commit."""


def ticket_digest(issue):
    content = json.dumps(primary(issue), ensure_ascii=False, separators=(',', ':')).encode()
    return hashlib.sha256(content).hexdigest()


def read_decision(number, name, state=None):
    folder = (state or STATE) / 'decisions'
    path = folder / name
    if not path.exists():
        return None
    import stat
    need(not folder.is_symlink() and not path.is_symlink())
    meta = path.stat()
    need(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and meta.st_size <= 16384)
    if os.name == 'posix':
        need(meta.st_uid == os.getuid() and not meta.st_mode & 0o077)
    decision = load(path)
    need(type(decision['number']) is int and decision['number'] == number
         and re.fullmatch(r'admin-ui\.[a-f0-9]{12}', decision['actor'])
         and type(decision['at']) is int and decision['at'] > 0)
    return decision


def decision_for(dest, number, state=None):
    # Hash the same bytes served to the Owner, including the PNG digest and source commit.
    revision = hashlib.sha256(dest.read_bytes()).hexdigest()
    decision = read_decision(number, f'{number}-{revision}.json', state)
    if decision is None:
        return None
    note = decision.pop('note', None)
    need((note is not None) == (decision.get('action') == 'answer') and (note is None or type(note) is str and note.strip()))
    need(set(decision) == {'number','revision','action','actor','at'}
         and decision['revision'] == revision and decision['action'] in ('approve','reject','refresh','answer'))
    return decision if note is None else dict(decision, note=note)


def cancelling(number):
    return (STATE / 'decisions' / f'{number}.cancel.json').exists()


def cancel_ticket(root, doc, dest):
    number = root[0]
    decision = read_decision(number, f'{number}.cancel.json')
    need(decision is not None and set(decision) == {'number','action','actor','at'} and decision['action'] == 'cancel')
    if doc['state'] != 'cancelling':
        doc.update(state='cancelling', cancel=decision)
        save(dest, doc)
    # GĐ2 watches the immutable decision directly. Also stop every old or current GĐ3 job.
    for path in (STATE / 'jobs').glob(f'{number}-*.json'):
        if re.fullmatch(r'\d+-(fix|repair|live)-[0-9a-f]{16}', path.stem) and not path.with_suffix('.result').exists():
            path.with_suffix('.cancel').touch()
    identity()
    issue = get('/issues/' + str(number))
    status = check_issue(root, issue, closing=True)
    need(issue['id'] == doc.get('issue_id', issue['id']))
    if status != 'closed':
        if 'issue_id' not in doc:
            # Before GĐ2's first result there is no issue id yet. Bind retries before the PATCH.
            doc['issue_id'] = issue['id']
            save(dest, doc)
        result = close_issue(number)
        need(check_issue(root, result) == 'closed' and result['id'] == issue['id'])
    doc.update(state='cancelled', issue_id=issue['id'], ended=int(time.time()))
    save(dest, doc)
    return 'cancelled'


def answers(number):
    """What the Owner told GĐ2 on Admin about this ticket, oldest first."""
    try:
        return load(STATE / 'answers' / f'{number}.json')['items']
    except FileNotFoundError:
        return []


def add_answer(number, decision):
    items = answers(number)
    if any(item['revision'] == decision['revision'] for item in items):
        return
    note = clean(decision['note']).strip()[:2000]
    need(note)
    folder = STATE / 'answers'
    folder.mkdir(mode=0o700, exist_ok=True)
    save(folder / f'{number}.json', dict(number=number, items=items + [
        dict(revision=decision['revision'], at=decision['at'], note=note)]))


def rework_for(root, doc, dest):
    """Start over when the Owner asked GĐ3 to redo this exact reviewed patch.

    Without the request file nothing of GĐ3 is read and the report keeps its bytes.
    Any doubt about the request or its authority also leaves the report alone.
    """
    number = root[0]
    revision = hashlib.sha256(dest.read_bytes()).hexdigest()
    folder = STATE / 'decisions'
    path = folder / f'{number}-{revision}.rework.json'
    if not path.exists():
        return None
    try:
        import stat
        need(not folder.is_symlink() and not path.is_symlink())
        meta = path.stat()
        need(stat.S_ISREG(meta.st_mode) and meta.st_size <= 2048)
        if os.name == 'posix':
            need(meta.st_uid == os.getuid() and not meta.st_mode & 0o077)
        request = load(path)
        need(set(request) == {'number','revision','actor','at','command_id','vector','store_id'}
             and request['number'] == number and request['revision'] == revision
             and re.fullmatch(r'admin-ui\.[a-f0-9]{12}', request['actor'])
             and re.fullmatch(r'[a-f0-9]{64}', request['command_id']))
        from tg_triage import delivery_files, delivery_gate
        paths = delivery_files.Paths(DELIVERY)
        granted = request['vector']
        need(set(granted) == {'ledger_id','stop','disable','ticket'})
        vector = dict(ledger_id=granted['ledger_id'], stop=granted['stop'], disable=granted['disable'],
                      tickets={str(number): dict(ticket=granted['ticket'], reply=None)},
                      auto_merge_off=None, auto_send_off=None, ops_off=None)
        with delivery_gate.lock(paths):
            # A request made against a database that has since been lost or replaced is dead.
            state = delivery_gate.read_state(paths)
            if (state is None or state['store_id'] != request['store_id']
                    or delivery_gate.check(paths, vector) is not None):
                return None
            save(dest, dict(number=number, message=root[1], issue_id=doc['issue_id'], state='new',
                            seen=int(time.time()), attempts=0, refresh=revision,
                            rework=dict(command_id=request['command_id'], from_revision=revision)))
    except (ImportError, OSError, ValueError, KeyError, TypeError, RuntimeError, RecursionError) as exc:
        print('issue', number, 'rework ignored', type(exc).__name__, file=sys.stderr)
        return None
    return 'new'


def verify_ticket(root, floor, doc):
    token()
    if (root not in candidates(floor) or root[:2] != (doc['number'], doc['message'])
            or isinstance(root[2], dict) and root[2]['status'] != 'confirm'):
        raise Stale()
    issue = get('/issues/' + str(root[0]))
    if (check_issue(root, issue) != 'open' or issue['id'] != doc['issue_id']
            or ticket_digest(issue) != doc.get('ticket_digest')):
        raise Stale()
    return issue


def patch_source(path, sha):
    from tg_triage.code_redact import contains_secret, is_denied
    need(not is_denied(path) and len(path) <= 250 and not any(p.startswith('.') for p in path.split('/')))
    text = verified_blob(sha).decode('utf-8')
    need(not contains_secret(text))
    return text


def make_patch(originals, changes):
    """Produce a plain unified diff, preserving exact bytes including missing final LFs."""
    import difflib
    from tg_triage.code_redact import contains_secret
    pieces = []
    for path, new in sorted(changes.items()):
        old = originals[path]
        added = old is None
        need(not added or NEW_TEST.fullmatch(path))
        old = old or ''
        need(new != old and new.strip() and len(new.encode()) <= 120000 and not contains_secret(new)
             and set(INVISIBLE.findall(new)) <= set(INVISIBLE.findall(old)))
        if path.endswith('.json'):
            json.loads(new)
        for part in difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                         fromfile='/dev/null' if added else 'a/'+path, tofile='b/'+path):
            pieces.append(part if part.endswith('\n') else part+'\n\\ No newline at end of file\n')
    diff = ''.join(pieces)
    need(0 < len(diff.encode()) <= 65536 and not contains_secret(diff))
    return diff.encode()


def patched(originals, paths, patch):
    """Apply in a clean scratch tree. No repository scripts, hooks, credentials or model commands."""
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory(prefix='microbig-patch-') as tmp:
        folder = Path(tmp)
        for path in paths:
            target = folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            if originals[path] is not None:
                target.write_bytes(originals[path].encode())
        env = {'HOME':tmp, 'GIT_CONFIG_NOSYSTEM':'1', 'GIT_CONFIG_GLOBAL':os.devnull,
               'GIT_CEILING_DIRECTORIES':str(folder.parent), 'GIT_TERMINAL_PROMPT':'0',
               'PATH':os.defpath, 'LC_ALL':'C'}
        git = '/usr/bin/git'
        if os.name == 'nt':
            import shutil
            git = shutil.which('git')
            env.update(SystemRoot=os.environ['SystemRoot'], TEMP=tmp, TMP=tmp)
        for opt in (['--check'], []):
            subprocess.run([git, '-c', 'core.autocrlf=false', 'apply', '--no-index',
                            '--whitespace=error', *opt, '-'], cwd=folder, input=patch,
                           timeout=10, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return {path: (folder / path).read_bytes().decode('utf-8') for path in paths}


def verify_patch(originals, changes, patch):
    need(patched(originals, changes, patch) == changes)


def reply_text(value):
    """The Agent's part of the reply, checked with the same rules the delivery worker applies."""
    from tg_triage import delivery_files, delivery_flow
    need(type(value) is str)
    frame = delivery_files.frames()['completion']
    text = clean(value).strip().rstrip('.')
    need(text != delivery_flow.PLACEHOLDER
         and delivery_flow.check_text(frame, frame.replace(delivery_flow.PLACEHOLDER, text)) is None)
    return text


# --- the Agent loops of GĐ2 and GĐ3 -------------------------------------------------------------------------
# GĐ2's own report is the proposal, and approved work goes as a job to microbig-gd3.service, which answers with a
# result file. Only `install-microbig.sh enable` creates STATE/jobs; nothing runs without it.

MINUTES = dict(fix=100, repair=80, live=30, probe=8)


def gd2_result(number, source=None):
    """(version, state, plan) of the newest GĐ2 folder of this ticket. No plan while GĐ2 is not done."""
    found = []
    for kind in ('bug', 'task', 'feedback'):
        folder = FOLDERS / kind / f'ticket-{number}'
        if (folder / 'TASK.md').is_file():
            header = re.match(rf'# {re.escape(REPO)} · {kind} · #{number} · v(\d+)\n',
                              (folder / 'TASK.md').read_text(encoding='utf-8'))
            need(header)
            found.append((int(header[1]), folder))
    if not found:
        return 0, 'pending', None
    version, folder = max(found)
    if isinstance(source, dict):
        from tg_triage.manual_handoff import verify_folder
        need(len(found) == 1 and folder.parent.name == source['kind'])
        verify_folder(folder, source)
    try:
        progress = load(folder / 'logs' / 'progress.json')
        need(progress['issue_number'] == number)
        # A run that has not read the newest answer of the Owner says nothing about it.
        if progress.get('answers', 0) != len(answers(number)):
            return version, 'pending', None
        if progress['revision'] != version or progress['status'] not in ('failed', 'published', 'done'):
            return version, 'quota' if progress['status'] == 'queued' else 'pending', None
        if progress['status'] == 'failed':
            return version, 'failed', None
        need((folder / 'PLAN.json').stat().st_size <= 65536)
        return version, 'published', load(folder / 'PLAN.json')
    except FileNotFoundError:
        return version, 'pending', None


def propose(root, doc, dest):
    """Put GĐ2's report in front of the Owner. There is no second analysis."""
    n = root[0]
    version, state, given = gd2_result(n, root[2])
    if given is None:
        if (doc['state'], doc.get('gd2_state')) != ('waiting-gd2', state):
            doc.update(state='waiting-gd2', gd2_state=state)
            save(dest, doc)
        return None
    identity()
    issue = get('/issues/' + str(n))
    status = check_issue(root, issue)
    need(issue['id'] == doc.get('issue_id', issue['id']))
    pair = microbig_models.settings(STATE)['selected']
    doc.update(issue_id=issue['id'], title=clean(issue['title'][:240]), gd2_state=state, gd2_version=version,
               models=pair, model=pair['analysis']['model'], effort=pair['analysis']['effort'], tools=[],
               attempts=doc['attempts'] + 1)
    if status != 'open':
        if status == 'closed':
            try:
                doc['closure'] = build_closure(issue)
            except (OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError):
                pass
        doc['state'] = status
        save(dest, doc)
        return status
    head, files = source_index()
    plan = dict(ui=False, screen='', layout=[], **{k: given[k] for k in ('summary', 'findings', 'proposed', 'checks', 'questions')})
    refused = [f['path'] for f in plan['findings'] if f['path'] not in files]
    # GĐ2 understood the request and found nothing in the code to change now.
    idle = given['status'] == 'ready' and not plan['findings']
    ready = given['status'] == 'ready' and not refused and not idle
    if ready:
        plan = validated(plan, files)
    else:
        words = lambda key: [clean(v)[:1200] for v in plan[key][:11] if type(v) is str]
        questions = words('questions')
        if refused:
            questions.append('GĐ2 đề xuất sửa tệp không có trên main hoặc ngoài vùng Agent được sửa: '
                             + clean(', '.join(refused))[:900])
        plan.update(summary=clean(plan['summary'])[:1200], findings=[], proposed=words('proposed'),
                    checks=words('checks'), questions=questions, idle=idle,
                    options=[clean(v)[:300] for v in (given.get('options') or [])[:4] if type(v) is str and v.strip()])
    doc.update(main=head, gd2_sha=head, plan=plan, files=[f['path'] for f in plan['findings']],
               ticket_digest=ticket_digest(issue), completed=int(time.time()),
               state='awaiting-approval' if ready else 'gd2-unclear')
    for key in ('error', 'next', 'reason', 'note'):
        doc.pop(key, None)
    save(dest, doc)
    return doc['state']


def authority(number):
    """The counters the Owner raises to stop work, so an Agent already running is stopped too."""
    try:
        from tg_triage import delivery_files, delivery_gate
        ledger = delivery_gate.read_ledger(delivery_files.Paths(DELIVERY))
        return [ledger['ledger_id'], ledger['stop'], ledger['disable'], delivery_gate.ticket_counter(ledger, number)]
    except (ImportError, OSError, ValueError, KeyError, TypeError):
        return None


def job_file(key, suffix):
    need(re.fullmatch(r'\d{1,10}-(fix|repair|live|probe)-[0-9a-f]{16}', key))
    return STATE / 'jobs' / (key + suffix)


def start_job(kind, number, record, path, **fields):
    """Name the job in `record` first: a crash in between is then a failed job, never a second one."""
    need(not number or not cancelling(number))
    key = f'{number}-{kind}-{secrets.token_hex(8)}'
    record.update(job=key, authority=authority(number))
    save(path, record)
    if number and cancelling(number):
        return
    save(job_file(key, '.json'), dict(schema=1, id=key, number=number, kind=kind, at=int(time.time()), **fields))


def job_result(record, number):
    """The answer of the Agent, or None while it works."""
    key = record['job']
    answer, started = job_file(key, '.result'), job_file(key, '.started')
    if answer.exists():
        need(answer.stat().st_size <= 2 << 20)
        value = load(answer)
        need(value['id'] == key and value['number'] == number and value['state'] in ('done', 'stopped', 'failed'))
        return value
    failed = lambda code: dict(state='failed', code=code, reason='')
    if not job_file(key, '.json').exists():
        return failed('interrupted')
    now, code = time.time(), None
    if authority(number) != record['authority']:
        code = 'cancelled'
    elif started.exists():
        code = 'timeout' if now - started.stat().st_mtime > 60 * MINUTES[key.split('-')[1]] else None
    elif now - job_file(key, '.json').stat().st_mtime > 6 * 3600:
        code = 'not_started'
    if code:
        job_file(key, '.cancel').touch()
        return failed(code)
    return None


def said(value, limit):
    return clean(value).strip()[:limit] if type(value) is str else ''


def agent_patch(result, scope, files):
    """Turn what the Agent left into the patch GĐ3 publishes, checked against the real main again."""
    changes = result['files']
    need(type(changes) is dict and 0 < len(changes) <= 8 and all(type(v) is str for v in changes.values()))
    need(all(path in scope or path not in files and NEW_TEST.fullmatch(path) for path in changes)
         and set(changes) & set(scope))
    originals = {path: patch_source(path, files[path]) if path in files else None for path in changes}
    patch = make_patch(originals, changes)
    verify_patch(originals, changes, patch)
    return patch, sorted(changes)


def begin_fix(root, floor, doc, dest):
    try:
        identity()
        verify_ticket(root, floor, doc)
        head, files = source_index()
        selection = microbig_models.pinned(doc)['execution']
        need(doc['plan'] == validated(doc['plan'], files))
    except (Stale, ValueError):
        doc.update(state='stale', reason='changed', ended=int(time.time()))
        save(dest, doc)
        return 'stale'
    # The Owner approved the plan, not a commit: the work starts from the newest main.
    doc.update(state='executing', main=head, execution_tools=[], execution_started=int(time.time()))
    start_job('fix', root[0], doc, dest, main=head, title=doc['title'],
              scope=sorted({f['path'] for f in doc['plan']['findings']}),
              plan={k: doc['plan'][k] for k in ('summary', 'proposed', 'findings', 'checks', 'questions')}, **selection)
    return 'executing'


def end_fix(root, floor, doc, dest):
    result = job_result(doc, root[0])
    if result is None:
        return None
    doc.update(ended=int(time.time()), note=said(result.get('reason'), 600))
    try:
        if result['state'] == 'stopped' and result['code'] == 'needs_scope':
            _, files = source_index()
            more = [p for p in dict.fromkeys(result.get('paths', [])) if p in files and p not in doc['files']]
            if more and len(doc['files']) + len(more) <= 6:
                # A wider change is a new proposal, and needs a new approval.
                plan = dict(doc['plan'], findings=doc['plan']['findings'] + [
                    dict(path=p, observation='Agent xin sửa thêm tệp này. ' + doc['note']) for p in more],
                    questions=['Agent dừng lại vì cần sửa thêm ' + ', '.join(more) + '. ' + doc['note']])
                doc.update(state='awaiting-approval', plan=validated(plan, files), files=doc['files'] + more, main=doc['main'])
                doc.pop('decision', None)
                doc.pop('job', None)
                save(dest, doc)
                return doc['state']
        if result['state'] != 'done':
            doc.update(state='execution-failed', reason=said(result['code'], 40))
            save(dest, doc)
            return doc['state']
        _, files = source_index(doc['main'])
        patch, changed = agent_patch(result, {f['path'] for f in doc['plan']['findings']}, files)
        verify_ticket(root, floor, doc)
        words = result['result']
        try:
            doc['reply'] = reply_text(words['reply'])
        except ValueError:
            doc.pop('reply', None)
        doc['agent'] = dict(
            job=doc['job'], cause=said(words['cause'], 1200), change=said(words['change'], 1200), page=said(words['page'], 200),
            steps=[said(v, 400) for v in words['steps'][:12]],
            images={k: v for k, v in result['images'].items() if k in ('before.png', 'after.png') and type(v) is str},
            checks=[dict(name=said(c['name'], 40), ok=c['ok'] is True, seconds=int(c['seconds'])) for c in result['checks'][:8]])
        if cancelling(root[0]):
            return None
        atomic(STATE / f'issue-{root[0]}.patch', patch)
        doc.update(state='review-ready', patch_sha=hashlib.sha256(patch).hexdigest(), changed=changed,
                   execution_verified=True)
    except Stale:
        doc.update(state='stale', reason='changed')
    except Exception as exc:
        doc.update(state='execution-failed', reason='check', error=type(exc).__name__)
    save(dest, doc)
    return doc['state']


LIVE_KEYS = {'schema','number','request_id','report_revision','final_sha','vector','store_id','at'}


def live_for(root, doc, dest):
    """After the deployment GĐ3 asks the Agent to look at the real page before anything is said to the reporter."""
    number = root[0]
    if 'agent' not in doc:
        return None
    out = STATE / f'live-{number}.json'
    try:
        from tg_triage import delivery_files, delivery_gate
        paths = delivery_files.Paths(DELIVERY)
        source = paths.fixes / f'live-{number}.json'
        if not source.is_file():
            return None
        request = delivery_files.read_json(source, 16384, keys=LIVE_KEYS)
        need(request['number'] == number and re.fullmatch('[0-9a-f]{32}', request['request_id'])
             and re.fullmatch('[0-9a-f]{40}', request['final_sha']))
        answer = load(out) if out.exists() else {}
        if answer.get('request_id') != request['request_id']:
            with delivery_gate.lock(paths):
                state = delivery_gate.read_state(paths)
                need(state is not None and state['store_id'] == request['store_id']
                     and delivery_gate.check(paths, request['vector']) is None)
            need(request['report_revision'] == hashlib.sha256(dest.read_bytes()).hexdigest())
            agent = doc['agent']
            answer = dict(number=number, request_id=request['request_id'], state='running', code='', verdict='', note='')
            start_job('live', number, answer, out, title=doc['title'], source=agent['job'], page=agent['page'],
                      steps=agent['steps'], cause=agent['cause'], change=agent['change'],
                      **microbig_models.pinned(doc)['execution'])
            return 'live-running'
        if answer['state'] != 'running':
            return None
        result = job_result(answer, number)
        if result is None:
            return None
        if result['state'] == 'done':
            answer.update(state='done', verdict=result['result']['status'], note=said(result['result']['note'], 400))
            need(answer['verdict'] in ('fixed', 'still', 'unsure'))
        else:
            answer.update(state='failed', code=said(result['code'], 40), note=said(result.get('reason'), 400))
        save(out, answer)
        return 'live-' + answer['state']
    except (ImportError, OSError, ValueError, KeyError, TypeError, RuntimeError, RecursionError) as exc:
        print('issue', number, 'live check ignored', type(exc).__name__, file=sys.stderr)
        return None


FIX_KEYS = {'schema','number','request_id','report_revision','patch_sha','changed','step','log','vector',
            'store_id','at'}


def fix_for(root, floor, doc, dest):
    """Repair a pull request whose CI failed, when GĐ3 asks under the Owner's permission for this report.

    The report and its patch keep their bytes: the answer is a separate file that GĐ3 reads. Without a
    request nothing of GĐ3 is read.
    """
    number = root[0]
    try:
        from tg_triage import delivery_files, delivery_gate
        paths = delivery_files.Paths(DELIVERY)
        source = paths.fixes / f'{number}.json'
        if not source.is_file():
            return None
        request = delivery_files.read_json(source, 65536, keys=FIX_KEYS)
        need(request['number'] == number and re.fullmatch('[0-9a-f]{32}', request['request_id'])
             and re.fullmatch('[0-9a-f]{64}', request['patch_sha']))
        out = STATE / f'fix-{number}.json'
        answer = load(out) if out.exists() else {}
        if answer.get('request_id') == request['request_id']:
            if answer['state'] != 'running':
                return None
            if 'job' in answer:
                return end_repair(root, floor, doc, request, answer, out)
            # Cut off before the job was named. GĐ3 hands the ticket back to the Owner.
            answer.update(state='failed', code='interrupted', ended=int(time.time()))
            save(out, answer)
            return 'fix-failed'

        with delivery_gate.lock(paths):
            state = delivery_gate.read_state(paths)
            need(state is not None and state['store_id'] == request['store_id']
                 and delivery_gate.check(paths, request['vector']) is None)
        need(request['report_revision'] == hashlib.sha256(dest.read_bytes()).hexdigest())
    except (ImportError, OSError, ValueError, KeyError, TypeError, RuntimeError, RecursionError) as exc:
        print('issue', number, 'fix ignored', type(exc).__name__, file=sys.stderr)
        return None
    answer = dict(number=number, request_id=request['request_id'], state='running', code='', started=int(time.time()))
    save(out, answer)
    code = 'context'
    try:
        identity()
        verify_ticket(root, floor, doc)
        _, files = source_index(doc['main'])
        changed = request['changed']
        scope = {f['path'] for f in doc['plan']['findings']}
        need(type(changed) is list and 0 < len(changed) <= 8
             and all(path in scope or path not in files and NEW_TEST.fullmatch(path) for path in changed))
        first = STATE / f'issue-{number}.patch'
        patch = first.read_bytes()
        if hashlib.sha256(patch).hexdigest() != request['patch_sha']:
            patch = (STATE / f"fix-{number}-{request['patch_sha']}.patch").read_bytes()
        need(hashlib.sha256(patch).hexdigest() == request['patch_sha'])
        originals = {path: patch_source(path, files[path]) if path in files else None for path in changed}
        start = patched(originals, changed, patch)
        code = 'edit'
        start_job('repair', number, answer, out, main=doc['main'], title=doc['title'], scope=sorted(scope), files=start,
                  plan={k: doc['plan'][k] for k in ('summary', 'proposed', 'findings', 'checks', 'questions')},
                  ci=dict(step=clean(str(request['step']))[:200], log=clean(str(request['log']))[:8000]),
                  **microbig_models.pinned(doc)['execution'])
        return 'fix-running'
    except Exception as exc:
        answer.update(state='failed', code=code, error=type(exc).__name__)
    answer['ended'] = int(time.time())
    save(out, answer)
    return 'fix-' + answer['state']


def end_repair(root, floor, doc, request, answer, out):
    """The Agent's answer to a failed CI. GĐ3 checks its own permission again before it pushes anything."""
    number = root[0]
    try:
        result = job_result(answer, number)
        if result is None:
            return None
        if result['state'] != 'done':
            answer.update(state='failed', code='edit', note=said(result.get('reason') or result['code'], 400))
        else:
            _, files = source_index(doc['main'])
            patch, changed = agent_patch(result, {f['path'] for f in doc['plan']['findings']}, files)
            digest = hashlib.sha256(patch).hexdigest()
            need(digest != request['patch_sha'])
            verify_ticket(root, floor, doc)
            if cancelling(number):
                return None
            atomic(STATE / f'fix-{number}-{digest}.patch', patch)
            answer.update(state='done', patch_sha=digest, changed=changed)
    except Exception as exc:
        answer.update(state='failed', code='check', error=type(exc).__name__)
    answer['ended'] = int(time.time())
    save(out, answer)
    return 'fix-' + answer['state']


def handle_decision(root, floor, doc, dest):
    if doc['state'] == 'cancelled':
        return None
    if doc['state'] == 'cancelling' or cancelling(root[0]):
        return cancel_ticket(root, doc, dest)
    if doc['state'] == 'executing' and 'job' in doc:
        return end_fix(root, floor, doc, dest)
    if doc['state'] == 'executing':
        # Left by the earlier version. It cannot authorize a second edit. Require a fresh proposal and decision.
        doc.update(state='execution-failed', reason='interrupted', ended=int(time.time()))
        save(dest, doc)
        return doc['state']
    if doc['state'] == 'review-ready':
        return rework_for(root, doc, dest) or fix_for(root, floor, doc, dest) or live_for(root, doc, dest)
    broken = doc['state'] == 'waiting-gd2' and doc.get('gd2_state') == 'failed'
    if not broken and doc['state'] not in ('awaiting-approval','execution-failed','stale','model-blocked','gd2-unclear'):
        return None
    if 'gd2_version' in doc and gd2_result(root[0], root[2])[0] > doc['gd2_version']:
        # The reporter added something and GĐ2 is looking again. What it said before no longer counts.
        save(dest, dict(number=root[0], message=root[1], issue_id=doc['issue_id'], state='new',
                        seen=int(time.time()), attempts=0))
        return 'new'
    decision = decision_for(dest, root[0])
    if cancelling(root[0]):
        return cancel_ticket(root, doc, dest)
    if not decision:
        return None
    action = decision['action']
    if action == 'answer':
        need(broken or doc['state'] in ('awaiting-approval', 'execution-failed', 'gd2-unclear'))
        add_answer(root[0], decision)
        save(dest, dict({k: doc[k] for k in ('issue_id', 'title') if k in doc}, number=root[0], message=root[1], state='new',
                        seen=int(time.time()), attempts=0, refresh=decision['revision']))
        return 'new'
    need(not broken)
    if action == 'refresh':
        # The previous immutable decision stays in the inbox. Never carry approval forward.
        save(dest, dict(number=root[0], message=root[1], issue_id=doc['issue_id'], state='new',
                        seen=int(time.time()), attempts=0, refresh=decision['revision']))
        return 'new'
    need(doc['state'] == 'awaiting-approval')
    if action == 'reject':
        doc.update(state='rejected', decision=decision)
        save(dest, doc)
        return 'rejected'
    doc['decision'] = decision
    return begin_fix(root, floor, doc, dest)


def tick():
    token()
    marker = load(STATE / 'start.json')
    need((marker['repo'], marker['generation'], marker['group']) == (RID, GEN, GROUP))
    floor = marker['floor']
    need(type(floor) is int and floor >= 33 and (STATE / 'jobs').is_dir())
    # A failing close must neither lose its place nor starve another ticket.
    rows = sorted(candidates(floor), key=lambda row: not cancelling(row[0]))
    unlisted = sync_closed(rows, floor)
    closed = False
    synced_closed = False
    for root in rows:
        try:
            result = process(root, floor, unlisted)
        except (OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError) as exc:
            # A damaged receipt must not stall unrelated Microbig tickets.
            print('issue', root[0], 'invalid', type(exc).__name__)
            continue
        if result == 'cancelled':
            closed = True
        elif result == 'closed':
            synced_closed = True
        elif result:
            return result
    if closed:
        return 'cancelled'
    if synced_closed:
        return 'closed'
    # Never run a probe ahead of an actionable ticket or an Owner decision.
    try:
        # The Agent loops use another CLI than the App Server, so they have to try the model themselves.
        microbig_models.check_by_job(
            STATE, lambda record, path, choices: start_job('probe', 0, record, path, choices=choices),
            lambda record: job_result(record, 0), lambda record: job_file(record['job'], '.cancel').touch())
        microbig_models.price_agent_check_by_job(
            STATE, lambda record, path, choices: start_job('probe', 0, record, path, choices=choices),
            lambda record: job_result(record, 0), lambda record: job_file(record['job'], '.cancel').touch())
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        print('Microbig model check unavailable', type(exc).__name__)
    return 'idle'


def process(root, floor, unlisted=()):
    n, message, source = root
    need(valid_root(root, floor))
    dest = STATE / f'issue-{n}.json'
    doc = load(dest) if dest.exists() else dict(number=n, message=message, attempts=0, state='new',
                                               seen=int(time.time()))
    need(doc['number'] == n and doc['message'] == message)
    if isinstance(source, dict):
        need(doc.get('issue_id', source['issue_id']) == source['issue_id'])
        if source['status'] == 'mine':
            # The Admin board owns the pending card. Only closure may supersede it.
            if n in unlisted:
                issue = get('/issues/' + str(n))
                if issue['state'] == 'closed':
                    return record_closed(root, doc, dest, issue)
            return None
        doc.setdefault('issue_id', source['issue_id'])
        doc.setdefault('title', clean(source['title']))
    result = handle_decision(root, floor, doc, dest)
    if (not result and n in unlisted and not cancelling(n)
            and (doc['state'] in CLOSABLE_STATES or doc['state'] == 'closed' and 'closure' not in doc)):
        issue = get('/issues/' + str(n))
        if issue['state'] == 'closed':
            result = record_closed(root, doc, dest, issue)
    # The last three are left by the earlier version, which made its own analysis.
    if not result and doc['state'] in ('new','waiting-gd2','retry','running','waiting-model') and not cancelling(n):
        result = propose(root, doc, dest)
    # A decision can arrive while we read GitHub or check a result.
    if doc['state'] != 'cancelled' and cancelling(n):
        result = cancel_ticket(root, doc, dest)
    if result:
        print('issue', n, result)
    return result


def main():
    import fcntl
    need(os.getuid() == 994 and len(sys.argv) == 2)
    os.umask(0o077)
    with (STATE / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if sys.argv[1] == 'init':
            init()
        elif sys.argv[1] == 'tick':
            tick()
        else:
            raise ValueError('operation')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('Microbig review paused', type(exc).__name__, file=sys.stderr)
        sys.exit(1)
