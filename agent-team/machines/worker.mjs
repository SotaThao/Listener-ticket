#!/usr/bin/env node
// The program of a worker machine. It calls the gate, has Orca do one job at a time in a worktree of its own, and sends back
// what the Agent left there. It has no GitHub key and knows no ticket: only the files of the job.
//   node worker.mjs cai <address> <code>   once: check this machine and ask the Owner for approval
//   node worker.mjs chay                   work, and start again after a fault or a new version
//   node worker.mjs kiem | tu-chay | thoi-tu-chay | ban
// The installed program stays as it is in `app`. A newer one is put next to it, in `ban/<version>`, and only used once it is complete.
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { chmodSync, existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { commitBaseline } from '../../listener/gd2-native/microbig-workspace.mjs'
import { turnOff, turnOn } from './autostart.mjs'
import { accounts } from './accounts.mjs'
import { look as check, run, system } from './checks.mjs'
import { orcaHands } from './orca.mjs'
import { changes, encode, file, look, put, receiver, temporary, versionOf } from './pack.mjs'

const HOME = process.env.AGENT_TEAM_MAY_HOME || join(homedir(), '.agent-team'), CONFIG = join(HOME, 'may.json')
const SELF = fileURLToPath(import.meta.url), ROOT = join(dirname(SELF), '..', '..'), NEWER = join(HOME, 'ban'), USED = join(HOME, 'ban.txt')
const WORKER = 'agent-team/machines/worker.mjs', APP = join(HOME, 'app', WORKER), BAD = join(HOME, 'ban-loi.json')
const FOREVER = 2 ** 31 - 1, WIN = process.platform === 'win32'
const BEAT = Number(process.env.AGENT_TEAM_MAY_BEAT) || 10000, SYNC = Math.min(2000, BEAT)
const NEW_VERSION = 75, WAIT_CHECK = 60000, LATER_CHECK = 600000
const MARK = /^journal\/buoc-\d{1,3}\.(?:ok|sua)$/, UNREAD = 6
/** Ends early when `signal` fires. */
const wait = (ms, signal) => sleep(ms, undefined, { signal }).catch(error => { if (!signal?.aborted) throw error })
const say = text => console.log(`${new Date().toLocaleTimeString('vi-VN')} ${text}`)
const receive = receiver()

/** One request to the gate. `status` on the error: what the gate said; without it the gate was not reached. */
export async function call({ url, khoa }, method, path, value, stop) {
  let response
  try {
    const timeout = AbortSignal.timeout(600000)
    response = await fetch(url + path, { method, headers: khoa ? { Authorization: 'Bearer ' + khoa } : {}, body: value === undefined ? undefined : await encode(value), redirect: 'error', signal: stop ? AbortSignal.any([stop, timeout]) : timeout })
  } catch (error) { throw new Error(`không tới được cổng máy (${error.cause?.code || error.name})`) }
  const read = () => receive(response.body, undefined, undefined, response.headers.get('content-length'))
  if (!response.ok) {
    const answer = await read().catch(() => ({}))
    throw Object.assign(new Error(answer.loi || 'HTTP ' + response.status), { status: response.status, waiting: answer.cho })
  }
  return read() // a truncated receipt does not prove that either side has the files
}

async function beat(link, data, signal) {
  try { return await call(link, 'POST', '/nhip', data, signal) } catch (error) {
    if (error.status === 403 && error.waiting?.trang_thai === 'cho-duyet') return error.waiting
    throw error
  }
}

/** A command of the project, as its profile gives it. */
function command([name, ...args], cwd, signal) {
  const quote = text => /^[\w@%+=:,./\\-]+$/.test(text) ? text : `"${text.replace(/"/g, '\\"')}"`
  return new Promise((done, fail) => {
    // npm is a script on Windows and needs the shell there.
    const child = WIN ? spawn([name, ...args].map(quote).join(' '), { cwd, shell: true, windowsHide: true, signal }) : spawn(name, args, { cwd, signal })
    let tail = ''
    for (const stream of [child.stdout, child.stderr]) stream.on('data', data => { tail = (tail + data).slice(-4000) })
    child.on('error', fail)
    child.on('close', code => code === 0 ? done() : fail(Object.assign(new Error('prepare'), { reason: `${name} ${args.join(' ')}: ${tail.trim().split('\n').at(-1)?.slice(0, 200) || code}` })))
  })
}

/** A plain folder for a job, for an agent that needs no Orca. */
export function folder(root, agent) {
  let dir
  const clear = () => rmSync(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 200 })
  return {
    async open({ id }, base) {
      dir = join(root, id.replace(/[^\w-]/g, ''))
      clear()
      mkdirSync(dir, { recursive: true })
      if (base.length) { put(dir, { tep: base }); await commitBaseline(join(dir, 'repo')) }
      return dir
    },
    agent,
    async close() { if (dir) clear() },
  }
}

