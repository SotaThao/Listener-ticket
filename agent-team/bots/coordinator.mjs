// Điều phối: gives an approved ticket to a machine, moves it when the machine is gone, and tells the Owner. No AI here.
import { existsSync, readFileSync } from 'node:fs'
import { lastMachine, MOVES } from '../core/flow.mjs'
import { brokenProjects, checkAccount, DAY_MS, githubView, loadAccounts } from '../core/github-auth.mjs'
import { DECIDED, heading } from '../core/owner-mail.mjs'
import { listProjects, readProject } from '../core/projects.mjs'
import { Refused } from '../step-journal/note.mjs'
import { modelFor, sender } from './context.mjs'
import { quotaOf } from './quota.mjs'

const FULL = 95 // MM-54
const when = seconds => seconds ? new Date(seconds * 1000).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' }) : ''

function routeHasToken(routesFile, project) {
  if (!routesFile || !project || !existsSync(routesFile)) return false
  try {
    const item = JSON.parse(readFileSync(routesFile, 'utf8')).projects?.find(p => p.id === project.ma_repo)
    return Boolean(item?.mode === 'live' && item.repo === project.repo && item.token)
  } catch { return false }
}

const AGAIN = 600000
/** What GitHub answered at work, as release.mjs writes it down. */
const atWork = error => /^40[134]\. /.test(error ?? '')
/** Look at the connected GitHub accounts once a day, and at a broken one every ten minutes. A network fault is not a broken key.
 *  The Owner hears once when a connection breaks, and again only after it has worked. What was refused at work is looked at as if it were
 *  broken. When the look finds nothing, that error stays until the work itself succeeds or the Owner acts: the work may use another key
 *  (routes), or need a permission that cannot be seen without writing. */
export async function checkGitHub(ctx, { now = Date.now(), api, fetchImpl } = {}) {
  let accounts
  try { accounts = loadAccounts(ctx.home) } catch { return { checked: 0, broken: 0 } }
  if (!accounts.length) return { checked: 0, broken: 0 }
  // An account only knows the projects of its last check. One that was added or moved since then is looked up at once.
  const projects = listProjects(ctx.home).filter(project => !project.loi)
  let checked = 0, mang = false
  for (const account of accounts) {
    const broken = account.trang_thai === 'hong' || Object.entries(account.du_an || {}).some(([ma, entry]) => entry.trang_thai === 'hong' || entry.trang_thai === 'ok' && atWork(ctx.team.connectionError('github:' + ma)))
    const unknown = account.trang_thai === 'ok' && projects.some(({ ma, repo }) => account.du_an?.[ma]?.repo !== repo)
    if (now - (account.kiem_luc || 0) < (unknown ? 0 : broken ? AGAIN : DAY_MS)) continue
    let found
    try { found = await checkAccount(ctx.home, account.id, { now, api, fetchImpl }) } catch (error) {
      if (error instanceof Refused) continue // removed meanwhile
      throw error
    }
    if (found.mang) mang = true
    else if (!found.doi) checked++
  }
  const view = githubView(ctx.home, now), told = new Set()
  let broken = 0
  for (const item of view.du_an) {
    if (item.trang_thai === 'ok') {
      if (!atWork(ctx.team.connectionError('github:' + item.ma))) ctx.team.connectionWorks('github:' + item.ma)
    } else if (item.trang_thai === 'hong' && item.repo) {
      broken++
      told.add(item.id_nguoi)
      ctx.team.connectionFailed('github:' + item.ma, `${item.ten} (${item.repo}): ${item.loi}`, true)
    }
  }
  for (const account of view.ds) {
    if (account.trang_thai === 'ok') ctx.team.connectionWorks('github:' + account.id)
    else if (!told.has(account.id)) {
      broken++
      ctx.team.connectionFailed('github:' + account.id, `@${account.ten}: ${account.loi}`)
    }
  }
  return { checked, broken, mang }
}

/** Tickets of a project whose key is known to be broken stay in the queue. Those of other projects go on. Asked for one turn. */
export function withoutGitHub(ctx) {
  let broken
  return ticket => {
    broken ??= brokenProjects(ctx.home)
    if (!broken.has(ticket.du_an)) return false
    try { return !routeHasToken(ctx.cfg?.routes, readProject(ctx.home, ticket.du_an)) } catch { return true }
  }
}

/** What the next turn of DEV works with: the model, and the version of main of its first turn. */
export function workOf(ctx, ticket, history) {
  const chosen = modelFor(ctx, 'execution'), answered = history.findLast(event => event.su_kien === 'tra-loi')?.du_lieu
  // After a merge DEV synchronizes main before recording the new starting point.
  const latest = history.findLast(event => ['duyet', 'da-merge', 'merge-loi'].includes(event.su_kien))
  const begun = history.findLast(event => event.su_kien === 'bat-dau' && event.du_lieu.duyet === latest.id)
  return { model: answered?.model || (ticket.trang_thai === 'san-sang' ? `${chosen.model}@${chosen.effort}` : ticket.model), main: begun?.du_lieu.main || (latest.su_kien === 'duyet' ? ticket.de_xuat.main : undefined) }
}

