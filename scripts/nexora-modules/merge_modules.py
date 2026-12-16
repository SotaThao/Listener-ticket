"""Merge the BE catalog with the two FE catalogs (Webapp = master, App = app-master) by API path.

Usage: python merge_modules.py <be.json> <fe-webapp.json> <fe-app.json> <out.json>
Each FE module gets `be_modules` (BE modules it calls, with endpoint counts); each BE module gets
`fe_modules` = {"webapp": [...], "app": [...]}.
"""
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

be_file, web_file, app_file, out_file = map(Path, sys.argv[1:5])
load = lambda p: json.loads(p.read_text(encoding='utf-8'))
app_bytes = app_file.read_bytes()
be, fe_web, fe_app = load(be_file), load(web_file), json.loads(app_bytes.decode('utf-8'))

# A draft from one side must never silently enter an ordinary merge.
review = sys.argv[5:] == ['--review-webapp']
if sys.argv[5:] and not review:
    raise SystemExit('unexpected option')
if any('review_webapp' in part or 'review_ids' in part for part in (be, fe_web, fe_app)) != review:
    raise SystemExit('review inputs and mode must match')
web_ids = set()
if review:
    for part, repo, branch, pin in (
        (be, 'vlink-group/vlink-nexora', 'master', 'd2f4102d72ef3e0ad88172ef20f4407fd78cf57a'),
        (fe_web, 'vlink-group/vlink-nexora-fe', 'master', '00496d2b36d362b6129697ec5411871a7d2db070'),
        (fe_app, 'vlink-group/vlink-nexora-fe', 'app-master', '0c9581ad5a0dd943680f3bc99e61d6c3d5d7af44'),
    ):
        if (part['repo'], part['branch'], part['commit']) != (repo, branch, pin):
            raise SystemExit('review pin mismatch')
    if (be.get('review_webapp') is not True or fe_web.get('review_webapp') is not True
            or fe_web['platform'] != 'webapp' or fe_app['platform'] != 'app'
            or 'review_webapp' in fe_app or 'review_ids' in fe_app):
        raise SystemExit('expected BE + Webapp drafts and unchanged App input')
    # A broad controller prefix also matches write actions, prize details and other screens.
    # Require both sides of this review binding and its exact three search examples.
    spin_id = 'community-spin'
    spin_routes = ['/api/v1/community/spin' + s for s in ('', '/history', '/prizes')]
    spin_gets = ['GET ' + route for route in spin_routes]
    spin_be = [m for m in be['modules'] if m['id'] == spin_id]
    spin_fe = [m for m in fe_web['modules'] if m['id'] == spin_id]
    if (len(spin_be) != 1 or len(spin_fe) != 1
            or sorted(spin_be[0].get('api_routes', [])) != spin_routes
            or sorted(spin_fe[0].get('api_endpoints', [])) != spin_gets):
        raise SystemExit('invalid Community Spin binding')
    # Frozen output of the unchanged App generator at the reviewed pin.
    if hashlib.sha256(app_bytes).hexdigest() != '611c693b882eb3f8a88214d9c43ba5588bae817d56f928dab86ccd720dc38225':
        raise SystemExit('App snapshot changed')
    web_ids = set(be['review_ids'])
    if not web_ids or len(web_ids) != len(be['review_ids']) or not web_ids <= {m['id'] for m in be['modules']}:
        raise SystemExit('invalid review IDs')
    if spin_id not in web_ids:
        raise SystemExit('Community Spin must remain Webapp-only')

PARAM = re.compile(r'^(\{.*\}|:.+|\*)$')


def segs(path):
    path = path.split('?')[0].strip().lower()
    path = re.sub(r'^(get|post|put|patch|delete|any|ws)\s+', '', path)
    path = path.lstrip('~').strip('/')
    return [s for s in path.split('/') if s]


def match(be_segs, fe_segs):
    """BE route is a prefix pattern; returns number of literal segments matched, or -1."""
    if len(be_segs) > len(fe_segs):
        return -1
    lit = 0
    for b, f in zip(be_segs, fe_segs):
        if PARAM.match(b) or PARAM.match(f):
            continue
        if b != f:
            return -1
        lit += 1
    return lit


