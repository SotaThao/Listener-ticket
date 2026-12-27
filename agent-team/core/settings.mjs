// Settings split between the host file (created by the package installer, read-only to Admin)
// and the Owner file (<home>/cai-dat.json, written atomically by Admin with mode 0600).
import { createHash, randomBytes, timingSafeEqual } from 'node:crypto'
import { chmodSync, existsSync, lstatSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { Refused } from '../step-journal/note.mjs'
import { assertSafePath, scrubSecret, writeJsonAtomic } from './github-auth.mjs'
import { isCode } from './projects.mjs'

export const SERVER_KEYS = Object.freeze(['home', 'models', 'routes', 'sandbox', 'quota', 'cong_may'])
export const OWNER_KEYS = Object.freeze(['ket_noi', 'bao_cao', 'nhat_ky', 'bot_orca'])
export const CONN_NAME_RE = /^[a-z][a-z0-9-]{0,30}$/

const OWNER_KEY_SET = new Set(OWNER_KEYS)
const CONN_KINDS = ['telegram-bot', 'telegram-user']
// Of a real account `bot_id` and `ten_bot` are its own number and username, `ten_hien` its name, `so_cuoi` the end of its phone number.
const CONN_META_KEYS = new Set(['loai', 'khoa', 'bot_id', 'ten_bot', 'quyen_doc_nhom', 'kiem_luc', 'ten_hien', 'so_cuoi'])
const REPORT_KEYS = new Set(['ket_noi', 'den', 'gio', 'ten_den'])
const BOT_ORCA_KEYS = new Set(['ten'])
const isPosix = () => process.platform !== 'win32'
const isPlainObject = value => Boolean(value) && typeof value === 'object' && !Array.isArray(value)
const said = value => typeof value === 'string' && value.trim() !== ''

/** Strip GitHub tokens, Telegram bot tokens, and any explicit secret values from text. */
export function scrubAllSecrets(text, secrets = []) {
  let out = String(text ?? '')
  for (const secret of secrets) {
    if (typeof secret === 'string' && secret.length >= 6) out = out.replaceAll(secret, '[đã ẩn]')
  }
  out = scrubSecret(out)
  // Telegram bot tokens have the shape <bot_id>:<secret>
  out = out.replace(/\b\d{6,15}:[A-Za-z0-9_-]{20,}\b/g, '[đã ẩn]')
  out = out.replace(/\/bot[^/\s]+/g, '/bot[đã ẩn]')
  return out
}

export function ownerSettingsFile(home) {
  const file = join(home, 'cai-dat.json')
  assertSafePath(home, file)
  return file
}

export function connectionTokenFile(home, name) {
  if (typeof name !== 'string' || !CONN_NAME_RE.test(name)) {
    throw new Refused('data', 'Tên kết nối chỉ gồm chữ thường, số và dấu gạch ngang, bắt đầu bằng chữ cái (tối đa 31 ký tự).')
  }
  const file = join(home, 'ket-noi', `${name}.token`)
  assertSafePath(home, file)
  return file
}

export function writeTextAtomic(base, file, text) {
  assertSafePath(base, file)
  const dir = dirname(file)
  mkdirSync(dir, { recursive: true, mode: 0o700 })
  if (isPosix()) chmodSync(dir, 0o700)
  const tmp = `${file}.${process.pid}.${randomBytes(4).toString('hex')}.tmp`
  writeFileSync(tmp, text, { mode: 0o600 })
  if (isPosix()) chmodSync(tmp, 0o600)
  for (let i = 0; ; i++) {
    try { renameSync(tmp, file); return } catch (error) {
      if (i >= 5 || !['EPERM', 'EBUSY', 'EACCES'].includes(error.code)) {
        rmSync(tmp, { force: true })
        throw error
      }
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 20)
    }
  }
}

export function writeConnectionToken(home, name, token) {
  const clean = typeof token === 'string' ? token.trim() : ''
  if (!clean || clean.length > 500 || /[\s\r\n]/.test(clean)) {
    throw new Refused('data', 'Token Telegram không hợp lệ.')
  }
  const file = connectionTokenFile(home, name)
  writeTextAtomic(home, file, clean + '\n')
  return file
}

export function removeConnectionToken(home, name) {
  const file = connectionTokenFile(home, name)
  rmSync(file, { force: true })
}

