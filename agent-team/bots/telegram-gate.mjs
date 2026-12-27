// Cổng Telegram: the one process that has the sessions of real Telegram accounts open, by way of channels/telegram_user.py.
// The supervisor starts it only while there is such an account or somebody logs one in. Everybody else asks over a socket in
// the data folder; there is no network port. What may be sent where is decided here again, whoever asks.
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { chmodSync, existsSync, readdirSync, readFileSync, renameSync, rmSync } from 'node:fs'
import { createServer } from 'node:net'
import { delimiter, join } from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as wait } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { writeJsonAtomic } from '../core/github-auth.mjs'
import { reportCodeWaiting, settingsOf } from '../core/settings.mjs'
import { accountDir, keyFile, LOGIN_MS, loginDir, makePrivate, REAL, removeDir, writeStates } from '../core/telegram-user.mjs'
import { Refused } from '../step-journal/note.mjs'
import { gateAddress, pipeFile } from './channels/telegram-user.mjs'

const PROGRAM = fileURLToPath(new URL('./channels/telegram_user.py', import.meta.url))
const LIB = fileURLToPath(new URL('../../lib', import.meta.url)) // of the release: Telethon and what it needs, see the installer
const LOOK_MS = 1000, MAX_ASK = 1 << 20
const python = () => process.env.AGENT_TEAM_PYTHON || (process.platform === 'win32' ? 'python' : existsSync('/usr/bin/python3') ? '/usr/bin/python3' : 'python3')

/** The Python program. It ends when its stdin closes, so it never outlives this process. */
function startProgram(home, onEvent) {
  const env = { PATH: process.env.PATH, PYTHONPATH: [process.env.PYTHONPATH, LIB].filter(Boolean).join(delimiter), PYTHONUTF8: '1', PYTHONDONTWRITEBYTECODE: '1' }
  if (process.platform === 'win32') env.SystemRoot = process.env.SystemRoot
  const child = spawn(python(), [PROGRAM, join(home, 'telegram.khoa')], { env, stdio: ['pipe', 'pipe', 'inherit'], windowsHide: true })
  const waiting = new Map()
  let count = 0
  const ended = new Promise(resolve => { child.on('error', () => resolve('không khởi động được Python')); child.on('close', code => resolve(`kết thúc với mã ${code}`)) })
  ended.then(() => { for (const { reject } of waiting.values()) reject(new Error('Chương trình Telegram đã dừng.')); waiting.clear() })
  child.stdin.on('error', () => {}) // `close` says so
  createInterface({ input: child.stdout }).on('line', line => {
    const { id, ok, ket_qua, loi, ...more } = JSON.parse(line)
    if (id === undefined) return onEvent(more, loi)
    const one = waiting.get(id)
    waiting.delete(id)
    if (ok) one?.resolve(ket_qua)
    else one?.reject(Object.assign(new Error(loi), more))
  })
  return {
    ended,
    order: (lenh, data) => new Promise((resolve, reject) => {
      waiting.set(++count, { resolve, reject })
      child.stdin.write(JSON.stringify({ id: count, lenh, ...data }) + '\n')
    }),
    async stop() {
      child.stdin.end()
      const hard = setTimeout(() => child.kill('SIGKILL'), 12000)
      await ended
      clearTimeout(hard)
    },
  }
}

