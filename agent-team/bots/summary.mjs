// The end of the day and the end of the week for the Owner (MM-37). A program counts and writes it from fixed words (MM-60).
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { ROLES, STATES } from '../core/flow.mjs'
import { kpi } from '../core/kpi.mjs'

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
const dueOf = (title, hour) => { const [, d, m, y] = /(\d\d)\/(\d\d)\/(\d{4})$/.exec(title ?? '') ?? []; return y ? Date.UTC(y, m - 1, d) - ZONE + hour * HOUR : null }

function usageOf(home) {
  const file = join(home, 'usage.jsonl')
  if (!existsSync(file)) return []
  // The last line may still be being written.
  return readFileSync(file, 'utf8').split('\n').flatMap(line => { try { const value = JSON.parse(line); return value && typeof value === 'object' ? [value] : [] } catch { return [] } })
}
export const numbers = (ctx, from, to) => kpi({ tickets: ctx.team.list(), events: ctx.team.since(from), usage: usageOf(ctx.home) }, from, to)

const name = ticket => `[${ticket.du_an}] #${ticket.so} ${ticket.tieu_de.length > 60 ? ticket.tieu_de.slice(0, 59) + '…' : ticket.tieu_de}`
const list = (title, items) => items.length ? [`${title}: ${items.length}`, ...items.slice(0, MANY).map(item => '- ' + item), ...(items.length > MANY ? [`- và ${items.length - MANY} việc khác trong Admin`] : [])] : []
const fit = lines => { const text = lines.join('\n'); return text.length > LONG ? text.slice(0, LONG) + '…\nXem đủ trong Admin.' : text }

/** What was done, what is left and how the machines are. Null when there is nothing to say. */
export function dayText({ team }, from, to) {
  const tickets = team.list(), byId = new Map(tickets.map(ticket => [ticket.id, ticket]))
  const today = team.since(from).filter(event => { const at = Date.parse(event.luc); return at >= from && at < to })
  const open = tickets.filter(ticket => !STATES[ticket.trang_thai].het)
  const groups = team.pendingGroups().length, unclear = team.unclear().length, broken = team.channels().filter(channel => channel.loi).map(channel => channel.ma)
  if (!team.startedBefore(to) || !(today.length || open.length || groups || unclear || broken.length)) return null
  const those = event => [...new Set(today.filter(e => e.su_kien === event).map(e => e.ticket))].map(id => name(byId.get(id)))
  const mine = open.filter(t => ['cho-duyet', 'cho-owner'].includes(t.trang_thai) || (t.trang_thai === 'cho-merge' && !t.uy_quyen))
  const customer = open.filter(ticket => ticket.trang_thai === 'cho-khach').length // EC-63
  const wrong = [['mat-may', 'mất kết nối máy'], ['khong-dat', 'nghiệm thu không đạt'], ['ci-loi', 'CI không đạt'], ['merge-loi', 'merge có vấn đề'], ['kiem-khong-dat', 'trang thật chưa đúng']]
    .map(([event, text]) => [today.filter(e => e.su_kien === event).length, text]).filter(([count]) => count).map(([count, text]) => `${count} lần ${text}`)
  const machines = team.machines().map(machine => `${machine.ten}: ${!machine.noi ? 'mất kết nối' : machine.nghi ? 'đang nghỉ' : machine.dang_lam ? 'đang làm #' + machine.dang_lam : 'rảnh'}`)
  return fit([
    ...list('Đã xong', those('kiem-dat')), ...list('Đã dừng', those('dung')),
    ...list('Chờ bạn', mine.map(ticket => `${name(ticket)}: ${ticket.ten_trang_thai}`)),
    `Ticket mới: ${those('tao').length} · Bot đang xử lý: ${open.length - mine.length - customer} · Chờ khách: ${customer}`,
    ...(groups ? [`Tin chưa rõ là việc gì: ${groups} nhóm`] : []), ...(unclear ? [`Tin chưa rõ đã tới khách: ${unclear}`] : []),
    ...(wrong.length ? ['Sự cố: ' + wrong.join(', ')] : []), ...(broken.length ? ['Kênh lỗi: ' + broken.join(', ')] : []),
    ...(machines.length ? ['Máy: ' + machines.join('; ')] : []),
  ])
}

