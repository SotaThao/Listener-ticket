// Supervisor lifecycle, backoff, selective reloads, Admin request queue, and proof that owner.mjs never touches the network (#140 part B).
import assert from 'node:assert/strict'
import { spawn, spawnSync } from 'node:child_process'
import { EventEmitter } from 'node:events'
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { setTimeout as wait } from 'node:timers/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { readRecentResults, readSupervisorStatus, reqDir, secretDir, sendRequest, statusFile } from '../../core/requests.mjs'
import { updateOwnerSettings, writeConnectionToken, writeOwnerSettings } from '../../core/settings.mjs'
import { openTeam } from '../../core/team.mjs'
import { connect } from '../run.mjs'
import { acquireLock, startSupervisor } from '../supervisor.mjs'

const RUN = fileURLToPath(new URL('../run.mjs', import.meta.url))
const OWNER = fileURLToPath(new URL('../../core/owner.mjs', import.meta.url))

function makeTemp(t) {
  const root = mkdtempSync(join(tmpdir(), 'team-sup-'))
  const home = join(root, 'home')
  const settingsFile = join(root, 'settings.json')
  const closers = []
  t.after(async () => {
    for (const close of closers.reverse()) await close()
    rmSync(root, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 })
  })
  return { root, home, settingsFile, closeLater: fn => closers.push(fn) }
}

async function until(check, label, ms = 10000) {
  for (const end = Date.now() + ms; Date.now() < end; await wait(25)) {
    const v = await check()
    if (v) return v
  }
  assert.fail('timeout: ' + label)
}

function makeFakeSpawner(onStart) {
  const children = new Map()
  const spawns = []
  const spawner = (_exec, args) => {
    const bot = args[2]
    spawns.push(bot)
    const child = new EventEmitter()
    child.stderr = new EventEmitter()
    child.stderr.setEncoding = () => {}
    child.stdout = new EventEmitter()
    child.stdout.setEncoding = () => {}
    child.connected = true
    child.exited = false
    const exitWith = (code, signal = null) => {
      if (child.exited) return
      child.exited = true
      child.connected = false
      queueMicrotask(() => child.emit('exit', code, signal))
    }
    child.send = msg => { if (msg?.lenh === 'dung') exitWith(0, null) }
    child.kill = sig => exitWith(null, sig || 'SIGTERM')
    child.crash = (stderrText, code = 1) => {
      if (stderrText) child.stderr.emit('data', stderrText + '\n')
      exitWith(code, null)
    }
    children.set(bot, child)
    onStart?.(bot, child)
    return child
  }
  return { spawner, children, spawns }
}

test('supervisor creates home + team.sqlite, enforces single instance, and recovers from a dead lock', async t => {
  const { home, settingsFile, closeLater } = makeTemp(t)
  writeFileSync(settingsFile, JSON.stringify({ home, cong_may: { dia_chi: '127.0.0.1', cong: 18790 } }))
  assert.equal(existsSync(home), false)

  const fake = makeFakeSpawner()
  const sup = await startSupervisor(settingsFile, { spawn: fake.spawner, heartbeatMs: 200, watchMs: 5000 })
  closeLater(() => sup.close())

  assert.equal(existsSync(join(home, 'team.sqlite')), true)
  assert.deepEqual(sup.bots, ['listener', 'ba', 'dev', 'qa', 'giao', 'dieu-phoi', 'cong-may'])
  assert.deepEqual(fake.spawns, ['listener', 'ba', 'dev', 'qa', 'giao', 'dieu-phoi', 'cong-may'])

  // A second supervisor for the same home exits with a clear message.
  const second = spawnSync(process.execPath, [RUN, settingsFile, 'tat-ca'], { encoding: 'utf8', timeout: 8000 })
  assert.notEqual(second.status, 0)
  assert.match(second.stderr, /đang chạy/)

  await sup.close()

  // The one before was cut off at once. Nothing it left keeps the next from starting.
  const file = JSON.stringify(new URL('../supervisor.mjs', import.meta.url).href)
  const holder = spawn(process.execPath, ['--input-type=module', '-e', `const { acquireLock } = await import(${file}); acquireLock(${JSON.stringify(home)}); console.log('giu'); setInterval(() => {}, 1000)`], { stdio: ['ignore', 'pipe', 'inherit'] })
  await new Promise(done => holder.stdout.once('data', done))
  assert.throws(() => acquireLock(home), /đang chạy/)
  await new Promise(done => { holder.once('exit', done); holder.kill('SIGKILL') })
  acquireLock(home).release()
})