/** Last look, last receipt, and paths whose receipt was lost are three different things. A changing note must wait,
 *  even when the previous version of it may already have reached the gate. */
function outbox(dir, ours) {
  let before = look(dir, ours, undefined, { last: true }), known = before
  const unsure = new Set()
  const report = path => /^(?:journal|evidence)\/|^RESULT/.test(path)
  const fresh = path => report(path) || unsure.has(path)
  return last => {
    const now = look(dir, ours, before, { last, fresh }), settled = new Map(now), previous = new Map(known)
    for (const path of unsure) previous.set(path, { sha: null })
    if (!last) for (const [path, { sha }] of now) {
      if (!report(path) || before.get(path)?.sha === sha) continue
      const old = known.get(path)
      if (old) { settled.set(path, old); previous.set(path, old) }
      else { settled.delete(path); previous.delete(path) }
    }
    // A note freezes a step. Equal timestamps and lengths cannot vouch for its code.
    if (!last && [...settled].some(([path, entry]) => path.startsWith('journal/') && entry.sha !== previous.get(path)?.sha)) {
      for (const path of settled.keys()) if (path.startsWith('repo/')) settled.delete(path)
      for (const path of now.keys()) if (path.startsWith('repo/')) now.delete(path)
      for (const [path, entry] of look(dir, path => path.startsWith('repo') && ours(path), undefined, { last: true })) {
        settled.set(path, entry)
        now.set(path, entry)
      }
    }
    before = now
    let news
    try { news = changes(dir, previous, settled) } catch (error) { before = new Map(); throw error }
    const paths = [...news.tep.map(item => item[0]), ...news.xoa]
    if (!last && !paths.some(report)) return null
    for (const path of paths) unsure.add(path)
    return { news, received() { known = settled; for (const path of paths) unsure.delete(path) } }
  }
}

