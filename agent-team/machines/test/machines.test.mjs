// The worker machines (#115): the real gate over HTTP, the real program of the machine, and an Agent that is played.
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { EventEmitter } from 'node:events'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { request } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { fix } from '../../bots/dev.mjs'
import { DONE, note, place, png, setup, wait } from '../../bots/test/support.mjs'
import { openTeam } from '../../core/team.mjs'
import { plan } from '../autostart.mjs'
import { sleepOff } from '../checks.mjs'
import { desk as makeDesk, gateAddress, gateServer, tend } from '../gate.mjs'
import { guide, installCommand } from '../guide.mjs'
import { handsOf } from '../hands.mjs'
import { childrenOf } from '../main.mjs'
import { put, safePath, WIRE } from '../pack.mjs'
import { CODE_LIFE, newSecret, openMachines } from '../registry.mjs'
import { PAGE, trySample } from '../sample.mjs'
import { accounts, choose, readAccounts, shortened } from '../accounts.mjs'
import { orcaHands } from '../orca.mjs'
import { call, folder, work } from '../worker.mjs'

const GOOD = [{ ma: 'dia', ten: 'Ổ đĩa', dat: true, bat_buoc: true, ghi_chu: '' }, { ma: 'ngu', ten: 'Ngủ', dat: null, bat_buoc: false, ghi_chu: '' }]
const BAD = [{ ...GOOD[0], dat: false, ghi_chu: 'Còn 2 GB' }], REAL = { ten_may: 'PC-1', he: 'linux', he_dieu_hanh: 'Linux 6', tai_khoan: 'agent', dia_con: 50, orca: '', ai: 'Codex' }
const until = async (check, what, ms = 20000) => { for (const end = Date.now() + ms; Date.now() < end; await wait(30)) { const value = await check(); if (value) return value } throw new Error('timeout: ' + what) }
/** `close`: what still holds files in there. */
const temp = (t, close = () => {}) => { const dir = mkdtempSync(join(tmpdir(), 'may-')); t.after(() => { close(); rmSync(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }) }); return dir }
function registry(t) { const open = [], dir = temp(t, () => open.forEach(one => one.close())), machines = openMachines(join(dir, 'machines.sqlite')); open.push(machines); return { dir, machines, open } }
const one = (machines, ten) => machines.list().find(item => item.ten === ten)
/** A machine that was installed. Returns its key. */
function installed(machines, ten = 'A', kiem = GOOD) {
  const khoa = newSecret()
  machines.enrol({ ma: machines.add({ ten, he: 'linux' }), khoa, that: REAL, kiem })
  return khoa
}
const ready = (machines, ten = 'A') => { const khoa = installed(machines, ten); machines.approve(ten); machines.tested(ten, { dat: true }); return khoa }

test('the install command works once, for one machine, for fifteen minutes, and not after it was cancelled', t => {
  const { machines } = registry(t), now = Date.now(), give = (ma, at = now) => machines.enrol({ ma, khoa: newSecret(), that: REAL, kiem: GOOD }, at)
  const code = machines.add({ ten: 'Máy A', he: 'linux' }, now)
  assert.ok(!JSON.stringify([machines.list(), machines.history('Máy A')]).includes(code), 'the code is shown once only')
  assert.throws(() => give(newSecret()), /đã dùng, đã hủy hoặc quá 15 phút/)
  assert.equal(give(code, now + CODE_LIFE - 1), 'Máy A')
  assert.throws(() => give(code), /đã dùng/)
  const late = machines.add({ ten: 'B', he: 'windows' }, now)
  assert.throws(() => give(late, now + CODE_LIFE), /quá 15 phút/)
  const again = machines.add({ ten: 'B', he: 'windows' }, now)
  assert.throws(() => give(late), /đã dùng/, 'a new command ends the one before')
  machines.cancel('B')
  assert.throws(() => give(again), /đã hủy/)
  assert.equal(one(machines, 'B').trang_thai, 'da-go')
})

test('a machine gets work only after its own checks, the approval and the sample', t => {
  const { machines } = registry(t), khoa = installed(machines, 'A', BAD)
  assert.equal(machines.byKey(khoa).trang_thai, 'cho-duyet')
  assert.throws(() => machines.approve('A'), /chưa đạt: Ổ đĩa/)
  machines.seen('A', { kiem: GOOD })
  machines.approve('A')
  assert.equal(one(machines, 'A').trang_thai, 'dang-thu')
  machines.tested('A', { dat: false, ly_do: 'Không chụp được ảnh.' })
  assert.deepEqual([one(machines, 'A').trang_thai, one(machines, 'A').thu.ly_do], ['thu-loi', 'Không chụp được ảnh.'])
  machines.approve('A')
  machines.tested('A', { dat: true })
  assert.equal(one(machines, 'A').trang_thai, 'san-sang')
  machines.recheck('A')
  assert.equal(machines.seen('A', { kiem: GOOD }).trang_thai, 'dang-thu', 'checked again means tried again')
  machines.tested('A', { dat: true })
  machines.seen('A', { kiem: BAD })
  assert.equal(one(machines, 'A').trang_thai, 'thu-loi', 'a machine that is no longer fit stops by itself')
})

test('a name is one machine: a second one is refused, a reinstalled one takes over and the old key ends', t => {
  const { machines } = registry(t), old = installed(machines)
  assert.throws(() => machines.add({ ten: 'A', he: 'linux' }), /Đã có máy tên/)
  assert.throws(() => machines.add({ ten: 'a', he: 'linux', thay: true }), /Đã có máy tên "A"/)
  machines.add({ ten: 'A', he: 'linux', thay: true })
  assert.equal(machines.byKey(old), null)
  ready(machines, 'B')
  assert.throws(() => machines.add({ ten: 'B', he: 'linux', thay: true }), /Gỡ máy đó trước/, 'it may hold work')
  for (const ten of ['', '../x', 'a/b', 'x'.repeat(41), 'a\nb', null]) assert.throws(() => machines.add({ ten, he: 'linux' }), /Tên máy/)
  assert.throws(() => machines.add({ ten: 'C', he: 'dos' }), /Windows, Linux hoặc macOS/)
})

