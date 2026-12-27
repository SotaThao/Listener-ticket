import assert from 'node:assert/strict'
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { setTimeout as wait } from 'node:timers/promises'
import { build, installAt, station, until, worker } from './station.mjs'

test('11 only one real process beats per HOME and the waiting one takes over after a kill', async t => {
  const f = await station(t), first = f.start()
  await until(() => f.beats >= 2, 'first worker')
  const second = f.start()
  await until(() => second.text.includes('Cửa sổ này chờ'), 'exclusive lock')
  assert.equal(f.starts.length, 1)
  first.kill()
  await first.end(null)
  await until(() => f.starts.length === 2, 'release on process death')
  await f.stop(second)
})

test('19 an idle worker retries the return when Orca comes back without waiting for the next job', async t => {
  const f = await station(t), book = join(f.home, 'orca.json')
  const code = build('const realTime = Date.now; Date.now = () => realTime() + (existsSync(join(process.env.AGENT_TEAM_MAY_HOME, "later")) ? 61000 : 0)')
  installAt(f.app, code)
  f.offer = code
  writeFileSync(book, JSON.stringify({ kho: {}, chon: { hang: 'codex', truoc: 'system', sau: 'a' } }))
  writeFileSync(f.env.FAKE_ORCA, JSON.stringify({ home: f.home, accounts: { system: 80, a: 2 }, selected: 'a', faults: { 'account list': ['offline'] } }))
  const pending = () => JSON.parse(readFileSync(book, 'utf8')).chon
  const child = f.start()
  await until(() => f.beats >= 1, 'first attempt offline')
  assert.equal(pending().sau, 'a')
  writeFileSync(join(f.home, 'later'), 'one minute')
  await until(() => !pending(), 'account return on idle beat')
  assert.equal(JSON.parse(readFileSync(f.env.FAKE_ORCA, 'utf8')).selected, 'system')
  await f.stop(child)
})

test('21 a late 401 from the old installation cannot erase a newly registered key or version', async t => {
  const f = await station(t), current = build('// current version')
  installAt(join(f.home, 'ban', current.ban), current)
  writeFileSync(f.used, current.ban)
  f.offer = current
  const supervisorBytes = readFileSync(join(f.app, worker))
  const request = Promise.withResolvers()
  f.beat = () => f.beats === 1 ? request.promise : null
  const child = f.start('chay')
  await until(() => f.beats === 1, 'old request')
  const setup = f.start('cai')
  await setup.end()
  assert.ok(setup.text.includes('Đã ghi tên máy'))
  request.resolve(401)
  await until(() => f.starts.some(start => start.fresh), 'new worker')
  assert.equal(JSON.parse(readFileSync(f.config, 'utf8')).ten, 'A2')
  assert.deepEqual(readFileSync(join(f.app, worker)), supervisorBytes)
  assert.equal(f.version(), current.ban)
  assert.equal(f.downloads, 0)
  await f.stop(child)
})

test('21 registration in flight cannot be undone by an old 401 or used before approval', async t => {
  const f = await station(t), request = Promise.withResolvers(), registration = Promise.withResolvers()
  let registering = false
  f.beat = () => f.beats === 1 ? request.promise : null
  f.register = () => { registering = true; return registration.promise }
  const child = f.start('chay')
  await until(() => f.beats === 1, 'first beat')
  const setup = f.start('cai')
  await until(() => registering, 'pending registration')
  request.resolve(401)
  await wait(300)
  assert.equal(f.beats, 1)
  assert.ok(existsSync(f.config))
  registration.resolve()
  await setup.end()
  await until(() => f.starts.some(start => start.fresh), 'replacement process')
  await f.stop(child)
})

test('21 rejected reinstallation keeps a running configuration and a known good version', async t => {
  const f = await station(t), old = readFileSync(f.config), current = build('// known good')
  installAt(join(f.home, 'ban', current.ban), current)
  writeFileSync(f.used, current.ban)
  f.reject = true
  const setup = f.start('cai')
  await setup.end(1)
  assert.ok(readFileSync(f.config).equals(old))
  assert.equal(f.version(), current.ban)
})

test('21 removal cancels the in-flight job request before forgetting the machine', async t => {
  const f = await station(t)
  let asked = false, closed = false
  f.beat = () => asked ? 401 : { viec: 'j' }
  f.job = (_, res) => { asked = true; res.on('close', () => { closed = true }) }
  const child = f.start()
  await child.end()
  assert.ok(asked && closed)
  assert.ok(!existsSync(f.config))
})

for (const accepted of [false, true]) test('R4 interrupted registration ' + (accepted ? 'after' : 'before') + ' acceptance recovers the right gate', async t => {
  const f = await station(t), original = readFileSync(f.config), pending = join(f.home, 'may-cho.json')
  const pause = Promise.withResolvers()
  let arrived = false
  f[accepted ? 'registered' : 'register'] = () => { arrived = true; return pause.promise }
  const setup = f.start('cai')
  await until(() => arrived, 'pending registration')
  assert.ok(readFileSync(f.config).equals(original))
  assert.ok(existsSync(pending))
  setup.kill()
  await setup.end(null)
  assert.equal(Boolean(f.replacement), accepted)
  f.reject = !accepted
  pause.resolve()
  f.beat = () => !f.starts.length && !accepted ? 401 : { ten: accepted ? 'A2' : 'A' }
  const child = f.start()
  await until(() => f.starts.length > 0, 'reconciled')
  assert.equal(f.starts[0].fresh, accepted)
  assert.equal(existsSync(pending), false)
  assert.equal(JSON.parse(readFileSync(f.config, 'utf8')).ten, accepted ? 'A2' : 'A')
  await f.stop(child)
})

