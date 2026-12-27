// The life of a ticket: who may say what in which state, and where the ticket goes next. No clock and no storage here.
// Business rules: section 6.1 and MM-91..MM-110 of the multi-machine agent team document.
import { Refused } from '../step-journal/note.mjs'
import { CONTRACTS as C, isPeerReturn, number, oneOf, text, validate } from './contracts.mjs'

export const ROLES = {
  listener: 'Listener', ba: 'BA', dev: 'DEV',
  qa: 'QA & Release, phần AI', giao: 'QA & Release, phần chương trình', // MM-98: the AI judges, only the program delivers
  'dieu-phoi': 'Điều phối', owner: 'Owner',
  'bot-orca': 'Bot Orca', // helps the Owner; decides only where the Owner gave it the full authority, or said so to it just now
}
/** `uy_quyen` of a ticket. MERGE: the program may merge it. FULL: that, and the bot of Orca decides in place of the Owner. */
export const MERGE = 1, FULL = 2
/** `lam`: the bot that takes the ticket from its queue. Without it the ticket waits for something from outside. */
export const STATES = {
  'dang-lam-ro': { ten: 'Đang làm rõ', lam: 'ba' },
  'cho-khach': { ten: 'Chờ khách' },
  'dang-tai-hien': { ten: 'Đang tái hiện', lam: 'qa' },
  'dang-de-xuat': { ten: 'Đang đề xuất', lam: 'dev' },
  'cho-duyet': { ten: 'Chờ duyệt' },
  'san-sang': { ten: 'Sẵn sàng', lam: 'dieu-phoi' },
  'dang-lam': { ten: 'Đang làm', lam: 'dev' },
  'dang-chuyen': { ten: 'Đang chuyển', lam: 'dieu-phoi' },
  'dang-kiem': { ten: 'Đang kiểm', lam: 'qa' },
  'dang-giao': { ten: 'Đang kiểm', lam: 'giao' }, // accepted by the AI, now the fixed checks and the PR
  'cho-merge': { ten: 'Chờ merge' },
  'da-trien-khai': { ten: 'Đã triển khai', lam: 'qa' },
  'cho-owner': { ten: 'Chờ Owner' },
  'hoan-thanh': { ten: 'Hoàn thành', het: true },
  'da-dung': { ten: 'Đã dừng', het: true },
}
export const BEFORE_APPROVAL = ['dang-lam-ro', 'dang-tai-hien', 'dang-de-xuat']
/** From here to the merge the files of the ticket belong to it alone (MM-53). */
export const HOLDS_FILES = ['dang-lam', 'dang-chuyen', 'dang-kiem', 'dang-giao', 'cho-merge']
export const REPAIRS = 1, MOVES = 2 // MM-26, MM-24
export const lastMachine = t => Boolean(t.may) && t.chuyen >= MOVES
// No sign of the bot of Orca for this long: the program chooses the machine, and a decision is the Owner's again.
export const BOT_SILENT = 600000

const on = (contract, go) => ({ [contract.event]: { ...contract, go } })
const to = trang_thai => () => ({ trang_thai })
// A foreign commit or a problem at merge is outside the approved delivery.
export const mergeProblem = (state, data = {}) => state === 'cho-merge' || Boolean(data.la)
const ask = by => ({ by, need: { cau_hoi: text }, go: (t, d) => ({ trang_thai: 'cho-owner', ...(mergeProblem(t.trang_thai, d) ? { uy_quyen: 0 } : {}) }) })
// More from the customer may change what was approved. Before an approval there is nothing yet that could change. `da_duyet`: something
// was approved under the present authority. Unlike `duyet` it outlives a new proposal, which would else hide that change.
const approved = t => t.duyet || t.da_duyet
const kept = t => t.uy_quyen === FULL && !approved(t) ? FULL : 0
// The Owner decides the priority. What BA says counts only until then.
// Other criteria are another scope: what the Owner approved, and the permission to merge it, are gone (MM-119, EC-80).
export const changedCriteria = (before, after) => JSON.stringify(before) !== JSON.stringify(after)
const clear = trang_thai => (t, d) => ({ trang_thai, tieu_chi: d.tieu_chi, do_kho: d.do_kho, ...(t.uu_tien_owner ? {} : { uu_tien: d.uu_tien }),
  ...(approved(t) && changedCriteria(t.tieu_chi, d.tieu_chi) ? { duyet: 0, da_duyet: 0, uy_quyen: 0 } : {}) })