/** Do the job `id`. `hands`: where it is done and by whom, see orca.mjs. Resolves when the gate has the result, or no longer wants it. */
export async function work(link, id, { hands, every = SYNC, stop = new AbortController() }) {
  let sequence = 0
  const ask = (method, value) => call(link, method, '/viec/' + id, value && { ...value, so: ++sequence }, stop.signal)
  const gone = error => [401, 403, 410].includes(error.status)
  let events = [], inFlight, watch, refused
  const cancel = new AbortController(), signal = AbortSignal.any([stop.signal, cancel.signal])
  try {
    const job = await ask('GET'), skip = new RegExp(job.bo_qua)
    // The code as it was, so the changes so far show as changes.
    const changed = new Set(job.goc.map(([path]) => 'repo/' + path)), code = job.tep.filter(([path]) => path.startsWith('repo/')), now = new Set(code.map(([path]) => path))
    const base = [...code.filter(([path]) => !changed.has(path)), ...job.goc.filter(([, data]) => data !== null).map(([path, data, runs]) => ['repo/' + path, data, runs])]
    let dir, collect
    const fault = error => ({ loi: { message: error.message, reason: error.reason, quota: error.quota === true, resetAt: error.resetAt ?? null } })
    try { dir = await hands.open(job, base) } catch (error) {
      // Without a place to work there is nothing to send but the reason.
      for (let pause = every; !stop.signal.aborted; pause = Math.min(pause * 2, 60000)) try { await ask('POST', { luot: job.luot, xong: fault(error) }); return true } catch (failed) { if (gone(failed)) return false; if (failed.status === 400) throw failed; say(failed.message); await wait(pause, stop.signal) }
      return false
    }
    if (stop.signal.aborted) return false
    const repo = join(dir, 'repo')
    const ours = path => path === 'RESULT.json' || /^journal(?:\/buoc-\d{1,3}\.md)?$/.test(path) || /^(?:evidence|logs)(?:\/[^/]+)?$/.test(path) || path === 'repo' || (path.startsWith('repo/') && !temporary(path) && !skip.test(path.slice(5)))
    const marks = () => {
      // A locked or disappearing mark is unconfirmed. It must not block cancellation or the result.
      try { return [...look(dir, path => path === 'journal' || MARK.test(path)).keys()].map(path => file(dir, path).slice(0, 2)) }
      catch { return [] }
    }
    /** Send what is new. A note counts when it has stayed the same between two looks, and takes the code of that moment along. */
    const send = async xong => {
      if (refused) return ask('POST', { luot: job.luot, xong: { loi: { message: 'machine_files', reason: refused.message } } })
      let packet
      try { packet = collect(Boolean(xong)) } catch (error) {
        if (xong) throw Object.assign(error, { unread: true })
        say(error.message) // still ask for the marks and find out if the Owner stopped the job
      }
      const said = events.splice(0)
      try {
        const answer = await ask('POST', { luot: job.luot, dau: marks(), su_kien: said, ...packet?.news, xong })
        packet?.received()
        put(dir, answer, path => MARK.test(path))
      } catch (error) {
        events = [...said, ...events].slice(-500)
        throw error
      }
    }
    let xong
    try {
      for (const name of ['evidence', 'journal', 'logs']) mkdirSync(join(dir, name), { recursive: true })
      put(dir, { tep: job.tep, xoa: [...changed].filter(path => !now.has(path)) })
      collect = outbox(dir, ours)
      watch = setInterval(() => {
        if (inFlight || signal.aborted) return
        inFlight = send().catch(error => {
          if (gone(error)) stop.abort()
          else if (error.status === 400) { refused = error; cancel.abort() }
          else say(error.message)
        }).finally(() => { inFlight = null })
      }, every)
      if (job.cai_dat) await command(job.cai_dat.lenh, repo, signal)
      for (const one of job.chuan_bi) await command(one, repo, signal)
      const { usage } = await hands.agent({ ticketDir: dir, model: job.model, effort: job.effort, prompt: job.prompt.replaceAll(job.dir, dir), storageState: null, staffSession: null, timeoutMs: FOREVER, signal,
        onProgress: event => { events.push(event) } }) ?? {}
      xong = { ket_qua: { usage } }
    } catch (error) {
      if (!collect) refused = error
      xong = fault(error)
    }
    clearInterval(watch)
    await inFlight
    // The result is the only copy: it waits here until the gate has it.
    for (let pause = every, unread = 0; !stop.signal.aborted; pause = Math.min(pause * 2, 60000)) {
      try { await send(xong); return true } catch (error) {
        if (gone(error)) return false
        // A locked file may become readable. A refused package will not, so send only the reason.
        if (refused && error.status === 400) throw error
        if (error.status === 400 || error.unread && ++unread >= UNREAD) { refused = error; continue }
        say(error.message)
        await wait(pause, stop.signal)
      }
    }
    return false
  } catch (error) {
    if (gone(error) || stop.signal.aborted) return false
    throw error
  } finally {
    clearInterval(watch)
    await hands.close().catch(error => say('chưa dọn được thư mục việc: ' + error.message)) // pictures and words of a customer do not stay on a machine (MM-52)
  }
}

const PENDING = join(HOME, 'may-cho.json')
const readConfig = (file = CONFIG) => { try { return JSON.parse(readFileSync(file, 'utf8')) } catch (error) { if (error.code === 'ENOENT') return null; throw error } }
function keep(value, file = CONFIG) {
  writeFileSync(file + '.tmp', JSON.stringify(value), { mode: 0o600 })
  if (!WIN) chmodSync(file + '.tmp', 0o600)
  renameSync(file + '.tmp', file)
}
// The registration response may have been lost on either side of the gate's commit.
async function reconcile(allowCurrent = false) {
  const pending = readConfig(PENDING), current = readConfig()
  if (pending && pending.khoa !== current?.khoa) {
    let answer
    try { answer = await beat(pending, {}, AbortSignal.timeout(10000)) } catch (error) {
      if (error.status !== 401) {
        if (!allowCurrent || !current) throw error
        say('Chưa xác nhận được lần ghi tên mới. Vẫn dùng cấu hình cũ và sẽ thử lại.')
        return current
      }
    }
    if (answer) keep({ ...pending, ten: answer.ten })
  }
  if (pending) rmSync(PENDING, { force: true })
  return readConfig()
}
const readText = path => { try { return readFileSync(path, 'utf8').trim() } catch { return '' } }
const version = () => readText(join(ROOT, 'ban.txt'))
const programOf = ban => join(NEWER, ban, WORKER)
const valid = ban => typeof ban === 'string' && /^[0-9a-f]{16}$/.test(ban)
const complete = ban => valid(ban) && readText(join(NEWER, ban, 'ban.txt')) === ban && existsSync(programOf(ban))
const newest = () => { const ban = readText(USED); return complete(ban) ? programOf(ban) : existsSync(APP) ? APP : SELF }
function use(ban) {
  writeFileSync(USED + '.tmp', ban)
  renameSync(USED + '.tmp', USED)
}

