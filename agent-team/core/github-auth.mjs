// Per-project GitHub accounts managed from Admin, kept under <home>/github/ (mode 700, files 600).
// Tokens stay on disk in this folder only; every public answer, error, and log leaves them out.
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { chmodSync, existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, isAbsolute, join, relative, resolve, sep } from 'node:path'
import { setTimeout as wait } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { Refused } from '../step-journal/note.mjs'
import { listProjects, readProject } from './projects.mjs'

export const DEVICE_URL = 'https://github.com/login/device'
export const REVOKE_OAUTH_URL = 'https://github.com/settings/applications'
export const REVOKE_TOKEN_URL = 'https://github.com/settings/tokens'
export const DAY_MS = 86400000
const LOGIN_MS = 15 * 60 * 1000
const CHECK_MS = 12000 // for all questions of one check together: Admin waits 20 seconds for its answer
const LOGIN_HELPER = fileURLToPath(new URL('./github-login.mjs', import.meta.url))
// `_` is in the names of accounts that a company manages.
const LOGIN_RE = /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,38}$/
const ACCOUNT_ID_RE = /^(?:gh-[a-z0-9][a-z0-9_-]{0,38}|pat-[a-z0-9][a-z0-9_-]{0,38}-[0-9a-f]{8})$/
const CODE_RE = /^[A-Z0-9]{4}-[A-Z0-9]{4}$/
const FINE_GRAINED_NOTE = 'Khóa giới hạn quyền (fine-grained): đã xác nhận tài khoản và kho mã, chưa xác nhận được quyền ghi Contents/Pull requests/Issues nếu không thử ghi.'
const TOKEN_ENV_KEYS = ['GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN', 'GH_HOST', 'GH_REPO']

const apiBase = override => (override || process.env.AGENT_TEAM_GITHUB_API || 'https://api.github.com').replace(/\/+$/, '')
const timeoutMs = () => Math.max(1000, Number(process.env.AGENT_TEAM_GH_LOGIN_MS) || LOGIN_MS)
const isPosix = () => process.platform !== 'win32'

/** Strip any token literal or GitHub token pattern from text before it can be shown or logged. */
export function scrubSecret(text, secret = '') {
  let out = String(text ?? '')
  if (secret && secret.length >= 6) out = out.replaceAll(secret, '[đã ẩn]')
  return out.replace(/\b(?:gh[opusr]_[A-Za-z0-9_]{10,}|github_pat_[A-Za-z0-9_]{10,})\b/g, '[đã ẩn]')
}

/** Reject any path that escapes `base`, and links below it. `base` itself may be reached through one, as the home of the bots may. */
export function assertSafePath(base, target) {
  const root = resolve(base), full = resolve(target)
  const rel = relative(root, full)
  if (rel.startsWith('..') || isAbsolute(rel)) throw new Refused('github', 'Đường dẫn thư mục GitHub không hợp lệ.')
  if (!rel) return full
  let cur = root
  for (const part of rel.split(sep)) {
    if (!part || part === '.' || part === '..') throw new Refused('github', 'Đường dẫn thư mục GitHub không hợp lệ.')
    cur = join(cur, part)
    const info = lstatSync(cur, { throwIfNoEntry: false })
    if (info?.isSymbolicLink()) throw new Refused('github', 'Không được dùng liên kết trong thư mục GitHub.')
  }
  return full
}

export function validLogin(login) {
  return typeof login === 'string' && LOGIN_RE.test(login)
}

export function validAccountId(id) {
  return typeof id === 'string' && ACCOUNT_ID_RE.test(id)
}

