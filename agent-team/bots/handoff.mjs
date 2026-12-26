// Only public handoff fields belong here. Never copy a whole event, plan or DEV journal (MM-75).
import { criterionLines } from '../core/contracts.mjs'
import { ROLES, STATES } from '../core/flow.mjs'

const role = { ...ROLES, qa: 'QA', giao: 'Giao' }
const waiting = { 'cho-khach': 'Khách qua Listener', 'cho-duyet': 'Owner', 'cho-owner': 'Owner', 'cho-merge': 'Owner hoặc Giao' }
const recipient = state => role[STATES[state].lam] || waiting[state]
const action = {
  duyet: 'Đã duyệt đề xuất', 'giao-may': 'Đã bố trí máy cho DEV', 'tra-loi': 'Owner đã chọn bước tiếp theo',
  'uy-quyen': 'Cho phép tự merge', 'thu-hoi': 'Đã thu hồi quyền tự merge',
}

// Only the ledger flattens a whole message. Quote every line of the longer documents separately.
const plain = value => value.replace(/[\s\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]+/g, ' ').trim()
const escape = value => value.replace(/[\\`|#<>*_[\]~]/g, '\\$&').replace(/^[-+=]/, '\\$&').replace(/^(\d+)([.)]) /, '$1\\$2 ')
function section(title, ...values) {
  const lines = values.flat().filter(value => typeof value === 'string')
    .flatMap(value => value.split(/\r\n?|[\n\u2028\u2029]/)).map(plain).filter(Boolean)
  return lines.length ? `## ${title}\n\n` + lines.map(line => '- ' + escape(line)).join('\n') : ''
}
const notes = (...items) => section('Điều cần lưu ý', ...items.map(data => data?.luu_y))
const question = data => section('DEV cần làm rõ', data?.ly_do, data?.cau_hoi)

function row(ticket, { luc, vai, su_kien, den, du_lieu: d }) {
  const reason = d.cau_hoi?.startsWith(d.ly_do) ? d.cau_hoi : [d.ly_do, d.cau_hoi].filter(Boolean).join(' ')
  const summary = plain(reason || d.tom_tat || d.noi_dung || d.cach_tai_hien || d.nguyen_nhan || d.ban_sua || d.bang_chung
    || d.tieu_chi?.join(' · ') || d.commit || d.main || d.head || (d.pr && 'PR #' + d.pr) || (d.uu_tien && 'Ưu tiên ' + d.uu_tien)
    || (su_kien === 'tao' ? ticket.tieu_de : action[su_kien] || STATES[den].ten))
  return `| ${luc} | ${role[vai]} | ${su_kien} | ${recipient(den) || '—'} | ${STATES[den].ten} | ${escape(summary.length > 160 ? summary.slice(0, 159) + '…' : summary)} |`
}

/** Rebuild the current documents in queue order. A repeat supersedes everything downstream, even a previous QA verdict. */
export function handoffDocs(ticket, history, { cho } = {}) {
  const docs = {}
  const put = (name, title, ...parts) => {
    docs[name + '.md'] = [`# ${title} · #${ticket.so}`, ...parts].filter(Boolean).join('\n\n') + '\n'
  }
  const messages = [], other = new Map()
  for (const { su_kien, du_lieu } of history) {
    if (['khach-tra-loi', 'bo-sung'].includes(su_kien)) messages.push(du_lieu)
    else other.set(su_kien, du_lieu)
  }
  // Read stages in order. Notes on events without a document of their own stay in the ledger.
  let after = 0
  function latest(by, ...names) {
    for (const name of names) other.delete(name)
    const event = history.findLast(e => e.id > after && e.vai === by && names.includes(e.su_kien))
    if (event) after = event.id
    return event?.du_lieu
  }
  const ba = latest('ba', 'ro-loi', 'ro-viec'), toBA = latest('dev', 'tra-ba')
  const repro = latest('qa', 'tai-hien-duoc', 'khong-tai-hien'), toQA = latest('dev', 'tra-qa')
  const plan = latest('dev', 'de-xuat'), decision = latest('owner', 'tra-lai', 'duyet')
  const fix = latest('dev', 'tra-ban-sua'), verdict = latest('qa', 'nghiem-thu-dat', 'khong-dat')
  const pr = latest('giao', 'da-tao-pr'), delivery = latest('giao', 'khong-dat', 'ci-loi', 'da-merge', 'merge-loi')
  const live = latest('qa', 'kiem-dat', 'kiem-khong-dat')

  put('so-ban-giao', 'Sổ bàn giao', [ticket.ten_trang_thai, recipient(ticket.trang_thai)].filter(Boolean).join(' · '),
    ['| Thời điểm | Bên giao | Sự kiện | Bên nhận | Trạng thái | Lý do hoặc tóm tắt |', '|---|---|---|---|---|---|',
      ...history.map(event => row(ticket, event))].join('\n'), notes(...other.values()))
  put('yeu-cau', 'Yêu cầu', section('Tiêu đề', ticket.tieu_de), section('Nội dung', ticket.noi_dung, ...messages.map(d => d.noi_dung)),
    section('BA tóm tắt', ba?.tom_tat), section('Tiêu chí nghiệm thu', ticket.tieu_chi && criterionLines(ticket)), question(toBA), notes(...messages, ba, toBA))
  if (repro || toQA) put('tai-hien', 'Tái hiện', section('Trang', repro?.trang), section('Cách tái hiện', repro?.cach_tai_hien),
    section('Chưa tái hiện được', repro?.ly_do), question(toQA), notes(repro, toQA))
  if (plan) put('de-xuat', 'Đề xuất', section('Nguyên nhân', plan.nguyen_nhan), section('Cách sửa', plan.cach_sua),
    section('Tệp cần sửa', plan.tep), section('Cách kiểm', plan.ke_hoach?.checks), section('Owner trả lại', decision?.ly_do),
    section('Ý kiến của Owner', decision?.noi_dung), notes(plan, decision))
  if (fix) put('ban-sua', 'Bản sửa', cho === 'qa' ? '**Lời của DEV, chưa kiểm**. QA phải tự kiểm từng tiêu chí.' : 'DEV báo kết quả dưới đây. Xem kết luận riêng của QA khi có.', section('Mã bản sửa', fix.ban_sua),
    section('Kết quả DEV báo', fix.checks), notes(fix))
  if (verdict) {
    const evidence = (verdict.bang_chung || verdict.ly_do).split('\n')
    const each = verdict.criteria?.filter(item => !evidence.some(line => line.startsWith(item.id + ' ') && line.includes(item.seen)))
    put('nghiem-thu', 'Nghiệm thu', section(verdict.bang_chung ? 'QA xác nhận đạt' : 'QA báo chưa đạt', evidence),
      section('Kết quả từng tiêu chí', each?.map(item => `${item.id} · ${item.ok ? 'Đạt' : 'Chưa đạt'} · ${item.seen}`)),
      section(delivery?.ly_do ? 'Giao báo lỗi' : 'Triển khai', pr && 'PR #' + pr.pr, delivery?.commit, delivery?.ly_do),
      section(live?.bang_chung ? 'Trang thật đạt' : 'Trang thật chưa đạt', live?.bang_chung, live?.ly_do, live?.anh), notes(verdict, pr, delivery, live))
  }
  return docs
}
