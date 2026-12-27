// File-based status and Admin -> Supervisor request queue under <home>/.
// Admin (owner.mjs) runs without internet access on the server, so every network operation
// goes through this queue; secrets travel only in a 0600 temp file inside <home>/yeu-cau/.bi-mat/.
import { randomBytes } from 'node:crypto'
import { existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { setTimeout as wait } from 'node:timers/promises'
import { Refused } from '../step-journal/note.mjs'
import { assertSafePath, writeJsonAtomic } from './github-auth.mjs'
import { scrubAllSecrets, writeTextAtomic } from './settings.mjs'

export const STATUS_STALE_MS = 15000
export const REQUEST_WAIT_MS = 15000
const RECENT_TTL_MS = 15 * 60 * 1000
const MAX_RECENT = 20
const REQ_ID_RE = /^[0-9a-f]{16,32}$/

export function statusFile(home) {
  const file = join(home, 'trang-thai.json')
  assertSafePath(home, file)
  return file
}

export function reqDir(home) {
  const dir = join(home, 'yeu-cau')
  assertSafePath(home, dir)
  return dir
}

export function secretDir(home) {
  const dir = join(reqDir(home), '.bi-mat')
  assertSafePath(home, dir)
  return dir
}

export function recentResultsFile(home) {
  const file = join(reqDir(home), 'ket-qua.json')
  assertSafePath(home, file)
  return file
}

export function readSupervisorStatus(home, now = Date.now()) {
  const empty = { chay: false, phien: null, pid: null, nhip: null, bat_dau: null, cong_may: false, co_models: null, bot: {} }
  const file = statusFile(home)
  const info = lstatSync(file, { throwIfNoEntry: false })
  if (!info?.isFile()) return empty
  let parsed
  try { parsed = JSON.parse(readFileSync(file, 'utf8')) } catch { return empty }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return empty
  const nhip = Number.isFinite(parsed.nhip) ? parsed.nhip : null
  const chay = nhip !== null && now - nhip <= STATUS_STALE_MS && typeof parsed.phien === 'string' && parsed.phien.length > 0
  return {
    chay,
    phien: chay ? parsed.phien : null,
    pid: Number.isInteger(parsed.pid) ? parsed.pid : null,
    nhip,
    bat_dau: Number.isFinite(parsed.bat_dau) ? parsed.bat_dau : null,
    cong_may: Boolean(parsed.cong_may),
    co_models: typeof parsed.co_models === 'boolean' ? parsed.co_models : null,
    routes_du_an: Array.isArray(parsed.routes_du_an) ? parsed.routes_du_an : [],
    bot: parsed.bot && typeof parsed.bot === 'object' && !Array.isArray(parsed.bot) ? parsed.bot : {},
  }
}

export function writeSupervisorStatus(home, status) {
  writeJsonAtomic(home, statusFile(home), status)
}

export function readRecentResults(home, now = Date.now()) {
  const file = recentResultsFile(home)
  const info = lstatSync(file, { throwIfNoEntry: false })
  if (!info?.isFile()) return []
  try {
    const parsed = JSON.parse(readFileSync(file, 'utf8'))
    if (!Array.isArray(parsed)) return []
    return parsed.filter(item => item && typeof item === 'object' && Number.isFinite(item.luc) && now - item.luc <= RECENT_TTL_MS)
  } catch { return [] }
}

export function recordRecentResult(home, entry, now = Date.now()) {
  const list = readRecentResults(home, now).filter(item => item.id !== entry.id)
  list.unshift({ ...entry, luc: now })
  writeJsonAtomic(home, recentResultsFile(home), list.slice(0, MAX_RECENT))
}

/** Read and immediately remove a secret temp file referenced by a request. */
export function takeRequestSecret(home, name) {
  if (!name) return null
  if (typeof name !== 'string' || !/^[0-9a-f]{16,32}\.sec$/.test(name)) {
    throw new Refused('data', 'Tệp bí mật của yêu cầu không hợp lệ.')
  }
  const file = join(secretDir(home), name)
  assertSafePath(home, file)
  try {
    const info = lstatSync(file, { throwIfNoEntry: false })
    if (!info?.isFile()) throw new Refused('data', 'Không tìm thấy tệp bí mật của yêu cầu.')
    return readFileSync(file, 'utf8').trim()
  } finally {
    rmSync(file, { force: true })
  }
}

export function removeRequestSecret(home, name) {
  if (!name || typeof name !== 'string' || !/^[0-9a-f]{16,32}\.sec$/.test(name)) return
  try {
    const file = join(secretDir(home), name)
    assertSafePath(home, file)
    rmSync(file, { force: true })
  } catch { /* ignore */ }
}

/**
 * Send one request from Admin (owner.mjs) to the running supervisor and wait up to `waitMs`.
 * Never uses the network and never spawns any child process.
 */
export async function sendRequest(home, { action, data = {}, secret = null }, { waitMs = REQUEST_WAIT_MS, pollMs = 80, now = () => Date.now() } = {}) {
  const status = readSupervisorStatus(home, now())
  if (!status.chay || !status.phien) {
    throw new Refused('supervisor', 'Bộ chạy Agent system chưa chạy trên máy chủ.')
  }
  const id = randomBytes(12).toString('hex')
  const dir = reqDir(home)
  mkdirSync(dir, { recursive: true, mode: 0o700 })
  let secretFileName = null
  if (secret !== null && secret !== undefined) {
    if (typeof secret !== 'string' || !secret.trim()) {
      throw new Refused('data', 'Thiếu khóa hoặc token.')
    }
    secretFileName = `${id}.sec`
    writeTextAtomic(home, join(secretDir(home), secretFileName), secret.trim() + '\n')
  }
  const reqFile = join(dir, `yc-${id}.json`)
  const resFile = join(dir, `kq-${id}.json`)
  try {
    writeJsonAtomic(home, reqFile, {
      id,
      phien: status.phien,
      action,
      data,
      tep_bi_mat: secretFileName,
      tao_luc: now(),
    })
  } catch (error) {
    if (secretFileName) removeRequestSecret(home, secretFileName)
    throw error
  }

  const deadline = Date.now() + waitMs
  while (Date.now() < deadline) {
    if (existsSync(resFile)) {
      let reply
      try {
        reply = JSON.parse(readFileSync(resFile, 'utf8'))
      } catch {
        // Atomic rename should prevent partial reads; retry briefly just in case.
        await wait(25)
        continue
      }
      rmSync(resFile, { force: true })
      if (reply.ok) return reply.ket_qua ?? null
      throw new Refused(reply.code || 'failed', scrubAllSecrets(reply.message || 'Yêu cầu không thành công.', secret ? [secret] : []))
    }
    await wait(Math.min(pollMs, Math.max(10, deadline - Date.now())))
  }
  return { dang_lam: true, ma_yeu_cau: id, thong_bao: 'Đang làm, kết quả sẽ hiện trên trang.' }
}

export function cleanOldResultFiles(home, now = Date.now()) {
  const dir = reqDir(home)
  if (!existsSync(dir)) return
  for (const name of readdirSync(dir)) {
    if (!/^kq-[0-9a-f]{16,32}\.json$/.test(name)) continue
    const file = join(dir, name)
    try {
      const info = lstatSync(file, { throwIfNoEntry: false })
      if (info?.isFile() && now - info.mtimeMs > RECENT_TTL_MS) rmSync(file, { force: true })
    } catch { /* ignore */ }
  }
}

export function isRequestId(id) {
  return typeof id === 'string' && REQ_ID_RE.test(id)
}