export function extractDeviceCode(output) {
  const clean = String(output ?? '').replace(/\x1b\[[0-9;]*[A-Za-z]/g, '')
  const explicit = /one-time code[:\s]+([A-Z0-9]{4}-[A-Z0-9]{4})\b/i.exec(clean)
  if (explicit && CODE_RE.test(explicit[1])) return explicit[1]
  for (const line of clean.split(/\r?\n/)) {
    if (!/code/i.test(line)) continue
    const match = /\b([A-Z0-9]{4}-[A-Z0-9]{4})\b/.exec(line)
    if (match && CODE_RE.test(match[1])) return match[1]
  }
  return null
}

function tightenDir(dir) {
  mkdirSync(dir, { recursive: true, mode: 0o700 })
  if (isPosix()) chmodSync(dir, 0o700)
}

export function tightenTree(dir) {
  if (!isPosix()) return
  const info = lstatSync(dir, { throwIfNoEntry: false })
  if (!info || info.isSymbolicLink()) return
  if (info.isDirectory()) {
    chmodSync(dir, 0o700)
    for (const entry of readdirSync(dir)) tightenTree(join(dir, entry))
  } else if (info.isFile()) {
    chmodSync(dir, 0o600)
  }
}

export function githubDir(home) {
  const dir = join(home, 'github')
  assertSafePath(home, dir)
  return dir
}

function ensureGithubDirs(home) {
  const base = githubDir(home), tk = join(base, 'tk')
  tightenDir(base)
  assertSafePath(home, base)
  tightenDir(tk)
  assertSafePath(base, tk)
  return { base, tk }
}

export function writeJsonAtomic(base, file, data) {
  assertSafePath(base, file)
  tightenDir(dirname(file))
  const tmp = `${file}.${process.pid}.${randomBytes(4).toString('hex')}.tmp`
  writeFileSync(tmp, JSON.stringify(data, null, 2) + '\n', { mode: 0o600 })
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

function writeSecretFile(base, file, secret) {
  assertSafePath(base, file)
  tightenDir(dirname(file))
  const tmp = `${file}.${process.pid}.${randomBytes(4).toString('hex')}.tmp`
  writeFileSync(tmp, secret + '\n', { mode: 0o600 })
  if (isPosix()) chmodSync(tmp, 0o600)
  renameSync(tmp, file)
}

/** Parse oauth_token for github.com from a gh hosts.yml file (single-user or multi-user layout). */
export function parseHostsToken(yaml) {
  let inGithub = false
  for (const raw of String(yaml ?? '').split(/\r?\n/)) {
    if (!raw.trim() || raw.trim().startsWith('#')) continue
    const indent = raw.length - raw.trimStart().length
    const trimmed = raw.trim()
    if (indent === 0) {
      inGithub = /^["']?github\.com["']?\s*:/.test(trimmed)
      continue
    }
    if (!inGithub) continue
    const match = /^oauth_token\s*:\s*(.+?)\s*$/.exec(trimmed)
    if (!match) continue
    let value = match[1].trim()
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1)
    }
    if (value && !/[\s\r\n]/.test(value)) return value
  }
  return null
}

/** Read the token of a stored account folder synchronously (never cached). */
export function readAccountToken(home, id) {
  if (!validAccountId(id)) return null
  const base = githubDir(home), dir = join(base, 'tk', id)
  try { assertSafePath(base, dir) } catch { return null }
  const info = lstatSync(dir, { throwIfNoEntry: false })
  if (!info?.isDirectory()) return null
  const tokenFile = join(dir, 'token')
  const tokenInfo = lstatSync(tokenFile, { throwIfNoEntry: false })
  if (tokenInfo?.isFile()) {
    assertSafePath(dir, tokenFile)
    const value = readFileSync(tokenFile, 'utf8').trim()
    return value && !/[\s\r\n]/.test(value) ? value : null
  }
  const hostsFile = join(dir, 'hosts.yml')
  const hostsInfo = lstatSync(hostsFile, { throwIfNoEntry: false })
  if (hostsInfo?.isFile()) {
    assertSafePath(dir, hostsFile)
    return parseHostsToken(readFileSync(hostsFile, 'utf8'))
  }
  return null
}

function readMeta(base, dir) {
  const file = join(dir, 'meta.json')
  try { assertSafePath(base, file) } catch { return null }
  const info = lstatSync(file, { throwIfNoEntry: false })
  if (!info?.isFile()) return null
  try {
    const meta = JSON.parse(readFileSync(file, 'utf8'))
    return meta && typeof meta === 'object' && validAccountId(meta.id) ? meta : null
  } catch { return null }
}

/** All valid stored accounts sorted stably by creation time then account ID. */
export function loadAccounts(home) {
  const base = githubDir(home), tk = join(base, 'tk')
  if (!existsSync(tk)) return []
  assertSafePath(base, tk)
  if (!lstatSync(tk).isDirectory()) return []
  const list = []
  for (const name of readdirSync(tk)) {
    if (!validAccountId(name)) continue
    const dir = join(tk, name)
    try { assertSafePath(base, dir) } catch { continue }
    const info = lstatSync(dir, { throwIfNoEntry: false })
    if (!info?.isDirectory()) continue
    const meta = readMeta(base, dir)
    if (meta && meta.id === name) list.push(meta)
  }
  return list.sort((a, b) => (a.tao_luc || 0) - (b.tao_luc || 0) || a.id.localeCompare(b.id))
}

function validKnownProjects(home) {
  const result = []
  for (const item of listProjects(home)) {
    if (item.loi) continue
    try { result.push(readProject(home, item.ma)) } catch { /* broken profiles are shown with their own error */ }
  }
  return result
}

/** Read the token for one project from connected accounts under <home>/github/. Stable choice across accounts. */
export function tokenFromHome(home, { ma_repo, repo }) {
  if (!home || !Number.isInteger(ma_repo) || !repo) return null
  let accounts
  try { accounts = loadAccounts(home) } catch { return null }
  for (const account of accounts) {
    if (account.trang_thai !== 'ok') continue
    const match = Object.values(account.du_an || {}).find(entry => entry.ma_repo === ma_repo && entry.repo === repo && entry.trang_thai === 'ok')
    if (!match) continue
    const token = readAccountToken(home, account.id)
    if (token) return token
  }
  return null
}

/** Clean environment for running gh CLI without inheriting any personal token or host overrides. */
export function cleanGhEnv(extra = {}) {
  const env = { ...process.env }
  for (const key of TOKEN_ENV_KEYS) delete env[key]
  return { ...env, NO_COLOR: '1', BROWSER: '', ...extra }
}

/** Read-only GitHub API probe: GET /user and GET /repos/{repo}. Never writes to GitHub. No answer within `ms` is a network fault. */
export async function verifyToken(token, projects, { api, loai = 'pat', now = Date.now(), fetchImpl = globalThis.fetch, ms = CHECK_MS } = {}) {
  const base = apiBase(api)
  const headers = {
    Authorization: `Bearer ${token}`,
    'User-Agent': 'agent-team',
    Accept: 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28',
  }
  const signal = AbortSignal.timeout(ms)
  const get = async path => {
    try {
      const response = await fetchImpl(base + path, { method: 'GET', headers, redirect: 'manual', signal })
      let body = null
      const text = await response.text()
      if (text) {
        try { body = JSON.parse(text) } catch { body = null }
      }
      return { status: response.status, headers: response.headers, body }
    } catch {
      return { network: true }
    }
  }

  // GitHub also answers 403 when it is asked too often. That says nothing about the key.
  const limited = ({ status, headers }) => status === 429 || status === 403 && (headers.get('x-ratelimit-remaining') === '0' || headers.has('retry-after'))
  const later = reply => reply.network || reply.status >= 500 ? { mang: true, loi: 'Không kết nối được tới GitHub. Kiểm tra mạng trên máy chủ rồi thử lại.' }
    : limited(reply) ? { mang: true, loi: 'GitHub đang giới hạn số lần gọi. Thử lại sau ít phút.' } : null
  const user = await get('/user')
  if (later(user)) return later(user)
  if (user.status === 401) {
    return { mang: false, trang_thai: 'hong', loi: 'Khóa đã hết hạn hoặc bị thu hồi.', kiem_luc: now, du_an: {} }
  }
  if (user.status === 403) {
    return { mang: false, trang_thai: 'hong', loi: 'GitHub từ chối khóa này (403).', kiem_luc: now, du_an: {} }
  }
  if (user.status !== 200 || !validLogin(user.body?.login)) {
    return { mang: false, trang_thai: 'hong', loi: 'GitHub trả về thông tin tài khoản không hợp lệ.', kiem_luc: now, du_an: {} }
  }

  const login = user.body.login
  const scopeHeader = user.headers.get('x-oauth-scopes')
  const scopes = new Set((scopeHeader || '').replaceAll(',', ' ').split(/\s+/).filter(Boolean))
  const fineGrained = loai === 'pat' && (token.startsWith('github_pat_') || scopeHeader === null)
  const classicWithScopes = scopeHeader !== null && !token.startsWith('github_pat_')

  const du_an = {}
  let writable = 0, anyMoved = null
  const replies = [], next = projects.entries()
  await Promise.all(Array.from({ length: 4 }, async () => { for (const [i, project] of next) replies[i] = await get(`/repos/${project.repo}`) }))
  for (const [i, project] of projects.entries()) {
    const reply = replies[i]
    if (later(reply)) return later(reply)
    if (reply.status === 401) {
      return { mang: false, tai_khoan: login, trang_thai: 'hong', loi: 'Khóa đã hết hạn hoặc bị thu hồi.', kiem_luc: now, du_an: {} }
    }
    if (reply.status >= 300 && reply.status < 400) {
      const loi = `Kho mã ${project.repo} đã đổi tên hoặc chuyển vị trí.`
      anyMoved ||= loi
      du_an[project.ma] = { repo: project.repo, ma_repo: project.ma_repo, trang_thai: 'hong', loi, chua_xac_nhan: false, ghi_chu: null, kiem_luc: now }
      continue
    }
    if (reply.status === 404 || reply.status === 403) {
      du_an[project.ma] = { repo: project.repo, ma_repo: project.ma_repo, trang_thai: 'khong-quyen', loi: `Không có quyền truy cập kho mã ${project.repo}.`, chua_xac_nhan: false, ghi_chu: null, kiem_luc: now }
      continue
    }
    if (reply.status !== 200 || !reply.body || typeof reply.body !== 'object') {
      du_an[project.ma] = { repo: project.repo, ma_repo: project.ma_repo, trang_thai: 'hong', loi: `Không đọc được thông tin kho mã ${project.repo} (HTTP ${reply.status}).`, chua_xac_nhan: false, ghi_chu: null, kiem_luc: now }
      continue
    }
    const meta = reply.body
    if (meta.id !== project.ma_repo || meta.full_name !== project.repo) {
      const loi = `Kho mã ${project.repo} đã đổi tên hoặc không khớp mã kho (nhận ${meta.full_name || '?'}).`
      anyMoved ||= loi
      du_an[project.ma] = { repo: project.repo, ma_repo: project.ma_repo, trang_thai: 'hong', loi, chua_xac_nhan: false, ghi_chu: null, kiem_luc: now }
      continue
    }
    if (meta.archived === true || meta.disabled === true) {
      const loi = `Kho mã ${project.repo} đang bị lưu trữ hoặc khóa, không ghi được.`
      anyMoved ||= loi
      du_an[project.ma] = { repo: project.repo, ma_repo: project.ma_repo, trang_thai: 'hong', loi, chua_xac_nhan: false, ghi_chu: null, kiem_luc: now }
      continue
    }
    if (meta.permissions?.push !== true) {
      du_an[project.ma] = { repo: project.repo, ma_repo: project.ma_repo, trang_thai: 'khong-quyen', loi: 'Tài khoản không có quyền ghi vào kho mã này.', chua_xac_nhan: false, ghi_chu: null, kiem_luc: now }
      continue
    }
    if (classicWithScopes) {
      const hasScope = scopes.has('repo') || (scopes.has('public_repo') && meta.private === false)
      if (!hasScope) {
        du_an[project.ma] = { repo: project.repo, ma_repo: project.ma_repo, trang_thai: 'khong-quyen', loi: 'Khóa thiếu phạm vi repo để ghi vào kho mã này.', chua_xac_nhan: false, ghi_chu: null, kiem_luc: now }
        continue
      }
    }
    writable++
    du_an[project.ma] = {
      repo: project.repo,
      ma_repo: project.ma_repo,
      trang_thai: 'ok',
      loi: null,
      chua_xac_nhan: fineGrained,
      ghi_chu: fineGrained ? FINE_GRAINED_NOTE : null,
      kiem_luc: now,
    }
  }

  return {
    mang: false,
    tai_khoan: login,
    trang_thai: projects.length > 0 && writable === 0 ? 'hong' : 'ok',
    loi: projects.length > 0 && writable === 0 ? (anyMoved || `Tài khoản @${login} không có quyền ghi trên dự án nào.`) : null,
    ghi_chu: fineGrained ? FINE_GRAINED_NOTE : null,
    kiem_luc: now,
    du_an,
    du_an_ghi: Object.entries(du_an).filter(([, item]) => item.trang_thai === 'ok').map(([ma]) => ma),
  }
}

/** What the account serves after a check. A project it could write to and no longer can is broken, not "never connected":
 *  the Owner has to hear of it and its tickets have to wait. */
function served(before, checked, now) {
  const found = { ...checked.du_an }
  for (const [ma, prev] of Object.entries(before || {})) {
    if (!['ok', 'hong'].includes(prev.trang_thai)) continue
    // No answer for any project: the whole key is refused.
    if (!Object.keys(checked.du_an).length && checked.trang_thai === 'hong') found[ma] = { ...prev, trang_thai: 'hong', loi: checked.loi, kiem_luc: now }
    else if (found[ma]?.trang_thai === 'khong-quyen') found[ma] = { ...found[ma], trang_thai: 'hong' }
  }
  return found
}

/** Save a pasted fine-grained (or personal) token after verifying it against GitHub. */
export async function saveToken(home, rawToken, { api, now = Date.now(), fetchImpl } = {}) {
  const token = typeof rawToken === 'string' ? rawToken.trim() : ''
  if (!token || token.length < 10 || token.length > 400 || /[\s\r\n]/.test(token)) {
    throw new Refused('data', 'Khóa GitHub không hợp lệ.')
  }
  const { base, tk } = ensureGithubDirs(home)
  const projects = validKnownProjects(home)
  const checked = await verifyToken(token, projects, { api, loai: 'pat', now, fetchImpl })
  if (checked.mang) throw new Refused('network', checked.loi)
  if (!checked.tai_khoan) throw new Refused('github', checked.loi)
  if (projects.length > 0 && checked.du_an_ghi.length === 0) throw new Refused('github', checked.loi)

  const id = `pat-${checked.tai_khoan.toLowerCase()}-${randomBytes(4).toString('hex')}`
  const dir = join(tk, id)
  assertSafePath(base, dir)
  tightenDir(dir)
  writeSecretFile(base, join(dir, 'token'), token)
  const meta = {
    id,
    loai: 'pat',
    ten: checked.tai_khoan,
    tao_luc: now,
    kiem_luc: now,
    trang_thai: 'ok',
    loi: null,
    ghi_chu: checked.ghi_chu,
    du_an: checked.du_an,
  }
  writeJsonAtomic(base, join(dir, 'meta.json'), meta)
  return { id, loai: 'pat', ten: checked.tai_khoan, du_an_ghi: checked.du_an_ghi, ghi_chu: checked.ghi_chu }
}

const ASIDE = '.login-cu-'
/** Finalize a completed gh OAuth login by verifying the staged config dir and moving it into place. */
/** `wanted`: asked again after GitHub has answered, because the Owner can cancel meanwhile. */
export async function finishOAuthStage(home, stageDir, { api, now = Date.now(), fetchImpl, wanted = () => true } = {}) {
  const { base, tk } = ensureGithubDirs(home)
  assertSafePath(base, stageDir)
  const hostsFile = join(stageDir, 'hosts.yml')
  const info = lstatSync(hostsFile, { throwIfNoEntry: false })
  if (!info?.isFile()) return { ok: false, mang: false, loi: 'Không đọc được khóa sau khi đăng nhập GitHub.' }
  const token = parseHostsToken(readFileSync(hostsFile, 'utf8'))
  if (!token) return { ok: false, mang: false, loi: 'Không đọc được khóa sau khi đăng nhập GitHub.' }

  const projects = validKnownProjects(home)
  const checked = await verifyToken(token, projects, { api, loai: 'gh', now, fetchImpl })
  if (checked.mang) return { ok: false, mang: true, loi: checked.loi }
  if (!checked.tai_khoan) return { ok: false, mang: false, loi: checked.loi }
  if (projects.length > 0 && checked.du_an_ghi.length === 0) {
    return { ok: false, mang: false, loi: checked.loi }
  }

  if (!wanted()) return { ok: false, huy: true }

  const id = `gh-${checked.tai_khoan.toLowerCase()}`
  if (!validAccountId(id)) return { ok: false, mang: false, loi: 'Tên tài khoản GitHub không hợp lệ.' }
  const target = join(tk, id)
  assertSafePath(base, target)
  const old = readMeta(base, target)
  const meta = {
    id,
    loai: 'gh',
    ten: checked.tai_khoan,
    tao_luc: old?.tao_luc || now,
    kiem_luc: now,
    trang_thai: 'ok',
    loi: null,
    ghi_chu: checked.ghi_chu,
    du_an: served(old?.du_an, checked, now),
  }
  writeJsonAtomic(base, join(stageDir, 'meta.json'), meta)
  tightenTree(stageDir)
  // The key in use is only put aside until the new one is in its place.
  const aside = join(base, ASIDE + id), had = existsSync(target)
  rmSync(aside, { recursive: true, force: true, maxRetries: 10, retryDelay: 50 })
  if (had) renameSync(target, aside)
  try { renameSync(stageDir, target) } catch (error) {
    if (had) renameSync(aside, target)
    throw error
  }
  rmSync(aside, { recursive: true, force: true, maxRetries: 10, retryDelay: 50 })
  tightenTree(target)
  return { ok: true, id, ten: checked.tai_khoan, du_an_ghi: checked.du_an_ghi, ghi_chu: checked.ghi_chu }
}

/** Check one connected account. A network fault leaves the stored state intact. `doi`: it was removed, connected again or
 *  looked at later than this while GitHub answered, so this answer is old and nothing is stored. */
export async function checkAccount(home, id, { api, now = Date.now(), fetchImpl } = {}) {
  if (!validAccountId(id)) throw new Refused('data', 'Tài khoản GitHub không hợp lệ.')
  const { base, tk } = ensureGithubDirs(home)
  const dir = join(tk, id)
  assertSafePath(base, dir)
  const meta = readMeta(base, dir)
  if (!meta) throw new Refused('data', 'Không tìm thấy tài khoản GitHub này.')
  const token = readAccountToken(home, id)
  const store = next => {
    const current = readMeta(base, dir)
    if (!current || current.kiem_luc > now || readAccountToken(home, id) !== token) return false
    writeJsonAtomic(base, join(dir, 'meta.json'), next)
    return true
  }
  if (!token) {
    const broken = { ...meta, kiem_luc: now, trang_thai: 'hong', loi: 'Không đọc được tệp khóa trên máy chủ.' }
    if (!store(broken)) return { mang: false, doi: true, id, ten: meta.ten }
    return { mang: false, id, ten: meta.ten, trang_thai: 'hong', loi: broken.loi, du_an_ghi: [], du_an: broken.du_an }
  }
  const projects = validKnownProjects(home)
  const checked = await verifyToken(token, projects, { api, loai: meta.loai, now, fetchImpl })
  if (checked.mang) return { mang: true, id, ten: meta.ten, loi: checked.loi }
  const next = {
    ...meta,
    ten: checked.tai_khoan || meta.ten,
    kiem_luc: now,
    trang_thai: checked.trang_thai,
    loi: checked.loi,
    ghi_chu: checked.ghi_chu ?? null,
    du_an: served(meta.du_an, checked, now),
  }
  if (!store(next)) return { mang: false, doi: true, id, ten: meta.ten }
  return { mang: false, id, ten: next.ten, trang_thai: next.trang_thai, loi: next.loi, ghi_chu: next.ghi_chu, du_an_ghi: checked.du_an_ghi || [], du_an: next.du_an }
}

/** Remove one connected account from <home>/github/ immediately. */
export function removeAccount(home, id) {
  if (!validAccountId(id)) throw new Refused('data', 'Tài khoản GitHub không hợp lệ.')
  const { base, tk } = ensureGithubDirs(home)
  const dir = join(tk, id)
  assertSafePath(base, dir)
  const meta = readMeta(base, dir)
  if (!meta) throw new Refused('data', 'Không tìm thấy tài khoản GitHub này.')
  for (const path of [dir, join(base, ASIDE + id)]) rmSync(path, { recursive: true, force: true, maxRetries: 10, retryDelay: 50 })
  const url = meta.loai === 'gh' ? REVOKE_OAUTH_URL : REVOKE_TOKEN_URL
  return {
    id: meta.id,
    loai: meta.loai,
    ten: meta.ten,
    du_an: Object.keys(meta.du_an || {}),
    thu_hoi_url: url,
    thong_bao: `Đã xóa khóa của @${meta.ten} khỏi máy chủ. Để thu hồi hẳn quyền trên GitHub, mở ${url}.`,
  }
}

function pidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false
  try {
    process.kill(pid, 0)
    return true
  } catch (error) {
    return error.code === 'EPERM'
  }
}