test('keys are kept as hashes and a silence is written down', t => {
  const { dir, machines } = registry(t), khoa = ready(machines), now = Date.now()
  machines.seen('A', {}, now + 30000)
  machines.seen('A', {}, now + 200000)
  assert.deepEqual(machines.history('A').filter(item => item.viec === 'noi-lai').map(item => item.noi_dung), ['170000'])
  assert.ok(![...readFileSync(join(dir, 'machines.sqlite')).toString('latin1'), ...(existsSync(join(dir, 'machines.sqlite-wal')) ? readFileSync(join(dir, 'machines.sqlite-wal')).toString('latin1') : '')].join('').includes(khoa))
  assert.ok(machines.list().every(item => !('khoa' in item) && !('ma' in item)))
})

test('files of a machine cannot leave the folder, reach .git or go through a link', t => {
  for (const path of ['../a', 'a/../../b', '/etc/passwd', 'C:/x', 'a\\b', '.git/config', 'repo/.GIT/hooks/x', 'repo/git~1/x', 'a//b', '', 'a/.', 'nul', 'a/con.txt', 'a.', 'x\u202ey', 'a:b', 7, null]) assert.equal(safePath(path), false, String(path))
  for (const path of ['RESULT.json', 'repo/src/[id]/trang chủ.tsx', 'repo/.gitignore', 'repo/.github/a.yml']) assert.equal(safePath(path), true, path)
  const dir = temp(t), outside = temp(t), x = Buffer.from('x').toString('base64')
  assert.throws(() => put(dir, { tep: [['ok.txt', x, 0], ['../bad', x, 0]] }), /Đường dẫn không được nhận/)
  assert.equal(existsSync(join(dir, 'ok.txt')), false, 'all or nothing')
  try { symlinkSync(outside, join(dir, 'link'), 'junction') } catch { return t.skip('no links here') }
  assert.throws(() => put(dir, { tep: [['link/a.txt', x, 0]] }), /liên kết/)
  assert.throws(() => put(dir, { xoa: ['link/a.txt'] }), /liên kết/)
  assert.equal(existsSync(join(outside, 'a.txt')), false)
})

test('the gate only listens on this computer or on Tailscale', () => {
  assert.equal(gateAddress({ dia_chi: '100.64.0.1', cong: 8790 }).url, 'http://100.64.0.1:8790')
  assert.equal(gateAddress({ dia_chi: '127.0.0.1', cong: 8790, url: 'https://may.example.com' }).url, 'https://may.example.com')
  for (const dia_chi of ['0.0.0.0', '192.168.1.5', '100.128.0.1', '8.8.8.8', '::', undefined]) assert.throws(() => gateAddress({ dia_chi, cong: 8790 }), /Tailscale/)
  assert.throws(() => gateAddress({ dia_chi: '127.0.0.1', cong: 80 }), /1024/)
})

/** The gate on a free port. */
async function gate(t, machines) {
  const errors = [], desk = makeDesk({ machines, log: text => errors.push(text) }), server = gateServer({ machines, desk, log: text => errors.push(text) })
  await new Promise(done => server.listen(0, '127.0.0.1', done))
  t.after(() => { server.closeAllConnections(); server.close(); assert.deepEqual(errors, []) })
  return { desk, url: `http://127.0.0.1:${server.address().port}` }
}

test('without a key the gate says nothing, and a removed machine is turned away', async t => {
  const { machines } = registry(t), { url } = await gate(t, machines), khoa = ready(machines)
  for (const [method, path] of [['POST', '/nhip'], ['GET', '/viec/1-1'], ['POST', '/viec/1-1'], ['GET', '/may']]) {
    await assert.rejects(call({ url }, method, path, method === 'POST' ? {} : undefined), { status: 401 })
    await assert.rejects(call({ url, khoa: newSecret() }, method, path, method === 'POST' ? {} : undefined), { status: 401 })
  }
  assert.equal((await call({ url, khoa }, 'POST', '/nhip', {})).trang_thai, 'san-sang')
  await assert.rejects(call({ url, khoa }, 'GET', '/viec/1-1'), { status: 410 })
  machines.remove('A')
  machines.removed('A')
  await assert.rejects(call({ url, khoa }, 'POST', '/nhip', {}), { status: 401 })
  const response = await fetch(url + '/ghi-ten', { method: 'POST', body: 'not gzip' })
  assert.equal(response.status, 400)
  const bomb = await fetch(url + '/ghi-ten', { method: 'POST', body: Buffer.alloc(300 << 10) }).catch(() => ({ status: 400 }))
  assert.equal(bomb.status, 400)
})

