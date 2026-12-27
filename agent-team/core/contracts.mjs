// The wire format is the event in the queue, not an Agent's working files.
import { Refused } from '../step-journal/note.mjs'
import { holdsSecret } from '../bots/tg-triage.mjs'
import { isCode } from './projects.mjs'

const field = (type, valid) => ({ type, valid })
const said = value => typeof value === 'string' && value.trim() !== ''
export const text = field('chuỗi không rỗng', said)
export const number = field('số nguyên dương', value => Number.isInteger(value) && value > 0)
export const oneOf = (...values) => field(values.join(' | '), value => values.includes(value))
const list = (value, valid) => Array.isArray(value) && value.length > 0 && value.every(valid)
const file = value => said(value) && !/^[/\\]|^[a-z]:|[*?\0]|\/$/i.test(value) && !value.split(/[/\\]/).some(part => part === '..' || part === '')
const files = field('danh sách đường dẫn tương đối', value => list(value, file))
const steps = field('danh sách các bước', value => list(value, said))
const request = {
  tom_tat: text,
  tieu_chi: field('1–6 câu', value => list(value, said) && value.length <= 6),
  uu_tien: oneOf(1, 2, 3), do_kho: oneOf('de', 'vua', 'kho'),
}

export const criterionId = index => 'TC-' + (index + 1)
/** The digest is part of the name: a QA that lost its turn writes a file of its own, never over the accepted one. */
export const checkImage = (reference, sha256) => reference.split('@')[0] + '-check' + (sha256 ? '-' + sha256.slice(0, 16) : '') + '.png'
export const criterionLines = ticket => ticket.tieu_chi.map((line, i) => criterionId(i) + ': ' + line)
// PLAN.json already uses strings. A check covers only the ID at its start, never an ID in its description.
const checks = { ...field('danh sách “TC-n: nội dung”', value => list(value, said)),
  id: line => /^(TC-[1-9]\d*):\s*\S/u.exec(line)?.[1] }
const verdict = pass => ({ ...field('mỗi mã một {id, ok, seen}', value => list(value, item =>
  said(item?.id) && typeof item.ok === 'boolean' && (!pass || item.ok) && said(item.seen))
  && (pass !== false || value.some(item => !item.ok))),
  id: item => item.id, unique: true,
  why: (name, value) => (Array.isArray(value) ? value : []).flatMap(item => !said(item?.id) ? [] : [
    ...(typeof item.ok !== 'boolean' || (pass && !item.ok) ? [`${name}.${item.id}.ok`] : []), ...(said(item.seen) ? [] : [`${name}.${item.id}.seen`])]) })

const handoff = (by, to, event, need, start, trust, verify) => ({ by, to, event, need, start, trust, verify })
const normalized = value => typeof value === 'string' ? value.normalize('NFD').toLowerCase().replace(/\p{M}/gu, '').replace(/[^\p{L}\p{N}]+/gu, ' ').trim() : ''
const specific = line => line !== '' && !/^(?:(?:van |con )?(?:chua|khong) ro|(?:xin |can |vui long )?(?:lam ro|bo sung|them thong tin)|thieu thong tin)$/.test(line)
const question = {
  ly_do: field('lý do cụ thể', value => specific(normalized(value))),
  cau_hoi: field('câu hỏi cụ thể', (value, data) => said(value) && value.trim().split(/\r\n?|[\n\u2028\u2029]/).map(normalized)
    .every(line => specific(line) && line !== normalized(data.ly_do))),
}
const repair = event => handoff('giao', 'dev', event, { ly_do: text },
  'Còn lượt sửa chung với QA, hết lượt thì chuyển Owner.', 'Kết quả lệnh hoặc CI trên bản đã giao.', 'Tự tìm nguyên nhân và kiểm lại trong phạm vi đã duyệt.')
const assign = need => handoff('dieu-phoi', 'dev', 'giao-may', { may: text, model: text, ...need },
  'Đã duyệt, máy rảnh và không tranh tệp.', 'Máy, model và phạm vi được giao.', 'Đối chiếu phiên bản mã và bước đã lưu trước khi làm.')