const loginFile = home => join(githubDir(home), 'dang-nhap.json')
const stagePath = (home, id) => join(githubDir(home), `.login-${id}`)
const cancelPath = (home, id) => join(githubDir(home), `.huy-${id}`)

function sanitizeLoginState(state) {
  if (!state || typeof state !== 'object') return null
  const code = typeof state.ma === 'string' && CODE_RE.test(state.ma) ? state.ma : null
  return {
    id: typeof state.id === 'string' ? state.id : null,
    trang_thai: state.trang_thai,
    ma: state.trang_thai === 'cho' ? code : null,
    url: state.trang_thai === 'cho' && code ? DEVICE_URL : null,
    het_han: Number.isFinite(state.het_han) ? state.het_han : null,
    ten: validLogin(state.ten) ? state.ten : null,
    id_nguoi: validAccountId(state.id_nguoi) ? state.id_nguoi : null,
    du_an_ghi: Array.isArray(state.du_an_ghi) ? state.du_an_ghi.filter(item => typeof item === 'string') : [],
    ghi_chu: typeof state.ghi_chu === 'string' ? state.ghi_chu : null,
    loi: typeof state.loi === 'string' ? scrubSecret(state.loi) : null,
  }
}

/** Read pending/recent sign-in state and reconcile stale/expired helpers so they never block the next sign-in. */
export function readLogin(home, now = Date.now()) {
  const base = githubDir(home), file = loginFile(home)
  if (!existsSync(file)) return null
  assertSafePath(base, file)
  let state
  try { state = JSON.parse(readFileSync(file, 'utf8')) } catch { return null }
  if (!state || typeof state !== 'object') return null
  if (state.trang_thai === 'khoi-tao' || state.trang_thai === 'cho') {
    const expired = Number.isFinite(state.het_han) && now >= state.het_han
    const starting = state.trang_thai === 'khoi-tao' && state.pid === null && Number.isFinite(state.bat_dau) && now - state.bat_dau < 60000
    const alive = starting || pidAlive(state.pid)
    if (expired || !alive) {
      // Re-read once before declaring a dead helper failed: it may have published its final state just before exiting.
      if (!expired && !alive) {
        try {
          const fresh = JSON.parse(readFileSync(file, 'utf8'))
          if (fresh && (fresh.id !== state.id || (fresh.trang_thai !== 'khoi-tao' && fresh.trang_thai !== 'cho'))) {
            return sanitizeLoginState(fresh)
          }
        } catch { /* fall through */ }
      }
      // Nothing is killed by its number: after a restart of the computer it can belong to another program. The helper ends by itself.
      if (!alive && typeof state.id === 'string' && /^[0-9a-f]{16}$/.test(state.id)) {
        rmSync(stagePath(home, state.id), { recursive: true, force: true })
        rmSync(cancelPath(home, state.id), { force: true })
      }
      state = {
        ...state,
        trang_thai: 'loi',
        ma: null,
        url: null,
        ket_thuc: now,
        loi: expired
          ? 'Mã xác nhận đã hết hạn. Bấm Kết nối GitHub để tạo mã mới.'
          : 'Tiến trình kết nối GitHub đã dừng giữa chừng. Bấm Kết nối GitHub để thử lại.',
      }
      try { writeJsonAtomic(base, file, state) } catch { /* read-only view fallback */ }
    }
  }
  return sanitizeLoginState(state)
}

