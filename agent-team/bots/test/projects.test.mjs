// The bots are roles: one set of them serves every project, and what belongs to a project comes from its two files.
import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { listProjects, readProject } from '../../core/projects.mjs'
import { fixture } from '../../../listener/gd2-native/test/support.mjs'
import { loadFix } from '../context.mjs'
import { changedFiles } from '../job.mjs'
import { makeTickets } from '../listener.mjs'
import { watch } from '../release.mjs'
import { turn } from '../run.mjs'
import { syncMirror } from '../tg-triage.mjs'
import { addProject, CLEAR, DONE, note, place, PLAN, png, setup } from './support.mjs'

const json = value => JSON.stringify(value)
const refused = pattern => error => error.code === 'project' && pattern.test(error.message) || assert.fail(error.message)
const HERE = fileURLToPath(new URL('../..', import.meta.url))

/** A project of another kind: other folders, other commands, nothing to install, tests somewhere else. */
const OTHER = { tep: { duoc_sua: 'app/[a-z_/]+\\.py', kiem_thu_moi: 'spec/[a-z_]+\\.py', bo_qua: '\\.venv|__pycache__' }, cai_dat: null, chuan_bi: [], kiem_tra: [{ ten: 'test', lenh: ['make', 'test'] }] }

describe('projects', { concurrency: 4 }, () => {
test('the same bots work for two projects, each with its own source, rules, words and history', async t => {
  const second = fixture({ 'app/a.py': 'a = 1\n', 'spec/old.py': '# old\n', 'README.md': 'Đọc\n' }), asked = []
  t.after(second.close)
  const s = await setup(t, {
    propose: ({ ticketDir: d }) => place(d, { 'PLAN.json': json(existsSync(join(d, 'nguon/app/a.py')) ? { ...PLAN, findings: [{ path: 'app/a.py', observation: 'x' }] } : PLAN) }),
    fix: ({ ticketDir: d }) => place(d, { 'evidence/before.png': png(1), 'evidence/after.png': png(2), 'journal/buoc-01.md': note('Đã sửa'), 'RESULT.json': json(DONE),
      ...(existsSync(join(d, 'repo/app/a.py')) ? { 'repo/app/a.py': 'a = 10\n', 'repo/spec/new.py': '# new\n' } : { 'repo/src/a.tsx': 'const a = 10;\nconst b = 2;\n' }) }),
  }, { token: project => 'key of ' + project.ma, sync: o => syncMirror({ ...o, token: '', remote: o.remote.endsWith('/kho.git') ? second.remote : s.remote }),
    github: async (request, token) => { asked.push([request.op, request.project.repo, token]); return request.op === 'deliver' ? { status: 'done', pr: 9, head: 'h' } : { status: 'open', head: 'h', reasons: [] } } })
  addProject(s.ctx.home, 'kho', OTHER, 'Kho dùng Python.')
  const { team } = s, ids = ['demo', 'kho'].map(du_an => team.create('owner', { du_an, so: 7, tieu_de: 'Sai số', noi_dung: 'Sai số' }).id) // the same number in both
  const go = (bot, more) => turn(s.ctx, bot, bot, more), both = state => assert.deepEqual(ids.map(id => team.get(id).trang_thai), [state, state])
  for (const id of ids) team.event('ba', id, 'ro-viec', CLEAR, team.claim('ba', 'ba').key)
  await go('dev'); await go('dev')
  both('cho-duyet')
  for (const id of ids) team.event('owner', id, 'duyet')
  for (const [i, id] of ids.entries()) team.event('dieu-phoi', id, 'giao-may', { may: 'M' + i, model: 'm@high' }, team.claim('dieu-phoi', 'dp').key)
  assert.deepEqual(['M0', 'M1'].map(may => { team.beat(may); return may }).map((_, i) => [team.machines()[i].du_an, team.machines()[i].dang_lam]), [['demo', 7], ['kho', 7]])
  for (const may of ['M0', 'M1']) await go('dev', { may })
  both('dang-kiem')
  assert.deepEqual(Object.keys(loadFix(s.ctx, team.get(ids[1])).files), ['app/a.py', 'spec/new.py'])
  await go('qa'); await go('qa')
  await go('giao'); await go('giao')
  both('cho-merge')
  await watch(s.ctx)
  assert.deepEqual(asked, ['deliver', 'look'].flatMap(op => ['demo', 'kho'].map(ma => [op, 'To-Chuc/' + ma, 'key of ' + ma])))
  const prompts = Map.groupBy(s.calls, call => call.prompt.includes('To-Chuc/kho#7') ? 'kho' : 'demo')
  for (const [ma, calls] of prompts) {
    assert.deepEqual(calls.map(call => call.name), ['propose', 'fix', 'accept'])
    for (const { prompt } of calls) assert.ok(prompt.includes(`# Dự án: Dự án ${ma}`) && prompt.includes(`https://${ma}.example/`) && prompt.includes('Kho dùng Python.') === (ma === 'kho') && !/microbig/i.test(prompt), ma)
  }
  assert.deepEqual([s.commands.filter(command => command === 'make test').length, s.commands.filter(command => command === 'npm run build').length], [2, 2], 'DEV and Release, with the commands of the project')
  for (const ma of ['demo', 'kho']) {
    const folder = join(s.ctx.home, 'projects', ma)
    assert.deepEqual(JSON.parse(readFileSync(join(folder, 'journal/config.json'), 'utf8')).project, ma)
    assert.equal(JSON.parse(readFileSync(join(folder, 'progress/dev/ticket-7.json'), 'utf8')).ticket_ref, `To-Chuc/${ma}#7`)
  }
})

test('trouble with one project does not hold up another', async t => {
  const s = await setup(t, {}, { github: async ({ project }) => project.repo === 'To-Chuc/kho' ? { status: 'error', code: 'github_401' } : { status: 'done', number: 50 } })
  addProject(s.ctx.home, 'kho')
  for (const [ma, du_an] of [['tg:1', 'mat'], ['tg:2', 'kho'], ['tg:3', 'demo']]) {
    s.team.setChannel('owner', { ma, du_an })
    s.team.received('tg', [{ kenh: ma, ma: '1', nguoi: '7', noi_dung: 'Lỗi' }], '1')
    s.team.sort(ma, '1', 'tao', { nhom: '1', tieu_de: 'Lỗi' })
  }
  await assert.rejects(makeTickets(s.ctx), refused(/"mat"/))
  assert.deepEqual(s.team.list().map(ticket => [ticket.du_an, ticket.so]), [['demo', 50]])
  assert.match(s.told()[0][1], /^github kho: 401/)
  // A ticket whose project is gone goes to the Owner like any other failure.
  const { id } = s.team.create('owner', { du_an: 'mat', so: 1, tieu_de: 'x', noi_dung: 'x' }), failures = new Map()
  const first = s.team.claim('ba', 'khac') // the one of demo is somebody else's
  assert.equal(first.ticket.du_an, 'demo')
  for (let i = 0; i < 3; i++) await turn(s.ctx, 'ba', 'ba', { failures })
  assert.deepEqual([s.team.get(id).trang_thai, /Không có hồ sơ/.test(s.team.history(id).at(-1).du_lieu.cau_hoi)], ['cho-owner', true])
})

test('a profile with a mistake is refused with its place, and the list still shows the others', async t => {
  const { ctx: { home } } = await setup(t)
  for (const [change, what] of [[{ repo: 'x' }, /: repo/], [{ trang_that: 'http://a.example/' }, /trang_that/], [{ tep: { duoc_sua: '(' } }, /duoc_sua/], [{ tep: {} }, /duoc_sua/], [{ kiem_tra: [] }, /kiem_tra/], [{ chuan_bi: ['npm ci'] }, /chuan_bi/],
    [{ cai_dat: { khoa: '../x', can: ['a'], lenh: ['a'], ra: 'b' } }, /cai_dat/], [{ phat_hanh: null }, /phat_hanh/], [{ ma_repo: '1' }, /ma_repo/]]) {
    addProject(home, 'sai', change)
    assert.throws(() => readProject(home, 'sai'), refused(what))
  }
  for (const ma of ['../demo', 'Demo', '', undefined, null]) assert.throws(() => readProject(home, ma), refused(/Không có hồ sơ/))
  assert.deepEqual(listProjects(home).map(({ ma, loi }) => [ma, Boolean(loi)]), [['demo', false], ['microbig', false], ['sai', true]])
  addProject(home, 'microbig')
  assert.equal(readProject(home, 'microbig').repo, 'To-Chuc/microbig', 'the private profile comes first')
})

test('only what the project allows counts as a change', t => {
  const dir = mkdtempSync(join(tmpdir(), 'changed-')), rules = { bo_qua: /^(?:out|[^/]+\.log)$/, kiem_thu_moi: /^spec\/\w+\.py$/, tu_sinh: /^AGENTS\.md$/ }
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  place(dir, { 'app/a.py': 'a = 2\n', 'out/x.py': 'x', 'run.log': 'x', 'AGENTS.md': 'x', 'spec/new.py': '# new\n', '.git/config': 'x' })
  const tree = new Map([['app/a.py', { mode: '100644', sha: 'x' }], ['out/kept.py', { mode: '100644', sha: 'y' }]])
  assert.deepEqual(Object.keys(changedFiles(dir, tree, ['app/a.py'], rules)).sort(), ['app/a.py', 'spec/new.py'])
  const no = (scope, more, code) => { place(dir, more); assert.throws(() => changedFiles(dir, tree, scope, rules), error => error.code === code || assert.fail(error.message)) }
  no([], {}, 'scope')
  no(['app/a.py'], { 'app/new.py': 'x' }, 'scope')
  tree.set('app/new.py', { mode: '100644', sha: 'z' })
  no(['app/a.py', 'app/new.py'], { 'app/new.py': 'a\0b' }, 'file_content')
  tree.set('app/gone.py', { mode: '100644', sha: 'z' })
  no(['app/a.py', 'app/new.py'], { 'app/new.py': 'ok' }, 'scope')
})

test('no role and no bot knows a project by name; the old code comes in through one door', () => {
  const files = ['bots', 'bots/channels', 'core', 'roles', 'step-journal'].flatMap(folder => readdirSync(join(HERE, folder), { withFileTypes: true }).filter(entry => entry.isFile()).map(entry => folder + '/' + entry.name))
  assert.deepEqual(files.filter(name => /microbig|gd2-native/i.test(name + readFileSync(join(HERE, name), 'utf8'))), ['bots/tg-triage.mjs'])
  for (const name of files.filter(name => name.startsWith('roles/'))) assert.doesNotMatch(readFileSync(join(HERE, name), 'utf8'), /\bnpm\b|https?:\/\/(?!127)|GĐ[123]/, name)
})
})
