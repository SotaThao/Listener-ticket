const fs = require('fs'), path = require('path');
// usage: node gen.js <repoRoot> <out.json> --commit <sha> [--branch <name>]
const ARGS = process.argv.slice(2);
const opt = (k, d) => { const i = ARGS.indexOf('--' + k); if (i < 0) return d; const v = ARGS[i + 1]; ARGS.splice(i, 2); return v; };
const COMMIT = opt('commit', null);
const BRANCH = opt('branch', 'master');
if (!COMMIT) { console.error('missing --commit <sha>'); process.exit(2); }
const R = ARGS[0];
const OUT = ARGS[1];
const mods = require('./modules.js');
const reviewIds = ARGS.includes('--review-webapp')
  ? require('./review-bindings.js').applyReview(mods, { R, BRANCH, COMMIT })
  : null;
const warn = [];
function walk(d, out = []) { for (const e of fs.readdirSync(d, { withFileTypes: true })) { const p = path.join(d, e.name); if (e.isDirectory()) { if (!/^(bin|obj|obj-debugtmp|node_modules)$/.test(e.name)) walk(p, out); } else out.push(p); } return out; }
const rel = p => path.relative(R, p).split(path.sep).join('/');
const ALL = walk(path.join(R, 'backend/src')).map(rel);
const DOCS = walk(path.join(R, 'docs')).map(rel);
const byBase = {};
for (const f of ALL) { const b = path.basename(f).replace(/\.cs$/, ''); (byBase[b] = byBase[b] || []).push(f); }

function globRe(g) {
  let s = '';
  for (let i = 0; i < g.length; i++) {
    const c = g[i];
    if (c === '*') { if (g[i + 1] === '*') { s += '.*'; i++; } else s += '[^/]*'; }
    else if (c === '{') s += '(?:';
    else if (c === '}') s += ')';
    else if (c === ',' ) s += '|';
    else if ('.+?^$()|[]\\'.includes(c)) s += '\\' + c;
    else s += c;
  }
  return new RegExp('^' + s + '(?:/.*)?$');
}
function expand(p) { const re = globRe(p); return ALL.filter(f => re.test(f)); }