test('the program a machine downloads is complete: it starts without the rest of the repository', async t => {
  const { machines } = registry(t), { url } = await gate(t, machines), home = temp(t), script = join(home, 'cai-may.mjs'), code = machines.add({ ten: 'A', he: 'windows' })
  writeFileSync(script, Buffer.from(await (await fetch(url + '/cai.mjs')).arrayBuffer()))
  const env = { ...process.env, AGENT_TEAM_MAY_HOME: join(home, 'may'), AGENT_TEAM_ORCA: join(home, 'none'), PATH: '', Path: '', MICROBIG_GIT: join(home, 'none'), HOME: home, USERPROFILE: home, APPDATA: home, GD2_PLAYWRIGHT_CLI: '', AGENT_TEAM_MAY_AUTOSTART: '0' }
  const started = spawn(process.execPath, [script, url, code], { env }), said = []
  for (const stream of [started.stdout, started.stderr]) stream.on('data', data => said.push(data))
  await new Promise(done => started.on('close', done))
  const text = Buffer.concat(said).toString('utf8')
  assert.match(text, /CHƯA ĐẠT\s+Git/)
  assert.match(text, /Đã ghi tên máy "A"/)
  assert.ok(!text.includes(code))
  const found = one(machines, 'A')
  assert.deepEqual([found.trang_thai, found.du_dieu_kien, found.kiem.find(item => item.ma === 'git').dat], ['cho-duyet', false, false], 'Admin shows what is missing')
  assert.equal(machines.byKey(JSON.parse(readFileSync(join(home, 'may', 'may.json'), 'utf8')).khoa).ten, 'A')
})

/** One machine that works, in this process: it asks the gate for its job and does it with `agent`. */
function machine(t, link, agent) {
  const root = temp(t), state = { stop: false, now: null, dirs: [] }
  state.loop = (async () => {
    for (let last; !state.stop; await wait(20)) {
      const { viec } = await call(link, 'POST', '/nhip', {}).catch(() => ({}))
      if (viec && viec !== last) { const stop = state.now = new AbortController(); last = await work(link, viec, { every: 60, stop, hands: folder(root, async options => { state.dirs.push(options.ticketDir); return agent(options) }) }).then(done => done ? viec : null, () => null) }
    }
  })()
  t.after(async () => { state.stop = true; state.now?.abort(); await state.loop })
  return Object.assign(state, { root })
}
/** The gate on one side and DEV on the other, joined as by the channel of two processes. */
function channel(desk, ten) {
  const child = new EventEmitter()
  child.send = message => {
    const { viec, huy } = structuredClone(message)
    if (viec) desk.give(ten, viec, { events: su_kien => child.emit('message', { id: viec.id, su_kien }), answer: answer => child.emit('message', { id: viec.id, ...answer }) })
    if (huy) desk.drop(ten, huy)
  }
  return child
}
const saved = async (dir, name) => until(() => existsSync(join(dir, 'journal', name + '.ok')) || existsSync(join(dir, 'journal', name + '.sua')) && assert.fail(readFileSync(join(dir, 'journal', name + '.sua'), 'utf8')), name + ' saved')

test('a ticket is fixed on another machine: no key goes there, its steps are saved here, and nothing stays there', async t => {
  const s = await setup(t), { machines } = registry(t), { desk, url } = await gate(t, machines), khoa = ready(machines), seen = {}
  const far = machine(t, { url, khoa }, async options => {
    const { ticketDir: d, prompt, onProgress } = options
    Object.assign(seen, { prompt, git: spawnSync('git', ['log', '--oneline'], { cwd: join(d, 'repo'), encoding: 'utf8' }).stdout, before: readFileSync(join(d, 'repo', 'src', 'a.tsx'), 'utf8'), env: Object.keys(options) })
    onProgress({ action: 'shell', detail: 'đang tìm lỗi' })
    place(d, { 'evidence/before.png': png(1), 'repo/src/a.tsx': 'const a = 9;\nconst b = 2;\n', 'journal/buoc-01.md': note('Tìm ra lỗi') })
    await saved(d, 'buoc-01')
    place(d, { 'repo/src/a.tsx': 'const a = 10;\nconst b = 2;\n', 'evidence/after.png': png(2), 'journal/buoc-02.md': note('Đã sửa'), 'RESULT.json': JSON.stringify(DONE) })
    await saved(d, 'buoc-02')
    return { usage: { tokens_in: 7, tokens_out: 3 } }
  })
  const id = s.toFix()
  s.ctx.deps.agent = handsOf(channel(desk, 'A'))
  await fix(s.ctx, s.dev())
  const ticket = s.team.get(id), kept = JSON.parse(readFileSync(join(s.ctx.home, 'fixes', ticket.ban_sua.split('@')[0] + '.json'), 'utf8'))
  assert.equal(ticket.trang_thai, 'dang-kiem')
  assert.deepEqual([kept.files, kept.buoc], [{ 'src/a.tsx': 'const a = 10;\nconst b = 2;\n' }, 2])
  assert.ok(seen.prompt.includes(far.dirs[0]) && !seen.prompt.includes(join(s.ctx.cfg.data, 'work')), 'the paths are those of the machine')
  assert.equal(seen.before, 'const a = 1;\nconst b = 2;\n')
  assert.match(seen.git, /main/)
  await until(() => !existsSync(far.dirs[0]), 'the folder of the job is gone')
  assert.match(readFileSync(s.ctx.cfg.usage, 'utf8'), /"tokens_in":7/)
})