/** A power cut leaves the installed supervisor and the current version intact. Only the last rename activates a download. */
async function update(link, expected) {
  const { ban, tep } = await call(link, 'GET', '/chuong-trinh')
  if (!valid(ban) || ban !== expected || ban === version() || !Array.isArray(tep) || versionOf(tep) !== ban) throw new Error('bản mới không đúng')
  const dir = join(NEWER, ban)
  mkdirSync(dir, { recursive: true })
  put(dir, { tep }, path => /^(?:[\w-]+\/)+[\w-]+\.mjs$/.test(path))
  writeFileSync(join(dir, 'ban.txt'), ban)
  const { ok, out } = await run(process.execPath, [programOf(ban), 'ban'])
  if (!ok || out.split(/\r?\n/)[0] !== ban) throw new Error('bản mới không chạy được: ' + out.split('\n')[0].slice(0, 200))
  writeFileSync(join(dir, 'truoc.txt'), version())
  for (const entry of readdirSync(NEWER, { withFileTypes: true })) {
    if (!entry.isDirectory() || [ban, version()].includes(entry.name) || !complete(entry.name)) continue
    try { rmSync(join(NEWER, entry.name), { recursive: true, force: true }) } catch { /* an older process may still have it open */ }
  }
  use(ban)
}

/** A version that has reached the gate is good. A later stop, such as the computer going down, is no reason to go back. */
function proven(entry) {
  const ban = readText(USED)
  if (valid(ban) && programOf(ban) === entry) rmSync(join(NEWER, ban, 'truoc.txt'), { force: true })
}
/** A new program may pass "ban" yet fail before its first beat. Do not keep starting the same broken version. */
function rollBack(entry) {
  const ban = readText(USED)
  if (!valid(ban) || programOf(ban) !== entry) return false
  if (!existsSync(join(NEWER, ban, 'truoc.txt'))) return false // it has worked before, see proven()
  const previous = readText(join(NEWER, ban, 'truoc.txt'))
  writeFileSync(BAD, JSON.stringify({ ban, at: Date.now() }))
  if (previous !== ban && complete(previous)) use(previous)
  else rmSync(USED, { force: true })
  return true
}

let lock // kept, or it would be closed
/** SQLite releases the lock even when a process is killed. */
async function acquire(file, work = false) {
  const db = new DatabaseSync(join(HOME, file))
  for (let told = false; ; told = true) {
    try { db.exec('BEGIN EXCLUSIVE'); return db } catch (error) { if (error.errcode !== 5) { db.close(); throw error } }
    if (work && !told) say('Chương trình đang chạy ở một cửa sổ khác. Cửa sổ này chờ.')
    await wait(work ? 2000 : 100)
  }
}
/** Registration and removal cannot overwrite one another, even while the gate is answering. */
async function configuring(action) {
  const db = await acquire('cai-dat.sqlite')
  try { return await action() } finally { db.close() }
}
const printed = kiem => kiem.map(item => `  ${item.dat === true ? 'đạt     ' : item.dat === false ? item.bat_buoc ? 'CHƯA ĐẠT' : 'nên sửa ' : 'chưa rõ '}  ${item.ten}: ${item.ghi_chu}`).join('\n')