export function validateOwnerSettings(data, { home } = {}) {
  if (!isPlainObject(data)) {
    throw new Refused('settings', 'Tệp cai-dat.json không hợp lệ: phải là đối tượng JSON.')
  }
  for (const key of Object.keys(data)) {
    if (!OWNER_KEY_SET.has(key)) {
      throw new Refused('settings', `Tệp cai-dat.json chứa mục không được phép: "${key}".`)
    }
  }
  if (Object.hasOwn(data, 'ket_noi')) {
    if (!isPlainObject(data.ket_noi)) {
      throw new Refused('settings', 'Tệp cai-dat.json có mục ket_noi không hợp lệ.')
    }
    for (const [name, entry] of Object.entries(data.ket_noi)) {
      if (!CONN_NAME_RE.test(name) || !isPlainObject(entry)) {
        throw new Refused('settings', `Kết nối "${name}" trong cai-dat.json không hợp lệ.`)
      }
      for (const k of Object.keys(entry)) {
        if (!CONN_META_KEYS.has(k)) {
          throw new Refused('settings', `Kết nối "${name}" chứa khóa không được phép: "${k}".`)
        }
      }
      if (!CONN_KINDS.includes(entry.loai) || !said(entry.khoa)) {
        throw new Refused('settings', `Kết nối "${name}" thiếu loại hoặc đường dẫn tệp khóa hợp lệ.`)
      }
      if (home) {
        try { assertSafePath(home, entry.khoa) } catch {
          throw new Refused('settings', `Đường dẫn khóa của kết nối "${name}" phải nằm trong thư mục dữ liệu.`)
        }
      }
      if (entry.bot_id !== undefined && (!Number.isInteger(entry.bot_id) || entry.bot_id <= 0)) {
        throw new Refused('settings', `bot_id của kết nối "${name}" không hợp lệ.`)
      }
      if (entry.ten_bot !== undefined && typeof entry.ten_bot !== 'string') {
        throw new Refused('settings', `ten_bot của kết nối "${name}" không hợp lệ.`)
      }
      if (entry.loai === 'telegram-user' && !entry.bot_id) {
        throw new Refused('settings', `Kết nối "${name}" thiếu mã tài khoản.`)
      }
      if (entry.ten_hien !== undefined && typeof entry.ten_hien !== 'string' || entry.so_cuoi !== undefined && !/^\d{0,2}$/.test(entry.so_cuoi)) {
        throw new Refused('settings', `Tên hoặc số cuối của kết nối "${name}" không hợp lệ.`)
      }
      if (entry.quyen_doc_nhom !== undefined && typeof entry.quyen_doc_nhom !== 'boolean') {
        throw new Refused('settings', `quyen_doc_nhom của kết nối "${name}" không hợp lệ.`)
      }
      if (entry.kiem_luc !== undefined && !Number.isFinite(entry.kiem_luc)) {
        throw new Refused('settings', `kiem_luc của kết nối "${name}" không hợp lệ.`)
      }
    }
  }
  if (Object.hasOwn(data, 'bao_cao') && data.bao_cao !== null) {
    const r = data.bao_cao
    if (!isPlainObject(r)) {
      throw new Refused('settings', 'Mục bao_cao trong cai-dat.json không hợp lệ.')
    }
    for (const k of Object.keys(r)) {
      if (!REPORT_KEYS.has(k)) {
        throw new Refused('settings', `Mục bao_cao chứa khóa không được phép: "${k}".`)
      }
    }
    if (!said(r.ket_noi) || !CONN_NAME_RE.test(r.ket_noi)) {
      throw new Refused('settings', 'Mục bao_cao thiếu tên kết nối hợp lệ.')
    }
    if (r.den !== undefined && r.den !== null && (!said(r.den) || /[\r\n]/.test(r.den))) {
      throw new Refused('settings', 'Nơi nhận báo cáo (bao_cao.den) không hợp lệ.')
    }
    if (r.gio !== undefined && (!Number.isInteger(r.gio) || r.gio < 0 || r.gio > 23)) {
      throw new Refused('settings', 'Giờ gửi báo cáo phải là số nguyên từ 0 đến 23.')
    }
    if (r.ten_den !== undefined && r.ten_den !== null && typeof r.ten_den !== 'string') {
      throw new Refused('settings', 'Tên nơi nhận báo cáo không hợp lệ.')
    }
  }
  if (Object.hasOwn(data, 'nhat_ky')) {
    if (!isPlainObject(data.nhat_ky)) {
      throw new Refused('settings', 'Mục nhat_ky trong cai-dat.json không hợp lệ.')
    }
    for (const [ma, url] of Object.entries(data.nhat_ky)) {
      if (!isCode(ma) || !said(url) || /[\r\n]/.test(url)) {
        throw new Refused('settings', `Mục nhat_ky cho dự án "${ma}" không hợp lệ.`)
      }
    }
  }
  if (Object.hasOwn(data, 'bot_orca') && data.bot_orca !== null) {
    if (!isPlainObject(data.bot_orca)) {
      throw new Refused('settings', 'Mục bot_orca trong cai-dat.json không hợp lệ.')
    }
    for (const k of Object.keys(data.bot_orca)) {
      if (!BOT_ORCA_KEYS.has(k)) {
        throw new Refused('settings', `Mục bot_orca chứa khóa không được phép: "${k}".`)
      }
    }
    if (!said(data.bot_orca.ten)) {
      throw new Refused('settings', 'Mục bot_orca.ten không hợp lệ.')
    }
  }
  return data
}