/** A ticket that is ready, or that has lost its machine. Without a machine it waits; it is nobody's failure. */
export async function assign(ctx, claim) {
  const { ticket } = claim, { team } = ctx, moving = ticket.trang_thai === 'dang-chuyen'
  const say = sender(ctx, claim, 'dieu-phoi')
  const history = team.history(ticket.id)
  const { model, main } = workOf(ctx, ticket, history)
  const [machine] = team.places(ticket.id), last = lastMachine(ticket)
  if (!machine && last) {
    const old = team.machines().find(one => one.ten === ticket.may)
    // One that works on something else comes free again. One that is gone may never.
    const why = !old ? 'không còn trong danh sách' : old.nghi ? 'đang nghỉ' : !old.noi ? 'mất kết nối'
      : !old.san_sang ? 'chưa sẵn sàng nhận việc' : !old.on_dinh ? 'chưa kết nối ổn định' : null
    if (why) return say('hoi-owner', { het_luot: true, cau_hoi: `Ticket đã chuyển máy ${MOVES} lần và ${ticket.may} ${why}. Cho làm tiếp thì ticket được chọn máy khác.` })
  }
  // Asked once for each approval: the Owner who sends it back here has decided to go on (MM-55).
  const asked = history.findLast(event => event.vai === 'dieu-phoi' && event.su_kien === 'hoi-owner' && event.du_lieu.quota), approved = history.findLast(event => event.su_kien === 'duyet')
  const quota = quotaOf(model.split('@')[0], ctx.quota)
  if ((machine || !last) && quota?.used >= FULL && !(asked && asked.id > approved.id && asked.du_lieu.quota === model)) {
    return say('hoi-owner', { quota: model, cau_hoi: `Tài khoản của ${model.split('@')[0]} đã dùng ${quota.used}%${quota.resets ? `, làm mới lúc ${when(quota.resets)}` : ''}. Vẫn giao, chờ, hay đổi model? Vẫn giao thì có thể hết giữa chừng.` })
  }
  if (!machine) {
    team.release(claim)
    team.notice(ticket.id, 'cho-may', last ? `Đã chuyển máy ${MOVES} lần nên chờ ${ticket.may} rảnh.` : 'Chưa có máy nào rảnh và đang kết nối.')
    throw Object.assign(new Error('chưa có máy'), { again: true, released: true })
  }
  return say('giao-may', { may: machine.ten, model, main, ...(moving ? { ly_do: machine.ten === ticket.may ? `${ticket.may} đã kết nối lại và ổn định, làm tiếp ở đó.` : `${ticket.may} mất kết nối, chuyển sang ${machine.ten}.` } : {}) })
}

/** MM-19 to MM-21: a machine that is silent loses its ticket, unless all of them are, because then the network is the reason. */
export function lookAtMachines(ctx) {
  const { team } = ctx, machines = team.machines()
  if (!machines.some(machine => machine.noi)) return
  for (const ticket of team.list('dang-lam')) {
    const machine = machines.find(machine => machine.ten === ticket.may)
    if (machine?.noi) continue
    try { sender(ctx, ticket, 'dieu-phoi')('mat-may', { ly_do: `${ticket.may} mất kết nối.` }) } catch (error) { if (!(error instanceof Refused)) throw error } // it has just handed over its work
  }
}

const TEXT = {
  'can-duyet': 'Có đề xuất cần duyệt.', 'can-quyet': 'Cần Owner quyết định:', 'mat-may': 'Đang chuyển máy:', 'cho-merge': 'Chờ merge:', xong: 'Đã xong và đã kiểm trên trang thật.',
  'khach-bo-sung': 'Người gửi bổ sung sau khi đã duyệt. Tự merge đã tắt:', 'khong-ro-da-gui': 'Không rõ tin này đã tới người gửi chưa. Xem trên kênh rồi xác nhận trong Admin:',
  'chuyen-khach': 'Không gửi được cho người gửi. Nhờ Owner chuyển:', 'kenh-loi': 'Kết nối không hoạt động:', 'tin-khong-ro': 'Tin không chắc là việc gì:', 'cho-may': 'Đang chờ máy:', 'het-quota': 'Hết hạn mức AI:', loi: 'Bot gặp lỗi:',
  'bot-quyet': DECIDED, 'bot-im': 'Bot Orca chưa trả lời:',
  'bao-cao-ngay': 'Báo cáo ngày', 'bao-cao-tuan': 'Số liệu tuần',
}
/** One message to the Owner. It is only done with its receipt, otherwise the same one is sent again (MM-64). */
export async function report(ctx, name, send) {
  const message = ctx.team.takeMessage('dieu-phoi', name)
  if (!message) return false
  const { ticket } = message, head = ticket ? heading(ticket) : 'Agent system'
  try {
    const source = message.loai === 'chuyen-khach' && ticket?.nguon
    ctx.team.messageSent(name, message.id, await send([head, TEXT[message.loai] || message.loai, source, message.noi_dung].filter(Boolean).join('\n')))
  } catch (error) { throw Object.assign(error, { again: true, more: error.sent === false && ctx.team.ownerNotReached(name, message.id) }) }
  return true
}
