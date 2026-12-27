import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, symlinkSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { test } from 'node:test'
import { pathToFileURL } from 'node:url'
import { build, installAt, station, until, worker } from './station.mjs'

test('22 killing a real update at the probe leaves a bootable app, then chay runs the new child', async t => {
  const f = await station(t), before = readFileSync(join(f.app, worker)), probe = join(f.home, 'probing')
  f.offer = build([
    'const marker = join(process.env.AGENT_TEAM_MAY_HOME, "probing")',
    'if (process.argv[2] === "ban" && !existsSync(marker)) { writeFileSync(marker, "probing"); await new Promise(done => setTimeout(done, 1500)) }',
    'if (process.argv[2] === "lam") writeFileSync(marker, import.meta.url)',
  ].join('\n'))
  const other = join(f.home, 'ban', 'unrelated')
  mkdirSync(other, { recursive: true })
  const first = f.start()
  await until(() => existsSync(probe), 'new program probe')
  first.kill()
  await first.end(null)
  assert.equal(f.version(), null)
  assert.deepEqual(readFileSync(join(f.app, worker)), before)
  const next = f.start('chay')
  await until(() => f.starts.some(item => item.ban === f.offer.ban), 'new worker')
  assert.equal(f.version(), f.offer.ban)
  assert.equal(readFileSync(probe, 'utf8'), pathToFileURL(join(realpathSync(f.home), 'ban', f.offer.ban, worker)).href)
  assert.deepEqual(readFileSync(join(f.app, worker)), before)
  assert.ok(existsSync(other))
  await f.stop(next)
})

test('22 a downloaded module that cannot load leaves the old worker running', async t => {
  const f = await station(t)
  f.offer = build('import "./not-installed.mjs"')
  const child = f.start('chay')
  await until(() => child.text.includes('vẫn chạy bản cũ') && f.beats >= 3, 'stay on the old program')
  assert.equal(f.downloads, 1)
  assert.equal(f.version(), null)
  assert.equal(f.starts.length, 1)
  await f.stop(child)
})

test('22 when ban works but lam exits before the first beat the supervisor restores the previous version', async t => {
  const f = await station(t), previous = build('// known good child')
  installAt(join(f.home, 'ban', previous.ban), previous)
  writeFileSync(f.used, previous.ban)
  f.offer = build('if (process.argv[2] === "lam") process.exit(3)')
  const child = f.start('chay')
  await until(() => child.text.includes('quay lại bản cũ') && f.beats >= 4, 'fallback after failed launch')
  assert.deepEqual(f.starts.map(start => start.ban), [previous.ban, previous.ban])
  assert.equal(f.version(), previous.ban)
  assert.equal(f.downloads, 1)
  await f.stop(child)
})

test('22 a mismatched download cannot replace the version the gate announced', async t => {
  const f = await station(t)
  f.offer = { ...f.original, ban: '1234567890abcdef' }
  const child = f.start('chay')
  await until(() => child.text.includes('bản mới không đúng') && f.beats >= 2, 'bad version')
  assert.equal(f.version(), null)
  assert.equal(f.downloads, 1)
  await f.stop(child)
})

test('22 browser locates the same HOME and tools under app and ban without inherited machine variables', async t => {
  const f = await station(t), newer = join(f.home, 'ban', f.original.ban), tools = join(f.home, 'tools/node_modules/playwright')
  installAt(newer, f.original)
  mkdirSync(tools, { recursive: true })
  writeFileSync(join(tools, 'index.js'), 'exports.chromium = { path: process.env.PLAYWRIGHT_BROWSERS_PATH }')
  const env = { ...f.env }
  delete env.AGENT_TEAM_MAY_HOME
  delete env.PLAYWRIGHT_BROWSERS_PATH
  for (const dir of [f.app, newer]) {
    const file = pathToFileURL(join(dir, 'agent-team/machines/browser.mjs'))
    const source = 'import { chromium } from ' + JSON.stringify(file.href) + '; console.log(chromium.path)'
    const path = execFileSync(process.execPath, ['--input-type=module', '--eval', source], { env, encoding: 'utf8', windowsHide: true }).trim()
    assert.equal(path, join(realpathSync(f.home), 'browsers'))
  }
})

test('the program also starts when its folder is reached through a link', async t => {
  const f = await station(t), link = join(f.root, 'link')
  symlinkSync(f.app, link, 'junction')
  for (const dir of [f.app, link]) assert.equal(execFileSync(process.execPath, [join(dir, 'agent-team/machines/worker.mjs'), 'ban'], { env: f.env, encoding: 'utf8', windowsHide: true }).trim(), f.original.ban)
})

test('R7 a rolled-back release stays blocked beyond ten minutes until its id changes', async t => {
  const f = await station(t)
  const previous = build('const now = Date.now; Date.now = () => now() + (existsSync(join(process.env.AGENT_TEAM_MAY_HOME, "later")) ? 601000 : 0)')
  installAt(f.app, previous)
  f.offer = build('if (process.argv[2] === "lam") process.exit(3)')
  const child = f.start('chay')
  await until(() => f.starts.length === 2 && f.beats >= 4, 'rollback')
  writeFileSync(join(f.home, 'later'), 'later')
  const after = f.beats + 5
  await until(() => f.beats >= after, 'after ten minutes')
  assert.equal(f.downloads, 1)
  f.offer = build('// corrected')
  await until(() => f.starts.some(item => item.ban === f.offer.ban), 'new release')
  assert.equal(f.downloads, 2)
  await f.stop(child)
})

test('a version that has worked stays when it once stops before its first beat', async t => {
  const f = await station(t)
  f.offer = build('if (process.argv[2] === "lam" && existsSync(join(process.env.AGENT_TEAM_MAY_HOME, "die"))) process.exit(3)')
  const child = f.start('chay')
  await until(() => f.starts.some(start => start.ban === f.offer.ban), 'new release')
  const { beats } = f
  await until(() => f.beats > beats, 'it works')
  const stopped = process.platform === 'win32' ? null : 0 // elsewhere it hears the signal and ends by itself
  child.kill()
  await child.end(stopped)
  writeFileSync(join(f.home, 'die'), '')
  const next = f.start('chay')
  await until(() => next.text.includes('dừng bất ngờ'), 'stopped before a beat')
  assert.ok(!next.text.includes('quay lại bản cũ'))
  assert.equal(f.version(), f.offer.ban)
  next.kill()
  await next.end(stopped)
})

test('an older machine is installed again although an interrupted update left a broken folder', async t => {
  const f = await station(t), next = join(f.home, 'ban', f.offer.ban, worker)
  writeFileSync(join(f.app, worker), "console.log('1111222233334444')\n")
  mkdirSync(dirname(next), { recursive: true })
  writeFileSync(next, '// cut off\n')
  const setup = f.start('cai')
  await setup.end()
  assert.match(setup.text, /Đã ghi tên máy/)
  assert.equal(f.version(), f.offer.ban)
  assert.deepEqual(readdirSync(join(f.home, 'ban')), [f.offer.ban])
})