test('backoff grows on repeated crashes, resets after steady run, isolates bots, and scrubs secrets from status', async t => {
  const { home, settingsFile, closeLater } = makeTemp(t)
  writeFileSync(settingsFile, JSON.stringify({ home }))
  const secret = 'ghp_SuperSecretLeakCheck1234567890'
  const tgSecret = '123456789:AAFakeTelegramBotSecretToken999'

  const fake = makeFakeSpawner()
  const sup = await startSupervisor(settingsFile, {
    spawn: fake.spawner,
    initialBackoffMs: 40,
    maxBackoffMs: 120,
    steadyMs: 120,
    heartbeatMs: 100,
    watchMs: 5000,
  })
  closeLater(() => sup.close())

  // Crash only `ba`; other bots keep running untouched.
  const devBefore = fake.children.get('dev')
  fake.children.get('ba').crash(`Lỗi mạng ${secret} và ${tgSecret}`, 1)
  await until(() => sup.status().bot.ba.trang_thai === 'cho-chay-lai', 'ba waiting backoff')
  const st1 = readSupervisorStatus(home)
  assert.equal(st1.bot.ba.so_lan_chay_lai, 1)
  assert.ok(!st1.bot.ba.loi_gan_nhat.includes(secret) && !st1.bot.ba.loi_gan_nhat.includes(tgSecret))
  assert.match(st1.bot.ba.loi_gan_nhat, /\[đã ẩn\]/)
  assert.equal(fake.children.get('dev'), devBefore, 'other bots unaffected')

  // Second crash waits longer (80ms vs 40ms).
  await until(() => sup.status().bot.ba.trang_thai === 'dang-chay', 'ba restarted 1')
  const before2 = Date.now()
  fake.children.get('ba').crash('crash 2', 1)
  await until(() => sup.status().bot.ba.trang_thai === 'cho-chay-lai', 'ba backoff 2')
  const wait2 = sup.status().bot.ba.cho_den - before2
  assert.ok(wait2 >= 60, `expected second backoff >= 60ms, got ${wait2}`)

  // Let it stay steady past steadyMs so backoff resets to initialBackoffMs.
  await until(() => sup.status().bot.ba.trang_thai === 'dang-chay', 'ba restarted 2')
  await wait(160)
  const before3 = Date.now()
  fake.children.get('ba').crash('crash 3', 1)
  await until(() => sup.status().bot.ba.trang_thai === 'cho-chay-lai', 'ba backoff reset')
  const wait3 = sup.status().bot.ba.cho_den - before3
  assert.ok(wait3 <= 75, `expected reset backoff <= 75ms, got ${wait3}`)

  // Stale heartbeat (> 15s) is reported as not running.
  const futureStatus = readSupervisorStatus(home, Date.now() + 20000)
  assert.equal(futureStatus.chay, false)
})