// The last BA classification and the Owner's answer live in the queue, never in the Agent's reply.
const askPeer = (contract, destination) => on(contract, (ticket, data, history) => {
  if (ticket.duyet) return { trang_thai: 'cho-owner' }
  if (contract === C.toQA && history.findLast(e => [C.bug.event, C.work.event].includes(e.su_kien))?.su_kien !== C.bug.event) {
    throw new Refused('not_bug', 'Chỉ ticket lỗi mới được trả QA để tái hiện.')
  }
  const last = history.findLast(e => e.su_kien === contract.event || (['owner', 'bot-orca'].includes(e.vai) && e.su_kien === 'tra-loi' && text.valid(e.du_lieu?.noi_dung)))
  return { trang_thai: last?.su_kien === contract.event ? 'cho-owner' : destination }
})
/** One repair for each ticket, shared by the acceptance and CI (MM-105). */
const repair = t => t.vong_sua < REPAIRS ? { trang_thai: 'dang-lam', vong_sua: t.vong_sua + 1 } : { trang_thai: 'cho-owner' }
/** Merged, but not the way it should be: the deployment failed, or a newer fix was still on its way. A merge uses up the
 *  permission: what comes after it needs a new one, and one that the Owner gives after it counts. */
const badMerge = { by: 'giao', need: { commit: text, ly_do: text }, go: (t, d) => ({ trang_thai: 'cho-owner', commit_merge: d.commit, uy_quyen: 0 }) }
// After a merge, both a fresh approval and another try on the old plan need a PR of their own.
// The Owner opens the repair and the moves again by letting it go on. The bot by itself does not: those limits hold for it too.
// Only a fresh Owner approval or work after a merge starts on any machine.
const ready = (t, d, history, autonomous) => ({ trang_thai: 'san-sang', duyet: 1, da_duyet: 1, ...(autonomous ? {} : { vong_sua: 0, chuyen: 0 }),
  ...(t.trang_thai === 'cho-duyet' && !autonomous || t.commit_merge ? { may: null } : {}), ...(t.commit_merge ? { pr: null, commit_merge: null } : {}) })
/** Another machine under the same approval is a move, whichever way the ticket came back to be given out. The same machine is none. */
function give(t, d) {
  const moved = Boolean(t.may) && t.may !== d.may
  if (moved && lastMachine(t)) throw new Refused('limit', `Ticket đã chuyển máy ${MOVES} lần. Chỉ giao lại ${t.may}, hoặc để Owner quyết.`)
  return { trang_thai: 'dang-lam', may: d.may, model: d.model, chuyen: t.chuyen + Number(moved) }
}
const BACK = ['dang-lam-ro', 'dang-tai-hien', 'dang-de-xuat', 'san-sang']
const back = { by: 'owner', need: { den: oneOf(...BACK) }, go(t, d, history, autonomous) {
  // An empty answer would only start the same question again (MM-118).
  const asked = history.findLast(e => e.su_kien === 'hoi-owner' || e.su_kien === 'tra-loi')
  if (asked?.su_kien === 'hoi-owner' && isPeerReturn(asked.du_lieu?.tra) && !text.valid(d.noi_dung)) throw new Refused('data', 'Cần trả lời câu hỏi của DEV trước khi chuyển việc.')
  if (['dang-tai-hien', 'dang-de-xuat'].includes(d.den) && !t.tieu_chi?.length) throw new Refused('data', 'Cần BA làm rõ tiêu chí nghiệm thu trước khi chuyển QA hoặc DEV.')
  if (d.den !== 'san-sang') return { trang_thai: d.den }
  if (!t.duyet) throw new Refused('not_approved', 'Chưa có đề xuất được duyệt nên chưa thể giao làm.')
  return ready(t, d, history, autonomous)
} }

