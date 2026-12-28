// Restarts, lost machines and late messages across the boundary between the gate and DEV.
import assert from 'node:assert/strict'
import { EventEmitter } from 'node:events'
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { commitBaseline } from '../../bots/tg-triage.mjs'
import { changedFiles } from '../../bots/job.mjs'
import { place, wait } from '../../bots/test/support.mjs'
import { openTeam } from '../../core/team.mjs'
import { desk as makeDesk, tend } from '../gate.mjs'
import { guide, serverGuide } from '../guide.mjs'
import { handsOf } from '../hands.mjs'
import { childrenOf } from '../main.mjs'
import { trySample } from '../sample.mjs'
import { decode, encode, put } from '../pack.mjs'
import { work } from '../worker.mjs'

const temp = t => {
  const path = mkdtempSync(join(tmpdir(), 'cong-'))
  t.after(() => rmSync(path, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }))
  return path
}
const data = text => Buffer.from(text).toString('base64')
const deskOf = () => makeDesk({ machines: { working() {} } })
const job = dir => ({ dir, id: 'test', bo_qua: '^(?:out)$', prompt: dir, chuan_bi: [] })
const callbacks = { answer() {}, events() {} }

test('11 a second start invalidates the first before any further change or result', async t => {
  const desk = deskOf(), dir = temp(t), answers = []
  place(dir, { 'repo/a': 'start', 'repo/b': 'start' })
  desk.give('A', job(dir), { ...callbacks, answer: result => answers.push(result) })
  const late = { tep: [['repo/a', data('old')]], xong: { ket_qua: {} } }
  assert.throws(() => desk.take('A', 'test', { luot: 0, ...late }), { code: 'gone' })
  const first = await desk.hand('A', 'test'), second = await desk.hand('A', 'test')
  assert.notEqual(first.luot, second.luot)
  assert.throws(() => desk.take('A', 'test', { luot: first.luot, ...late }), { code: 'gone' })
  assert.throws(() => desk.take('A', 'test', late), { code: 'gone' })
  assert.deepEqual(answers, [])
  desk.take('A', 'test', { luot: second.luot, so: 1, tep: [['repo/b', data('new')]], xong: { ket_qua: {} } })
  assert.equal(answers.length, 1)
  assert.equal(readFileSync(join(dir, 'repo/a'), 'utf8'), 'start')
  assert.equal(readFileSync(join(dir, 'repo/b'), 'utf8'), 'new')
})

test('11 concurrent requests never deliver a superseded job', async t => {
  const desk = deskOf()
  desk.give('A', job(temp(t)), callbacks)
  const first = desk.hand('A', 'test'), second = desk.hand('A', 'test')
  await assert.rejects(first, { code: 'gone' })
  assert.equal((await second).luot, 2)
  const last = desk.hand('A', 'test')
  desk.drop('A')
  await assert.rejects(last, { code: 'gone' })
})

test('12 a restart in the same PID cannot deliver the previous result to a new job', async t => {
  const desk = deskOf(), dir = temp(t)
  const start = async name => {
    const { handsOf } = await import('../hands.mjs?start=' + name)
    const gate = new EventEmitter(), stop = new AbortController()
    gate.send = ({ viec, huy }) => {
      if (huy) return desk.drop('A', huy)
      desk.give('A', viec, { ...callbacks, answer: result => gate.emit('message', { id: viec.id, ...result }) })
    }
    const done = handsOf(gate)({ ticketDir: dir, model: 'gpt', prompt: '', signal: stop.signal })
    const { id } = desk.of('A'), { luot } = await desk.hand('A', id)
    return { id, luot, done, stop }
  }
  const first = await start('first')
  first.stop.abort()
  await assert.rejects(first.done, /cancelled/)
  const second = await start('second')
  assert.notEqual(first.id, second.id)
  assert.throws(() => desk.take('A', first.id, { luot: first.luot, xong: { ket_qua: {} } }), { code: 'gone' })
  desk.take('A', second.id, { luot: second.luot, so: 1, xong: { ket_qua: { usage: { model_calls: 2 } } } })
  assert.equal((await second.done).usage.model_calls, 2)
})

