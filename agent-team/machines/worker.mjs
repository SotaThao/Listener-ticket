#!/usr/bin/env node
// The program of a worker machine. It calls the gate, has Orca do one job at a time in a worktree of its own, and sends back
// what the Agent left there. It has no GitHub key and knows no ticket: only the files of the job.
//   node worker.mjs cai <address> <code>   once: check this machine and ask the Owner for approval
//   node worker.mjs chay                   work, and start again after a fault or a new version
//   node worker.mjs kiem | tu-chay | thoi-tu-chay
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { chmodSync, existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { commitBaseline } from '../../listener/gd2-native/microbig-workspace.mjs'
import { turnOff, turnOn } from './autostart.mjs'
import { accounts } from './accounts.mjs'
import { look as check, system, tools } from './checks.mjs'
import { orcaHands } from './orca.mjs'
import { changes, decode, encode, look, put } from './pack.mjs'

const HOME = process.env.AGENT_TEAM_MAY_HOME || join(homedir(), '.agent-team'), CONFIG = join(HOME, 'may.json'), APP = join(HOME, 'app')
const FOREVER = 2 ** 31 - 1, WIN = process.platform === 'win32'
const BEAT = Number(process.env.AGENT_TEAM_MAY_BEAT) || 10000, SYNC = Math.min(2000, BEAT)
const NEW_VERSION = 75, WAIT_CHECK = 60000, LATER_CHECK = 600000
/** Ends early when `signal` fires. */
const wait = (ms, signal) => new Promise(done => { const timer = setTimeout(done, ms); signal?.addEventListener('abort', () => { clearTimeout(timer); done() }, { once: true }) })
const say = text => console.log(`${new Date().toLocaleTimeString('vi-VN')} ${text}`)

/** One request to the gate. `status` on the error: what the gate said; without it the gate was not reached. */
export async function call({ url, khoa }, method, path, value) {
  let response
  try {
    response = await fetch(url + path, { method, headers: khoa ? { Authorization: 'Bearer ' + khoa } : {}, body: value === undefined ? undefined : await encode(value), redirect: 'error', signal: AbortSignal.timeout(600000) })
  } catch (error) { throw new Error(`không tới được cổng máy (${error.cause?.code || error.name})`) }
  const answer = await decode(Buffer.from(await response.arrayBuffer())).catch(() => ({}))
  if (!response.ok) throw Object.assign(new Error(answer.loi || 'HTTP ' + response.status), { status: response.status })
  return answer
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

/** Do the job `id`. `hands`: where it is done and by whom, see orca.mjs. Resolves when the gate has the result, or no longer wants it. */
export async function work(link, id, { hands, every = SYNC, stop = new AbortController() }) {
  const ask = (method, value) => call(link, method, '/viec/' + id, value)
  const gone = error => [401, 410].includes(error.status)
  let events = [], known = new Map(), before = new Map(), busy = false, ended = false, watch
  try {
    const job = await ask('GET'), skip = new RegExp(job.bo_qua)
    // The code as it was, so the changes so far show as changes.
    const original = new Map(job.goc), code = job.tep.filter(([path]) => path.startsWith('repo/')), now = new Set(code.map(([path]) => path))
    const base = [...code.map(([path, data, runs]) => [path, original.get(path.slice(5)) ?? data, runs]), ...job.goc.filter(([path]) => !now.has('repo/' + path)).map(([path, data]) => ['repo/' + path, data, 0])]
    let dir, repo
    const fault = error => ({ loi: { message: error.message, reason: error.reason, quota: error.quota === true, resetAt: error.resetAt ?? null } })
    try { dir = await hands.open(job, base) } catch (error) {
      // Without a place to work there is nothing to send but the reason.
      for (let pause = every; !stop.signal.aborted; pause = Math.min(pause * 2, 60000)) try { await ask('POST', { xong: fault(error) }); return true } catch (failed) { if (gone(failed)) return false; say(failed.message); await wait(pause, stop.signal) }
      return false
    }
    repo = join(dir, 'repo')
    const ours = path => path === 'RESULT.json' || /^journal(?:\/buoc-\d{1,3}\.md)?$/.test(path) || /^(?:evidence|logs)(?:\/[^/]+)?$/.test(path) || path === 'repo' || (path.startsWith('repo/') && !skip.test(path.slice(5)))
    /** Send what is new. A note counts when it has stayed the same between two looks, and takes the code of that moment along. */
    const send = async xong => {
      if (busy || ended) return
      busy = true
      try {
        const now = look(dir, ours, before), settled = new Map(now), said = events.splice(0)
        if (!xong) for (const [path, { sha }] of now) if (/^(?:journal|evidence)\/|^RESULT/.test(path) && before.get(path)?.sha !== sha) { const old = known.get(path); if (old) settled.set(path, old); else settled.delete(path) }
        before = now
        const news = changes(dir, known, settled), tells = [...news.tep.map(item => item[0]), ...news.xoa].some(path => !/^(?:repo|logs)\//.test(path))
        try {
          const answer = await ask('POST', { su_kien: said, ...(xong || tells ? news : {}), ...(xong ? { xong } : {}) })
          if (xong || tells) known = settled
          put(dir, answer, path => /^journal\/buoc-\d{1,3}\.(?:ok|sua)$/.test(path))
        } catch (error) { events = [...said, ...events].slice(-500); throw error }
      } finally { busy = false }
    }
    for (const name of ['evidence', 'journal', 'logs']) mkdirSync(join(dir, name), { recursive: true })
    put(dir, { xoa: job.goc.map(([path]) => 'repo/' + path).filter(path => !now.has(path)) })
    put(dir, { tep: job.tep })
    known = before = look(dir, ours)
    watch = setInterval(() => { send().catch(error => { if (gone(error)) stop.abort(); else say(error.message) }) }, every)
    let xong
    try {
      if (job.cai_dat) await command(job.cai_dat.lenh, repo, stop.signal)
      for (const one of job.chuan_bi) await command(one, repo, stop.signal)
      const { usage } = await hands.agent({ ticketDir: dir, model: job.model, effort: job.effort, prompt: job.prompt.replaceAll(job.dir, dir), storageState: null, staffSession: null, timeoutMs: FOREVER, signal: stop.signal,
        onProgress: event => { events.push(event) } }) ?? {}
      xong = { ket_qua: { usage } }
    } catch (error) {
      xong = fault(error)
    }
    clearInterval(watch)
    // The result is the only copy: it waits here until the gate has it.
    for (let pause = every; !stop.signal.aborted; pause = Math.min(pause * 2, 60000)) {
      try { while (busy) await wait(50); await send(xong); ended = true; return true } catch (error) { if (gone(error)) return false; if (error.status === 400) { xong = { loi: { message: 'machine_files', reason: error.message } }; known = before = look(dir, ours) } say(error.message); await wait(pause, stop.signal) }
    }
    return false
  } catch (error) {
    if (gone(error)) return false
    throw error
  } finally {
    clearInterval(watch)
    await hands.close().catch(error => say('chưa dọn được thư mục việc: ' + error.message)) // pictures and words of a customer do not stay on a machine (MM-52)
  }
}

const readConfig = () => { try { return JSON.parse(readFileSync(CONFIG, 'utf8')) } catch { return null } }
function keep(value) {
  writeFileSync(CONFIG + '.tmp', JSON.stringify(value), { mode: 0o600 })
  if (!WIN) chmodSync(CONFIG + '.tmp', 0o600)
  renameSync(CONFIG + '.tmp', CONFIG)
}
const version = () => { try { return readFileSync(join(APP, 'ban.txt'), 'utf8').trim() } catch { return '' } }

async function update(link) {
  const { ban, tep } = await call(link, 'GET', '/chuong-trinh')
  put(APP, { tep }, path => /^(?:[\w-]+\/)+[\w-]+\.mjs$/.test(path))
  writeFileSync(join(APP, 'ban.txt'), ban)
}
const printed = kiem => kiem.map(item => `  ${item.dat === true ? 'đạt     ' : item.dat === false ? item.bat_buoc ? 'CHƯA ĐẠT' : 'nên sửa ' : 'chưa rõ '}  ${item.ten}: ${item.ghi_chu}`).join('\n')

async function install(url, ma) {
  mkdirSync(HOME, { recursive: true })
  const khoa = randomBytes(32).toString('base64url'), found = await check(HOME, { gate: true })
  console.log('Kết quả tự kiểm:\n' + printed(found.kiem))
  // The key is kept before the gate learns it. Without the answer the code would be used up and the key lost.
  const old = readConfig()
  keep({ url, khoa })
  try {
    const { ten } = await call({ url }, 'POST', '/ghi-ten', { ma, khoa, ...found, that: { ...found.that, ban: version() } })
    keep({ url, khoa, ten })
    console.log(`\nĐã ghi tên máy "${ten}". Mở Admin, trang Năm bot, mục Máy trạm để xem và duyệt.`)
  } catch (error) { if (error.status) { if (old) keep(old); else rmSync(CONFIG, { force: true }) } throw error }
  if (process.env.AGENT_TEAM_MAY_AUTOSTART === '0') return
  try { turnOn(system(), { node: process.execPath, worker: fileURLToPath(import.meta.url), uid: String(process.getuid?.() ?? '') }); console.log('Chương trình đã chạy và sẽ tự chạy khi mở máy. Có thể đóng cửa sổ này.') }
  catch (error) { console.log(`Chưa đặt được tự chạy (${String(error.stderr || error.message).trim().split('\n')[0]}). Chạy bằng tay: node "${fileURLToPath(import.meta.url)}" chay`) }
}

/** Beats, checks and works until it is removed or there is a new version. */
async function serve() {
  const link = readConfig()
  if (!link) { console.error('Máy này chưa cài. Chạy lệnh cài trong Admin.'); return 0 }
  let current = null, checked = 0, asked = true, state = '', stop = new AbortController(), off = [], counted = 0
  const hands = orcaHands({ home: HOME, off: () => off, log: say })
  await hands.clean().catch(error => say('chưa dọn được việc cũ: ' + error.message))
  for (;;) {
    try {
      let found = {}
      if (!current && (asked || Date.now() - checked > (['cho-duyet', 'thu-loi'].includes(state) ? WAIT_CHECK : LATER_CHECK))) { found = await check(HOME, { gate: true }); found.that.ban = version() }
      // Also while it works: that is when an account is used up.
      if (Date.now() - counted > WAIT_CHECK) { counted = Date.now(); found.tai_khoan = await accounts().catch(() => undefined) }
      const answer = await call(link, 'POST', '/nhip', { ...found, viec: current })
      off = answer.tat || []
      if (found.kiem) { checked = Date.now(); asked = false }
      if (answer.trang_thai !== state) say('trạng thái: ' + (state = answer.trang_thai))
      asked ||= answer.kiem_lai
      if (!current && version() && answer.ban !== version()) { await update(link); say('đã tải bản mới'); return NEW_VERSION }
      if (answer.viec && !current) {
        current = answer.viec
        stop = new AbortController()
        say('nhận việc ' + current)
        work(link, current, { hands, stop }).then(done => say(done ? 'đã trả việc' : 'việc này không còn cần'), error => say('việc hỏng: ' + error.message)).finally(() => { current = null })
      }
    } catch (error) {
      if (error.status === 401) {
        stop.abort()
        for (let i = 0; current && i < 100; i++) await wait(100)
        await hands.forget().catch(error => say('chưa dọn hết trong Orca: ' + error.message))
        rmSync(CONFIG, { force: true })
        turnOff(system(), { node: process.execPath, worker: fileURLToPath(import.meta.url), uid: String(process.getuid?.() ?? '') })
        say('Máy này đã được gỡ trong Admin. Đã xóa khóa và dữ liệu việc.')
        return 0
      }
      say(error.message)
    }
    await wait(BEAT)
  }
}

/** The work runs in a program of its own, so a fault or a new version only starts that one again. */
async function supervise() {
  for (;;) {
    const child = spawn(process.execPath, [fileURLToPath(import.meta.url), 'lam'], { stdio: 'inherit', windowsHide: true })
    const end = signal => { child.kill(signal); process.exit(0) }
    for (const signal of ['SIGTERM', 'SIGINT']) process.removeAllListeners(signal).once(signal, () => end(signal))
    const code = await new Promise(done => { child.on('close', done); child.on('error', () => done(1)) })
    if (code === 0) return
    if (code !== NEW_VERSION) { say('dừng bất ngờ, chạy lại sau 10 giây'); await wait(10000) }
  }
}

async function main([what, url, code]) {
  mkdirSync(HOME, { recursive: true })
  if (what === 'cai' && url && code) return install(url, code)
  if (what === 'chay') return supervise()
  if (what === 'lam') process.exit(await serve())
  if (what === 'kiem') { const link = readConfig(), gate = link && await call(link, 'POST', '/nhip', {}).then(() => true, () => false); return console.log(printed((await check(HOME, { gate })).kiem)) }
  const place = { node: process.execPath, worker: fileURLToPath(import.meta.url), uid: String(process.getuid?.() ?? '') }
  if (what === 'tu-chay') return turnOn(system(), place)
  if (what === 'thoi-tu-chay') return turnOff(system(), place)
  console.error('Cách dùng: node worker.mjs cai <địa chỉ> <mã> | chay | kiem | tu-chay | thoi-tu-chay')
  process.exitCode = 1
}
if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) main(process.argv.slice(2)).catch(error => { console.error(error.message); process.exitCode = 1 })
