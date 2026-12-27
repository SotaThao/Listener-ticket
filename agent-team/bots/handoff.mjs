// Only public handoff fields belong here. Never copy a whole event, plan or DEV journal (MM-75).
import { criterionLines, publicNotes } from '../core/contracts.mjs'
import { autonomous, ROLES, STATES } from '../core/flow.mjs'

const role = { ...ROLES, qa: 'QA', giao: 'Giao' }
const waiting = { 'cho-khach': 'Khách qua Listener', 'cho-duyet': 'Owner', 'cho-owner': 'Owner', 'cho-merge': 'Owner hoặc Giao' }
const recipient = state => role[STATES[state].lam] || waiting[state]
const action = {
  duyet: 'Đã duyệt đề xuất', 'giao-may': 'Đã bố trí máy cho DEV', 'tra-loi': 'Đã chọn bước tiếp theo',
  'uy-quyen': 'Cho phép tự merge', 'thu-hoi': 'Đã thu hồi quyền tự merge',
}

/** Who decided. With `lenh` the bot of Orca only passed on what the Owner had said to it. */
export const decidedBy = event => autonomous(event) ? 'Bot Orca' : 'Owner'

// Only the ledger flattens a whole message. Quote every line of the longer documents separately.
const plain = value => value.replace(/[\s\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]+/g, ' ').trim()
const escape = value => value.replace(/[\\`|#*_[\]~]/g, '\\$&').replace(/^[-+=]/, '\\$&').replace(/^(\d+)([.)]) /, '$1\\$2 ')
  .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
  .replaceAll('@', '&#64;').replace(/:(?=\/\/)/g, '&#58;').replace(/(www)\./gi, '$1&#46;')
export const displayLine = value => escape(plain(value))
export const displayText = value => value.split(/\r\n?|[\n\u2028\u2029]/).map(displayLine).join('\n')
function section(title, ...values) {
  const lines = values.flat().filter(value => typeof value === 'string').flatMap(value => displayText(value).split('\n')).filter(Boolean)
  return lines.length ? `## ${title}\n\n` + lines.map(line => '- ' + line).join('\n') : ''
}
const notes = (...items) => section('Điều cần lưu ý', items.flatMap(publicNotes))
const question = data => section('DEV cần làm rõ', data?.ly_do, data?.cau_hoi)

function row(ticket, event) {
  const { id, luc, vai, su_kien, den, du_lieu: d } = event
  const by = vai === 'bot-orca' && !autonomous(event) ? 'Owner qua Bot Orca' : role[vai]
  const to = su_kien === 'kiem-dat' ? (ticket.nguon === 'owner' ? 'Owner' : 'Listener') : recipient(den)
  const reason = d.cau_hoi?.startsWith(d.ly_do) ? d.cau_hoi : [d.ly_do, d.cau_hoi].filter(Boolean).join(' ')
  const summary = plain(reason || d.tom_tat || d.noi_dung || d.cach_tai_hien || d.nguyen_nhan || d.bang_chung || d.ban_sua
    || d.tieu_chi?.join(' · ') || d.commit || d.main || d.head || (d.pr && 'PR #' + d.pr) || (d.uu_tien && 'Ưu tiên ' + d.uu_tien)
    || (su_kien === 'tao' ? ticket.tieu_de : su_kien === 'uy-quyen' && d.toan_bo ? 'Ủy quyền toàn bộ, bot Orca quyết thay' : action[su_kien] || STATES[den].ten))
  return `| ${luc} | ${by} | ${su_kien} · ${id} | ${to || '—'} | ${STATES[den].ten} | ${escape(summary.length > 160 ? summary.slice(0, 159) + '…' : summary)} |`
}

/** Rebuild the current documents in queue order. A repeat supersedes everything downstream, even a previous QA verdict. */
export function handoffDocs(ticket, history, { cho } = {}) {
  const docs = {}
  const put = (name, title, ...parts) => {
    docs[name + '.md'] = [`# ${title} · #${ticket.so}`, ...parts].filter(Boolean).join('\n\n') + '\n'
  }
  const messages = history.filter(e => ['khach-tra-loi', 'bo-sung'].includes(e.su_kien)).map(e => e.du_lieu)
  const concerns = history.flatMap(e => publicNotes(e.du_lieu).map(line => `Lượt ${e.id} · ${e.su_kien} · ${line}`))
  // Read stages in order. The ledger keeps every occurrence, even for repeated events.
  let after = 0
  /** The Owner, or the bot of Orca in their place. */
  const same = (by, e) => e.vai === by || by === 'owner' && e.vai === 'bot-orca'
  function latestEvent(by, ...names) {
    const event = history.findLast(e => e.id > after && same(by, e) && names.includes(e.su_kien))
    if (event) after = event.id
    return event
  }
  const latest = (...given) => latestEvent(...given)?.du_lieu
  const ba = latest('ba', 'ro-loi', 'ro-viec'), toBA = latest('dev', 'tra-ba')
  const repro = latest('qa', 'tai-hien-duoc', 'khong-tai-hien'), toQA = latest('dev', 'tra-qa')
  // BA may confirm the same criteria after approval. Keep that proposal without reviving an older fix or verdict.
  const approved = ticket.duyet ? history.findLast(e => e.su_kien === 'duyet') : null
  const plan = latest('dev', 'de-xuat') ?? (approved && (history.findLast(e => e.su_kien === 'de-xuat' && e.id < approved.id)?.du_lieu ?? ticket.de_xuat))
  const decided = latestEvent('owner', 'tra-lai', 'duyet') ?? approved, decision = decided?.du_lieu, who = decided && decidedBy(decided)
  const fix = latest('dev', 'tra-ban-sua'), verdict = latest('qa', 'nghiem-thu-dat', 'khong-dat')
  const returned = latest('giao', 'thieu-bang-chung')
  const pr = latest('giao', 'da-tao-pr'), delivery = latest('giao', 'khong-dat', 'ci-loi', 'da-merge', 'merge-loi')
  const live = latest('qa', 'kiem-dat', 'kiem-khong-dat')

  put('so-ban-giao', 'Sổ bàn giao', [ticket.ten_trang_thai, recipient(ticket.trang_thai)].filter(Boolean).join(' · '),
    ['| Thời điểm | Bên giao | Sự kiện · Mã lượt | Bên nhận | Trạng thái | Lý do hoặc tóm tắt |', '|---|---|---|---|---|---|',
      ...history.map(event => row(ticket, event))].join('\n'), section('Điều cần lưu ý', concerns))
  put('yeu-cau', 'Yêu cầu', section('Tiêu đề', ticket.tieu_de), section('Nội dung', ticket.noi_dung, ...messages.map(d => d.noi_dung)),
    section('BA tóm tắt', ba?.tom_tat), section('Hiện tượng', ba?.hien_tuong), section('Kết quả mong đợi', ba?.mong_doi), section('Phạm vi', ba?.pham_vi),
    section('Ưu tiên', ticket.uu_tien && String(ticket.uu_tien)), section('Độ khó', { de: 'Dễ', vua: 'Vừa', kho: 'Khó' }[ticket.do_kho]),
    section('Tiêu chí nghiệm thu', ticket.tieu_chi && criterionLines(ticket)), question(toBA), notes(...messages, ba, toBA))
  if (repro || toQA) put('tai-hien', 'Tái hiện', section('Trang', repro?.trang), section('Cách tái hiện', repro?.cach_tai_hien),
    section('Chưa tái hiện được', repro?.ly_do), question(toQA), notes(repro, toQA))
  if (plan) put('de-xuat', 'Đề xuất', section('Phiên bản main', plan.main), section('Nguyên nhân', plan.nguyen_nhan), section('Cách sửa', plan.cach_sua),
    section('Tệp cần sửa', plan.tep), section('Cách kiểm', plan.ke_hoach?.checks), section(who + ' trả lại', decision?.ly_do),
    section('Ý kiến của ' + who, decision?.noi_dung), notes(plan, decision))
  if (fix) put('ban-sua', 'Bản sửa', cho === 'qa' ? '**Lời của DEV, chưa kiểm**. QA phải tự kiểm từng tiêu chí.' : 'DEV báo kết quả dưới đây. Xem kết luận riêng của QA khi có.', section('Mã bản sửa', fix.ban_sua),
    section('Thay đổi', fix.thay_doi), section('Các bước kiểm', fix.cac_buoc), section('Kết quả DEV báo', fix.checks), notes(fix))
  if (returned) put('nghiem-thu', 'Nghiệm thu', section('Giao yêu cầu kiểm lại', returned.ly_do), notes(returned))
  else if (verdict) {
    const evidence = (verdict.bang_chung || verdict.ly_do).split('\n')
    const each = verdict.criteria?.filter(item => !evidence.some(line => line.startsWith(item.id + ' ') && line.includes(item.seen)))
    put('nghiem-thu', 'Nghiệm thu', section(verdict.bang_chung ? 'QA xác nhận đạt' : 'QA báo chưa đạt', evidence),
      section('Cách thử', verdict.cach_thu), section('Bản sửa đã kiểm', verdict.ban_sua), section('Ảnh nghiệm thu và mã SHA-256', verdict.anh, verdict.sha256),
      section('Kết quả từng tiêu chí', each?.map(item => `${item.id} · ${item.ok ? 'Đạt' : 'Chưa đạt'} · ${item.seen}`)),
      section(delivery?.ly_do ? 'Giao báo lỗi' : 'Triển khai', pr && 'PR #' + pr.pr, delivery?.commit, delivery?.ly_do),
      section(live?.bang_chung ? 'Trang thật đạt' : 'Trang thật chưa đạt', live?.bang_chung, live?.ly_do, live?.anh), notes(verdict, pr, delivery, live))
  }
  return docs
}
