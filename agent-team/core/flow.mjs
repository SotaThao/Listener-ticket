// The life of a ticket: who may say what in which state, and where the ticket goes next. No clock and no storage here.
// Business rules: section 6.1 and MM-91..MM-110 of the multi-machine agent team document.
import { Refused } from '../step-journal/note.mjs'

export const ROLES = {
  listener: 'Listener', ba: 'BA', dev: 'DEV',
  qa: 'QA & Release, phần AI', giao: 'QA & Release, phần chương trình', // MM-98: the AI judges, only the program delivers
  'dieu-phoi': 'Điều phối', owner: 'Owner',
}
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

const text = value => typeof value === 'string' && value.trim() !== ''
const texts = value => Array.isArray(value) && value.length > 0 && value.every(text)
const number = value => Number.isInteger(value) && value > 0
const oneOf = (...list) => value => list.includes(value)
const file = value => text(value) && !/^[/\\]|^[a-z]:|[*?\0]|\/$/i.test(value) && !value.split(/[/\\]/).some(part => part === '..' || part === '')
const files = value => texts(value) && value.every(file)

const to = trang_thai => () => ({ trang_thai })
const ask = by => ({ by, need: { cau_hoi: text }, go: to('cho-owner') })
const clear = trang_thai => ({ by: 'ba', need: { tieu_chi: texts, uu_tien: oneOf(1, 2, 3), do_kho: oneOf('de', 'vua', 'kho') },
  // The Owner decides the priority. What BA says counts only until then.
  go: (t, d) => ({ trang_thai, tieu_chi: d.tieu_chi, do_kho: d.do_kho, ...(t.uu_tien_owner ? {} : { uu_tien: d.uu_tien }) }) })
/** One repair for each ticket, shared by the acceptance and CI (MM-105). */
const repair = by => ({ by, need: { ly_do: text }, go: t => t.vong_sua < REPAIRS ? { trang_thai: 'dang-lam', vong_sua: t.vong_sua + 1 } : { trang_thai: 'cho-owner' } })
/** Merged, but not the way it should be: the deployment failed, or a newer fix was still on its way. */
const badMerge = { by: 'giao', need: { commit: text, ly_do: text }, go: (t, d) => ({ trang_thai: 'cho-owner', commit_merge: d.commit }) }
const BACK = ['dang-lam-ro', 'dang-tai-hien', 'dang-de-xuat', 'san-sang']
const back = { by: 'owner', need: { den: oneOf(...BACK) }, go(t, d) {
  if (d.den !== 'san-sang') return { trang_thai: d.den }
  if (!t.duyet) throw new Refused('not_approved', 'Chưa có đề xuất được duyệt nên chưa thể giao làm.')
  // The Owner grants another try. What was merged stays merged: the next fix is a new one, with a PR of its own.
  return { trang_thai: 'san-sang', vong_sua: 0, chuyen: 0, ...(t.commit_merge ? { pr: null, commit_merge: null, uy_quyen: 0 } : {}) }
} }