test('a machine that is switched off in the middle goes on with what had arrived', async t => {
  const s = await setup(t), { machines } = registry(t), { desk, url } = await gate(t, machines), link = { url, khoa: ready(machines) }, root = temp(t), id = s.toFix()
  s.ctx.deps.agent = handsOf(channel(desk, 'A'))
  const fixed = fix(s.ctx, s.dev())
  const { viec } = await until(async () => { const answer = await call(link, 'POST', '/nhip', {}); return answer.viec && answer }, 'the job')
  const stop = new AbortController()
  // The first try saves a step and is then gone without a word, as after a power cut.
  await Promise.race([work(link, viec, { every: 60, stop, hands: folder(join(root, '1'), async ({ ticketDir: d }) => {
    place(d, { 'evidence/before.png': png(1), 'repo/src/a.tsx': 'const a = 5;\nconst b = 2;\n', 'journal/buoc-01.md': note('Nửa chừng') })
    await saved(d, 'buoc-01')
    stop.abort()
    await wait(3000)
  }) }), until(() => stop.signal.aborted, 'the first try')])
  let found
  assert.equal((await call(link, 'POST', '/nhip', {})).viec, viec, 'the same job is offered again')
  await work(link, viec, { every: 60, hands: folder(join(root, '2'), async ({ ticketDir: d }) => {
    found = [readFileSync(join(d, 'repo', 'src', 'a.tsx'), 'utf8'), existsSync(join(d, 'journal', 'buoc-01.ok')), spawnSync('git', ['show', 'HEAD:src/a.tsx'], { cwd: join(d, 'repo'), encoding: 'utf8' }).stdout]
    place(d, { 'repo/src/a.tsx': 'const a = 10;\nconst b = 2;\n', 'evidence/after.png': png(2), 'RESULT.json': JSON.stringify(DONE) })
  }) })
  await fixed
  assert.deepEqual(found, ['const a = 5;\nconst b = 2;\n', true, 'const a = 1;\nconst b = 2;\n'], 'the code so far, and main to compare with')
  assert.equal(s.team.get(id).trang_thai, 'dang-kiem')
})

test('stopping the ticket stops the Agent on the machine, and an error there is told as it was', async t => {
  const s = await setup(t), { machines } = registry(t), { desk, url } = await gate(t, machines), dir = join(temp(t), 'x'), link = { url, khoa: ready(machines) }
  mkdirSync(join(dir, 'repo'), { recursive: true })
  const hands = handsOf(channel(desk, 'A')), abort = new AbortController(), options = { ticketDir: dir, model: 'gpt@high', effort: 'high', prompt: dir }
  let stopped = false
  const far = machine(t, link, ({ signal, prompt }) => prompt.endsWith('hết') ? Promise.reject(Object.assign(new Error('rate_limited'), { quota: true, resetAt: 5 }))
    : new Promise((_, fail) => signal.addEventListener('abort', () => { stopped = true; fail(new Error('cancelled')) })))
  const running = hands({ ...options, signal: abort.signal })
  await until(() => far.dirs.length, 'started')
  abort.abort()
  await assert.rejects(running, /cancelled/)
  await until(() => stopped, 'the Agent was stopped')
  await assert.rejects(hands({ ...options, prompt: 'hết' }), { message: 'rate_limited', quota: true, resetAt: 5 })
  await assert.rejects(hands({ ...options, model: 'deepseek:x' }), { reason: /không chạy được model deepseek:x/ })
  assert.ok(s)
})

test('what a machine sends outside its places is refused and changes nothing', async t => {
  const { machines } = registry(t), { desk, url } = await gate(t, machines), link = { url, khoa: ready(machines) }, other = { url, khoa: ready(machines, 'B') }, dir = temp(t)
  place(dir, { 'context/request.md': 'a', 'repo/a.txt': 'a' })
  desk.give('A', { id: 'v1', dir, model: 'm', effort: 'high', prompt: '', cai_dat: null, chuan_bi: [], bo_qua: '^(?:node_modules)$' }, { events() {}, answer() {} })
  const { luot } = await call(link, 'GET', '/viec/v1')
  let sequence = 0
  const x = Buffer.from('x').toString('base64'), send = (tep, more, at = link) => call(at, 'POST', '/viec/v1', { luot, so: ++sequence, tep, ...more })
  for (const path of ['context/request.md', 'repo/node_modules/a/index.js', 'repo/.git/config', '../x', 'journal/buoc-01.ok', 'APPROVED.json']) await assert.rejects(send([[path, x, 0]]), { status: 400 }, path)
  await assert.rejects(send([], { xoa: ['context/request.md'] }), { status: 400 })
  await assert.rejects(send([['repo/a.txt', x, 0]], {}, other), { status: 410 }, 'the job of another machine')
  assert.deepEqual([readFileSync(join(dir, 'context/request.md'), 'utf8'), readFileSync(join(dir, 'repo/a.txt'), 'utf8')], ['a', 'a'])
  await send([['repo/a.txt', x, 0], ['journal/buoc-01.md', x, 0]])
  assert.equal(readFileSync(join(dir, 'repo/a.txt'), 'utf8'), 'x')
})

/** The queue and the registry, with DEV of each machine only noted. */
function floor(t) {
  const { dir, machines, open } = registry(t), team = openTeam(join(dir, 'team.sqlite')), started = new Set(), tried = [], waits = new Map(), desk = makeDesk({ machines })
  open.push(team)
  const children = { has: ten => started.has(ten), start: ten => started.add(ten), stop: ten => started.delete(ten) }
  return { dir, machines, team, started, tried, desk, look: now => tend({ team, machines, desk, children, waits, sample: ten => tried.push(ten) }, now) }
}
function given(team, may) {
  const { id } = team.create('owner', { du_an: 'demo', so: 1, tieu_de: 'a', noi_dung: 'a' }), say = (bot, event, data) => { const claim = team.claim(bot, bot); team.event(bot, id, event, data, claim.key) }
  say('ba', 'ro-viec', { tom_tat: 'a', pham_vi: 'a', tieu_chi: ['a'], uu_tien: 2, do_kho: 'de' })
  say('dev', 'de-xuat', { main: 'a'.repeat(40), nguyen_nhan: 'a', cach_sua: 'a', tep: ['a.css'], ke_hoach: { checks: ['TC-1: a'] } })
  team.event('owner', id, 'duyet')
  if (!team.machines().some(machine => machine.ten === may)) team.beat(may)
  say('dieu-phoi', 'giao-may', { may, model: 'm@high' })
  return id
}

