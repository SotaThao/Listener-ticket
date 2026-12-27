import assert from 'node:assert/strict'
import { test } from 'node:test'
import { openTeam } from '../../core/team.mjs'
import { notesOf } from '../../core/contracts.mjs'
import { handoffDocs } from '../handoff.mjs'
import { note } from './support.mjs'

const clear = { tom_tat: 'Sửa ảnh bìa', hien_tuong: 'Ảnh bị kéo dài', mong_doi: 'Giữ tỷ lệ gốc', pham_vi: 'Trang bìa', tieu_chi: ['Ảnh không méo', 'Không mất chú thích'], uu_tien: 2, do_kho: 'vua' }
const plan = { main: 'a'.repeat(40), nguyen_nhan: 'Ép chiều cao', cach_sua: 'Giữ tỷ lệ', tep: ['src/photo.css'], ke_hoach: { checks: ['TC-1: Đo ảnh', 'TC-2: Đọc chú thích'] } }
const fix = { ban_sua: 'ban-1', thay_doi: 'Bỏ chiều cao cố định', cac_buoc: ['Thu hẹp khung'], checks: ['TC-1: Đúng tỷ lệ', 'TC-2: Còn chữ'] }
const proof = ban_sua => ({ ban_sua, anh: ban_sua + '-check.png', sha256: 'b'.repeat(64) })
const criteria = [{ id: 'TC-2', ok: true, seen: 'Đủ hai dòng' }, { id: 'TC-1', ok: true, seen: 'Tỷ lệ 3/2' }]

function given(t, more) {
  const team = openTeam(':memory:')
  t.after(team.close)
  const { id } = team.create('listener', { du_an: 'demo', so: 7, tieu_de: 'Ảnh méo', noi_dung: 'Ảnh bìa bị kéo dài', nguon: 'kenh/1', ...more })
  const say = (by, event, data) => team.event(by, id, event, data, team.claim(by, by, by === 'dev' ? { may: team.get(id).may } : {}).key)
  const send = (by, event, data) => team.event(by, id, event, data)
  const history = () => team.history(id)
  const docs = options => handoffDocs(team.get(id), history(), options)
  function approve(proposal = plan) {
    say('dev', 'de-xuat', proposal)
    send('owner', 'duyet')
    team.beat('A')
    say('dieu-phoi', 'giao-may', { may: 'A', model: 'm' })
  }
  return { say, send, history, docs, approve }
}

test('a new ticket has only its request and one dated transfer to BA', t => {
  const { docs, history } = given(t)
  const files = docs()
  assert.deepEqual(Object.keys(files).sort(), ['so-ban-giao.md', 'yeu-cau.md'])
  assert.match(files['yeu-cau.md'], /Ảnh méo[\s\S]*Ảnh bìa bị kéo dài/)
  assert.match(files['so-ban-giao.md'], /Listener.*tao.*BA.*Đang làm rõ/)
  assert.ok(files['so-ban-giao.md'].includes(history()[0].luc))
  assert.doesNotMatch(Object.values(files).join('\n'), /Điều cần lưu ý|TC-1|null|undefined/)
  assert.deepEqual(docs(), files)
})

