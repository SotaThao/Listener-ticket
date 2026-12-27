// A Telegram without a network for the tests of real accounts: the Telethon of telethon-gia/ and the folder it takes for Telegram.
import assert from 'node:assert/strict'
import { appendFileSync, chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as wait } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'

export const ACCOUNT = { id: 700100, username: 'chu_shop', ten: 'Chủ Shop', phone: '+84900112233', api_id: 1234567, api_hash: 'fa1eab1efa1eab1efa1eab1efa1eab1e', ma: '58231', mat_khau: 'Mat Khau hai lop! ' }
export const SECRETS = [ACCOUNT.api_hash, ACCOUNT.phone, ACCOUNT.phone.slice(1), ACCOUNT.ma, ACCOUNT.mat_khau.trim()]
export const GROUP = -1001000000001, OTHER = -1001000000002, PERSON = 555001

export async function until(check, label, ms = 20000) {
  for (const end = Date.now() + ms; Date.now() < end; await wait(40)) {
    const value = await check()
    if (value) return value
  }
  assert.fail('timeout: ' + label)
}

export function walk(dir) {
  if (!existsSync(dir)) return []
  return readdirSync(dir, { withFileTypes: true }).flatMap(entry => entry.isDirectory() ? walk(join(dir, entry.name)) : entry.isFile() ? [join(dir, entry.name)] : [])
}
/** The files under `dir` that hold one of these texts. */
export const holding = (dir, texts, skip = () => false) => walk(dir).filter(file => !skip(file)).filter(file => {
  let raw
  try { raw = readFileSync(file) } catch (error) { if (['ENOENT', 'EBUSY', 'EPERM'].includes(error.code)) return false; throw error }
  return texts.some(text => raw.includes(Buffer.from(text)))
})

/** A short path: the socket is in `home`, and macOS already has a long one for temporary files. */
export function fakeTelegram(t) {
  const root = mkdtempSync(join(tmpdir(), 'tk-')), home = join(root, 'h'), host = join(root, 'gia', 'may-chu')
  mkdirSync(host, { recursive: true })
  mkdirSync(home, { mode: 0o700 })
  cpSync(fileURLToPath(new URL('./telethon-gia/telethon', import.meta.url)), join(root, 'gia', 'telethon'), { recursive: true, filter: from => !from.includes('__pycache__') })
  const file = join(root, 'settings.json'), closers = []
  writeFileSync(file, JSON.stringify({ home }))
  const before = process.env.PYTHONPATH
  process.env.PYTHONPATH = join(root, 'gia')
  t.after(async () => {
    for (const close of closers.reverse()) await close()
    if (before === undefined) delete process.env.PYTHONPATH
    else process.env.PYTHONPATH = before
    rmSync(root, { recursive: true, force: true, maxRetries: 30, retryDelay: 200 })
  })
  const put = (name, value) => { writeFileSync(join(host, name + '.tmp'), JSON.stringify(value)); renameSync(join(host, name + '.tmp'), join(host, name)) }
  const lines = name => existsSync(join(host, name)) ? readFileSync(join(host, name), 'utf8').split('\n').filter(Boolean).map(line => JSON.parse(line)) : []
  const accounts = {}
  let count = 100, turn = 0
  const tg = {
    root, home, file, host, later: close => closers.push(close),
    account(account = ACCOUNT) { const { phone, ...rest } = account; accounts[phone] = rest; put('tai-khoan.json', accounts) },
    /** Something is written in a chat the account sees. Returns the number of the message. */
    write(noi_dung, more = {}) {
      const ma = more.ma ?? ++count
      appendFileSync(join(host, 'tin.jsonl'), JSON.stringify({ cua: ACCOUNT.id, chat: GROUP, loai: 'nhom', ten_chat: 'Nhóm Khách', nguoi: 4201, ten_nguoi: 'Khách A', noi_dung, ...more, ma }) + '\n')
      return String(ma)
    },
    /** `faults`: { send: { loai: 'FloodWaitError', giay: 5, lan: 1 } } */
    fail(faults) { turn++; put('loi.json', Object.fromEntries(Object.entries(faults).map(([name, fault]) => [name, { ...fault, dot: turn }]))) },
    sent: () => lines('gui.jsonl'),
    did: viec => lines('viec.jsonl').filter(line => !viec || line.viec === viec),
    /** The session was never open in two programs, and no handler failed. */
    clean() { assert.deepEqual(tg.did().filter(line => line.viec === 'HAI-CHU' || line.viec.startsWith('handler')), []) },
    hold(on) { if (on) writeFileSync(join(host, 'giu-anh'), ''); else rmSync(join(host, 'giu-anh'), { force: true }) },
    /** An account that is logged in already, without the steps of the page. */
    async session(name, account = ACCOUNT) {
      const { DatabaseSync } = await import('node:sqlite')
      const dir = join(home, 'ket-noi', name), key = account.id.toString(16).padStart(32, '0')
      mkdirSync(dir, { recursive: true, mode: 0o700 })
      mkdirSync(join(host, 'phien'), { recursive: true })
      writeFileSync(join(host, 'phien', key), JSON.stringify({ id: account.id, ten: account.ten, username: account.username }))
      const db = new DatabaseSync(join(dir, 'phien.session'))
      db.exec(`CREATE TABLE sessions (auth_key TEXT); CREATE TABLE entities (id INTEGER PRIMARY KEY, hash INTEGER, username TEXT, phone TEXT, name TEXT);
        CREATE TABLE update_state (id INTEGER PRIMARY KEY, pts INTEGER); INSERT INTO sessions VALUES ('${key}'); INSERT INTO update_state VALUES (0, 0)`)
      db.close()
      chmodSync(join(dir, 'phien.session'), 0o600)
      const khoa = join(dir, 'khoa.json')
      writeFileSync(khoa, JSON.stringify({ api_id: account.api_id, api_hash: account.api_hash }), { mode: 0o600 })
      return { loai: 'telegram-user', khoa, bot_id: account.id, ten_bot: account.username, ten_hien: account.ten, so_cuoi: account.phone.slice(-2) }
    },
  }
  return tg
}