test('only a ready machine is offered to the coordinator; one that is tried gets the sample instead', t => {
  const f = floor(t)
  installed(f.machines)
  f.look()
  assert.deepEqual([f.team.machines(), [...f.started], f.tried], [[], [], []], 'not approved: unknown to the queue')
  f.machines.approve('A')
  f.look()
  assert.deepEqual([f.team.machines(), f.tried], [[], ['A']])
  f.machines.tested('A', { dat: true })
  f.look()
  assert.deepEqual([f.team.machines()[0].san_sang, f.team.machines()[0].on_dinh, [...f.started]], [true, true, ['A']])
  f.machines.recheck('A')
  f.look()
  assert.deepEqual([f.team.machines()[0].san_sang, [...f.started]], [false, []])
  assert.throws(() => given(f.team, 'A'), /chưa sẵn sàng/, 'also when the coordinator saw it a moment before')
})

test('removing a machine waits for the next saved step, moves the ticket, ends its key and keeps the history', async t => {
  const f = floor(t), khoa = ready(f.machines)
  f.look()
  const id = given(f.team, 'A'), dir = join(f.dir, 'job')
  place(dir, { 'journal/buoc-01.md': 'a' })
  f.desk.give('A', { id: 'v1', dir, bo_qua: '^(?!)' }, { events() {}, answer() {} })
  const { luot } = await f.desk.hand('A', 'v1')
  f.machines.remove('A')
  f.look()
  assert.deepEqual([f.team.get(id).trang_thai, one(f.machines, 'A').trang_thai, f.team.machines()[0].san_sang], ['dang-lam', 'dang-go', false])
  place(dir, { 'journal/buoc-01.ok': 'a' })
  f.desk.take('A', 'v1', { luot, so: 1 })
  f.look()
  assert.deepEqual([f.team.get(id).trang_thai, one(f.machines, 'A').trang_thai, f.machines.byKey(khoa), f.team.machines(), f.desk.has('A')], ['dang-chuyen', 'da-go', null, [], false])
  assert.deepEqual([f.team.history(id).at(-1).du_lieu.ly_do, f.team.history(id).at(-2).du_lieu.may], ['Owner gỡ máy A.', 'A'])
  assert.ok(f.machines.history('A').length > 4)
  const next = f.machines.add({ ten: 'A', he: 'linux' })
  assert.ok(next, 'the name is free again')
})

test('a removed machine that is away, or that the Owner does not want to wait for, loses its ticket at once', t => {
  for (const [ngay, later] of [[true, 0], [false, 61000]]) {
    const f = floor(t)
    ready(f.machines)
    f.look()
    const id = given(f.team, 'A')
    f.machines.remove('A', ngay)
    f.look(Date.now() + later)
    assert.deepEqual([f.team.get(id).trang_thai, one(f.machines, 'A').trang_thai], ['dang-chuyen', 'da-go'])
  }
})

test('the sample is judged by what is there, not by what the Agent says', async t => {
  const { machines } = registry(t), { desk, url } = await gate(t, machines), home = temp(t), khoa = ready(machines)
  const does = { good: true, picture: true }
  machine(t, { url, khoa }, async ({ ticketDir: d }) => {
    const ma = readFileSync(join(d, 'context', 'ma.txt'), 'utf8')
    place(d, { 'repo/trang.html': (does.mark || '') + (does.good ? PAGE.replace('Chưa sửa', ma) : PAGE), 'RESULT.json': JSON.stringify({ ma }), ...(does.picture ? { 'evidence/thu.png': png() } : { 'evidence/thu.png': 'not a picture' }) })
  })
  const go = () => trySample({ home, desk, ten: 'A', model: 'gpt', effort: 'low' })
  assert.deepEqual(await go(), { dat: true, ly_do: '' })
  does.mark = '\uFEFF'
  assert.match((await go()).ly_do, /đổi đầu tệp/)
  does.mark = ''
  does.picture = false
  assert.match((await go()).ly_do, /ảnh/i)
  does.good = false
  assert.match((await go()).ly_do, /chưa sửa đúng tệp/)
  assert.match((await trySample({ home, desk, ten: 'A', model: 'deepseek:x', effort: 'low' })).ly_do, /không chạy được model/)
})

test('a DEV that dies is started again after a pause, and its job is not left behind', async t => {
  const { machines } = registry(t), desk = makeDesk({ machines }), made = []
  ready(machines)
  const children = childrenOf({ desk, pause: 50, log() {}, start: () => { const child = Object.assign(new EventEmitter(), { connected: true, send() {}, kill() { child.killed = true } }); made.push(child); return child } })
  children.start('A')
  children.start('A')
  made[0].emit('message', { viec: { id: 'v1', dir: '.', bo_qua: '^(?!)' } })
  assert.equal(desk.has('A'), true)
  made[0].emit('exit', 1)
  children.start('A')
  assert.deepEqual([desk.has('A'), children.has('A'), made.length], [false, false, 1])
  await wait(80)
  children.start('A')
  assert.equal(made.length, 2)
  children.stop('A')
  assert.deepEqual([made[1].killed, children.has('A')], [true, false])
})