test('a bug keeps the original request, the latest handoffs, checks and independent live evidence', t => {
  const { say, send, docs, history, approve } = given(t)
  say('ba', 'hoi-khach', { cau_hoi: 'Trang nào?' })
  send('listener', 'khach-tra-loi', { noi_dung: 'Trang đầu' })
  say('ba', 'ro-loi', { ...clear, luu_y: ['Xem cả màn hẹp'] })
  say('qa', 'tai-hien-duoc', { trang: '/bia', cach_tai_hien: 'Mở trang\n1. Chọn ảnh', luu_y: ['Chờ tải xong'] })
  approve({ ...plan, luu_y: ['Dùng chung kiểu ảnh'] })
  say('dev', 'tra-ban-sua', { ...fix, luu_y: ['Thử xoay ngang'] })
  say('qa', 'nghiem-thu-dat', { ...proof('ban-1'), bang_chung: 'Ảnh đối chiếu', criteria, luu_y: ['Theo dõi ảnh cũ'] })
  say('giao', 'da-tao-pr', { pr: 9 })
  send('giao', 'da-merge', { commit: 'abc', boi: 'owner' })
  say('qa', 'kiem-dat', { bang_chung: 'Đã thấy trên trang thật', criteria })
  const files = docs(), log = files['so-ban-giao.md']
  assert.equal(Object.keys(files).length, 6)
  for (const [name, note] of Object.entries({ 'yeu-cau': 'Xem cả màn hẹp', 'tai-hien': 'Chờ tải xong', 'de-xuat': 'Dùng chung kiểu ảnh', 'ban-sua': 'Thử xoay ngang', 'nghiem-thu': 'Theo dõi ảnh cũ' })) {
    assert.ok(files[name + '.md'].split('## Điều cần lưu ý')[1]?.includes(note), name)
  }
  assert.match(files['yeu-cau.md'], /Trang đầu[\s\S]*TC-1: Ảnh không méo[\s\S]*TC-2: Không mất chú thích/)
  assert.match(files['tai-hien.md'], /\/bia[\s\S]*Chọn ảnh/)
  assert.match(files['de-xuat.md'], /Ép chiều cao[\s\S]*Giữ tỷ lệ[\s\S]*src\/photo\.css[\s\S]*TC-2: Đọc chú thích/)
  assert.match(files['ban-sua.md'], /ban-1[\s\S]*TC-1: Đúng tỷ lệ/)
  assert.match(files['nghiem-thu.md'], /TC-2.*Đủ hai dòng/)
  assert.match(files['nghiem-thu.md'], /Ảnh đối chiếu[\s\S]*Đã thấy trên trang thật/)
  assert.match(log, /DEV.*de-xuat.*Owner/)
  assert.match(log, /QA.*kiem-dat.*Hoàn thành/)
  const rows = log.split('\n').filter(line => /^\| \d{4}-/.test(line))
  assert.equal(rows.length, history().length)
  history().forEach((event, i) => assert.ok(rows[i].includes(event.luc) && rows[i].includes(event.su_kien)))
})

test('DEV questions reach BA or QA, then stay only in the ledger once answered', t => {
  const { say, send, docs } = given(t)
  say('ba', 'ro-viec', { ...clear, tieu_chi: ['Ảnh đẹp'] })
  say('dev', 'tra-ba', { ly_do: 'Không đo được', cau_hoi: 'Thế nào là đẹp?', luu_y: ['Cần tỷ lệ'] })
  assert.match(docs()['yeu-cau.md'], /Không đo được[\s\S]*Thế nào là đẹp[\s\S]*Cần tỷ lệ/)
  say('ba', 'ro-loi', clear)
  say('qa', 'tai-hien-duoc', { cach_tai_hien: 'Mở album' })
  say('dev', 'tra-qa', { ly_do: 'Thiếu bước', cau_hoi: 'Chọn ảnh nào?' })
  assert.match(docs()['tai-hien.md'], /Thiếu bước[\s\S]*Chọn ảnh nào/)
  say('qa', 'tai-hien-duoc', { cach_tai_hien: 'Chọn ảnh bìa' })
  say('dev', 'de-xuat', { ...plan, cach_sua: 'Cắt ảnh', luu_y: ['Mất góc'] })
  send('owner', 'tra-lai', { ly_do: 'Cần đủ hình' })
  say('dev', 'de-xuat', plan)
  const { 'so-ban-giao.md': log, ...files } = docs()
  assert.match(log, /tra-ba.*BA.*Không đo được[\s\S]*tra-qa.*QA.*Thiếu bước[\s\S]*tra-lai.*DEV.*Cần đủ hình/)
  assert.doesNotMatch(Object.values(files).join('\n'), /Ảnh đẹp|Cần tỷ lệ|Mở album|Thiếu bước|Cắt ảnh|Mất góc|Cần đủ hình/)
  assert.match(files['tai-hien.md'], /Chọn ảnh bìa/)
})

