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