routes = [(m['id'], segs(r)) for m in be['modules'] for r in m.get('api_routes', [])]
be_used_by = defaultdict(lambda: {'webapp': set(), 'app': set()})


def link(fe, platform):
    # A new public reader has a narrower scope than a historical bundle that
    # also owns admin controllers. Replace only those exact Webapp routes.
    readers = {
        tuple(segs('/api/v1/public/subscription-packages')): 'public-homepage',
        tuple(segs('/api/v1/community/features')): 'community-features',
    }
    active = []
    for mid, bs in routes:
        if review and platform == 'webapp':
            if readers.get(tuple(bs), mid) != mid:
                continue
            if mid in web_ids and bs[:4] == ['api', 'v1', 'merchant', 'restaurant'] and len(bs) == 5 and PARAM.match(bs[-1]):
                continue  # shared controller root, does not identify a feature
        elif mid in web_ids:
            continue
        active.append((mid, bs))
    unmatched = Counter()
    mods = []
    for m in fe['modules']:
        counts = Counter()
        for ep in m.get('api_endpoints', []):
            fs = segs(ep)
            best, winners = (0, 0), set()
            for mid, bs in active:
                if review and mid == spin_id and (m['id'] != spin_id or ep not in spin_gets):
                    continue
                score = match(bs, fs)
                if score <= 0:
                    continue
                key = (score, len(bs))
                if key > best:
                    best, winners = key, {mid}
                elif key == best:
                    winners.add(mid)
            if not winners:
                unmatched['/' + '/'.join(fs[:4])] += 1
            for mid in (sorted(winners) if review else winners):
                counts[mid] += 1
        m = dict(m)
        m['be_modules'] = [{'be': k, 'endpoints': v} for k, v in counts.most_common()]
        for k in counts:
            be_used_by[k][platform].add(m['id'])
        mods.append(m)
    return {
        'repo': fe['repo'], 'branch': fe['branch'], 'commit': fe['commit'], 'platform': platform,
        'router_files': fe.get('router_files', []), 'modules': mods,
        'shared_paths': fe.get('unassigned', []), 'unmatched_endpoints': dict(unmatched.most_common()),
    }


web = link(fe_web, 'webapp')
app = link(fe_app, 'app')
be_mods = []
for m in be['modules']:
    m = dict(m)
    used = be_used_by.get(m['id'], {'webapp': set(), 'app': set()})
    m['fe_modules'] = {'webapp': sorted(used['webapp']), 'app': sorted(used['app'])}
    if review and m['id'] in web_ids:
        # Keep optional Webapp hints out of the App's BE search as well as its API links.
        m['webapp_search_only'] = True
    be_mods.append(m)

out = {
    'version': 2,
    'generated': '2026-12-02',
    'purpose': 'Nexora module catalog for code reproduction: pick the platform (webapp/app), classify a case into modules, then search only their paths.',
    'be': {'repo': be['repo'], 'branch': be.get('branch', 'master'), 'commit': be['commit'],
           'notes': be.get('notes', []), 'modules': be_mods},
    'fe': {'webapp': web, 'app': app},
}
if review:
    out['generated'] = '2026-12-14'
    # Not a deployable catalog. No version, be or fe fields at the outer level.
    out = {'kind': 'nexora-webapp-review/v1', 'approved': False, 'catalog': out}
with out_file.open('x' if review else 'w', encoding='utf-8') as output:
    output.write(json.dumps(out, ensure_ascii=False, indent=1))
for name, part in (('webapp', web), ('app', app)):
    eps = sum(len(m.get('api_endpoints', [])) for m in part['modules'])
    miss = sum(part['unmatched_endpoints'].values())
    print(name, 'modules', len(part['modules']), 'endpoints', eps, 'unmatched', miss,
          'no-be-link', [m['id'] for m in part['modules'] if not m['be_modules']])
    print('  top unmatched', list(part['unmatched_endpoints'].items())[:10])
print('be modules', len(be_mods), 'without any fe link',
      [m['id'] for m in be_mods if not (m['fe_modules']['webapp'] or m['fe_modules']['app'])])
