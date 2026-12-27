// Điều phối: gives an approved ticket to a machine, moves it when the machine is gone, and tells the Owner. No AI here.
import { lastMachine, MOVES } from '../core/flow.mjs'
import { DECIDED, heading } from '../core/owner-mail.mjs'
import { Refused } from '../step-journal/note.mjs'
import { modelFor, sender } from './context.mjs'
import { quotaOf } from './quota.mjs'

const FULL = 95 // MM-54
const when = seconds => seconds ? new Date(seconds * 1000).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' }) : ''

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
  const { ticket } = message, head = ticket ? heading(ticket) : 'Hệ năm bot'
  try {
    const source = message.loai === 'chuyen-khach' && ticket?.nguon
    ctx.team.messageSent(name, message.id, await send([head, TEXT[message.loai] || message.loai, source, message.noi_dung].filter(Boolean).join('\n')))
  } catch (error) { throw Object.assign(error, { again: true, more: error.sent === false && ctx.team.ownerNotReached(name, message.id) }) }
  return true
}