test('14 removing a sample before or after handoff frees its name and its folder', async t => {
  const home = temp(t), desk = deskOf()
  const sample = signal => trySample({ home, desk, ten: 'A', model: 'gpt', signal })
  const stop = new AbortController(), starting = sample(stop.signal)
  stop.abort()
  assert.deepEqual(await starting, { huy: true })
  assert.equal(desk.has('A'), false)
  for (let i = 0; i < 2; i++) {
    const active = sample()
    for (let n = 0; !desk.has('A') && n < 500; n++) await wait(50)
    assert.ok(desk.has('A'))
    await desk.hand('A', desk.of('A').id)
    desk.drop('A')
    assert.deepEqual(await active, { huy: true })
    assert.deepEqual(readdirSync(join(home, 'may-tram')), [])
  }
})

test('15 a stopped DEV gets no cancellation error and its late IPC cannot replace the new job', t => {
  const desk = deskOf(), replies = [], children = []
  const group = childrenOf({ desk, start() {
    const child = Object.assign(new EventEmitter(), { connected: true, kill() {}, send: message => replies.push(message) })
    children.push(child)
    return child
  } })
  group.start('A')
  const old = children[0], dir = temp(t)
  old.emit('message', { viec: job(dir) })
  old.emit('message', { huy: 'test' })
  assert.deepEqual(replies, [])
  old.emit('message', { viec: job(dir) })
  group.stop('A')
  old.emit('message', { viec: job(dir) })
  group.start('A')
  children[1].emit('message', { viec: { ...job(dir), id: 'next' } })
  old.emit('message', { huy: 'next' })
  old.emit('exit', 0)
  assert.equal(desk.of('A').id, 'next')
  group.stopAll()
  assert.deepEqual(replies, [])
})

test('17 the last heartbeat is the time on the wire, not a fresh minute from every poll', t => {
  const team = openTeam(':memory:'), luc = Date.now()
  t.after(team.close)
  const machines = { list: at => [{ ten: 'A', trang_thai: 'san-sang', luc, noi: at - luc <= 60000 }] }
  for (let i = 0; i <= 70000; i += 2000) tend({ team, machines, children: { start() {} } }, luc + i)
  assert.ok(team.machines(luc + 60000)[0].noi)
  assert.equal(team.machines(luc + 60001)[0].noi, false)
  assert.equal(team.machines(luc + 70000)[0].on_dinh, false)
})

test('23 a resumed job keeps new, changed, deleted and ignored files distinct from its base', async t => {
  const desk = deskOf(), host = temp(t), dir = temp(t)
  place(host, { 'repo/src/a': 'old\n', 'repo/src/xóa': 'gone\n', 'repo/out/ignore': 'x\n' })
  await commitBaseline(join(host, 'repo'))
  place(host, { 'repo/src/a': 'new\n', 'repo/src/new.test.ts': 'test\n', 'repo/out/ignore': 'changed\n' })
  rmSync(join(host, 'repo/src/xóa'))
  desk.give('A', job(host), callbacks)
  t.mock.method(globalThis, 'fetch', async (_, { method, body }) => new Response(await encode(method === 'GET'
    ? await desk.hand('A', 'test') : desk.take('A', 'test', await decode(body)))))
  let base, observed
  const hands = {
    async open(_, original) { base = original; put(dir, { tep: original }); return dir },
    async agent() {
      observed = [readFileSync(join(dir, 'repo/src/a'), 'utf8'), readFileSync(join(dir, 'repo/src/new.test.ts'), 'utf8'),
        existsSync(join(dir, 'repo/src/xóa')), existsSync(join(dir, 'repo/out'))]
    },
    async close() {},
  }
  assert.ok(await work({ url: 'http://mock' }, 'test', { hands }))
  assert.deepEqual(base.sort(), [['repo/src/a', data('old\n'), 0], ['repo/src/xóa', data('gone\n'), 0]])
  assert.deepEqual(observed, ['new\n', 'test\n', false, false])
})

