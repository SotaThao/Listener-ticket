// The sign-ins of the AI vendors that Orca keeps on this machine, and how much of its limit each one has used. No key and
// no token is read: only what `orca account list` shows, with the addresses shortened.
import { splitModel } from '../../listener/gd2-native/codex-agent.mjs'
import { orca } from './orca-cli.mjs'

export const FULL = 95 // MM-54: from here on an account gets no new work
/** The vendor in the name of a model → the agent of Orca. Without one of these Orca cannot be told which model to use. */
export const AGENTS = { codex: 'codex', claude: 'claude', antigravity: 'antigravity', copilot: 'copilot', cursor: 'cursor', opencode: 'opencode' }
export const NAMES = { codex: 'Codex', claude: 'Claude', antigravity: 'Antigravity', copilot: 'Copilot', cursor: 'Cursor', opencode: 'OpenCode' }
const SELECTABLE = ['codex', 'claude', 'opencode', 'antigravity'] // the others have only the sign-in of their own program
export const SYSTEM = 'system' // the sign-in of the vendor's own program, not one that Orca added

export function agentOf(model) {
  const { provider, model: name } = splitModel(model)
  return Object.hasOwn(AGENTS, provider) ? { hang: provider, agent: AGENTS[provider], model: name } : null
}
/** Enough to tell two accounts apart, not enough to write to one. */
export const shortened = address => { const [name, home] = String(address || '').split('@'); return home ? `${name.slice(0, 2)}***@${home.slice(0, 2)}***` : name.slice(0, 20) }

/** { dung: percent of the window that is used most, moi: when it can work again (ms) }, or nulls when it is not known. With several
 *  windows over the limit that is the one that opens last. */
export function usedOf(limits) {
  if (limits?.status !== 'ok') return { dung: null, moi: null }
  const windows = [limits.session, limits.weekly, limits.monthly].filter(window => Number.isFinite(window?.usedPercent)).sort((a, b) => b.usedPercent - a.usedPercent)
  const over = windows.filter(window => window.usedPercent >= FULL), moi = Math.max(...(over.length ? over : windows.slice(0, 1)).map(window => Number(window.resetsAt) || Infinity))
  return { dung: windows[0]?.usedPercent ?? null, moi: Number.isFinite(moi) ? moi : null }
}

/** [{ hang, id, ten, goi, dung, moi, chon }]. `chon`: Orca uses this one now. */
export function readAccounts(list) {
  const found = [], limits = list.rateLimits || {}
  for (const hang of Object.keys(AGENTS)) {
    const own = list[hang] || {}, now = limits[hang], active = own.activeAccountId ?? null
    const others = new Map((limits[`inactive${hang[0].toUpperCase()}${hang.slice(1)}Accounts`] || limits[`${hang}Accounts`] || []).map(item => [item.accountId ?? SYSTEM, item.rateLimits]))
    // What was read belongs to the account it was read with. Right after a change that is still the one before.
    const reading = now?.usageMetadata?.readingAccount, readWith = reading ? reading.accountId ?? SYSTEM : active ?? SYSTEM
    const used = id => usedOf(id === readWith ? now : others.get(id))
    for (const item of own.accounts || []) found.push({ hang, id: item.id, ten: shortened(item.email || item.label), goi: item.workspaceLabel || '', ...used(item.id), chon: item.id === active })
    const signedIn = hang === 'codex' ? own.systemDefault?.hasAuth : now?.status === 'ok' && ![...own.accounts || []].some(item => item.id === readWith)
    if (signedIn) found.push({ hang, id: SYSTEM, ten: own.systemDefault?.email ? shortened(own.systemDefault.email) : 'đăng nhập sẵn trên máy', goi: own.systemDefault?.workspaceLabel || now?.planType || '', ...used(SYSTEM), chon: active === null })
  }
  return found
}
export const accounts = async options => readAccounts(await orca(['account', 'list'], options))

const at = ms => new Date(ms).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' })
/** The account for the next piece of work: allowed by the Owner, below the limit, the least used first. `tat`: "vendor/id" the
 *  Owner switched off. `spent`: ids that ran out during this job. Throws what the ticket has to wait for. */
export function choose(list, hang, { tat = [], spent = new Set() } = {}) {
  const all = list.filter(item => item.hang === hang), name = NAMES[hang] || hang
  if (!all.length) throw Object.assign(new Error('machine_login'), { reason: `Máy này chưa đăng nhập ${name} trong Orca.` })
  const allowed = all.filter(item => !tat.includes(`${hang}/${item.id}`))
  if (!allowed.length) throw Object.assign(new Error('machine_login'), { reason: `Mọi tài khoản ${name} trên máy này đang bị tắt trong Admin.` })
  const free = allowed.filter(item => !spent.has(item.id) && !(item.dung >= FULL)).sort((a, b) => (a.dung ?? 50) - (b.dung ?? 50) || Number(b.chon) - Number(a.chon))
  if (free.length) return free[0]
  const resetAt = Math.min(...allowed.map(item => item.moi || Infinity))
  throw Object.assign(new Error('rate_limited'), { quota: true, resetAt: Number.isFinite(resetAt) ? resetAt : null,
    reason: `${allowed.length > 1 ? `Cả ${allowed.length} tài khoản` : 'Tài khoản'} ${name} trên máy này đã hết hạn mức${Number.isFinite(resetAt) ? `, sớm nhất làm mới lúc ${at(resetAt)}` : ''}.` })
}
export const canSelect = hang => SELECTABLE.includes(hang)