const EVENTS = {
  'dang-lam-ro': { ...on(C.askCustomer, t => {
    if (t.nguon === 'owner') throw new Refused('no_customer', 'Ticket do Owner giao, không có khách để hỏi. Dùng hoi-owner.')
    return { trang_thai: 'cho-khach' }
  }), 'hoi-owner': ask('ba'), ...on(C.bug, clear('dang-tai-hien')), ...on(C.work, clear('dang-de-xuat')) },
  // The Owner may answer for a customer who cannot be reached on the channel.
  'cho-khach': { ...on(C.reply, t => ({ trang_thai: 'dang-lam-ro', uy_quyen: kept(t) })), 'tra-loi': back },
  'dang-tai-hien': {
    ...on(C.reproduced, to('dang-de-xuat')),
    ...on(C.missing, to('dang-lam-ro')),
    'hoi-owner': ask('qa'),
  },
  'dang-de-xuat': {
    ...askPeer(C.toBA, 'dang-lam-ro'), ...askPeer(C.toQA, 'dang-tai-hien'),
    // A new proposal is a new scope: the approval and the permission to merge of the old one are gone (MM-41). The full
    // authority stays: it is there to decide about proposals.
    ...on(C.proposal, (t, d) => ({ trang_thai: 'cho-duyet', de_xuat: { main: d.main, nguyen_nhan: d.nguyen_nhan, cach_sua: d.cach_sua, tep: d.tep, ke_hoach: d.ke_hoach }, duyet: 0, uy_quyen: t.uy_quyen === FULL ? FULL : 0 })),
    'hoi-owner': ask('dev'),
  },
  'cho-duyet': {
    duyet: { by: 'owner', bot: true, go: ready },
    'tra-lai': { by: 'owner', bot: true, need: { ly_do: text }, go: to('dang-de-xuat') },
  },
  'san-sang': { ...on({ ...C.assign, bot: true }, give),
    'hoi-owner': ask('dieu-phoi') },
  'dang-lam': {
    'bat-dau': { by: 'dev', need: { duyet: number, main: text }, go: () => ({}) }, // which approval, on which version of main
    ...on(C.fix, (t, d) => ({ trang_thai: 'dang-kiem', ban_sua: d.ban_sua })),
    'hoi-owner': ask('dev'),
    'mat-may': { by: 'dieu-phoi', bot: true, need: { ly_do: text }, go: t => ({ trang_thai: t.chuyen < MOVES ? 'dang-chuyen' : 'cho-owner' }) },
  },
  'dang-chuyen': { ...on({ ...C.reassign, bot: true }, give), 'hoi-owner': ask('dieu-phoi') },
  'dang-kiem': { ...on(C.accepted, to('dang-giao')), ...on(C.rejected, repair), 'hoi-owner': ask('qa') },
  'dang-giao': { ...on(C.missingProof, to('dang-kiem')), 'da-tao-pr': { by: 'giao', need: { pr: number }, go(t, d) {
    if (t.pr && t.pr !== d.pr) throw new Refused('second_pr', `Ticket đã có PR #${t.pr}. Sửa tiếp trên PR đó.`) // MM-15
    return { trang_thai: 'cho-merge', pr: d.pr }
  } }, ...on(C.checks, repair), 'hoi-owner': ask('giao'), 'merge-loi': badMerge },
  'cho-merge': { ...on(C.ci, repair), ...on(C.missingProof, to('dang-kiem')), 'hoi-owner': ask('giao'),
    // Said right before the merge. It is refused in the same moment the Owner has taken the permission back.
    'bat-dau-merge': { by: 'giao', need: { head: text }, go(t) {
      if (!t.uy_quyen) throw new Refused('not_authorized', 'Ticket chưa được Owner ủy quyền merge.')
      return {}
    } },
    // Merged and live. This has happened on GitHub, whoever did it, so nothing here may refuse it.
    ...on(C.merged, (t, d) => ({ trang_thai: 'da-trien-khai', commit_merge: d.commit, uy_quyen: 0 })),
    'merge-loi': badMerge },
  'da-trien-khai': { ...on(C.live, to('hoan-thanh')), ...on(C.liveFailed, to('cho-owner')) },
  'cho-owner': { 'tra-loi': { ...back, bot: true } },
  'hoan-thanh': {},
  'da-dung': { 'tra-loi': back },
}
/** In every state that is not the end. The ticket stays where it is, except when the Owner stops it. */
const ALWAYS = {
  // MM-41, EC-25: more from the customer after the approval may change the scope, so nothing merges by itself any more.
  'bo-sung': { by: 'listener', need: { noi_dung: text }, go: t => ({ uy_quyen: kept(t) }) },
  'uu-tien': { by: 'owner', bot: true, need: { uu_tien: oneOf(1, 2, 3) }, go: (t, d) => ({ uu_tien: d.uu_tien, uu_tien_owner: 1 }) },
  // The full authority includes the approval, so it may be given before there is a proposal.
  'uy-quyen': { by: 'owner', bot: 'lenh', go(t, d) {
    if (d.toan_bo === true) return { uy_quyen: FULL, da_duyet: t.duyet }
    if (!t.duyet) throw new Refused('not_approved', 'Duyệt đề xuất trước, rồi mới ủy quyền merge.')
    return { uy_quyen: MERGE, da_duyet: t.duyet }
  } },
  'thu-hoi': { by: 'owner', bot: true, go: () => ({ uy_quyen: 0 }) },
  // Whoever opens it again decides anew what it may do by itself.
  dung: { by: 'owner', bot: 'lenh', need: { ly_do: text }, go: () => ({ trang_thai: 'da-dung', uy_quyen: 0 }) },
}

const RETURNS = 2 // proposals the bot may send back by itself before it has to approve one or leave it to the Owner
export const autonomous = event => event.vai === 'bot-orca' && !text.valid(event.du_lieu?.lenh)
/** May the bot of Orca say this? With `lenh`, the words the Owner has just said to it, it passes on a decision of the Owner.
 *  By itself it decides only with the full authority, and never round the limits that bring a ticket to the Owner. */