/** `team`: the file of the queue, where the helper says that the projects are connected again. */
/** Start a detached gh OAuth login helper and briefly wait for the one-time code or an immediate error. */
export async function startLogin(home, { now = Date.now(), waitMs = 4000, team = '' } = {}) {
  const { base, tk } = ensureGithubDirs(home)
  const current = readLogin(home, now)
  if (current && (current.trang_thai === 'khoi-tao' || current.trang_thai === 'cho')) {
    throw new Refused('busy', 'Đang có một phiên kết nối GitHub chờ xác nhận. Hoàn tất hoặc hủy phiên hiện tại trước.')
  }
  // The computer stopped while a new key was being put in place: the one that was put aside is still the only one.
  for (const name of readdirSync(base)) {
    const id = name.startsWith(ASIDE) && name.slice(ASIDE.length)
    if (id && validAccountId(id) && !existsSync(join(tk, id))) renameSync(join(base, name), join(tk, id))
  }
  // What a helper that was killed has left can hold a key.
  for (const name of readdirSync(base)) if (/^\.(?:login|huy)-[\w-]+$/.test(name)) rmSync(join(base, name), { recursive: true, force: true })
  const id = randomBytes(8).toString('hex')
  const stage = stagePath(home, id)
  assertSafePath(base, stage)
  tightenDir(stage)
  const expires = now + timeoutMs()
  const initial = { id, pid: null, trang_thai: 'khoi-tao', ma: null, url: null, bat_dau: now, het_han: expires, ket_thuc: null, ten: null, id_nguoi: null, du_an_ghi: [], loi: null }
  writeJsonAtomic(base, loginFile(home), initial)

  const child = spawn(process.execPath, [LOGIN_HELPER, home, id, String(expires), team], {
    detached: true,
    stdio: 'ignore',
    windowsHide: true,
    env: cleanGhEnv(),
  })
  child.unref()

  // Wait briefly so Admin can show the code (or a missing-gh error) on the very first response.
  const until = Date.now() + waitMs
  while (Date.now() < until) {
    const seen = readLogin(home)
    if (seen && seen.id === id && seen.trang_thai !== 'khoi-tao') {
      if (seen.trang_thai === 'loi') throw new Refused('github', seen.loi || 'Đăng nhập GitHub không thành công.')
      return seen
    }
    await wait(50)
  }
  return readLogin(home) || sanitizeLoginState(initial)
}

