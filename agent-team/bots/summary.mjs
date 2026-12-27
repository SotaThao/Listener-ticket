// The end of the day and the end of the week for the Owner (MM-37). A program counts and writes it from fixed words (MM-60).
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { decider, permission, ROLES, STATES } from '../core/flow.mjs'
import { kpi, lostMachine } from '../core/kpi.mjs'
import { oneLine } from '../core/owner-mail.mjs'

const HOUR = 3600000, DAY = 24 * HOUR, ZONE = 7 * HOUR // Vietnam, the whole year
const LONG = 3500, MANY = 8 // one Telegram message
const two = number => String(number).padStart(2, '0')
/** The clock of the Owner in the UTC fields of a Date. */
const local = ms => new Date(ms + ZONE)
const day = ms => { const at = local(ms); return `${two(at.getUTCDate())}/${two(at.getUTCMonth() + 1)}/${at.getUTCFullYear()}` }

/** The last time it was `hour` o'clock for the Owner; with `sunday` on a Sunday. */
export function lastDue(now, hour, sunday = false) {
  const midnight = Math.floor((now + ZONE) / DAY) * DAY - ZONE
  let due = midnight + hour * HOUR
  if (due > now) due -= DAY
  return sunday ? due - local(due).getUTCDay() * DAY : due
}
const clock = ms => { const at = local(ms); return `${two(at.getUTCHours())}:${two(at.getUTCMinutes())} ${day(ms)}` }

function usageOf(home) {
  const file = join(home, 'usage.jsonl')
  if (!existsSync(file)) return []
  // The last line may still be being written.
  return readFileSync(file, 'utf8').split('\n').flatMap(line => { try { const value = JSON.parse(line); return value && typeof value === 'object' ? [value] : [] } catch { return [] } })
}
const openAt = (team, to) => [...team.statesAt(to)].filter(([, state]) => !STATES[state].het)
export const numbers = (ctx, from, to) => kpi({ tickets: ctx.team.list(), events: ctx.team.since(from), usage: usageOf(ctx.home), held: ctx.team.botHeld(), open: openAt(ctx.team, to).length }, from, to)

/** Words of somebody else: they must not look like lines of the report. */
export { oneLine }
const name = ticket => { const title = oneLine(ticket.tieu_de); return `[${ticket.du_an}] #${ticket.so} ${title.length > 60 ? title.slice(0, 59) + '…' : title}` }
const list = (title, items) => items.length ? [`${title}: ${items.length}`, ...items.slice(0, MANY).map(item => '- ' + item), ...(items.length > MANY ? [`- và ${items.length - MANY} việc khác trong Admin`] : [])] : []
const fit = lines => { const text = lines.join('\n'); return text.length > LONG ? text.slice(0, LONG) + '…\nXem đủ trong Admin.' : text }

/** Did this ticket wait for the Owner at `to`? A late report still tells how it was then. */
function waitedForOwner(history, held, { id, trang_thai }, to) {
  const permitted = permission()
  let given = 0
  for (const event of history) given = permitted(event).given
  const who = decider(trang_thai, given, history), asked = history.findLast(event => event.den !== event.tu || event.su_kien === 'uy-quyen')
  // What the bot of Orca is deciding does not wait for the Owner.
  return who === 'owner' || who === 'bot' && !held.get(id + ' ' + asked.id)?.some(({ tu, den }) => tu <= to && to < den)
}

/** What was done, what was left and how the machines were at `to`. Null when there is nothing to say. */
export function dayText({ team }, from, to) {
  const tickets = team.list(), byId = new Map(tickets.map(ticket => [ticket.id, ticket]))
  const today = team.since(from).filter(event => { const at = Date.parse(event.luc); return at >= from && at < to })
  const open = openAt(team, to).map(([id, trang_thai]) => ({ ...byId.get(id), trang_thai }))
  const { groups, unclear, broken, machines } = team.dayAt(to)
  if (!(today.length || open.length || groups || unclear || broken.length)) return null
  const those = event => [...new Set(today.filter(e => e.su_kien === event).map(e => e.ticket))].map(id => name(byId.get(id)))
  const held = team.botHeld(), mine = [], busy = new Map()
  for (const ticket of open) {
    const history = team.history(ticket.id).filter(event => Date.parse(event.luc) < to)
    if (ticket.trang_thai === 'dang-lam') busy.set(history.findLast(event => event.su_kien === 'giao-may')?.du_lieu.may, ticket.so)
    if (waitedForOwner(history, held, ticket, to)) mine.push(ticket)
  }
  const customer = open.filter(ticket => ticket.trang_thai === 'cho-khach').length // EC-63
  const unsure = today.filter(e => e.su_kien === 'kiem-khong-dat' && e.du_lieu?.chua_ket_luan)
  const wrong = [['mat-may', 'mất kết nối máy'], ['khong-dat', 'nghiệm thu không đạt'], ['ci-loi', 'CI không đạt'], ['merge-loi', 'merge có vấn đề'], ['kiem-khong-dat', 'trang thật chưa đúng']]
    .map(([event, text]) => [today.filter(e => e.su_kien === event && !unsure.includes(e) && (event !== 'mat-may' || lostMachine(e))).length, text]).filter(([count]) => count).map(([count, text]) => `${count} lần ${text}`)
  const status = ({ ten, noi, nghi }) => `${ten}: ${!noi ? 'mất kết nối' : nghi ? 'đang nghỉ' : busy.has(ten) ? 'đang làm #' + busy.get(ten) : 'rảnh'}`
  return fit([
    ...list('Đã xong', those('kiem-dat')), ...list('Đã dừng', those('dung')),
    ...list('Chờ bạn', mine.map(ticket => `${name(ticket)}: ${STATES[ticket.trang_thai].ten}`)),
    `Ticket mới: ${those('tao').length} · Bot đang xử lý: ${open.length - mine.length - customer} · Chờ khách: ${customer}`,
    ...(groups ? [`Tin chưa rõ là việc gì: ${groups} nhóm`] : []), ...(unclear ? [`Tin chưa rõ đã tới khách: ${unclear}`] : []),
    ...(wrong.length ? ['Sự cố: ' + wrong.join(', ')] : []), ...(unsure.length ? [`Chưa kiểm được trang thật: ${unsure.length} lần`] : []), ...(broken.length ? ['Kênh lỗi: ' + broken.join(', ')] : []),
    ...(machines.length ? ['Máy: ' + machines.map(status).join('; ')] : []),
  ])
}