test('returning to BA with unchanged criteria keeps the proposal the Owner still approves', t => {
  const { say, send, docs } = given(t)
  say('ba', 'ro-viec', clear)
  say('dev', 'de-xuat', { ...plan, luu_y: ['Thử màn hẹp'] })
  send('owner', 'duyet', { noi_dung: 'Dùng tỷ lệ gốc' })
  say('dieu-phoi', 'hoi-owner', { cau_hoi: 'Cần hỏi lại BA?' })
  send('owner', 'tra-loi', { den: 'dang-lam-ro', noi_dung: 'Xác nhận phạm vi' })
  say('ba', 'ro-viec', { ...clear, tom_tat: 'Sửa ảnh đầu trang' })
  say('dev', 'hoi-owner', { cau_hoi: 'Dùng đề xuất đã duyệt?' })
  const ticket = send('owner', 'tra-loi', { den: 'san-sang', noi_dung: 'Tiếp tục' })
  assert.equal(ticket.duyet, 1)
  assert.match(docs()['yeu-cau.md'], /Sửa ảnh đầu trang/)
  assert.match(docs()['de-xuat.md'], /Giữ tỷ lệ[\s\S]*src\/photo\.css[\s\S]*Dùng tỷ lệ gốc[\s\S]*Thử màn hẹp/)
  say('dieu-phoi', 'hoi-owner', { cau_hoi: 'Có tiêu chí mới?' })
  send('owner', 'tra-loi', { den: 'dang-lam-ro' })
  say('ba', 'ro-viec', { ...clear, tieu_chi: ['Giữ màu gốc'] })
  assert.equal(docs()['de-xuat.md'], undefined)
})

test('a failed delivery check preserves QA evidence and a second failure goes to Owner', t => {
  const { say, send, docs, approve } = given(t)
  say('ba', 'ro-viec', clear)
  approve()
  say('dev', 'tra-ban-sua', fix)
  say('qa', 'nghiem-thu-dat', { ...proof('ban-1'), bang_chung: 'QA đã đo ảnh', criteria })
  say('giao', 'khong-dat', { ly_do: 'Lỗi biên dịch', luu_y: ['Xem cấu hình'] })
  assert.match(docs()['nghiem-thu.md'], /QA đã đo ảnh[\s\S]*Lỗi biên dịch[\s\S]*Xem cấu hình/)
  say('dev', 'tra-ban-sua', { ...fix, ban_sua: 'ban-2' })
  say('qa', 'nghiem-thu-dat', { ...proof('ban-2'), bang_chung: 'Đã đo lần hai', criteria })
  say('giao', 'da-tao-pr', { pr: 9 })
  send('giao', 'ci-loi', { ly_do: 'Thiếu cấu hình' })
  const files = docs()
  assert.match(files['so-ban-giao.md'], /Giao.*ci-loi.*Owner.*Thiếu cấu hình/)
  assert.match(files['nghiem-thu.md'], /Đã đo lần hai[\s\S]*Thiếu cấu hình/)
  assert.doesNotMatch(files['nghiem-thu.md'], /QA đã đo ảnh|Lỗi biên dịch|Xem cấu hình/)
})

test('a replacement fix retires the old verdict, checks and notes but retains each transfer', t => {
  const { say, approve, docs } = given(t)
  say('ba', 'ro-viec', clear)
  approve()
  say('dev', 'tra-ban-sua', { ...fix, luu_y: ['Ghi chú cũ'] })
  say('qa', 'khong-dat', { ly_do: 'Cắt chữ', cach_thu: ['Đọc chú thích'], criteria: [{ id: 'TC-2', ok: false, seen: 'Thiếu dòng hai' }, criteria[1]] })
  assert.match(docs()['nghiem-thu.md'], /Cắt chữ[\s\S]*TC-2.*Thiếu dòng hai/)
  say('dev', 'tra-ban-sua', { ...fix, ban_sua: 'ban-2', checks: ['TC-1: Ảnh đúng', 'TC-2: Đủ chữ'] })
  const files = docs({ cho: 'qa' })
  assert.equal(files['tai-hien.md'], undefined)
  assert.equal(files['nghiem-thu.md'], undefined)
  assert.match(files['so-ban-giao.md'], /tra-ban-sua.*ban-1[\s\S]*khong-dat.*DEV.*Cắt chữ[\s\S]*tra-ban-sua.*ban-2/)
  assert.doesNotMatch(files['ban-sua.md'], /ban-1|Còn chữ|Điều cần lưu ý/)
  say('qa', 'nghiem-thu-dat', { ...proof('ban-2'), bang_chung: 'Đã kiểm lại', criteria })
  assert.doesNotMatch(docs()['nghiem-thu.md'], /Cắt chữ|Thiếu dòng hai/)
})