test('the real process of the gate starts DEV for a ready machine and ends it again', async t => {
  const s = await setup(t), home = s.ctx.home, machines = openMachines(join(home, 'machines.sqlite')), khoa = ready(machines), port = 20000 + Math.floor(Math.random() * 20000), said = []
  writeFileSync(join(home, 'cai-dat.json'), JSON.stringify({ home, models: join(home, 'models.json'), routes: s.ctx.cfg.routes, cong_may: { dia_chi: '127.0.0.1', cong: port } }))
  const child = spawn(process.execPath, [fileURLToPath(new URL('../../bots/run.mjs', import.meta.url)), join(home, 'cai-dat.json'), 'cong-may'], { stdio: ['ignore', 'pipe', 'pipe'] })
  for (const stream of [child.stdout, child.stderr]) stream.on('data', data => said.push(String(data)))
  const ended = new Promise(done => child.on('close', done)), link = { url: `http://127.0.0.1:${port}`, khoa }
  try {
    assert.equal((await until(() => call(link, 'POST', '/nhip', {}).catch(() => null), 'the gate')).trang_thai, 'san-sang')
    await until(() => s.team.machines().some(item => item.ten === 'A' && item.san_sang), 'the machine is offered')
    assert.equal(machines.gate().chay, true)
    const id = s.toFix()
    await until(() => s.team.get(id).nguoi_giu === 'dev-A', 'DEV of that machine took the ticket')
  } catch (error) { throw new Error(`${error.message}\n${said.join('')}`) } finally { child.kill(); await ended; machines.close() } // 'close' comes when DEV has ended too
})

test('each system has its eight steps, a command for its own shell, and an own way to start', () => {
  for (const he of ['windows', 'linux', 'macos']) {
    const steps = guide(he)
    assert.deepEqual(steps.map(step => step.so), [1, 2, 3, 4, 5, 6, 7, 8])
    assert.ok(steps.every(step => step.loi.length && step.lenh.every(item => item.cho && item.lenh)))
    assert.match(installCommand(he, 'http://100.64.0.1:8790', 'x'), he === 'windows' ? /^irm .*; node / : /^curl .* && node /)
    const { file, text } = plan(he, { node: '/a b/node', worker: '/a b/worker.mjs', home: '/home/x', uid: '501' })
    assert.ok(file.includes('agent-team-may') && text.includes('/a b/node') && text.includes('chay'))
  }
  assert.deepEqual([sleepOff.windows('AC: 0x00000000\nDC: 0x00000384'), sleepOff.windows('0x00000384 0x00000000'), sleepOff.windows('lỗi'), sleepOff.macos(' sleep                0 (x)'), sleepOff.macos(' sleep 10'), sleepOff.linux('masked'), sleepOff.linux('static')], [true, false, null, true, false, true, null])
})

/** Orca is played by fake-orca.mjs, with real worktrees. */
function played(t, given) {
  const dir = temp(t), file = join(dir, 'orca-state.json'), home = join(dir, 'may'), old = [process.env.AGENT_TEAM_ORCA, process.env.FAKE_ORCA]
  mkdirSync(home)
  writeFileSync(file, JSON.stringify({ accounts: { system: 10 }, selected: 'system', home, ...given }))
  Object.assign(process.env, { AGENT_TEAM_ORCA: fileURLToPath(new URL('fake-orca.mjs', import.meta.url)), FAKE_ORCA: file })
  t.after(() => { for (const [i, name] of ['AGENT_TEAM_ORCA', 'FAKE_ORCA'].entries()) if (old[i] === undefined) delete process.env[name]; else process.env[name] = old[i] })
  const said = [], off = []
  return { dir, home, said, off, hands: orcaHands({ home, every: 20, off: () => off, log: text => said.push(text) }), state: () => JSON.parse(readFileSync(file, 'utf8')), change: more => writeFileSync(file, JSON.stringify({ ...JSON.parse(readFileSync(file, 'utf8')), ...more })) }
}
const b64 = text => Buffer.from(text).toString('base64'), RESULT = { 'RESULT.json': '{}' }

test('through Orca a ticket has a worktree of its own, the result comes back, and nothing stays', async t => {
  const s = await setup(t), { machines } = registry(t), { desk, url } = await gate(t, machines), link = { url, khoa: ready(machines) }
  const f = played(t, { accounts: { system: 60, a1: 20, a2: 97 }, plays: [{ files: { 'evidence/before.png': png(1).toString('latin1'), ...RESULT }, ends: 'succeeded', says: 'Đã xong' }] })
  const dir = temp(t), events = []
  place(dir, { 'context/x.md': 'a', 'repo/src/a.txt': 'mới\r\n', 'repo/.gitattributes': '* text=auto eol=lf\n' })
  const ended = new Promise(done => desk.give('A', { id: 'v1', ten: 'demo-7', dir, model: 'codex:gpt@x', effort: 'high', prompt: 'Làm ở ' + dir, cai_dat: null, chuan_bi: [], bo_qua: '^(?!)' }, { events: list => events.push(...list), answer: done }))
  // The code it sent before the last stop: only its first version is part of the worktree, the rest shows as a change.
  desk.hand = (hand => async (...given) => ({ ...await hand.apply(desk, given), goc: [['src/a.txt', b64('cũ\r\n')], ['src/xoa.txt', b64('xóa')]] }))(desk.hand)
  let seen
  const open = f.hands.open
  f.hands.open = async (...given) => { const at = await open(...given); seen = { at, head: spawnSync('git', ['show', 'HEAD:repo/src/a.txt'], { cwd: at, encoding: 'utf8' }).stdout, files: spawnSync('git', ['ls-files'], { cwd: at, encoding: 'utf8' }).stdout.trim().split('\n') }; return at }
  const agent = f.hands.agent
  f.hands.agent = function (options) { seen.now = [readFileSync(join(seen.at, 'repo/src/a.txt'), 'utf8'), existsSync(join(seen.at, 'repo/src/xoa.txt')), existsSync(join(seen.at, 'context/x.md'))]; return agent.call(this, options) }
  assert.equal(await work(link, 'v1', { every: 40, hands: f.hands }), true)
  assert.deepEqual(await ended, { ket_qua: { usage: { model_calls: 0, tokens_in: 0, cache_hit_tokens: 0, tokens_out: 0, reasoning_tokens: 0 } } })
  assert.deepEqual([seen.head, seen.files, seen.now], ['cũ\r\n', ['repo/.gitattributes', 'repo/src/a.txt', 'repo/src/xoa.txt'], ['mới\r\n', false, true]], 'byte for byte')
  assert.ok(existsSync(join(dir, 'RESULT.json')))
  const now = f.state()
  assert.deepEqual([now.used, now.selected], [[['a1', 'codex', 'gpt@x', 'high']], 'system'], 'the account that has used least, and the choice of the person comes back')
  assert.ok(now.spec.includes(seen.at) && !now.spec.includes(dir) && now.spec.includes('browser.mjs'))
  assert.ok(events.some(event => /a1\*\*\*@ex/.test(event.detail)) && events.some(event => event.detail === 'Đã xong'))
  assert.deepEqual([existsSync(seen.at), spawnSync('git', ['branch', '--list', 'demo-7', 'demo-7-*'], { cwd: join(f.home, 'kho', 'demo'), encoding: 'utf8' }).stdout, f.said], [false, '', []])
  assert.ok(s)
})