const time = ({ n, phut }) => !n ? 'chưa có' : `${phut < 90 ? phut + ' phút' : Math.round(phut / 6) / 10 + ' giờ'} (${n} lần)`
const share = ({ dat, tong, ty_le }) => tong ? `${dat}/${tong} (${ty_le}%)` : 'chưa có'
const EVENTS = { 'khong-dat': 'Nghiệm thu không đạt', 'ci-loi': 'CI không đạt', 'tra-lai': 'Bạn trả lại đề xuất', 'tra-ba': 'DEV hỏi lại BA', 'mat-may': 'Mất kết nối máy', 'merge-loi': 'Merge có vấn đề', 'kiem-khong-dat': 'Trang thật chưa đúng' }
export const repeatedText = ({ su_kien, vai }) => EVENTS[su_kien] || `${ROLES[vai] || vai} phải hỏi bạn`

export function weekText(ctx, from, to) {
  const k = numbers(ctx, from, to)
  if (!ctx.team.startedBefore(to) || !(k.ticket.moi || k.ticket.xong || k.ticket.dang_mo)) return null
  return fit([
    `Ticket: ${k.ticket.moi} mới, ${k.ticket.xong} xong, ${k.ticket.dung} dừng, ${k.ticket.dang_mo} đang mở`,
    `Duyệt đến bắt đầu: ${time(k.toc_do.xep_hang)}`, `Bắt đầu đến bản sửa: ${time(k.toc_do.sua)}`, `Bản sửa đến PR: ${time(k.toc_do.giao)}`,
    `Chờ bạn duyệt: ${time(k.owner.duyet)} · chờ bạn merge: ${time(k.owner.merge)}`,
    ...k.model.filter(item => item.dat_lan_dau.tong).map(item => `${item.model}: đạt ngay lần đầu ${share(item.dat_lan_dau)}${item.du ? '' : ', chưa đủ 10 ticket để so sánh'}`),
    ...(k.token_moi_ticket ? [`Token mỗi ticket xong: ${k.token_moi_ticket.toLocaleString('vi-VN')}`] : []),
    ...(k.lap_lai.length ? ['Lặp lại nhiều, nên xem có cần ticket cải tiến:', ...k.lap_lai.slice(0, 5).map(item => `- ${repeatedText(item)}: ${item.ticket.length} ticket`)] : []),
    'Xem đủ số liệu trong Admin, trang Năm bot.',
  ])
}

/** Say what is due and was not said yet. After a stop, the next one covers the days in between, at most a week. */
export function summarize(ctx, hour = 18, now = Date.now()) {
  if (!Number.isInteger(hour) || hour < 0 || hour > 23) throw new Error('Giờ gửi báo cáo phải từ 0 đến 23.')
  const daily = lastDue(now, hour), last = dueOf(ctx.team.lastSummary('bao-cao-ngay'), hour), weekly = lastDue(now, hour, true)
  const text = !(last >= daily) && dayText(ctx, Math.max(daily - 7 * DAY, Math.min(daily - DAY, last ?? daily - DAY)), daily)
  if (text) ctx.team.summary('bao-cao-ngay', day(daily), text)
  const lastWeek = dueOf(ctx.team.lastSummary('bao-cao-tuan'), hour), numbersText = !(lastWeek >= weekly) && weekText(ctx, weekly - 7 * DAY, weekly)
  if (numbersText) ctx.team.summary('bao-cao-tuan', `${day(weekly - 6 * DAY)} đến ${day(weekly)}`, numbersText)
}