/** Read and validate <home>/cai-dat.json. Never overwrites a corrupt file. */
export function readOwnerSettings(home) {
  const file = ownerSettingsFile(home)
  const info = lstatSync(file, { throwIfNoEntry: false })
  if (!info) return { exists: false, data: {} }
  if (!info.isFile()) {
    throw new Refused('settings', 'Tệp cai-dat.json không phải tệp thường.')
  }
  let parsed
  try {
    parsed = JSON.parse(readFileSync(file, 'utf8'))
  } catch {
    throw new Refused('settings', 'Tệp cai-dat.json bị hỏng (JSON không đọc được). Chưa ghi đè dữ liệu; hãy kiểm tra tệp này trên máy chủ.')
  }
  return { exists: true, data: validateOwnerSettings(parsed, { home }) }
}

/** Write <home>/cai-dat.json atomically (0600). Refuses to overwrite an existing corrupt file. */
export function writeOwnerSettings(home, nextData) {
  // Refuse if the existing file is corrupt so we never silently destroy Owner data.
  if (existsSync(ownerSettingsFile(home))) readOwnerSettings(home)
  validateOwnerSettings(nextData, { home })
  const file = ownerSettingsFile(home)
  writeJsonAtomic(home, file, nextData)
  return nextData
}

/** Read, transform, validate and atomically persist <home>/cai-dat.json. Admin, the supervisor and Listener all change it, so
 *  one at a time: otherwise the later one would put back what the other had just changed. */
export function updateOwnerSettings(home, updater) {
  const file = join(home, 'cai-dat.khoa')
  assertSafePath(home, file)
  const db = new DatabaseSync(file, { timeout: 5000 })
  try {
    if (isPosix()) chmodSync(file, 0o600)
    db.exec('BEGIN EXCLUSIVE')
    const { data } = readOwnerSettings(home)
    return writeOwnerSettings(home, updater(structuredClone(data)))
  } finally { db.close() }
}

/** Read the host settings file (created by installer). */
export function readServerSettings(file) {
  let parsed
  try {
    parsed = JSON.parse(readFileSync(file, 'utf8'))
  } catch {
    throw new Refused('settings', `Không đọc được tệp cài đặt máy chủ "${file}".`)
  }
  if (!isPlainObject(parsed) || !said(parsed.home)) {
    throw new Refused('settings', 'Tệp cài đặt máy chủ thiếu đường dẫn home hợp lệ.')
  }
  if (resolve(file) === resolve(ownerSettingsFile(parsed.home))) {
    throw new Refused('settings', 'Tệp cài đặt máy chủ không được là cai-dat.json trong home: tên đó dành cho cài đặt của Owner. Hãy đặt tên khác.')
  }
  return parsed
}

/** Read host settings and merge <home>/cai-dat.json on top (per Owner section). */
export function settingsOf(file) {
  const server = readServerSettings(file)
  const { exists, data } = readOwnerSettings(server.home)
  if (!exists) return { ...server }
  const merged = { ...server }
  for (const key of OWNER_KEYS) {
    if (Object.hasOwn(data, key)) merged[key] = data[key]
  }
  return merged
}