async function install(url, ma) {
  mkdirSync(HOME, { recursive: true })
  const khoa = randomBytes(32).toString('base64url'), found = await check(HOME, { gate: true })
  console.log('Kết quả tự kiểm:\n' + printed(found.kiem))
  // The key is kept before the gate learns it. Without the answer the code would be used up and the key lost.
  await configuring(async () => {
    await reconcile()
    keep({ url, khoa }, PENDING)
    try {
      const { ten } = await call({ url }, 'POST', '/ghi-ten', { ma, khoa, ...found, that: { ...found.that, ban: version() } })
      keep({ url, khoa, ten })
      rmSync(PENDING, { force: true })
      console.log('\nĐã ghi tên máy "' + ten + '". Mở Admin, trang Agent system, mục Máy trạm để xem và duyệt.')
    } catch (error) { if (error.status === 400) rmSync(PENDING, { force: true }); throw error }
  })
  if (process.env.AGENT_TEAM_MAY_AUTOSTART === '0') return
  try { turnOn(system(), { node: process.execPath, worker: existsSync(APP) ? APP : SELF, uid: String(process.getuid?.() ?? '') }); console.log('Chương trình đã chạy và sẽ tự chạy khi mở máy. Có thể đóng cửa sổ này.') }
  catch (error) { console.log(`Chưa đặt được tự chạy (${String(error.stderr || error.message).trim().split('\n')[0]}). Chạy bằng tay: node "${SELF}" chay`) }
}

/** Beats, checks and works until it is removed or there is a new version. */
async function serve() {
  lock = await acquire('dang-chay.sqlite', true)
  if (process.connected && realpathSync(newest()) !== realpathSync(SELF)) return NEW_VERSION // a waiting child may have missed an update
  let current = null, running, checked = 0, asked = true, state = '', stop = new AbortController(), off = [], counted = 0, broken = {}, ready = false
  try { broken = { ...JSON.parse(readText(BAD)), rollback: true } } catch { /* no failed version */ }
  const hands = orcaHands({ home: HOME, off: () => off, log: say })
  const forget = async () => {
    try { return await hands.forget() } catch (error) { say('Chưa dọn hết trong Orca: ' + error.message); return false }
  }
  let link
  for (;;) {
    try { link = await configuring(() => reconcile(true)); break } catch (error) {
      say('Chưa đối soát được lần ghi tên, sẽ thử lại: ' + error.message)
      await wait(BEAT)
    }
  }
  if (!link) {
    if (existsSync(join(HOME, 'orca.json')) && !await forget()) say('Còn việc cần dọn trong Orca. Chạy lại khi Orca sẵn sàng.')
    console.error('Máy này chưa cài. Chạy lệnh cài trong Admin.')
    return 0
  }
  const ours = () => readConfig()?.khoa === link.khoa
  let lastCheck = Date.now()
  await hands.clean().catch(error => say('chưa dọn được việc cũ: ' + error.message))
  for (;;) {
    try {
      if (!current && existsSync(PENDING) && Date.now() - lastCheck >= WAIT_CHECK) {
        await configuring(() => reconcile(true))
        lastCheck = Date.now()
      }
      if (!current && !ours() && !await configuring(ours)) return NEW_VERSION
      let found = {}
      if (!current && (asked || Date.now() - checked > (['cho-duyet', 'thu-loi'].includes(state) ? WAIT_CHECK : LATER_CHECK))) { found = await check(HOME, { gate: true }); found.that.ban = version() }
      // Also while it works: that is when an account is used up.
      if (Date.now() - counted > WAIT_CHECK) {
        // Orca may have come back while the machine was idle. Return a pending account without waiting for another job.
        if (!current && counted) await hands.clean().catch(error => say('chưa dọn được việc cũ: ' + error.message))
        counted = Date.now()
        found.tai_khoan = await accounts().catch(() => undefined)
      }
      const checking = current, answer = await beat(link, { ...found, viec: checking })
      if (current && (answer.huy || answer.viec && answer.viec !== current)) {
        stop.abort()
        await running
      }
      if (!ready && process.connected) { process.send({ ready: true }); ready = true }
      off = answer.tat || []
      if (found.kiem) { checked = Date.now(); asked = false }
      if (answer.trang_thai !== state) say('trạng thái: ' + (state = answer.trang_thai))
      asked ||= answer.kiem_lai
      if (!current && version() && answer.ban !== version() && !(broken.ban === answer.ban && (broken.rollback || Date.now() - broken.at < LATER_CHECK))) {
        try { await update(link, answer.ban); say('đã tải bản mới'); return NEW_VERSION } catch (error) { broken = { ban: answer.ban, at: Date.now() }; say('chưa đổi được sang bản mới, vẫn chạy bản cũ: ' + error.message) }
      }
      if (answer.viec && !current && checking !== answer.viec) {
        if (!await hands.ready()) {
          say('Đang chờ Orca xác nhận đã dừng Agent cũ. Sẽ thử lại.')
          await wait(BEAT)
          continue
        }
        current = answer.viec
        stop = new AbortController()
        say('nhận việc ' + current)
        running = work(link, current, { hands, stop }).then(done => say(done ? 'đã trả việc' : 'việc này không còn cần'), error => say('việc hỏng: ' + error.message)).finally(() => { current = null })
      }
    } catch (error) {
      if (error.status === 401) {
        stop.abort()
        await running
        // Installed again meanwhile: the new key is not ours to delete.
        const code = await configuring(async () => {
          // A refusal from the old gate says nothing about a pending registration at another one.
          try { await reconcile() } catch (error) {
            say('Chưa đối soát được lần ghi tên, sẽ thử lại: ' + error.message)
            return
          }
          if (!ours()) { say('Máy vừa được cài lại, chạy tiếp với cài đặt mới.'); return NEW_VERSION }
          const clean = await forget()
          rmSync(CONFIG, { force: true })
          if (process.env.AGENT_TEAM_MAY_AUTOSTART !== '0') turnOff(system(), { node: process.execPath, worker: SELF, uid: String(process.getuid?.() ?? '') })
          say(clean ? 'Máy này đã được gỡ trong Admin. Đã xóa khóa và dữ liệu việc.' : 'Máy này đã được gỡ trong Admin. Còn việc cần dọn trong Orca. Chạy lại khi Orca sẵn sàng.')
          return 0
        })
        if (code !== undefined) return code
      } else say(error.message)
    }
    await wait(BEAT)
  }
}