export const CONTRACTS = {
  intake: handoff('listener', 'ba', 'tao', { du_an: field('mã dự án', isCode), so: number, tieu_de: text, noi_dung: text, nguon: text },
    'Đã có số ticket và nguồn.', 'Tin gốc và dự án đã gán.', 'Làm rõ yêu cầu và xác định tiêu chí.'),
  askCustomer: handoff('ba', 'listener', 'hoi-khach', { cau_hoi: text },
    'Cần thông tin từ khách đã gửi tin.', 'Câu hỏi của BA.', 'Kiểm đúng kênh, quyền gửi và tin gốc.'),
  reply: handoff('listener', 'ba', 'khach-tra-loi', { noi_dung: text },
    'Đang chờ khách.', 'Nội dung nhận từ kênh.', 'Đối chiếu với yêu cầu và quyết định của Owner.'),
  bug: handoff('ba', 'qa', 'ro-loi', { ...request, hien_tuong: text, mong_doi: text },
    'Đã rõ hành vi mong đợi.', 'Tiêu chí BA ghi và mức ưu tiên hiện tại.', 'Tự tái hiện, ghi bước làm và điều thấy.'),
  work: handoff('ba', 'dev', 'ro-viec', { ...request, pham_vi: text },
    'Việc đã rõ, không cần tái hiện.', 'Tiêu chí BA ghi.', 'Đối chiếu với nguồn, xác định phạm vi và cách kiểm.'),
  reproduced: handoff('qa', 'dev', 'tai-hien-duoc', { cach_tai_hien: text },
    'QA đã thấy lỗi và ghi các bước.', 'Những gì QA quan sát.', 'Tự tìm nguyên nhân trong mã nguồn.'),
  missing: handoff('qa', 'ba', 'khong-tai-hien', { ly_do: text },
    'QA chưa thấy lỗi.', 'Lý do và điều QA đã thử.', 'Làm rõ điều kiện còn thiếu trước khi hỏi khách.'),
  toBA: handoff('dev', 'ba', 'tra-ba', question,
    'Trước duyệt, tiêu chí chưa rõ, còn lượt trả BA.', 'Chỗ DEV chưa hiểu.', 'Đối chiếu tin gốc và làm rõ tiêu chí.'),
  toQA: handoff('dev', 'qa', 'tra-qa', question,
    'Trước duyệt, ticket lỗi còn lượt trả QA.', 'Thông tin DEV cần để làm lại.', 'Tự tái hiện và bổ sung bằng chứng.'),
  proposal: handoff('dev', 'owner', 'de-xuat', { main: field('SHA của main', value => said(value) && /^[a-f0-9]{40}$/.test(value)),
    nguyen_nhan: text, cach_sua: text, tep: files, 'ke_hoach.checks': checks },
    'DEV đã đối chiếu các tệp được sửa.', 'Phạm vi DEV đề nghị.', 'Đối chiếu tiêu chí, rủi ro và phạm vi trước khi duyệt.'),
  assign: assign({}),
  reassign: assign({ ly_do: text }),
  fix: handoff('dev', 'qa', 'tra-ban-sua', { ban_sua: text, thay_doi: text, cac_buoc: steps, checks },
    'Có bản sửa sau khi duyệt.', 'Mã tham chiếu bản sửa.', 'Kiểm toàn vẹn và tự nghiệm thu từng tiêu chí trên bản sao.'),
  accepted: handoff('qa', 'giao', 'nghiem-thu-dat', { bang_chung: text, criteria: verdict(true),
    ban_sua: field('bản sửa đang kiểm', (value, data, ticket) => said(value) && (!ticket.ban_sua || value === ticket.ban_sua)),
    anh: field('ảnh nghiệm thu của bản sửa', (value, data) => file(value) && said(data.ban_sua) && [checkImage(data.ban_sua), checkImage(data.ban_sua, String(data.sha256 || ''))].includes(value)),
    sha256: field('mã băm ảnh', value => said(value) && /^[a-f0-9]{64}$/.test(value)) },
    'QA xác nhận mọi tiêu chí và có ảnh.', 'Kết luận và bằng chứng QA.', 'Kiểm đúng bản sửa, chạy lại lệnh dự án trước khi tạo PR.'),
  missingProof: handoff('giao', 'qa', 'thieu-bang-chung', { ly_do: text },
    'Thiếu ảnh hoặc ảnh không khớp.', 'Lý do Giao trả lại.', 'Kiểm lại đúng bản sửa và chụp lại ảnh.'),
  rejected: handoff('qa', 'dev', 'khong-dat', { ly_do: text, cach_thu: steps, criteria: verdict(false) },
    'Còn lượt sửa, hết lượt thì chuyển Owner.', 'Điều QA thấy chưa đạt.', 'Tự tái hiện và sửa trong phạm vi đã duyệt.'),
  checks: repair('khong-dat'),
  ci: repair('ci-loi'),
  merged: handoff('giao', 'qa', 'da-merge', { commit: text, boi: oneOf('owner', 'chuong-trinh') },
    'Đã merge và triển khai.', 'Mã commit đã đưa lên.', 'Tự kiểm trang thật và ghi bằng chứng.'),
  live: handoff('qa', 'listener', 'kiem-dat', { bang_chung: text, criteria: verdict(true) },
    'Trang thật đạt mọi tiêu chí.', 'Kết luận của QA.', 'Chỉ gửi lời báo hoàn tất nếu có khách và đúng kênh.'),
  liveFailed: handoff('qa', 'owner', 'kiem-khong-dat', { ly_do: text,
    criteria: { ...verdict(), optional: data => data?.chua_ket_luan === true } },
    'Trang thật còn lỗi hoặc chưa đủ căn cứ.', 'Lý do QA báo.', 'Xem bằng chứng và quyết định bước tiếp theo.'),
}