export async function runTelegramGate({ file, home, team, log = console.error, onEnd = () => {} }) {
  gateAddress(home) // too long a path is said before anything is started
  const boxes = new Map(), states = {}, logins = new Map(), held = new Set()
  /** What was seen and is not a message: groups nobody assigned, and the code for the reports. Only kept in memory. */
  const box = name => boxes.get(name) ?? boxes.set(name, { la: [], ma: [], ring: () => {} }).get(name)
  let ready
  const started = new Promise(resolve => { ready = resolve })
  const program = startProgram(home, ({ su_kien, ten, ...what }, loi) => {
    if (su_kien === 'san-sang') return ready(true)
    if (su_kien === 'tinh-trang') {
      states[ten] = { loi: loi ?? null, cho_den: what.cho_den ?? null }
      return writeStates(home, states)
    }
    const { [su_kien]: list, ring } = box(ten)
    if (list.push(what) > 200) list.shift()
    ring()
  })
  const early = await Promise.race([started, program.ended])
  if (early !== true) throw new Error(`Chương trình Telegram ${early}.`)

  const chatsOf = name => team.channels().filter(channel => channel.ma.startsWith(name + ':')).map(channel => ({ ...channel, chat: channel.ma.slice(name.length + 1) }))
  const real = () => Object.entries(settingsOf(file).ket_noi || {}).filter(([, entry]) => entry?.loai === REAL)
  let last = '', opened = []
  /** Tell the program which accounts there are, whose messages it may keep, and where the reports go. */
  async function look() {
    const settings = settingsOf(file), names = real().map(([name]) => name), given = {}
    for (const name of held) if (!names.includes(name)) held.delete(name)
    for (const [name, entry] of real()) {
      if (held.has(name)) continue
      let key
      try { key = JSON.parse(readFileSync(entry.khoa, 'utf8')) } catch {
        states[name] = { loi: 'Thiếu hoặc không đọc được tệp khóa của kết nối này.', cho_den: null }
        writeStates(home, states)
        continue
      }
      const den = settings.bao_cao?.ket_noi === name ? Number(settings.bao_cao.den) : NaN
      given[name] = { thu_muc: accountDir(home, name), api_id: key.api_id, api_hash: key.api_hash, tai_khoan: entry.bot_id,
        kenh: chatsOf(name).filter(channel => channel.bat).map(channel => Number(channel.chat)).filter(Number.isSafeInteger),
        nhan: Number.isSafeInteger(den) ? den : null, ma_cho: reportCodeWaiting(home, name) }
    }
    const next = JSON.stringify(given)
    if (next === last) return
    last = next
    opened = []
    await program.order('cau-hinh', { ket_noi: given })
    opened = Object.keys(given)
  }

  async function dropLogin(phien, dang_xuat = false) {
    const login = logins.get(phien)
    if (!login) return { da_dang_xuat: false }
    logins.delete(phien)
    clearTimeout(login.timer)
    try { return await program.order('bo-dang-nhap', { phien, dang_xuat }) } finally { removeDir(login.dir) }
  }
  const loginOf = phien => {
    if (typeof phien !== 'string' || !logins.has(phien)) throw new Refused('expired', 'Lượt đăng nhập này đã hết hạn hoặc đã hủy. Hãy bắt đầu lại.')
    return logins.get(phien)
  }
  /** One step of a login. After an error that cannot be tried again the login is over, and nothing of it is left. */
  async function step(phien, lenh, data) {
    loginOf(phien)
    try { return await program.order(lenh, { phien, ...data }) } catch (error) {
      if (!error.lai) await dropLogin(phien)
      throw Object.assign(error, { con: Boolean(error.lai) })
    }
  }

  const ORDERS = {
    async nhan({ ten, cursor, biet, giay }, gone) {
      // Listener starts anew with every connection, often before this one has looked. That is no fault of the connection.
      for (const end = Date.now() + giay * 1000; !opened.includes(ten); await wait(100)) {
        await look()
        if (opened.includes(ten)) break
        if (Date.now() > end) return { tin: [], cho: [], la: [], ma: [], loi: states[ten]?.loi ?? null }
      }
      const mine = box(ten), ask = seconds => program.order('nhan', { ten, cursor, biet, giay: seconds })
      const seen = () => mine.la.length || mine.ma.length
      const rang = new Promise(resolve => { mine.ring = resolve })
      const messages = ask(seen() ? 0 : giay)
      messages.catch(() => {})
      const got = await Promise.race([messages, rang]) ?? await ask(0)
      return gone() ? null : { ...got, la: mine.la.splice(0), ma: mine.ma.splice(0) }
    },
    async gui({ ten, den, noi_dung, tra_loi }) {
      const { bao_cao } = settingsOf(file)
      // Read anew for every message: what was allowed a moment ago does not count.
      if (!(chatsOf(ten).some(channel => channel.chat === den && !channel.chi_doc) || bao_cao?.ket_noi === ten && bao_cao.den === den) || !Number.isSafeInteger(Number(den))) {
        throw Object.assign(new Refused('place', 'Nơi này không phải kênh đã gán hay nơi nhận báo cáo nên không được gửi.'), { sent: false, never: true })
      }
      return program.order('gui', { ten, den: Number(den), noi_dung, tra_loi: tra_loi ? Number(tra_loi) : null })
    },
    async kiem({ ten }) {
      await look() // it may have been connected this very moment
      return program.order('kiem', { ten })
    },
    async nhom({ ten }) {
      await look()
      return program.order('nhom', { ten })
    },
    /** Log out of Telegram and delete the files. They go in any case. */
    async go({ ten }) {
      held.add(ten)
      opened = opened.filter(name => name !== ten)
      try { return await program.order('dong', { ten, dang_xuat: true }) } finally {
        removeDir(accountDir(home, ten))
        last = ''
        delete states[ten]
        writeStates(home, states)
      }
    },
    async 'dang-nhap'({ ten, api_id, api_hash, so }) {
      for (const old of [...logins.keys()]) await dropLogin(old, true) // one at a time
      const phien = randomBytes(16).toString('hex'), dir = makePrivate(loginDir(home, phien))
      const timer = setTimeout(() => { dropLogin(phien, true).catch(error => log(`[telegram] ${error.message}`)) }, LOGIN_MS)
      logins.set(phien, { ten, dir, timer, key: { api_id, api_hash } })
      try { await program.order('dang-nhap', { phien, thu_muc: dir, api_id, api_hash, so }) } catch (error) {
        await dropLogin(phien)
        throw error
      }
      return { phien, het_han: Date.now() + LOGIN_MS }
    },
    ma: ({ phien, ma }) => step(phien, 'ma', { ma }),
    'mat-khau': ({ phien, mat_khau }) => step(phien, 'mat-khau', { mat_khau }),
    huy: ({ phien }) => dropLogin(phien, true),
    /** The login is finished and may stay. The inbox of the same account from before is kept, its old session is logged out. */
    async 'giu-lai'({ phien }) {
      const { ten, dir, key } = loginOf(phien), to = makePrivate(accountDir(home, ten))
      held.add(ten)
      opened = opened.filter(name => name !== ten)
      try {
        await program.order('dong', { ten, dang_xuat: true })
        await program.order('bo-dang-nhap', { phien, dang_xuat: false })
        for (const name of readdirSync(to).filter(name => name.startsWith('phien.session'))) rmSync(join(to, name), { force: true })
        for (const name of readdirSync(dir)) renameSync(join(dir, name), join(to, name))
        writeJsonAtomic(home, keyFile(home, ten), key)
      } finally {
        await dropLogin(phien)
        held.delete(ten)
        last = ''
      }
      return {}
    },
  }

  const server = createServer(socket => {
    let raw = '', asked = false
    socket.setEncoding('utf8')
    socket.on('error', () => {})
    socket.on('data', async data => {
      raw += data
      if (raw.length > MAX_ASK) return socket.destroy()
      if (asked || !raw.includes('\n')) return
      asked = true
      let answer
      try {
        const { lenh, ...request } = JSON.parse(raw)
        if (!Object.hasOwn(ORDERS, lenh)) throw new Refused('data', 'Cổng Telegram không có lệnh này.')
        answer = { ok: true, ket_qua: await ORDERS[lenh](request, () => socket.destroyed) }
      } catch (error) {
        const { sent, never, cho, ma, lai, con } = error
        answer = { ok: false, loi: error.message, sent, never, cho, ma: ma ?? (error instanceof Refused ? error.code : undefined), lai, con }
      }
      if (!socket.destroyed) socket.end(JSON.stringify(answer))
    })
  })
  let address
  if (process.platform === 'win32') {
    address = `\\\\.\\pipe\\agent-team-${randomBytes(16).toString('hex')}`
  } else {
    address = gateAddress(home)
    rmSync(address, { force: true })
  }

  let closing = false, timer
  const close = async () => {
    if (closing) return
    closing = true
    clearTimeout(timer)
    for (const { timer } of logins.values()) clearTimeout(timer)
    server.close()
    await program.stop()
    for (const { dir } of logins.values()) removeDir(dir)
    rmSync(process.platform === 'win32' ? pipeFile(home) : address, { force: true })
  }
  // Without the program there is nothing to give. The supervisor starts both again.
  program.ended.then(async why => {
    if (closing) return
    log(`[telegram] Chương trình Telegram ${why}.`)
    await close()
    onEnd()
  })
  try {
    await look()
    const old = process.umask(0o177) // nobody else may open the socket, not even for a moment
    try { await new Promise((resolve, reject) => { server.once('error', reject); server.listen(address, resolve) }) } finally { process.umask(old) }
    if (process.platform === 'win32') writeJsonAtomic(home, pipeFile(home), { ong: address })
    else chmodSync(address, 0o600)
  } catch (error) {
    await close()
    throw error
  }
  let trouble = ''
  const again = () => {
    timer = setTimeout(async () => {
      try { await look(); trouble = '' } catch (error) {
        if (!closing && error.message !== trouble) log(`[telegram] ${trouble = error.message}`)
      }
      if (!closing) again()
    }, LOOK_MS)
  }
  again()
  return { close }
}