test('an account that runs out hands the same worktree to the next one; when all are used up the ticket waits', async t => {
  const f = played(t, { accounts: { system: 96, a1: 10, a2: 30, a3: 5 }, plays: [{ files: { 'journal/buoc-01.md': 'một' }, ends: 'failed', says: 'You have hit your usage limit', uses: 100 }, { files: RESULT, ends: 'succeeded' }] })
  f.off.push('codex/a3')
  const dir = await f.hands.open({ ten: 'demo-8' }, [['repo/a.txt', b64('a'), 0]]), go = () => f.hands.agent({ ticketDir: dir, model: 'gpt', effort: 'low', prompt: 'x' })
  await go()
  assert.deepEqual(f.state().used.map(([account]) => account), ['a1', 'a2'])
  assert.match(f.state().spec, /làm tiếp từ đó/)
  rmSync(join(dir, 'RESULT.json'))
  f.change({ accounts: { system: 96, a1: 100, a2: 99, a3: 5 } })
  await assert.rejects(go(), { quota: true, resetAt: 2e12, reason: /Cả 3 tài khoản Codex .* sớm nhất làm mới/ })
  f.change({ accounts: { a1: 1 }, selected: 'a1', plays: [{ ends: 'failed', says: 'Không hiểu việc' }] })
  await assert.rejects(go(), { message: 'agent_stopped', reason: /Không hiểu việc/ })
  await assert.rejects(f.hands.agent({ ticketDir: dir, model: 'claude:x', prompt: 'x' }), { reason: /chưa đăng nhập Claude/ })
  await f.hands.close()
  assert.equal(existsSync(dir), false)
})

test('a question is shown, a stop ends the agent, and the next start clears what was left', async t => {
  const f = played(t, { plays: [{ asks: 'Cho chạy lệnh này?' }, {}, { files: RESULT, idle: true }] }), base = [['repo/a.txt', b64('a'), 0]]
  const dir = await f.hands.open({ ten: 'demo-9' }, base), stop = new AbortController(), events = []
  const running = f.hands.agent({ ticketDir: dir, model: 'gpt', prompt: 'x', signal: stop.signal, onProgress: event => { events.push(event.detail); if (/chờ người/.test(event.detail)) stop.abort() } })
  await assert.rejects(running, /cancelled/)
  assert.match(events.at(-1), /Agent chờ người trả lời trong Orca: Cho chạy lệnh này\?/)
  assert.equal(f.state().stopped.length, 1)
  // The program is killed while an agent works. Another one starts with the same home, and Orca has forgotten our terminal.
  const lost = new AbortController(), second = f.hands.agent({ ticketDir: dir, model: 'gpt', prompt: 'x', signal: lost.signal })
  await until(() => f.state().used.length === 2, 'started')
  const fresh = orcaHands({ home: f.home, every: 20 })
  await fresh.clean()
  assert.deepEqual([existsSync(dir), f.state().stopped.length], [false, 2])
  lost.abort()
  await assert.rejects(second)
  f.change({ terminal: 'gone' })
  const again = await fresh.open({ ten: 'demo-9' }, base)
  await fresh.agent({ ticketDir: again, model: 'gpt', prompt: 'x' }) // it stopped without telling Orca, but the result is there
  await fresh.forget()
  assert.deepEqual([existsSync(again), existsSync(join(f.home, 'kho')), f.state().log.includes('project setup-delete')], [false, false, true])
})

test('an agent that has written its result and still works is not stopped', async t => {
  const f = played(t, { plays: [{ files: { ...RESULT, 'repo/a.txt': 'nửa chừng' }, later: { 'repo/a.txt': 'xong' }, wait: 8, ends: 'succeeded' }] })
  const dir = await f.hands.open({ ten: 'demo-10' }, [['repo/a.txt', b64('a'), 0]])
  await f.hands.agent({ ticketDir: dir, model: 'gpt', prompt: 'x' })
  assert.equal(readFileSync(join(dir, 'repo/a.txt'), 'utf8'), 'xong')
  await f.hands.close()
})