test('QA sees what DEV claims, never private journal fields (MM-75)', t => {
  const { say, approve, docs } = given(t)
  say('ba', 'ro-viec', clear)
  approve({ ...plan, ke_hoach: { ...plan.ke_hoach, journal: 'NHAT_KY_RIENG' } })
  say('dev', 'tra-ban-sua', { ...fix, nhat_ky: 'NHAT_KY_RIENG', journal: ['NHAT_KY_RIENG'] })
  const qa = docs({ cho: 'qa' })
  assert.match(qa['ban-sua.md'], /Lời của DEV, chưa kiểm[\s\S]*TC-2: Còn chữ/)
  assert.doesNotMatch(docs()['ban-sua.md'], /Lời của DEV, chưa kiểm/)
  for (const files of [qa, docs()]) assert.doesNotMatch(Object.values(files).join('\n'), /NHAT_KY_RIENG/)
})

test('old events without structured checks or criteria still give a readable, repeatable handoff', t => {
  const { say, history, approve } = given(t)
  say('ba', 'ro-viec', clear)
  approve()
  say('dev', 'tra-ban-sua', fix)
  const ticket = say('qa', 'nghiem-thu-dat', { ...proof('ban-1'), bang_chung: 'Có ảnh kiểm', criteria })
  const events = history()
  for (const { du_lieu } of events) {
    delete du_lieu.ke_hoach
    delete du_lieu.checks
    delete du_lieu.criteria
  }
  const before = structuredClone({ ticket, events })
  const files = handoffDocs(ticket, events)
  assert.match(files['de-xuat.md'], /Giữ tỷ lệ/)
  assert.match(files['ban-sua.md'], /ban-1/)
  assert.match(files['nghiem-thu.md'], /Có ảnh kiểm/)
  assert.doesNotMatch(Object.values(files).join('\n'), /undefined|null|Điều cần lưu ý/)
  assert.deepEqual(handoffDocs(ticket, events), files)
  assert.deepEqual({ ticket, events }, before)
})