test('selective reloads restart only affected bots when cai-dat.json or a token file changes', async t => {
  const { home, settingsFile, closeLater } = makeTemp(t)
  writeFileSync(settingsFile, JSON.stringify({ home, cong_may: { dia_chi: '127.0.0.1', cong: 18791 } }))
  const fake = makeFakeSpawner()
  const sup = await startSupervisor(settingsFile, { spawn: fake.spawner, watchMs: 10000, heartbeatMs: 1000 })
  closeLater(() => sup.close())

  const count = bot => fake.spawns.filter(b => b === bot).length
  const tokenFile = writeConnectionToken(home, 'tg1', '123456:TokenVersionOne1234567890123')
  writeOwnerSettings(home, { ket_noi: { tg1: { loai: 'telegram-bot', khoa: tokenFile } } })
  await sup.checkConfigChanges()
  assert.deepEqual(['listener', 'dieu-phoi', 'ba', 'dev', 'qa', 'giao', 'cong-may'].map(count), [2, 2, 1, 1, 1, 1, 1])

  // Token content changes -> listener and dieu-phoi restart again.
  writeConnectionToken(home, 'tg1', '123456:TokenVersionTwo1234567890123')
  await sup.checkConfigChanges()
  assert.deepEqual(['listener', 'dieu-phoi', 'dev'].map(count), [3, 3, 1])

  // bao_cao changes -> only dieu-phoi restarts.
  updateOwnerSettings(home, d => ({ ...d, bao_cao: { ket_noi: 'tg1', den: '42', gio: 18 } }))
  await sup.checkConfigChanges()
  assert.deepEqual(['listener', 'dieu-phoi', 'dev'].map(count), [3, 4, 1])

  // bot_orca changes -> only dieu-phoi restarts.
  updateOwnerSettings(home, d => ({ ...d, bot_orca: { ten: 'tro-ly' } }))
  await sup.checkConfigChanges()
  assert.deepEqual(['listener', 'dieu-phoi', 'dev'].map(count), [3, 5, 1])

  // nhat_ky changes -> dev and cong-may restart.
  updateOwnerSettings(home, d => ({ ...d, nhat_ky: { demo: 'https://git.example/j.git' } }))
  await sup.checkConfigChanges()
  assert.deepEqual(['listener', 'dieu-phoi', 'dev', 'cong-may', 'ba'].map(count), [3, 5, 2, 2, 1])
})

test('connect tolerates missing connections and isolates one broken token without failing others', t => {
  const { home, closeLater } = makeTemp(t)
  mkdirSync(home, { recursive: true })
  const team = openTeam(join(home, 'team.sqlite'))
  closeLater(() => team.close())

  // No connections at all -> empty object, no error.
  assert.deepEqual(connect({ ket_noi: {} }, team), {})

  // One missing token + one valid token -> valid one stays usable, broken one records its error.
  const goodFile = writeConnectionToken(home, 'good', '111222:ValidTokenForTesting1234567890')
  const conns = connect({
    ket_noi: {
      bad: { loai: 'telegram-bot', khoa: join(home, 'ket-noi', 'missing.token') },
      good: { loai: 'telegram-bot', khoa: goodFile },
    },
  }, team)
  assert.deepEqual(Object.keys(conns), ['good'])
  assert.match(team.connectionError('bad'), /Thiếu hoặc không đọc được/)
  assert.equal(team.connectionError('good'), null)
})