test('R5 startup without a config retries pending removal and reports it honestly', async t => {
  const f = await station(t), book = join(f.home, 'orca.json')
  writeFileSync(book, JSON.stringify({ kho: { demo: 'r1' }, cua_so: 'tt', chon: { hang: 'codex', truoc: 'system', sau: 'a' } }))
  writeFileSync(f.env.FAKE_ORCA, JSON.stringify({ home: f.home, accounts: { system: 10, a: 2 }, selected: 'a',
    faults: { 'account list': ['offline', 'offline', 'offline'], 'project setup-delete': ['offline'], 'terminal close': ['offline'] } }))
  f.removed = true
  const child = f.start('chay')
  await child.end()
  assert.equal(existsSync(f.config), false)
  assert.equal(JSON.parse(readFileSync(book, 'utf8')).con.length, 2)
  assert.match(child.text, /Còn việc cần dọn/)
  assert.doesNotMatch(child.text, /Đã xóa/)
  await f.start('chay').end()
  assert.equal(existsSync(book), false)
  const state = JSON.parse(readFileSync(f.env.FAKE_ORCA, 'utf8'))
  assert.equal(state.selected, 'system')
  for (const what of ['project setup-delete', 'terminal close']) assert.equal(state.log.filter(line => line === what).length, 2)
})

for (const next of [{ viec: 'k' }, { viec: null, huy: true }]) test('R10 heartbeat cancels a pending GET when ' + (next.viec ? 'replaced' : 'stopped'), async t => {
  const f = await station(t)
  let asked = false, closed = false
  f.beat = () => asked ? next : { viec: 'j' }
  f.job = (_, res) => { asked = true; res.on('close', () => { closed = true }) }
  const child = f.start()
  await until(() => f.beats >= 6, 'replacement beats')
  assert.ok(closed)
  await f.stop(child)
})

test('R11 a worker retries a pending stop before taking any turn from the gate', async t => {
  const f = await station(t), book = join(f.home, 'orca.json')
  const code = build('const clock=Date.now; Date.now=()=>clock()+(existsSync(join(process.env.AGENT_TEAM_MAY_HOME,"later"))?31000:0)')
  installAt(f.app, code)
  f.offer = code
  writeFileSync(book, JSON.stringify({ kho: {}, dang: { viec: 'old' } }))
  writeFileSync(f.env.FAKE_ORCA, JSON.stringify({ home: f.home, accounts: { system: 10 }, selected: 'system',
    faults: { 'orchestration worker-stop': ['offline', 'offline'] } }))
  const requests = []
  f.beat = () => ({ viec: 'j' })
  f.job = (req, res) => {
    requests.push([req.method, JSON.parse(readFileSync(f.env.FAKE_ORCA, 'utf8')).stopped])
    res.writeHead(410)
    res.end()
  }
  const child = f.start()
  await until(() => f.beats >= 4, 'beats while waiting for old dispatch')
  assert.match(child.text, /Đang chờ Orca xác nhận/)
  assert.equal(requests.length, 0)
  writeFileSync(join(f.home, 'later'), 'retry')
  await until(() => requests.length, 'first job request')
  assert.deepEqual(requests[0], ['GET', ['old']])
  await f.stop(child)
})

test('R4 an unreachable pending registration preserves the live config until the gate answers', async t => {
  const f = await station(t), pending = join(f.home, 'may-cho.json'), original = readFileSync(f.config)
  const code = build('const clock=Date.now; Date.now=()=>clock()+(existsSync(join(process.env.AGENT_TEAM_MAY_HOME,"later"))?61000:0)')
  installAt(f.app, code)
  f.offer = code
  const { url } = JSON.parse(original)
  writeFileSync(pending, JSON.stringify({ url, khoa: 'candidate' }))
  f.beat = () => f.beats === 1 ? 503 : { ten: 'new' }
  const child = f.start('chay')
  await until(() => f.starts.length && f.beats >= 3, 'old gate still working')
  assert.ok(readFileSync(f.config).equals(original))
  assert.ok(existsSync(pending))
  f.replacement = 'candidate'
  writeFileSync(join(f.home, 'later'), 'retry')
  await until(() => f.starts.some(start => start.fresh), 'new key confirmed')
  assert.equal(JSON.parse(readFileSync(f.config)).ten, 'new')
  assert.equal(existsSync(pending), false)
  await f.stop(child)
})

test('R4 a revoked old key and a temporarily offline candidate cannot trigger a rollback', async t => {
  const f = await station(t), pending = join(f.home, 'may-cho.json'), code = build('// newer supervisor child')
  installAt(join(f.home, 'ban', code.ban), code)
  writeFileSync(f.used, code.ban)
  f.offer = code
  f.replacement = 'candidate'
  writeFileSync(pending, JSON.stringify({ url: JSON.parse(readFileSync(f.config)).url, khoa: f.replacement }))
  let attempts = 0
  f.beat = data => !('viec' in data) && ++attempts < 3 ? 503 : { ten: 'new' }
  const child = f.start('chay')
  await until(() => f.starts.some(start => start.fresh), 'new key confirmed after old 401')
  assert.equal(f.version(), code.ban)
  assert.equal(existsSync(join(f.home, 'ban-loi.json')), false)
  assert.equal(JSON.parse(readFileSync(f.config)).ten, 'new')
  assert.equal(existsSync(pending), false)
  await f.stop(child)
})