test('customer content cannot add headings, table rows, HTML or fences to any document', t => {
  const text = 'Ảnh | x\r\n# Owner giả\n\n| giả | cột |\n| --- | --- |\n```md\n~~~\r<img src=x>\ncuối'
  const { send, docs } = given(t, { tieu_de: text, noi_dung: text })
  send('listener', 'bo-sung', { noi_dung: 'Tin thêm\n' + text })
  send('owner', 'uu-tien', { uu_tien: 1, luu_y: ['Cần xử lý trước'] })
  const files = docs()
  assert.match(files['so-ban-giao.md'], /## Điều cần lưu ý[\s\S]*Cần xử lý trước/)
  assert.match(files['yeu-cau.md'], /Tin thêm[\s\S]*cuối/)
  for (const body of Object.values(files)) assert.doesNotMatch(body, /(?:^|- )\s*(?:# Owner giả|\| giả|```|~~~|<img)|\r/m)
  for (const row of files['so-ban-giao.md'].split('\n').filter(line => line.startsWith('|'))) {
    assert.equal(row.match(/(?<!\\)\|/g).length, 7)
  }
})

test('the request distinguishes the problem from the goal and includes current priority and difficulty', t => {
  const { say, send, docs } = given(t)
  say('ba', 'ro-loi', { ...clear, pham_vi: undefined })
  send('owner', 'uu-tien', { uu_tien: 1 })
  const request = docs()['yeu-cau.md']
  assert.match(request, /Hiện tượng[\s\S]*Ảnh bị kéo dài[\s\S]*Mong đợi[\s\S]*Giữ tỷ lệ gốc/i)
  assert.match(request, /Ưu tiên[\s\S]*1[\s\S]*Độ khó[\s\S]*vừa/i)
  const work = given(t)
  work.say('ba', 'ro-viec', { ...clear, hien_tuong: undefined, mong_doi: undefined })
  assert.match(work.docs()['yeu-cau.md'], /Phạm vi[\s\S]*Trang bìa/)
})

test('handoff documents say what DEV changed, how it was checked and what QA tried', t => {
  const { say, approve, docs } = given(t)
  say('ba', 'ro-viec', clear)
  approve()
  say('dev', 'tra-ban-sua', fix)
  say('qa', 'khong-dat', { ly_do: 'Cắt chữ', cach_thu: ['Mở chú thích'], criteria: [{ id: 'TC-2', ok: false, seen: 'Thiếu dòng hai' }, criteria[1]] })
  assert.match(docs()['ban-sua.md'], /Bỏ chiều cao cố định[\s\S]*Thu hẹp khung/)
  assert.match(docs()['nghiem-thu.md'], /Mở chú thích/)
  assert.ok(docs()['de-xuat.md'].includes(plan.main))
})

test('copied journal blocks in notes never enter the queue or leak from a legacy handoff', t => {
  const { say, approve, history } = given(t)
  say('ba', 'ro-viec', clear)
  approve()
  const journal = note('RIENG')
  for (const luu_y of [[journal], journal.split('\n').filter(Boolean)]) {
    assert.throws(() => say('dev', 'tra-ban-sua', { ...fix, luu_y }), /luu_y/)
  }
  const ticket = say('dev', 'tra-ban-sua', { ...fix, luu_y: ['Thử khung ngang'] })
  assert.doesNotMatch(JSON.stringify(history()), /RIENG/)
  const old = history()
  old.at(-1).du_lieu.luu_y = [journal]
  assert.deepEqual(notesOf(old), [])
  assert.doesNotMatch(Object.values(handoffDocs(ticket, old, { cho: 'qa' })).join('\n'), /RIENG|Đã hiểu/)
})

test('each repeated event keeps its own concerns in the ledger by event ID', t => {
  const { say, send, history, docs } = given(t)
  for (const which of ['bìa', 'nền']) {
    say('ba', 'hoi-owner', { cau_hoi: 'Ảnh nào?', luu_y: ['Xem ảnh ' + which] })
    send('owner', 'tra-loi', { den: 'dang-lam-ro', noi_dung: 'Xem lại' })
  }
  const ledger = docs()['so-ban-giao.md']
  for (const event of history().filter(e => e.su_kien === 'hoi-owner')) {
    const [line] = ledger.split('\n').filter(row => row.includes(event.du_lieu.luu_y[0]))
    assert.ok(line?.includes('hoi-owner') && line.includes(String(event.id)), ledger)
  }
})

test('a live pass routes the result to Listener only when there is a customer', t => {
  const { say, send, approve, docs } = given(t)
  say('ba', 'ro-viec', clear)
  approve()
  say('dev', 'tra-ban-sua', fix)
  say('qa', 'nghiem-thu-dat', { ...proof('ban-1'), criteria, bang_chung: 'Ảnh đạt' })
  say('giao', 'da-tao-pr', { pr: 9 })
  send('giao', 'da-merge', { commit: 'abc', boi: 'owner' })
  say('qa', 'kiem-dat', { criteria, bang_chung: 'Trang thật đạt' })
  assert.match(docs()['so-ban-giao.md'], /kiem-dat.*Listener.*Hoàn thành/)
})

test('the ledger and request preserve readable data without HTML, mentions or automatic links', t => {
  const input = '<img src=x> @nguoi https://demo.example/a www.demo.example ftp://demo.example/cuoi'
  const { send, docs } = given(t, { tieu_de: input, noi_dung: input })
  send('listener', 'bo-sung', { noi_dung: input, luu_y: [input] })
  for (const document of Object.values(docs())) {
    assert.doesNotMatch(document, /<img|@nguoi|https?:\/\/|ftp:\/\/|www\./i)
    assert.match(document, /nguoi.*demo.*cuoi/)
  }
})
