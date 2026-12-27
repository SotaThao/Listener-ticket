// The files of real Telegram accounts, and what Admin may see of them. Only the gate (bots/telegram-gate.mjs) opens a session.
//   ket-noi/<name>/            the session, the inbox and the key (api_id, api_hash) of one account
//   ket-noi/.dang-nhap-<id>/   a login that is not finished
//   telegram-dang-nhap.json    the step a login waits for, without any secret
//   telegram.json              how each connection does
import { chmodSync, existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import { Refused } from '../step-journal/note.mjs'
import { assertSafePath, writeJsonAtomic } from './github-auth.mjs'
import { clearReportChallenge, CONN_NAME_RE, readOwnerSettings, removeConnectionToken, updateOwnerSettings } from './settings.mjs'

export const REAL = 'telegram-user'
export const LOGIN_MS = 10 * 60 * 1000
export const KEY_PAGE = 'https://my.telegram.org/apps'
const LOGIN_DIR = '.dang-nhap-'
const GONE = { recursive: true, force: true, maxRetries: 20, retryDelay: 100 } // Windows lets go of a closed file a little later

const inside = (home, ...parts) => {
  const path = join(home, ...parts)
  assertSafePath(home, path)
  return path
}
const readJson = path => {
  try { return lstatSync(path, { throwIfNoEntry: false })?.isFile() ? JSON.parse(readFileSync(path, 'utf8')) : null } catch { return null }
}

export function accountDir(home, name) {
  if (typeof name !== 'string' || !CONN_NAME_RE.test(name)) throw new Refused('data', 'Tên kết nối không hợp lệ.')
  return inside(home, 'ket-noi', name)
}
export const keyFile = (home, name) => join(accountDir(home, name), 'khoa.json')
export const loginDir = (home, id) => inside(home, 'ket-noi', LOGIN_DIR + id)
export function makePrivate(dir) {
  mkdirSync(dir, { recursive: true, mode: 0o700 })
  if (process.platform !== 'win32') chmodSync(dir, 0o700)
  return dir
}
export const removeDir = dir => rmSync(dir, GONE)

const stepFile = home => inside(home, 'telegram-dang-nhap.json')
export const writeLogin = (home, step) => step ? writeJsonAtomic(home, stepFile(home), step) : rmSync(stepFile(home), { force: true })
export function readLogin(home, now = Date.now()) {
  const step = readJson(stepFile(home))
  return step && now < step.het_han ? step : null
}

const statesFile = home => inside(home, 'telegram.json')
export const writeStates = (home, states) => writeJsonAtomic(home, statesFile(home), states)
export const readStates = home => readJson(statesFile(home)) ?? {}

/** Whatever a login left behind when the program was cut off, and folders no setting knows. Nobody may have a session open. */
export function cleanUp(home) {
  writeLogin(home, null)
  const dir = join(home, 'ket-noi')
  if (!existsSync(dir)) return
  const known = readOwnerSettings(home).data.ket_noi || {}
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (entry.isDirectory() && known[entry.name]?.loai !== REAL && (entry.name.startsWith(LOGIN_DIR) || CONN_NAME_RE.test(entry.name))) removeDir(join(dir, entry.name))
  }
}

/** Take a connection of either kind out of the settings, with its key. Returns whether the reports went there. */
export function forgetConnection(home, team, name) {
  const wasReport = readOwnerSettings(home).data.bao_cao?.ket_noi === name
  updateOwnerSettings(home, ({ ket_noi: { [name]: gone, ...rest }, ...data }) => ({ ...data, ket_noi: rest, ...(data.bao_cao?.ket_noi === name ? { bao_cao: null } : {}) }))
  removeConnectionToken(home, name)
  removeDir(accountDir(home, name))
  if (wasReport) clearReportChallenge(home)
  team.disableConnectionChannels(name)
  return wasReport
}