test('request queue handles fast reply, 15s timeout with later result on page, stopped supervisor refusal, stale request discard, and secret file cleanup', async t => {
  const { home, settingsFile, closeLater } = makeTemp(t)
  writeFileSync(settingsFile, JSON.stringify({ home }))
  mkdirSync(home, { recursive: true })
  const team = openTeam(join(home, 'team.sqlite'))
  team.close()

  // Supervisor stopped -> immediate refusal.
  await assert.rejects(
    sendRequest(home, { action: 'test-fast', data: {} }),
    { code: 'supervisor', message: /Bộ chạy Agent system chưa chạy trên máy chủ/ },
  )

  let slowRelease
  let sawSecret = null
  const secretToken = 'ghp_TempFileOnlySecretToken1234567'
  let staleRan = false

  const fake = makeFakeSpawner()
  const sup = await startSupervisor(settingsFile, {
    spawn: fake.spawner,
    pollReqMs: 30,
    heartbeatMs: 500,
    watchMs: 5000,
    extraHandlers: {
      'test-secret': async (_data, secret) => {
        sawSecret = secret
        // Secret file must already be deleted before handler finishes.
        const left = existsSync(secretDir(home)) ? readdirSync(secretDir(home)) : []
        assert.deepEqual(left, [], 'secret temp file must be removed immediately')
        return { ok_len: secret.length }
      },
      'test-slow': async () => {
        await new Promise(resolve => { slowRelease = resolve })
        return { xong: 'cham' }
      },
      'test-stale': async () => {
        staleRan = true
        return { ran: true }
      },
    },
  })
  closeLater(() => sup.close())

  // Secret travels only in 0600 file, never in request JSON, and is deleted immediately.
  const res = await sendRequest(home, { action: 'test-secret', data: { x: 1 }, secret: secretToken })
  assert.equal(sawSecret, secretToken)
  assert.deepEqual(res, { ok_len: secretToken.length })
  assert.deepEqual(existsSync(secretDir(home)) ? readdirSync(secretDir(home)) : [], [])

  // Timeout returns "đang làm", and the page can read the result once the supervisor finishes.
  const timed = await sendRequest(home, { action: 'test-slow', data: {} }, { waitMs: 120, pollMs: 20 })
  assert.equal(timed.dang_lam, true)
  assert.match(timed.thong_bao, /Đang làm, kết quả sẽ hiện trên trang/)
  assert.ok(timed.ma_yeu_cau)
  slowRelease()
  const found = await until(() => readRecentResults(home).find(r => r.id === timed.ma_yeu_cau), 'late result recorded')
  assert.deepEqual([found.ok, found.ket_qua], [true, { xong: 'cham' }])

  // Leftover request from before a restart must NOT execute late.
  await sup.close()
  mkdirSync(reqDir(home), { recursive: true })
  writeFileSync(join(reqDir(home), 'yc-aaaaaaaaaaaaaaaaaaaaaaaa.json'), JSON.stringify({
    id: 'aaaaaaaaaaaaaaaaaaaaaaaa',
    phien: sup.session,
    action: 'test-stale',
    data: {},
    tep_bi_mat: null,
    tao_luc: Date.now(),
  }))
  const sup2 = await startSupervisor(settingsFile, {
    spawn: fake.spawner,
    pollReqMs: 30,
    heartbeatMs: 500,
    watchMs: 5000,
    extraHandlers: {
      'test-stale': async () => { staleRan = true; return {} },
    },
  })
  closeLater(() => sup2.close())
  await wait(150)
  assert.equal(staleRan, false, 'request left from previous supervisor must never run')
  assert.equal(existsSync(join(reqDir(home), 'yc-aaaaaaaaaaaaaaaaaaaaaaaa.json')), false)
  const kq = JSON.parse(readFileSync(join(reqDir(home), 'kq-aaaaaaaaaaaaaaaaaaaaaaaa.json'), 'utf8'))
  assert.deepEqual([kq.ok, kq.code], [false, 'restarted'])
})

test('real child processes stop cleanly with zero orphans when supervisor closes', async t => {
  const { home, settingsFile, closeLater } = makeTemp(t)
  writeFileSync(settingsFile, JSON.stringify({ home }))

  const pids = []
  const sup = await startSupervisor(settingsFile, {
    heartbeatMs: 500,
    watchMs: 5000,
    pollReqMs: 200,
    spawn: (exec, args, opts) => {
      const c = spawn(exec, args, opts)
      if (c.pid) pids.push(c.pid)
      return c
    },
  })
  closeLater(() => sup.close())

  assert.equal(pids.length, 6)
  // Let all 6 real bot processes start up cleanly (including listener with zero connections).
  await wait(800)
  const st = readSupervisorStatus(home)
  assert.equal(st.chay, true)
  assert.equal(st.bot.listener.trang_thai, 'dang-chay', 'listener stays running even with zero connections')

  await sup.close()
  await wait(200)
  for (const pid of pids) {
    let alive = false
    try { process.kill(pid, 0); alive = true } catch { alive = false }
    assert.equal(alive, false, `orphan process left alive: PID ${pid}`)
  }
  assert.equal(readSupervisorStatus(home).chay, false)
})

