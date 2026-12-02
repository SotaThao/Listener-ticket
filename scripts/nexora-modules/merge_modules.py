"""Merge the BE catalog with the two FE catalogs (Webapp = master, App = app-master) by API path.

Usage: python merge_modules.py <be.json> <fe-webapp.json> <fe-app.json> <out.json>
Each FE module gets `be_modules` (BE modules it calls, with endpoint counts); each BE module gets
`fe_modules` = {"webapp": [...], "app": [...]}.
"""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

be_file, web_file, app_file, out_file = map(Path, sys.argv[1:5])
load = lambda p: json.loads(p.read_text(encoding='utf-8'))
be, fe_web, fe_app = load(be_file), load(web_file), load(app_file)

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
    unmatched = Counter()
    mods = []
    for m in fe['modules']:
        counts = Counter()
        for ep in m.get('api_endpoints', []):
            fs = segs(ep)
            best, winners = (0, 0), set()
            for mid, bs in routes:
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
            for mid in winners:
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
    be_mods.append(m)

out = {
    'version': 2,
    'generated': '2026-12-02',
    'purpose': 'Nexora module catalog for code reproduction: pick the platform (webapp/app), classify a case into modules, then search only their paths.',
    'be': {'repo': be['repo'], 'branch': be.get('branch', 'master'), 'commit': be['commit'],
           'notes': be.get('notes', []), 'modules': be_mods},
    'fe': {'webapp': web, 'app': app},
}
out_file.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
for name, part in (('webapp', web), ('app', app)):
    eps = sum(len(m.get('api_endpoints', [])) for m in part['modules'])
    miss = sum(part['unmatched_endpoints'].values())
    print(name, 'modules', len(part['modules']), 'endpoints', eps, 'unmatched', miss,
          'no-be-link', [m['id'] for m in part['modules'] if not m['be_modules']])
    print('  top unmatched', list(part['unmatched_endpoints'].items())[:10])
print('be modules', len(be_mods), 'without any fe link',
      [m['id'] for m in be_mods if not (m['fe_modules']['webapp'] or m['fe_modules']['app'])])