/** Cancel the active sign-in, if any. */
export function cancelLogin(home, now = Date.now()) {
  const { base } = ensureGithubDirs(home), file = loginFile(home)
  if (!existsSync(file)) return { trang_thai: 'huy', loi: 'Đã hủy kết nối GitHub.' }
  assertSafePath(base, file)
  let state
  try { state = JSON.parse(readFileSync(file, 'utf8')) } catch { state = null }
  if (state && (state.trang_thai === 'khoi-tao' || state.trang_thai === 'cho')) {
    if (typeof state.id === 'string' && /^[0-9a-f]{16}$/.test(state.id)) {
      const marker = cancelPath(home, state.id)
      assertSafePath(base, marker)
      // The helper looks for this, stops `gh` and removes what it has stored.
      writeFileSync(marker, '1', { mode: 0o600 })
      if (state.pid !== null && !pidAlive(state.pid)) for (const path of [stagePath(home, state.id), marker]) rmSync(path, { recursive: true, force: true })
    }
    const next = { ...state, trang_thai: 'huy', ma: null, url: null, ket_thuc: now, loi: 'Đã hủy kết nối GitHub.' }
    writeJsonAtomic(base, file, next)
    return sanitizeLoginState(next)
  }
  // Clear a completed or failed notice when the Owner dismisses it.
  rmSync(file, { force: true })
  return null
}