test('owner.mjs never calls fetch or spawns child processes even for GitHub actions', async t => {
  const { home, settingsFile, closeLater } = makeTemp(t)
  writeFileSync(settingsFile, JSON.stringify({ home }))
  mkdirSync(home, { recursive: true })
  const dbFile = join(home, 'team.sqlite')
  const team = openTeam(dbFile)
  team.close()

  // Run owner.mjs inside a harness where globalThis.fetch throws and child_process.spawn throws.
  const runIsolated = request => new Promise((resolve, reject) => {
    const script = `
      import childProcess from 'node:child_process'
      globalThis.fetch = () => { throw new Error('FORBIDDEN_FETCH') }
      for (const fn of ['spawn', 'spawnSync', 'exec', 'execSync', 'execFile', 'execFileSync', 'fork']) {
        try { childProcess[fn] = () => { throw new Error('FORBIDDEN_CHILD_' + fn) } } catch {}
      }
      await import(process.argv[1])
    `
    const child = spawn(process.execPath, ['--input-type=module', '-e', script, pathToFileURL(OWNER).href, dbFile], {
      windowsHide: true,
    })
    let stdout = '', stderr = ''
    child.stdout.setEncoding('utf8').on('data', d => { stdout += d })
    child.stderr.setEncoding('utf8').on('data', d => { stderr += d })
    child.on('error', reject)
    child.on('close', status => {
      try {
        assert.equal(status, 0, stderr)
        resolve(JSON.parse(stdout))
      } catch (err) { reject(err) }
    })
    child.stdin.end(JSON.stringify(request))
  })

  for (const action of ['gh-bat-dau', 'gh-khoa', 'gh-kiem']) {
    const data = action === 'gh-khoa' ? { khoa: 'ghp_IsolatedOwnerCheck1234567' } : action === 'gh-kiem' ? { id: 'gh-alice' } : {}
    const out = await runIsolated({ op: 'do', action, id: null, seen: null, data, actor: 'admin' })
    assert.equal(out.ok, false)
    assert.equal(out.code, 'supervisor', `expected supervisor refusal for ${action}, got ${JSON.stringify(out)}`)
    assert.match(out.message, /Bộ chạy Agent system chưa chạy/)
  }

  // With a live supervisor, owner.mjs completes gh-bat-dau using only files (no fetch, no spawn).
  const fake = makeFakeSpawner()
  const sup = await startSupervisor(settingsFile, {
    spawn: fake.spawner,
    pollReqMs: 25,
    heartbeatMs: 500,
    watchMs: 5000,
    extraHandlers: {
      'gh-bat-dau': async () => ({ trang_thai: 'cho', ma: 'AB12-CD34', url: 'https://github.com/login/device' }),
    },
  })
  closeLater(() => sup.close())
  const started = await runIsolated({ op: 'do', action: 'gh-bat-dau', id: null, seen: null, data: {}, actor: 'admin' })
  assert.equal(started.ok, true)
  assert.equal(started.ket_qua.ma, 'AB12-CD34')
  assert.ok(existsSync(statusFile(home)))
})

test('the program keeps going while every bot waits for its next try, and passes on what the bots say without secrets', async t => {
  const { home, settingsFile, closeLater } = makeTemp(t)
  mkdirSync(home, { recursive: true })
  writeFileSync(settingsFile, JSON.stringify({ home }))
  writeFileSync(join(home, 'cai-dat.json'), '{hỏng') // every bot ends at once
  const run = spawn(process.execPath, [RUN, settingsFile, 'tat-ca'], { stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true })
  let said = '', code
  for (const stream of [run.stdout, run.stderr]) stream.setEncoding('utf8').on('data', text => { said += text })
  run.on('exit', value => { code = value ?? 'signal' })
  closeLater(async () => { if (code === undefined) await new Promise(done => { run.once('exit', done); run.kill('SIGKILL') }) })
  await until(() => Object.values(readSupervisorStatus(home).bot).filter(bot => bot.trang_thai === 'cho-chay-lai').length === 6, 'every bot waits', 20000)
  await wait(1500)
  assert.equal(code, undefined, 'the supervisor is still there')
  assert.equal(readSupervisorStatus(home).chay, true)
  assert.match(said, /cai-dat\.json/)
})

test('two writers of the settings of the Owner lose nothing of each other', async t => {
  const { home } = makeTemp(t)
  mkdirSync(home, { recursive: true })
  const file = JSON.stringify(new URL('../../core/settings.mjs', import.meta.url).href)
  const writer = ma => new Promise((done, fail) => spawn(process.execPath, ['--input-type=module', '-e', `const { updateOwnerSettings } = await import(${file})
    for (let i = 0; i < 25; i++) updateOwnerSettings(${JSON.stringify(home)}, data => ({ ...data, nhat_ky: { ...data.nhat_ky, ['${ma}' + i]: 'x' } }))`], { stdio: 'inherit' }).on('exit', code => code ? fail(new Error('mã ' + code)) : done()))
  await Promise.all([writer('a'), writer('b')])
  assert.equal(Object.keys(JSON.parse(readFileSync(join(home, 'cai-dat.json'), 'utf8')).nhat_ky).length, 50)
})