const EVENTS = {
  'dang-lam-ro': { 'hoi-khach': { by: 'ba', need: { cau_hoi: text }, go(t) {
    if (t.nguon === 'owner') throw new Refused('no_customer', 'Ticket do Owner giao, không có khách để hỏi. Dùng hoi-owner.')
    return { trang_thai: 'cho-khach' }
  } }, 'hoi-owner': ask('ba'), 'ro-loi': clear('dang-tai-hien'), 'ro-viec': clear('dang-de-xuat') },
  // The Owner may answer for a customer who cannot be reached on the channel.
  'cho-khach': { 'khach-tra-loi': { by: 'listener', need: { noi_dung: text }, go: to('dang-lam-ro') }, 'tra-loi': back },
  'dang-tai-hien': {
    'tai-hien-duoc': { by: 'qa', need: { cach_tai_hien: text }, go: to('dang-de-xuat') },
    'khong-tai-hien': { by: 'qa', need: { ly_do: text }, go: to('dang-lam-ro') },
    'hoi-owner': ask('qa'),
  },
  'dang-de-xuat': {
    // A new proposal is a new scope: the approval and the permission to merge of the old one are gone (MM-41).
    'de-xuat': { by: 'dev', need: { nguyen_nhan: text, cach_sua: text, tep: files },
      go: (t, d) => ({ trang_thai: 'cho-duyet', de_xuat: { nguyen_nhan: d.nguyen_nhan, cach_sua: d.cach_sua, tep: d.tep, ...(d.ke_hoach ? { ke_hoach: d.ke_hoach } : {}) }, duyet: 0, uy_quyen: 0 }) },
    'hoi-owner': ask('dev'),
  },
  'cho-duyet': {
    duyet: { by: 'owner', go: () => ({ trang_thai: 'san-sang', duyet: 1, vong_sua: 0, chuyen: 0 }) },
    'tra-lai': { by: 'owner', need: { ly_do: text }, go: to('dang-de-xuat') },
  },
  'san-sang': { 'giao-may': { by: 'dieu-phoi', need: { may: text, model: text }, go: (t, d) => ({ trang_thai: 'dang-lam', may: d.may, model: d.model }) },
    'hoi-owner': ask('dieu-phoi') },
  'dang-lam': {
    'bat-dau': { by: 'dev', need: { duyet: number, main: text }, go: () => ({}) }, // which approval, on which version of main
    'tra-ban-sua': { by: 'dev', need: { ban_sua: text }, go: (t, d) => ({ trang_thai: 'dang-kiem', ban_sua: d.ban_sua }) },
    'hoi-owner': ask('dev'),
    'mat-may': { by: 'dieu-phoi', need: { ly_do: text }, go: t => ({ trang_thai: t.chuyen < MOVES ? 'dang-chuyen' : 'cho-owner' }) },
  },
  'dang-chuyen': { 'giao-may': { by: 'dieu-phoi', need: { may: text, model: text, ly_do: text },
    go: (t, d) => ({ trang_thai: 'dang-lam', may: d.may, model: d.model, chuyen: t.chuyen + 1 }) }, 'hoi-owner': ask('dieu-phoi') },
  'dang-kiem': { 'nghiem-thu-dat': { by: 'qa', need: { bang_chung: text }, go: to('dang-giao') }, 'khong-dat': repair('qa'), 'hoi-owner': ask('qa') },
  'dang-giao': { 'da-tao-pr': { by: 'giao', need: { pr: number }, go(t, d) {
    if (t.pr && t.pr !== d.pr) throw new Refused('second_pr', `Ticket đã có PR #${t.pr}. Sửa tiếp trên PR đó.`) // MM-15
    return { trang_thai: 'cho-merge', pr: d.pr }
  } }, 'khong-dat': repair('giao'), 'hoi-owner': ask('giao'), 'merge-loi': badMerge },
  'cho-merge': { 'ci-loi': repair('giao'), 'hoi-owner': ask('giao'),
    // Said right before the merge. It is refused in the same moment the Owner has taken the permission back.
    'bat-dau-merge': { by: 'giao', need: { head: text }, go(t) {
      if (!t.uy_quyen) throw new Refused('not_authorized', 'Ticket chưa được Owner ủy quyền merge.')
      return {}
    } },
    // Merged and live. This has happened on GitHub, whoever did it, so nothing here may refuse it.
    'da-merge': { by: 'giao', need: { commit: text, boi: oneOf('owner', 'chuong-trinh') }, go: (t, d) => ({ trang_thai: 'da-trien-khai', commit_merge: d.commit }) },
    'merge-loi': badMerge },
  'da-trien-khai': { 'kiem-dat': { by: 'qa', need: { bang_chung: text }, go: to('hoan-thanh') }, 'kiem-khong-dat': { by: 'qa', need: { ly_do: text }, go: to('cho-owner') } },
  'cho-owner': { 'tra-loi': back },
  'hoan-thanh': {},
  'da-dung': { 'tra-loi': back },
}
/** In every state that is not the end. The ticket stays where it is, except when the Owner stops it. */
const ALWAYS = {
  // MM-41, EC-25: more from the customer after the approval may change the scope, so nothing merges by itself any more.
  'bo-sung': { by: 'listener', need: { noi_dung: text }, go: () => ({ uy_quyen: 0 }) },
  'uu-tien': { by: 'owner', need: { uu_tien: oneOf(1, 2, 3) }, go: (t, d) => ({ uu_tien: d.uu_tien, uu_tien_owner: 1 }) },
  'uy-quyen': { by: 'owner', go(t) {
    if (!t.duyet) throw new Refused('not_approved', 'Duyệt đề xuất trước, rồi mới ủy quyền merge.')
    return { uy_quyen: 1 }
  } },
  'thu-hoi': { by: 'owner', go: () => ({ uy_quyen: 0 }) },
  dung: { by: 'owner', need: { ly_do: text }, go: to('da-dung') },
}

/** What changes on the ticket when `by` says `event`. Throws Refused when it may not, or says too little. */
export function next(ticket, by, event, data = {}) {
  const state = STATES[ticket.trang_thai]
  const own = Object.hasOwn(EVENTS[ticket.trang_thai], event) ? EVENTS[ticket.trang_thai][event] : null
  const rule = own || (!state.het && Object.hasOwn(ALWAYS, event) ? ALWAYS[event] : null)
  if (!rule) throw new Refused('state', `Ticket đang ở "${state.ten}", không nhận "${event}".`)
  if (rule.by !== by) throw new Refused('role', `${ROLES[by] || by} không được làm "${event}".`)
  const bad = Object.entries(rule.need || {}).filter(([name, valid]) => !valid(data?.[name])).map(([name]) => name)
  if (bad.length) throw new Refused('data', `"${event}" thiếu hoặc sai: ${bad.join(', ')}.`)
  return { change: rule.go(ticket, data), claimed: Boolean(own) && state.lam === by }
}

const plain = path => path.replace(/\\/g, '/').replace(/^(?:\.\/)+/, '').normalize('NFC').toLowerCase()
export function sharedFile(one, other) {
  const theirs = other.map(plain)
  return one.find(path => theirs.some(b => { const a = plain(path); return a === b || a.startsWith(b + '/') || b.startsWith(a + '/') }))
}