const time = ({ n, phut }) => !n ? 'chưa có' : `${phut < 90 ? phut + ' phút' : Math.round(phut / 6) / 10 + ' giờ'} (${n} lần)`
const share = ({ dat, tong, ty_le }) => tong ? `${dat}/${tong} (${ty_le}%)` : 'chưa có'
const EVENTS = { 'khong-dat': 'Nghiệm thu không đạt', 'thieu-bang-chung': 'Thiếu ảnh nghiệm thu', 'ci-loi': 'CI không đạt', 'tra-lai': 'Bạn trả lại đề xuất', 'tra-ba': 'DEV hỏi lại BA', 'mat-may': 'Mất kết nối máy', 'merge-loi': 'Merge có vấn đề', 'kiem-khong-dat': 'Trang thật chưa đúng' }
export const repeatedText = ({ su_kien, vai }) => su_kien === 'tra-lai' && vai === 'bot-orca' ? 'Bot Orca trả lại đề xuất' : EVENTS[su_kien] || `${ROLES[vai] || vai} phải hỏi bạn`

export function weekText(ctx, from, to) {
  const k = numbers(ctx, from, to)
  if (!(k.ticket.moi || k.ticket.xong || k.ticket.dung || k.ticket.dang_mo)) return null
  return fit([
    `Ticket: ${k.ticket.moi} mới, ${k.ticket.xong} xong, ${k.ticket.dung} dừng, ${k.ticket.dang_mo} đang mở`,
    `Duyệt đến giao máy: ${time(k.toc_do.xep_hang)}`, `Bắt đầu đến bản sửa: ${time(k.toc_do.sua)}`, `Bản sửa đến PR: ${time(k.toc_do.giao)}`,
    `Chờ bạn duyệt: ${time(k.owner.duyet)} · chờ bạn merge: ${time(k.owner.merge)}`,
    ...k.model.filter(item => item.dat_lan_dau.tong).map(item => `${item.model}: đạt ngay lần đầu ${share(item.dat_lan_dau)}${item.du ? '' : ', chưa đủ 10 ticket để so sánh'}`),
    ...(k.token_moi_ticket ? [`Token mỗi ticket xong: ${k.token_moi_ticket.toLocaleString('vi-VN')}`] : []),
    ...(k.lap_lai.length ? ['Lặp lại nhiều, nên xem có cần ticket cải tiến:', ...k.lap_lai.slice(0, 5).map(item => `- ${repeatedText(item)}: ${item.ticket.length} ticket`)] : []),
    'Xem đủ số liệu trong Admin, trang Agent system.',
  ])
}

/** Say what is due and was not said yet. After a stop, the next one covers the days in between, at most a week. It goes on
 *  exactly where the last one ended, also when the Owner has chosen another hour since. */
export function summarize(ctx, hour = 18, now = Date.now()) {
  if (!Number.isInteger(hour) || hour < 0 || hour > 23) throw new Error('Giờ gửi báo cáo phải từ 0 đến 23.')
  const { team } = ctx
  const say = (loai, to, from, title, make) => {
    if (team.summedUp(loai) >= to) return
    const text = make(ctx, from, to)
    team.summary(loai, to, text && `${title}\n${text}`)
  }
  const daily = lastDue(now, hour), from = Math.max(daily - 7 * DAY, team.summedUp('bao-cao-ngay') ?? Math.min(daily - DAY, team.firstEvent() ?? daily - DAY))
  say('bao-cao-ngay', daily, from, daily - from === DAY ? day(daily) : `${clock(from)} đến ${clock(daily)}`, dayText)
  // A week of another hour is a little longer or shorter. After a longer stop it is the last seven days.
  const weekly = lastDue(now, hour, true), last = team.summedUp('bao-cao-tuan'), start = last && weekly - last < 8 * DAY ? last : weekly - 7 * DAY
  say('bao-cao-tuan', weekly, start, `${clock(start)} đến ${clock(weekly)}`, weekText)
}