// controller route parsing
const CTRL_ROOT = 'backend/src/Web/Controllers/';
const ctrlFiles = ALL.filter(f => f.startsWith(CTRL_ROOT) && f.endsWith('.cs'));
const ctrlInfo = {};
for (const f of ctrlFiles) {
  const src = fs.readFileSync(path.join(R, f), 'utf8');
  const cm = src.match(/class\s+(\w+Controller(?:Base)?)\b/);
  const cls = cm ? cm[1] : '';
  const isAbstract = new RegExp('abstract\\s+(?:partial\\s+)?class\\s+' + cls + '\\b').test(src);
  const baseCls = ((src.slice(cm ? cm.index : 0).match(/^class\s+\w+[^{;]*?:\s*(\w+)/) || [])[1]) || '';
  const name = cls.replace(/Controller(Base)?$/, '');
  const head = cm ? src.slice(0, cm.index) : src;
  let routes = [...head.matchAll(/\[Route\("([^"]*)"\)\]/g)].map(m => m[1]);
  const tmpls = [...src.matchAll(/\[Http(?:Get|Post|Put|Delete|Patch)(?:\("([^"]*)")?/g)].map(m => m[1] || '');
  let implicit = false;
  if (!routes.length && !isAbstract) {
    if (/ApiControllerBase|PasskeyManagementControllerBase/.test(baseCls) || /partial class AdminController/.test(src)) { routes = ['api/v1/[controller]']; implicit = true; }
  }
  const ctl = /partial class AdminController/.test(src) ? 'admin' : name.toLowerCase();
  routes = routes.map(r => '/' + r.replace('[controller]', ctl));
  const norm = tmpls.filter(t => !t.startsWith('~')).map(t => t.split('/').map(p => p.replace(/^\{.*\}$/, '{}')).join('/'));
  const segs = new Set(norm.map(t => t.split('/')[0]));
  const absolute = tmpls.filter(t => t.startsWith('~')).map(t => t.replace(/^~\/?/, ''));
  ctrlInfo[f] = { cls, baseCls, isAbstract, routes, segs, norm, implicit, absolute, hasHttp: tmpls.length > 0 };
}
// derived controllers without own endpoints inherit the base controller's endpoint segments
const byCls = {}; for (const [f, i] of Object.entries(ctrlInfo)) byCls[i.cls] = i;
for (const i of Object.values(ctrlInfo)) if (!i.hasHttp && byCls[i.baseCls] && byCls[i.baseCls].hasHttp) { i.segs = byCls[i.baseCls].segs; i.norm = byCls[i.baseCls].norm; i.inherited = i.baseCls; }

function docSpec(d) {
  if (d.startsWith('docs/')) return DOCS.includes(d) ? [d] : (warn.push('missing doc ' + d), []);
  if (d.startsWith('p1:')) {
    const k = d.slice(3);
    const c = [`docs/modules/business/tip/nexora-phase-1/nexora-phase-1-${k}-business.md`, `docs/modules/technical/tip/nexora-phase-1/nexora-phase-1-${k}-technical.md`].filter(x => DOCS.includes(x));
    if (!c.length) warn.push('missing p1 doc ' + k);
    return c;
  }
  const res = DOCS.filter(f => ['business', 'technical', 'test-cases'].some(t => f.startsWith(`docs/modules/${t}/${d}/`)) && /\.md$/.test(f));
  if (!res.length) warn.push('missing doc key ' + d);
  return res;
}

const covered = new Map(); // file -> [module ids]
const ctrlAssigned = new Map();
const out = [];
for (const m of mods) {
  const be = [];
  const addPath = (p, src) => { const files = expand(p); if (!files.length) { warn.push(`${m.id}: path matches nothing: ${p}${src ? ' (' + src + ')' : ''}`); return; } if (!be.includes(p)) be.push(p); for (const f of files) { if (!covered.has(f)) covered.set(f, []); if (!covered.get(f).includes(m.id)) covered.get(f).push(m.id); } };
  for (const p of m.paths) addPath(p);
  // entities -> domain + configuration files
  const entities = [];
  for (const e of (m.ents || [])) {
    const dom = (byBase[e] || []).filter(f => f.startsWith('backend/src/Domain/Entities/'));
    const cfg = (byBase[e + 'Configuration'] || []).filter(f => f.startsWith('backend/src/Infrastructure/Data/Configurations/'));
    if (!dom.length) { warn.push(`${m.id}: entity not found ${e}`); continue; }
    entities.push(e);
    dom.concat(cfg).forEach(f => addPath(f));
  }
  // entity folders listed as paths -> add entity names
  for (const p of m.paths) if (p.startsWith('backend/src/Domain/Entities/')) expand(p).forEach(f => {
    const b = path.basename(f, '.cs');
    if (/Extensions$/.test(b)) return;
    if (!entities.includes(b)) entities.push(b);
    (byBase[b + 'Configuration'] || []).filter(x => x.startsWith('backend/src/Infrastructure/Data/Configurations/')).forEach(x => addPath(x));
  });
  // jobs / services
  const ji = [];
  for (const j of (m.jobs || [])) {
    if (j.startsWith('~')) { ji.push(j.slice(1)); continue; }
    const hits = (byBase[j] || []).filter(f => /^backend\/src\/(Infrastructure|Web|Application)\//.test(f));
    if (!hits.length) { warn.push(`${m.id}: job/service not found ${j}`); continue; }
    hits.forEach(f => addPath(f));
    const kind = /BackgroundJobs\//.test(hits[0]) ? 'Background job' : /Hubs\//.test(hits[0]) ? 'SignalR hub/notifier' : 'Service';
    ji.push(`${kind}: ${j}`);
  }
  // controllers
  const controllers = [], routes = [], routeNotes = [];
  for (const c of m.ctrls) {
    const [cp, segs] = Array.isArray(c) ? c : [c, null];
    const f = CTRL_ROOT + cp + '.cs';
    const info = ctrlInfo[f];
    if (!info) { warn.push(`${m.id}: controller not found ${f}`); continue; }
    controllers.push(f);
    if (!ctrlAssigned.has(f)) ctrlAssigned.set(f, []);
    ctrlAssigned.get(f).push(m.id);
    if (!covered.has(f)) covered.set(f, []);
    covered.get(f).push(m.id);
    const base = info.routes[0];
    if (info.isAbstract) { routeNotes.push(`${cp}: abstract base class (${info.routes.length ? 'route ' + info.routes[0] : 'no own [Route]'}); its endpoints are served under the routes of the controllers that derive from it`); continue; }
    if (!info.cls) { routeNotes.push(`${cp}: helper file in the Controllers folder (no controller class, no endpoints)`); continue; }
    if (!base && !info.absolute.length) { routeNotes.push(`${cp}: no [Route] attribute and no HTTP endpoints`); continue; }
    if (info.inherited) routeNotes.push(`${cp}: endpoints inherited from ${info.inherited}`);
    const absOnly = info.absolute.length && info.segs.size === 0;
    if (absOnly) routeNotes.push(`${cp}: no [Route]; every action uses an absolute (~/) template`);
    let useSegs = segs;
    // a seg may be a multi-segment prefix such as 'me/spins'; it must match the start of at least one template
    const segOk = s => s.includes('/') ? info.norm.some(t => t === s || t.startsWith(s + '/')) : info.segs.has(s);
    if (useSegs) { for (const s of useSegs) if (!segOk(s)) warn.push(`${m.id}: seg '${s}' not in ${cp} (has: ${[...info.segs].join(' ')})`); }
    else if (info.implicit) useSegs = [...info.segs];
    if (base) {
      if (useSegs) for (const s of useSegs) routes.push(s === '' ? base : `${base}/${s.split('/').map(p => p === '{}' ? '{id}' : p).join('/')}`);
      else info.routes.forEach(r => routes.push(r));
    }
    info.absolute.forEach(a => routes.push('/' + a));
    if (info.implicit && !absOnly) routeNotes.push(`${cp}: no own [Route]; inherits api/v1/[controller] from ApiControllerBase => ${base}`);
  }
  if (reviewIds && m.verifiedRoutes) routes.push(...m.verifiedRoutes);
  out.push({
    id: m.id, name_vi: m.vi, name_en: m.en, domain: m.domain, summary_vi: m.sum, actors: m.actors,
    keywords: m.kw, be_paths: be, controllers, api_routes: [...new Set(routes)],
    ...(routeNotes.length ? { route_notes: routeNotes } : {}),
    entities, jobs_integrations: ji, docs: [...new Set((m.docs || []).flatMap(docSpec))], related: m.rel,
  });
}
// validate related + keywords count + unique ids
const ids = new Set(out.map(m => m.id));
for (const m of out) { m.related.forEach(r => { if (!ids.has(r)) warn.push(`${m.id}: related unknown ${r}`); }); if (m.keywords.length < 15 || m.keywords.length > 30) warn.push(`${m.id}: keywords ${m.keywords.length}`); }

// coverage: features folders (level1, level2), controllers
const FEAT = 'backend/src/Application/Features/';
const featFiles = ALL.filter(f => f.startsWith(FEAT));
const groups = {};
for (const f of featFiles) {
  const parts = f.slice(FEAT.length).split('/');
  const key = parts.length >= 3 ? parts[0] + '/' + parts[1] : parts[0] + '/(root files)';
  (groups[key] = groups[key] || { total: 0, cov: 0, files: [] }).total++;
  if (covered.has(f)) groups[key].cov++; else groups[key].files.push(f);
}
const unassigned = [];
const partial = [];
for (const [k, g] of Object.entries(groups)) {
  if (g.cov === 0) unassigned.push(FEAT + k);
  else if (g.cov < g.total) partial.push({ folder: FEAT + k, uncovered: g.files });
}
const uncoveredCtrls = ctrlFiles.filter(f => !ctrlAssigned.has(f));
unassigned.push(...uncoveredCtrls);
// also uncovered files inside partially-covered folders
for (const p of partial) unassigned.push(...p.uncovered);
const lvl1 = [...new Set(featFiles.map(f => f.slice(FEAT.length).split('/')[0]))];
const lvl1Cov = lvl1.filter(d => featFiles.some(f => f.startsWith(FEAT + d + '/') && covered.has(f)));
const multi = [...ctrlAssigned].filter(([, v]) => v.length > 1).map(([k, v]) => `${k.replace(CTRL_ROOT, '')} -> ${v.join(', ')}`);
const stats = {
  module_count: out.length,
  feature_top_folders: { total: lvl1.length, assigned: lvl1Cov.length },
  feature_subfolders: { total: Object.keys(groups).length, fully_assigned: Object.values(groups).filter(g => g.cov === g.total).length, partially: partial.length, unassigned: Object.values(groups).filter(g => g.cov === 0).length },
  feature_files: { total: featFiles.length, assigned: featFiles.filter(f => covered.has(f)).length },
  controllers: { total: ctrlFiles.length, assigned: ctrlFiles.length - uncoveredCtrls.length },
  domain_entity_files: { total: ALL.filter(f => f.startsWith('backend/src/Domain/Entities/')).length, assigned: ALL.filter(f => f.startsWith('backend/src/Domain/Entities/') && covered.has(f)).length },
  background_jobs: { total: ALL.filter(f => f.startsWith('backend/src/Infrastructure/Services/BackgroundJobs/')).length, assigned: ALL.filter(f => f.startsWith('backend/src/Infrastructure/Services/BackgroundJobs/') && covered.has(f)).length },
  controllers_shared_by_multiple_modules: multi,
};
const doc = {
  repo: 'vlink-group/vlink-nexora', branch: BRANCH, commit: COMMIT, generated: new Date().toISOString().slice(0, 10),
  notes: [
    'All paths are relative to the repo root. be_paths entries are directories, files or globs ({a,b} alternation, * within a segment); every entry was verified to match >=1 file at this commit.',
    'Pos/Orders (137 files) is the shared core of POS; several POS modules point at specific Commands/Queries sub-folders inside it while pos-front-desk-tickets owns the whole folder.',
    'api_routes are built from [Route] + [Http*] attributes. Controllers without [Route] inherit api/v1/[controller] from ApiControllerBase (e.g. AuthenticationController -> /api/v1/authentication, UserProfileController -> /api/v1/userprofile, partial AdminController files -> /api/v1/admin). No route-token transformer/LowercaseUrls is configured; ASP.NET route matching is case-insensitive. For controllers shared by modules only the relevant first path segments are listed.',
    'SignalR hubs: /hubs/community-chat and /hubs/pos-payment (mapped in Web/Program.cs). Twilio ConversationRelay WebSocket handlers live in Web/WebSockets.',
    'frontend/ in this repo is a separate Vite + React + shadcn SPA (package name vite_react_shadcn_ts): the VLINKPAY Admin portal (src/pages/admin) plus the legacy public website (Homepage, Blog, Contact). The main merchant/staff/customer app is a different repo (vlink-nexora-fe).',
    'No POS booking deposit logic exists in the backend at this commit: "Deposit" only appears in Community extra shifts (deposit proof), community group deposit policy and TaxIQ deposit schedules.',
  ],
  ...(reviewIds ? { review_webapp: true, review_ids: reviewIds } : {}),
  stats, modules: out, unassigned,
};
fs.writeFileSync(OUT, JSON.stringify(doc, null, 2), reviewIds ? {flag: 'wx', encoding: 'utf8'} : 'utf8');
console.log(JSON.stringify(stats, null, 1));
console.log('PARTIAL folders:', partial.map(p => `${p.folder} (${p.uncovered.length} uncovered)`).join('\n'));
console.log('UNASSIGNED:', unassigned.join('\n'));
console.log('UNCOV DOMAIN/CFG:', ALL.filter(f => /^backend\/src\/(Domain\/Entities|Infrastructure\/Data\/Configurations)\//.test(f) && !covered.has(f)).join('\n'));
console.log('WARN:\n' + warn.join('\n'));