/** The work runs in a program of its own, so a fault or a new version only starts that one again. */
async function supervise() {
  for (;;) {
    const entry = newest(), child = spawn(process.execPath, [entry, 'lam'], { stdio: ['inherit', 'inherit', 'inherit', 'ipc'], windowsHide: true })
    let ready = false
    child.on('message', message => { if (message?.ready === true && !ready) { ready = true; proven(entry) } })
    const end = signal => { child.kill(signal); process.exit(0) }
    for (const signal of ['SIGTERM', 'SIGINT']) process.removeAllListeners(signal).once(signal, () => end(signal))
    const code = await new Promise(done => { child.on('close', done); child.on('error', () => done(1)) })
    if (!ready && code !== NEW_VERSION && existsSync(CONFIG) && rollBack(entry)) { say('Bản mới dừng trước khi nối được với cổng, quay lại bản cũ.'); continue }
    if (code === 0) return
    if (code !== NEW_VERSION) { say('dừng bất ngờ, chạy lại sau 10 giây'); await wait(10000) }
  }
}

async function main([what, url, code]) {
  mkdirSync(HOME, { recursive: true })
  if (what === 'cai' && url && code) return install(url, code)
  if (what === 'chay') return supervise()
  if (what === 'lam') {
    if (process.connected) process.once('disconnect', () => process.exit(NEW_VERSION))
    process.exit(await serve())
  }
  if (what === 'ban') return console.log(version() + (url === 'cai' ? ' pending' : ''))
  if (what === 'kiem') { const link = readConfig(), gate = link && await beat(link, {}).then(() => true, () => false); return console.log(printed((await check(HOME, { gate })).kiem)) }
  const place = { node: process.execPath, worker: SELF, uid: String(process.getuid?.() ?? '') }
  if (what === 'tu-chay') return turnOn(system(), place)
  if (what === 'thoi-tu-chay') return turnOff(system(), place)
  console.error('Cách dùng: node worker.mjs cai <địa chỉ> <mã> | chay | kiem | tu-chay | thoi-tu-chay | ban')
  process.exitCode = 1
}
// Node gives the real path here, but the one that was typed there (macOS: /tmp is a link).
if (process.argv[1] && realpathSync(SELF) === realpathSync(process.argv[1])) main(process.argv.slice(2)).catch(error => { console.error(error.message); process.exitCode = 1 })