test('sign-ins are read without a full address, and one can be switched off for a machine', async t => {
  assert.deepEqual([shortened('nguyen.van@example.org'), shortened('máy'), shortened(null)], ['ng***@ex***', 'máy', ''])
  assert.deepEqual(readAccounts({}), [])
  const f = played(t, { accounts: { system: 40, a1: 20 } }), list = await accounts()
  assert.deepEqual(list.map(({ id, ten, dung, chon }) => [id, ten, dung, chon]), [['a1', 'a1***@ex***', 20, false], ['system', 'sy***@ex***', 40, true]])
  assert.throws(() => choose(list, 'codex', { tat: ['codex/a1', 'codex/system'] }), { reason: /đang bị tắt trong Admin/ })
  const { machines } = registry(t), { url } = await gate(t, machines), link = { url, khoa: ready(machines) }
  await call(link, 'POST', '/nhip', { tai_khoan: [...list, { hang: 'codex', id: 'x\u202e', dung: 'nhiều' }, 7] })
  assert.deepEqual(one(machines, 'A').tai_khoan.map(({ id, dung }) => [id, dung]), [['a1', 20], ['system', 40], ['x', null]])
  machines.account('A', 'codex/a1', true)
  assert.throws(() => machines.account('A', 'codex/khác', true), /không có tài khoản/)
  assert.deepEqual((await call(link, 'POST', '/nhip', {})).tat, ['codex/a1'])
  machines.account('A', 'codex/a1', false)
  assert.deepEqual((await call(link, 'POST', '/nhip', {})).tat, [])
  assert.ok(f)
})

test('R2 HTTP replacement cannot read or finish the previous ticket even with its name and job id', async t => {
  const f = floor(t), { machines, team } = f, { desk, url } = await gate(t, machines)
  const old = { url, khoa: ready(machines) }, next = { url, khoa: newSecret() }, dir = temp(t)
  f.look()
  const id = given(team, 'A'), answers = []
  place(dir, { 'repo/a': 'customer' })
  desk.give('A', { id: 'prior', dir, bo_qua: '^(?!)' }, { events() {}, answer: value => answers.push(value) })
  const { luot } = await call(old, 'GET', '/viec/prior')
  machines.seen('A', { kiem: BAD })
  const ma = machines.add({ ten: 'A', he: 'linux', thay: true })
  await call({ url }, 'POST', '/ghi-ten', { ma, khoa: next.khoa, that: REAL, kiem: GOOD })
  assert.deepEqual(answers, [{ huy: true }])
  for (const [link, status] of [[next, 403], [old, 401]]) {
    await assert.rejects(call(link, 'POST', '/nhip', {}), error => error.status === status && !error.waiting?.viec)
    await assert.rejects(call(link, 'GET', '/viec/prior'), { status })
    await assert.rejects(call(link, 'POST', '/viec/prior', { luot, so: 1, xoa: ['repo/a'], xong: {} }), { status })
  }
  assert.equal(readFileSync(join(dir, 'repo/a'), 'utf8'), 'customer')
  f.look()
  assert.equal(team.get(id).trang_thai, 'dang-chuyen')
  assert.equal(team.history(id).at(-1).su_kien, 'mat-may')
  machines.approve('A')
  await assert.rejects(call(next, 'GET', '/viec/prior'), { status: 403 })
  machines.tested('A', { dat: true })
  await assert.rejects(call(next, 'GET', '/viec/prior'), { status: 410 })
})

test('R10 HTTP heartbeat distinguishes running, replaced and stopped work', async t => {
  const { machines } = registry(t), { desk, url } = await gate(t, machines), link = { url, khoa: ready(machines) }
  const offer = id => desk.give('A', { id, dir: temp(t), bo_qua: '^(?!)' }, { events() {}, answer() {} })
  const beat = async () => {
    const { viec, huy } = await call(link, 'POST', '/nhip', { viec: 'j' })
    return [viec, huy]
  }
  offer('j')
  assert.deepEqual(await beat(), ['j', false])
  desk.drop('A')
  assert.deepEqual(await beat(), [null, true])
  offer('k')
  assert.deepEqual(await beat(), ['k', true])
})

test('R2 reusing a key cannot revive the old registration or finish an in-flight handoff', async t => {
  const { machines } = registry(t), desk = makeDesk({ machines }), khoa = ready(machines)
  const old = machines.byKey(khoa).lan, answers = []
  desk.give('A', { id: 'task', dir: temp(t), bo_qua: '^(?!)' }, { events() {}, answer: value => answers.push(value) })
  const request = desk.hand('A', 'task', old)
  machines.seen('A', { kiem: BAD })
  machines.enrol({ ma: machines.add({ ten: 'A', he: 'linux', thay: true }), khoa, that: REAL, kiem: GOOD })
  machines.approve('A')
  machines.tested('A', { dat: true })
  await assert.rejects(request, { code: 'gone' })
  assert.notEqual(machines.byKey(khoa).lan, old)
  assert.throws(() => machines.seen('A', { kiem: BAD }, Date.now(), old), { code: 'gone' })
  assert.equal(machines.byKey(khoa).trang_thai, 'san-sang')
  assert.deepEqual(answers, [{ huy: true }])
})

test('R13 HTTP rejects oversized registration, heartbeat and job headers without waiting for their bodies', async t => {
  const { machines } = registry(t), { url } = await gate(t, machines), key = ready(machines)
  for (const [path, size] of [['/ghi-ten', 300 << 10], ['/nhip', 300 << 10], ['/viec/j', WIRE + 1]]) {
    const status = await new Promise((resolve, reject) => {
      const req = request(url + path, { method: 'POST', headers: { Authorization: 'Bearer ' + key, 'Content-Length': size } }, res => {
        res.resume()
        res.once('end', () => { resolve(res.statusCode); req.destroy() })
      })
      req.on('error', reject)
      req.setTimeout(5000, () => req.destroy(new Error('Gate waited for an oversized body')))
      req.flushHeaders()
    })
    assert.equal(status, 400, path)
  }
  assert.equal((await call({ url, khoa: key }, 'POST', '/nhip', {})).trang_thai, 'san-sang')
})