export const isPeerReturn = event => event === CONTRACTS.toBA.event || event === CONTRACTS.toQA.event

// MM-75: one plain line per concern. Reject whole Markdown blocks, including headings split into separate items.
const plainNotes = notes => notes.every(line => !/[\r\n\u0085\u2028\u2029]|^\s*#{1,6}\s/u.test(line))
export const publicNotes = data => Array.isArray(data?.luu_y) && plainNotes(data.luu_y) ? data.luu_y : []

export function validateNotes(luu_y) {
  if (luu_y !== undefined && !(Array.isArray(luu_y) && luu_y.every(said))) throw new Refused('data', 'luu_y phải là danh sách các câu không rỗng.')
  if (luu_y?.some(holdsSecret)) throw Object.assign(new Refused('secret', 'luu_y có khóa hoặc token.'), { field: 'luu_y' })
  if (luu_y && !plainNotes(luu_y)) throw Object.assign(new Refused('data', 'Mỗi mục luu_y chỉ ghi một dòng, không chép tiêu đề hoặc nhật ký.'), { field: 'luu_y' })
}

// Never ask a bot to repeat the previous bot's concerns. Rebuild them in order from the ticket.
export const notesOf = history => [...new Set(history.flatMap(e => publicNotes(e.du_lieu)).filter(said).map(line => line.trim()))]
export const noteText = notes => notes.length ? 'Lưu ý\n' + notes.map(line => '- ' + line).join('\n') : ''

export function validate(need, event, data, ticket) {
  validateNotes(data?.luu_y)
  const bad = []
  for (const [name, spec] of Object.entries(need || {})) {
    const value = name.split('.').reduce((obj, key) => obj?.[key], data)
    if (value === undefined && spec.optional?.(data)) continue
    if (!spec.valid(value, data, ticket)) { const why = spec.why?.(name, value); bad.push(...(why?.length ? why : [name])) }
    else if (spec.id) {
      const expected = ticket.tieu_chi?.map((_, i) => criterionId(i)) || []
      const ids = value.map(spec.id), missing = expected.filter(id => !ids.includes(id))
      if (missing.length) bad.push(name + ' thiếu ' + missing.join(', '))
      else if (ids.some(id => !expected.includes(id)) || (spec.unique && ids.length !== expected.length)) bad.push(name + ' sai hoặc trùng mã TC')
    }
  }
  if (bad.length) throw new Refused('data', `"${event}" thiếu hoặc sai: ${bad.join(', ')}.`)
}

// Reject a partial RESULT before any pictures are published. The queue also checks the final handoff.
export const validateResult = (result, plan) => validate({ change: text, steps, checks }, 'RESULT.json', result, plan)