/** What Admin shows on the "GitHub" card. Never contains any token. */
export function githubView(home, now = Date.now()) {
  const accounts = loadAccounts(home)
  const projects = listProjects(home)
  const dang_nhap = readLogin(home, now)

  const du_an = projects.map(project => {
    if (project.loi) {
      return { ma: project.ma, ten: project.ten, repo: null, nguoi: null, id_nguoi: null, khac: [], trang_thai: 'hong', ten_trang_thai: 'Hỏng: hồ sơ dự án lỗi', loi: project.loi, ghi_chu: null, kiem_luc: null }
    }
    let full
    try { full = readProject(home, project.ma) } catch (error) {
      return { ma: project.ma, ten: project.ten, repo: project.repo || null, nguoi: null, id_nguoi: null, khac: [], trang_thai: 'hong', ten_trang_thai: `Hỏng: ${error.message}`, loi: error.message, ghi_chu: null, kiem_luc: null }
    }
    const usable = [], broken = []
    for (const account of accounts) {
      const entry = Object.values(account.du_an || {}).find(item => item.ma_repo === full.ma_repo && item.repo === full.repo)
      if (account.trang_thai === 'ok' && entry?.trang_thai === 'ok') usable.push({ account, entry })
      else if (entry?.trang_thai === 'hong' || (entry?.trang_thai === 'ok' && account.trang_thai === 'hong')) {
        broken.push({ account, reason: entry?.loi || account.loi || 'Khóa không còn dùng được.', kiem_luc: entry?.kiem_luc || account.kiem_luc || null })
      }
    }
    if (usable.length) {
      const [{ account, entry }, ...others] = usable
      return {
        ma: full.ma,
        ten: full.ten,
        repo: full.repo,
        nguoi: account.ten,
        id_nguoi: account.id,
        khac: others.map(item => item.account.ten),
        trang_thai: 'ok',
        ten_trang_thai: 'Dùng được',
        loi: null,
        ghi_chu: entry.ghi_chu || null,
        kiem_luc: entry.kiem_luc || account.kiem_luc || null,
      }
    }
    if (broken.length) {
      const first = broken[0]
      return {
        ma: full.ma,
        ten: full.ten,
        repo: full.repo,
        nguoi: first.account.ten,
        id_nguoi: first.account.id,
        khac: [],
        trang_thai: 'hong',
        ten_trang_thai: `Hỏng: ${first.reason}`,
        loi: first.reason,
        ghi_chu: null,
        kiem_luc: first.kiem_luc,
      }
    }
    const latestCheck = accounts.reduce((max, a) => Math.max(max, a.kiem_luc || 0), 0) || null
    return {
      ma: full.ma,
      ten: full.ten,
      repo: full.repo,
      nguoi: null,
      id_nguoi: null,
      khac: [],
      trang_thai: 'chua',
      ten_trang_thai: 'Chưa kết nối',
      loi: null,
      ghi_chu: null,
      kiem_luc: latestCheck,
    }
  })

  return {
    dang_nhap,
    trang_ma: DEVICE_URL,
    ds: accounts.map(account => ({
      id: account.id,
      loai: account.loai,
      ten: account.ten,
      trang_thai: account.trang_thai,
      loi: account.loi || null,
      ghi_chu: account.ghi_chu || null,
      kiem_luc: account.kiem_luc || null,
      du_an: Object.entries(account.du_an || {}).filter(([, item]) => item.trang_thai === 'ok').map(([ma]) => ma),
    })),
    du_an,
  }
}