test('23 and 24 DEV passes original modes through IPC and an unsupported chmod cannot be lost on publication', async t => {
  const desk = deskOf(), dir = temp(t), repo = join(dir, 'repo'), path = 'run.sh', gate = new EventEmitter()
  place(dir, { 'repo/run.sh': 'old\n' })
  if (process.platform !== 'win32') chmodSync(join(repo, path), 0o755)
  await commitBaseline(repo)
  place(dir, { 'repo/run.sh': 'new\n' })
  gate.send = ({ viec }) => desk.give('A', viec, { ...callbacks, answer: result => gate.emit('message', { id: viec.id, ...result }) })
  const done = handsOf(gate)({ ticketDir: dir, model: 'gpt', prompt: '', executables: [path] })
  const { id } = desk.of('A'), { tep, goc, luot } = await desk.hand('A', id)
  assert.deepEqual(goc, [[path, data('old\n'), 1]])
  assert.equal(tep.find(([name]) => name === 'repo/run.sh')[2], 1)
  if (process.platform === 'win32') {
    assert.throws(() => desk.take('A', id, { luot, so: 1, tep: [['repo/run.sh', data('changed'), 0]] }), /quyền chạy/)
    assert.equal(readFileSync(join(repo, path), 'utf8'), 'new\n')
  } else {
    chmodSync(join(repo, path), 0o644)
    const tree = new Map([[path, { sha: 'old', mode: '100755' }]])
    assert.throws(() => changedFiles(repo, tree, [path], { bo_qua: /^(?!)$/ }), { code: 'file_mode' })
  }
  desk.take('A', id, { luot, so: 2, tep: [['repo/run.sh', data('unchanged mode'), null]], xong: { ket_qua: {} } })
  await done
})

test('guide separates sudo npm from the sign-ins of the unprivileged machine user', () => {
  for (const os of ['linux', 'macos', 'windows']) {
    const steps = guide(os), ai = steps[5]
    assert.match(steps[4].loi[0], /22\.13/)
    if (os === 'windows') assert.doesNotMatch(ai.lenh[0].lenh, /sudo/)
    else {
      assert.match(ai.lenh[0].lenh, /^sudo npm/)
      assert.match(ai.loi.join(' '), /Lệnh đầu.*quản trị.*lệnh sau.*agent/)
      for (const item of ai.lenh.slice(1)) assert.doesNotMatch(item.lenh, /sudo/)
    }
    if (os === 'macos') {
      assert.ok(steps[0].lenh.some(item => /Homebrew\/install\/HEAD\/install\.sh/.test(item.lenh)), 'macOS guide includes Homebrew install')
      assert.ok(steps[0].lenh.some(item => /\/opt\/homebrew\/bin\/brew/.test(item.lenh) && /~\/\.zprofile/.test(item.lenh)), 'macOS guide includes zsh PATH setup')
      assert.match(steps[7].loi.join(' '), /command not found: brew/)
    }
  }
})

test('serverGuide covers macOS and Linux servers without requiring AI tools or Orca on the server', () => {
  const mac = serverGuide('macos'), lin = serverGuide('linux')
  assert.deepEqual(mac.map(s => s.so), [1, 2, 3, 4])
  assert.deepEqual(lin.map(s => s.so), [1, 2, 3])
  for (const steps of [mac, lin]) {
    assert.ok(steps.every(step => step.ten && step.loi.length && step.lenh.every(item => item.cho && item.lenh)))
    assert.match(steps[0].loi.join(' '), /không cần cài Orca, Playwright hay công cụ AI/)
  }
  const macCmds = mac.flatMap(s => s.lenh.map(x => x.lenh)).join('\n')
  const linCmds = lin.flatMap(s => s.lenh.map(x => x.lenh)).join('\n')
  assert.match(macCmds, /install-agent-team-macos\.sh install/)
  assert.match(macCmds, /Homebrew\/install\/HEAD\/install\.sh/)
  assert.match(macCmds, /brew install node python@3\.12 git gh/)
  assert.doesNotMatch(macCmds, /sudo bash deploy\/agent-team\/install-agent-team-macos\.sh/)
  assert.match(linCmds, /sudo bash deploy\/agent-team\/install-agent-team\.sh install/)
})

test('a machine is told nothing about the folders of the host, and the paths fit its own system', async t => {
  const dir = join(temp(t), 'tài khoản', 'work'), desk = deskOf()
  for (const name of ['repo', 'journal']) mkdirSync(join(dir, name), { recursive: true })
  desk.give('A', { id: 'v1', dir, model: 'gpt', prompt: `Thư mục: \`${dir}\`\nGhi vào \`${join(dir, 'journal', 'buoc-01.md')}\` và \`${dir}\\RESULT.json\`. Giữ C:\\khác.`, bo_qua: '^(?!)', chuan_bi: [] }, { events() {}, answer() {} })
  const job = await desk.hand('A', 'v1')
  assert.ok(!JSON.stringify(job).includes('tài khoản'))
  assert.equal(job.prompt.replaceAll(job.dir, '/home/a/cay'), 'Thư mục: `/home/a/cay`\nGhi vào `/home/a/cay/journal/buoc-01.md` và `/home/a/cay/RESULT.json`. Giữ C:\\khác.')
  desk.drop('A')
})