function botMay(ticket, event, { lenh }, rule, history) {
  if (text.valid(lenh)) return
  if (rule.bot === 'lenh') throw new Refused('not_authorized', 'Việc này cần lệnh trực tiếp của Owner. Ghi nguyên văn lệnh đó vào --lenh.')
  if (ticket.uy_quyen !== FULL) throw new Refused('not_authorized', 'Ticket chưa được ủy quyền toàn bộ, và chưa có lệnh trực tiếp của Owner.')
  const since = history.slice(history.findLastIndex(e => e.su_kien === 'uy-quyen') + 1)
  if (event === 'tra-lai' && since.filter(e => autonomous(e) && e.su_kien === event).length >= RETURNS) throw new Refused('limit', `Bot đã trả lại đề xuất ${RETURNS} lần. Duyệt, hoặc để Owner quyết.`)
  if (event !== 'tra-loi') return
  const cause = history.findLast(e => e.den === 'cho-owner' && e.tu !== e.den)
  // `la`: somebody else changed the pull request. What to do with that content is not in what was approved. `het_luot`: no move is left.
  if (cause?.su_kien !== 'hoi-owner' || mergeProblem(cause.tu, cause.du_lieu) || cause.du_lieu?.het_luot) throw new Refused('limit', 'Ticket đã hết lượt sửa hoặc lượt chuyển máy, hoặc merge hay trang thật có vấn đề. Owner phải quyết.')
  const asker = e => history.findLast(other => other.id < e.id && other.den === 'cho-owner' && other.tu !== other.den)?.vai
  if (since.some(e => autonomous(e) && e.su_kien === event && asker(e) === cause.vai)) throw new Refused('limit', `Bot đã trả lời ${ROLES[cause.vai]} một lần. Câu này để Owner quyết.`)
}

/** Would the bot be allowed to do this by itself now? */
export const botCan = (ticket, event, history) => { try { botMay(ticket, event, {}, {}, history); return true } catch { return false } }

// Replay in order for reports and upgrades. The current proposal (plan) and an approval in this grant (agreed) can differ.
export function permission() {
  let given = 0, plan = false, agreed = false, criteria = null
  return ({ su_kien: name, tu, du_lieu }) => {
    const data = du_lieu ?? {}
    if (['uy-quyen', 'tao'].includes(name)) {
      given = data.toan_bo === true ? FULL : name === 'uy-quyen' ? MERGE : 0
      agreed = plan
    }
    if (['thu-hoi', 'da-merge', 'merge-loi', 'dung'].includes(name) || name === 'hoi-owner' && mergeProblem(tu, data)) given = 0
    if (['bo-sung', 'khach-tra-loi'].includes(name) && (agreed || given !== FULL)) given = 0
    if (name === 'duyet') plan = agreed = true
    if (name === 'de-xuat') {
      plan = false
      if (given !== FULL) given = 0
    }
    if (['ro-loi', 'ro-viec'].includes(name)) {
      if (agreed && changedCriteria(criteria, data.tieu_chi)) { plan = agreed = false; given = 0 }
      criteria = data.tieu_chi
    }
    return { given, agreed }
  }
}
/** Who has to decide in this state with this permission: 'owner', 'bot' (of Orca), or null when nobody has to. */
export function decider(state, given, history) {
  if (state === 'cho-merge') return given ? null : 'owner'
  const event = { 'cho-duyet': 'duyet', 'cho-owner': 'tra-loi' }[state]
  return !event ? null : botCan({ uy_quyen: given }, event, history) ? 'bot' : 'owner'
}
/** What changes on the ticket when `by` says `event`. Throws Refused when it may not, or says too little. */
export function next(ticket, by, event, data = {}, history = []) {
  const state = STATES[ticket.trang_thai]
  const own = Object.hasOwn(EVENTS[ticket.trang_thai], event) ? EVENTS[ticket.trang_thai][event] : null
  const rule = own || (!state.het && Object.hasOwn(ALWAYS, event) ? ALWAYS[event] : null)
  if (!rule) throw new Refused('state', `Ticket đang ở "${state.ten}", không nhận "${event}".`)
  if (by === 'bot-orca' && rule.bot) botMay(ticket, event, data, rule, history)
  else if (rule.by !== by) throw new Refused('role', `${ROLES[by] || by} không được làm "${event}".`)
  validate(rule.need, event, data, ticket)
  return { change: rule.go(ticket, data, history, by === 'bot-orca' && !text.valid(data.lenh)), claimed: Boolean(own) && state.lam === by }
}

const plain = path => path.replace(/\\/g, '/').replace(/^(?:\.\/)+/, '').normalize('NFC').toLowerCase()
export function sharedFile(one, other) {
  const theirs = other.map(plain)
  return one.find(path => theirs.some(b => { const a = plain(path); return a === b || a.startsWith(b + '/') || b.startsWith(a + '/') }))
}