/** The projects whose connection is known to be broken. */
export function brokenProjects(home) {
  try { return new Set(githubView(home).du_an.filter(project => project.repo && project.trang_thai === 'hong').map(project => project.ma)) } catch { return new Set() }
}

/** Read-only GitHub inspection for the Add/Edit Project form: repo id, workflows, and latest run jobs/steps. Never writes to GitHub. */
export async function inspectGitHubRepo(home, rawRepo, { routesFile, api, fetchImpl = globalThis.fetch, ms = CHECK_MS } = {}) {
  const repo = typeof rawRepo === 'string' ? rawRepo.trim() : ''
  if (!/^[\w-]+\/[\w.-]+$/.test(repo)) {
    throw new Refused('data', 'Kho mã phải có dạng "to-chuc/ten-kho".')
  }
  // Collect candidate tokens: routes file entry matching repo first, then connected GitHub accounts in home.
  const tokens = []
  const addToken = tok => {
    if (typeof tok === 'string' && tok.trim() && !tokens.includes(tok.trim())) tokens.push(tok.trim())
  }
  if (routesFile && existsSync(routesFile)) {
    try {
      const routes = JSON.parse(readFileSync(routesFile, 'utf8'))
      for (const item of routes?.projects || []) {
        if (item?.repo === repo && item?.token) addToken(item.token)
      }
    } catch { /* ignore broken routes */ }
  }
  const accounts = loadAccounts(home).filter(a => a.trang_thai === 'ok')
  const matchingAccounts = accounts.filter(a => Object.values(a.du_an || {}).some(e => e.repo === repo && e.trang_thai === 'ok'))
  for (const acc of [...matchingAccounts, ...accounts.filter(a => !matchingAccounts.includes(a))]) {
    addToken(readAccountToken(home, acc.id))
  }
  if (!tokens.length) {
    throw new Refused('github', 'Chưa kết nối tài khoản GitHub nào dùng được để đọc kho mã.')
  }

  const base = apiBase(api)
  const signal = AbortSignal.timeout(ms)
  const getWith = async (token, path) => {
    try {
      const response = await fetchImpl(base + path, {
        method: 'GET',
        headers: {
          Authorization: `Bearer ${token}`,
          'User-Agent': 'agent-team',
          Accept: 'application/vnd.github+json',
          'X-GitHub-Api-Version': '2022-11-28',
        },
        redirect: 'manual',
        signal,
      })
      const text = await response.text()
      let body = null
      if (text) { try { body = JSON.parse(text) } catch { body = null } }
      return { status: response.status, headers: response.headers, body }
    } catch {
      return { network: true }
    }
  }
  const limited = ({ status, headers }) => status === 429 || (status === 403 && (headers.get('x-ratelimit-remaining') === '0' || headers.has('retry-after')))

  let chosenToken = null
  let repoBody = null
  let sawNetwork = false
  let sawLimited = false
  for (const token of tokens) {
    const res = await getWith(token, `/repos/${repo}`)
    if (res.network || res.status >= 500) { sawNetwork = true; continue }
    if (limited(res)) { sawLimited = true; continue }
    if (res.status === 200 && res.body && Number.isInteger(res.body.id)) {
      chosenToken = token
      repoBody = res.body
      break
    }
  }
  if (!chosenToken || !repoBody) {
    if (sawLimited) throw new Refused('network', 'GitHub đang giới hạn số lần gọi. Thử lại sau ít phút.')
    if (sawNetwork) throw new Refused('network', 'Không kết nối được tới GitHub. Kiểm tra mạng trên máy chủ rồi thử lại.')
    throw new Refused('github', `Không đọc được kho mã ${repo}. Kiểm tra tên kho hoặc quyền của tài khoản GitHub đã kết nối.`)
  }

  const wfReply = await getWith(chosenToken, `/repos/${repoBody.full_name}/actions/workflows?per_page=20`)
  const rawWorkflows = wfReply.status === 200 && Array.isArray(wfReply.body?.workflows) ? wfReply.body.workflows : []
  const ordered = [
    ...rawWorkflows.filter(w => w.state === 'active'),
    ...rawWorkflows.filter(w => w.state !== 'active'),
  ].slice(0, 8)

  const workflows = await Promise.all(ordered.map(async (wf, idx) => {
    const entry = {
      id: wf.id,
      name: wf.name || wf.path || String(wf.id),
      path: wf.path || '',
      state: wf.state || '',
      jobs: [],
    }
    // Fetch latest run jobs/steps for the first 5 workflows to keep inspection fast within timeout.
    if (idx < 5 && Number.isInteger(wf.id)) {
      const runs = await getWith(chosenToken, `/repos/${repoBody.full_name}/actions/workflows/${wf.id}/runs?per_page=1`)
      const latestRun = runs.status === 200 ? runs.body?.workflow_runs?.[0] : null
      if (latestRun?.id) {
        const jobsRes = await getWith(chosenToken, `/repos/${repoBody.full_name}/actions/runs/${latestRun.id}/jobs?per_page=20`)
        if (jobsRes.status === 200 && Array.isArray(jobsRes.body?.jobs)) {
          entry.jobs = jobsRes.body.jobs.map(job => ({
            name: job.name || '',
            steps: Array.isArray(job.steps) ? job.steps.map(s => s?.name).filter(Boolean) : [],
          })).filter(j => j.name)
        }
      }
    }
    return entry
  }))

  const homepage = typeof repoBody.homepage === 'string' && /^https:\/\/[^\s"'`]+$/.test(repoBody.homepage.trim())
    ? repoBody.homepage.trim()
    : ''
  return {
    ma_repo: repoBody.id,
    repo: repoBody.full_name,
    ten: repoBody.name || repo.split('/')[1],
    trang_that: homepage,
    workflows,
  }
}