const REPORT_CHALLENGE_TTL_MS = 15 * 60 * 1000
const BOT_USERNAME_RE = /^[A-Za-z0-9_]{3,64}$/

export function reportPendingFile(home) {
  const file = join(home, 'bao-cao-cho.json')
  assertSafePath(home, file)
  return file
}

function pendingChallenge(home, now) {
  const file = reportPendingFile(home)
  const info = lstatSync(file, { throwIfNoEntry: false })
  if (!info?.isFile()) return null
  try {
    const data = JSON.parse(readFileSync(file, 'utf8'))
    return data && typeof data === 'object' && Number.isFinite(data.het_han) && now < data.het_han ? data : null
  } catch { return null }
}

export function readReportChallengeState(home, now = Date.now()) {
  const data = pendingChallenge(home, now)
  return data && { ket_noi: data.ket_noi, het_han: data.het_han }
}

/** What a real account compares a private message with. Without it no private chat is read at all. */
export function reportCodeWaiting(home, ket_noi, now = Date.now()) {
  const data = pendingChallenge(home, now)
  return data?.ket_noi === ket_noi && /^[0-9a-f]{64}$/.test(data.bam) ? { bam: data.bam, het_han: data.het_han } : null
}

export function clearReportChallenge(home) {
  rmSync(reportPendingFile(home), { force: true })
}

/** Create a one-time report destination link. Only the SHA-256 hash is stored on disk (mode 0600, 15 min TTL).
 *  A real account cannot be started like a bot: the Owner sends it the code as a message, which the link only prepares. */
export function createReportChallenge(home, { ket_noi, ten_bot, loai, now = Date.now() }) {
  const real = loai === 'telegram-user'
  if (typeof ket_noi !== 'string' || !CONN_NAME_RE.test(ket_noi)) {
    throw new Refused('data', 'Kết nối Telegram không hợp lệ.')
  }
  const named = typeof ten_bot === 'string' && BOT_USERNAME_RE.test(ten_bot)
  if (!real && !named) {
    throw new Refused('telegram', 'Chưa rõ tên bot Telegram. Hãy kiểm tra kết nối Telegram trước.')
  }
  const code = randomBytes(18).toString('base64url')
  const bam = createHash('sha256').update(code).digest('hex')
  const het_han = now + REPORT_CHALLENGE_TTL_MS
  writeJsonAtomic(home, reportPendingFile(home), { ket_noi, bam, het_han, tao_luc: now })
  return { ket_noi, url: named ? `https://t.me/${ten_bot}?${real ? 'text' : 'start'}=${code}` : null, het_han, phut: 15, ...(real ? { ma: code } : {}) }
}

/** Verify the code of /start <code>, or of a message to a real account, in a private chat. Invalid/expired/reused codes return false silently. */
export function verifyAndConsumeReportChallenge(home, { ket_noi, payload, chatId, chatName = '', now = Date.now() }) {
  if (typeof payload !== 'string' || payload.length < 16 || payload.length > 64) return false
  const file = reportPendingFile(home)
  const info = lstatSync(file, { throwIfNoEntry: false })
  if (!info?.isFile()) return false
  let pending
  try { pending = JSON.parse(readFileSync(file, 'utf8')) } catch { return false }
  if (!pending || typeof pending !== 'object' || typeof pending.bam !== 'string' || !/^[0-9a-f]{64}$/.test(pending.bam)) return false
  if (!Number.isFinite(pending.het_han) || now >= pending.het_han) {
    rmSync(file, { force: true })
    return false
  }
  if (pending.ket_noi !== ket_noi) return false
  const candidate = createHash('sha256').update(payload).digest()
  const expected = Buffer.from(pending.bam, 'hex')
  if (candidate.length !== expected.length || !timingSafeEqual(candidate, expected)) return false

  // Valid one-time code: invalidate immediately before updating settings so it can never be reused.
  rmSync(file, { force: true })
  updateOwnerSettings(home, data => ({
    ...data,
    bao_cao: {
      ket_noi,
      den: String(chatId),
      gio: Number.isInteger(data.bao_cao?.gio) ? data.bao_cao.gio : 18,
      ten_den: typeof chatName === 'string' && chatName.trim() ? chatName.trim().slice(0, 120) : null,
    },
  }))
  return true
}
