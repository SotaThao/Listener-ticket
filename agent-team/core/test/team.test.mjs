// A real SQLite file and real processes. No network and no Agent.
import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { test } from 'node:test'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { telegramBot } from '../../bots/channels/telegram-bot.mjs'
import { assign, report } from '../../bots/coordinator.mjs'
import { FULL, MERGE, next, permission, ROLES, STATES } from '../flow.mjs'
import { kpi } from '../kpi.mjs'
import { openTeam } from '../team.mjs'

const CORE = join(dirname(fileURLToPath(import.meta.url)), '..')
const CLEAR = { tom_tat: 'Giữ tỷ lệ ảnh', hien_tuong: 'Ảnh méo', mong_doi: 'Ảnh đúng tỷ lệ', pham_vi: 'Ảnh bìa', tieu_chi: ['Ảnh giữ đúng tỷ lệ'], uu_tien: 2, do_kho: 'vua' }
const checks = ['TC-1: Ảnh đúng tỷ lệ']
const criteria = [{ id: 'TC-1', ok: true, seen: 'Đúng tỷ lệ' }]
const PLAN = { main: 'a'.repeat(40), ke_hoach: { checks }, nguyen_nhan: 'Sai số', cach_sua: 'Đổi số', tep: ['src/a.tsx'] }
const refused = code => error => error.code === code || assert.fail(`${error.code}: ${error.message}`)

function given(t) {
  const dir = mkdtempSync(join(tmpdir(), 'team-test-')), file = join(dir, 'team.sqlite')
  const team = openTeam(file), { event, events } = team
  t.after(() => { team.close(); rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }) })
  // Only a machine that has reported can get a ticket. Those of these tests do so when they are first named.
  const known = (name, may) => { if (name === 'giao-may' && may && !team.machines().some(machine => machine.ten === may)) team.beat(may) }
  team.event = (by, id, name, data, ...more) => { known(name, data?.may); return event(by, id, name, data, ...more) }
  team.events = list => { for (const [, , name, data] of list) known(name, data?.may); return events(list) }
  let so = 100
  const f = {
    team, file,
    add: (more = {}) => team.create('listener', { du_an: 'demo', so: ++so, tieu_de: 'Ảnh méo', noi_dung: 'Ảnh bị méo', nguon: `telegram:nhom:${so}`, ...more }),
    /** The bot takes its next ticket and says one thing about it. */
    does(bot, event, data, options) {
      const claim = team.claim(bot, bot + '-1', options)
      assert.ok(claim, `${bot} không có việc`)
      return team.event(bot, claim.id, event, data, claim.key)
    },
    toApproval(plan = PLAN, more) {
      const { id } = f.add(more)
      f.does('ba', 'ro-viec', CLEAR)
      f.does('dev', 'de-xuat', plan)
      return id
    },
    toWork(plan, may = 'máy A') {
      const id = f.toApproval(plan)
      team.event('owner', id, 'duyet')
      f.does('dieu-phoi', 'giao-may', { may, model: 'm1' })
      return id
    },
    toMerge(plan) {
      const id = f.toWork(plan)
      f.does('dev', 'tra-ban-sua', { checks, thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], ban_sua: 'cay-1' }, { may: 'máy A' })
      f.does('qa', 'nghiem-thu-dat', { criteria, ban_sua: 'cay-1', anh: 'cay-1-check.png', sha256: 'b'.repeat(64), bang_chung: 'ảnh' })
      f.does('giao', 'da-tao-pr', { pr: 7 })
      return id
    },
    messages(bot) {
      const kinds = []
      for (let m; (m = team.takeMessage(bot, 'gửi')); kinds.push(m.loai)) team.messageSent('gửi', m.id, 'biên nhận')
      return kinds
    },
  }
  return f
}

test('one ticket goes through the five bots, from the message to the answer', t => {
  const { team, add, does, messages } = given(t)
  const { id } = add()
  does('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
  assert.equal(team.claim('ba', 'ba-1'), null)
  assert.deepEqual(messages('listener'), ['hoi'])
  team.event('listener', id, 'khach-tra-loi', { noi_dung: 'Ảnh bìa' })
  does('ba', 'ro-loi', CLEAR)
  does('qa', 'tai-hien-duoc', { cach_tai_hien: 'Mở trang bìa' })
  does('dev', 'de-xuat', PLAN)
  assert.equal(team.claim('dieu-phoi', 'dp-1'), null, 'chưa duyệt thì không giao máy')
  team.event('owner', id, 'duyet')
  does('dieu-phoi', 'giao-may', { may: 'máy A', model: 'm1' })
  does('dev', 'tra-ban-sua', { checks, thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], ban_sua: 'cay-1' }, { may: 'máy A' })
  does('qa', 'nghiem-thu-dat', { criteria, ban_sua: 'cay-1', anh: 'cay-1-check.png', sha256: 'b'.repeat(64), bang_chung: 'ảnh trước và sau' })
  does('giao', 'da-tao-pr', { pr: 7 })
  team.event('giao', id, 'da-merge', { commit: 'abc', boi: 'owner' })
  assert.equal(does('qa', 'kiem-dat', { bang_chung: 'trang thật', criteria }).trang_thai, 'hoan-thanh')
  assert.deepEqual(messages('listener'), ['ket-qua'])
  assert.deepEqual(messages('dieu-phoi'), ['can-duyet', 'cho-merge', 'xong'])
  const history = team.history(id)
  assert.equal(history.length, 13)
  for (let i = 1; i < history.length; i++) assert.equal(history[i].tu, history[i - 1].den)
})

test('a bot that stands still holds up nobody else', t => {
  const { team, add, does, toApproval } = given(t)
  const waiting = toApproval()
  team.setStopped('owner', 'ba', true)
  add(); add() // Listener goes on taking messages
  assert.equal(team.claim('ba', 'ba-1'), null)
  assert.equal(team.queues().ba.cho, 2)
  team.event('owner', waiting, 'duyet')
  does('dieu-phoi', 'giao-may', { may: 'máy A', model: 'm1' })
  team.setStopped('owner', 'ba', false)
  assert.ok(team.claim('ba', 'ba-1'))
})

test('BA works on another ticket while a customer is asked', t => {
  const { team, add, does } = given(t)
  const first = add(), second = add()
  does('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
  assert.equal(team.claim('ba', 'ba-1').id, second.id)
  assert.equal(team.get(first.id).trang_thai, 'cho-khach')
})

test('each role may only do its own part', t => {
  const { team, add, toApproval, toMerge } = given(t)
  assert.throws(() => team.create('ba', {}), refused('role'))
  assert.throws(() => add({ nguon: 'owner' }), refused('role'))
  const id = toApproval()
  for (const by of Object.keys(ROLES).filter(by => by !== 'owner')) {
    // The bot of Orca could say these for the Owner, but nobody has given it that.
    for (const event of ['duyet', 'uu-tien', 'uy-quyen', 'dung']) assert.throws(() => team.event(by, id, event, { uu_tien: 1, ly_do: 'x' }), refused(by === 'bot-orca' ? 'not_authorized' : 'role'))
    assert.throws(() => team.setStopped(by, 'ba', true), refused('role'))
  }
  team.event('owner', id, 'dung', { ly_do: 'nhường chỗ' })
  // The AI of QA accepts, but only the program may say that a PR exists or was merged.
  const merging = toMerge()
  assert.throws(() => team.event('qa', merging, 'da-merge', { commit: 'abc', boi: 'owner' }), refused('role'))
  assert.throws(() => team.claim('owner', 'x'), refused('role'))
})

test('the full authority is for one ticket, may come before the proposal, and ends when the scope may have changed', t => {
  const { team, add, does, toApproval, messages } = given(t), bot = (id, event, data) => team.event('bot-orca', id, event, data)
  const { id } = add(), other = toApproval({ ...PLAN, tep: ['src/khac.tsx'] })
  assert.throws(() => team.event('owner', id, 'uy-quyen'), refused('not_approved'), 'only to merge: there is nothing to merge yet')
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  does('ba', 'ro-viec', CLEAR); does('dev', 'de-xuat', PLAN)
  assert.equal(team.get(id).uy_quyen, FULL)
  assert.throws(() => bot(other, 'duyet'), refused('not_authorized'))
  messages('dieu-phoi')
  assert.equal(bot(id, 'duyet').trang_thai, 'san-sang')
  assert.deepEqual(messages('dieu-phoi'), ['bot-quyet'], 'the Owner hears it at once')
  assert.equal(bot(id, 'giao-may', { may: 'máy A', model: 'm1' }).trang_thai, 'dang-lam')
  // Approved, and then more from the customer: the Owner looks again.
  team.event('listener', id, 'bo-sung', { noi_dung: 'Đổi cả màu nữa' })
  assert.equal(team.get(id).uy_quyen, 0)
  assert.throws(() => bot(id, 'mat-may', { ly_do: 'x' }), refused('not_authorized'))
  team.event('owner', other, 'uy-quyen', { toan_bo: true })
  team.event('listener', other, 'bo-sung', { noi_dung: 'Thêm ảnh' })
  assert.equal(team.get(other).uy_quyen, FULL, 'nothing was approved yet')
  team.setStopped('owner', 'bot-orca', true)
  assert.throws(() => bot(other, 'duyet'), refused('stopped'))
  team.setStopped('owner', 'bot-orca', false)
  team.event('owner', other, 'thu-hoi')
  assert.throws(() => bot(other, 'duyet'), refused('not_authorized'))
})

test('the bot of Orca passes on what the Owner has just said, word for word, and nothing more', t => {
  const { team, toApproval, toWork } = given(t), id = toApproval(), lenh = 'Duyệt ticket 101 giúp tôi'
  assert.throws(() => team.event('bot-orca', id, 'duyet', { lenh: ' ' }), refused('not_authorized'))
  assert.equal(team.event('bot-orca', id, 'duyet', { lenh }).trang_thai, 'san-sang')
  assert.equal(team.history(id).at(-1).du_lieu.lenh, lenh)
  const told = []
  for (let m; (m = team.takeMessage('dieu-phoi', 'x')); told.push(m)) team.messageSent('x', m.id, 'biên nhận')
  assert.match(told.at(-1).noi_dung, /Theo lệnh của bạn: “Duyệt ticket 101 giúp tôi”/)
  assert.throws(() => team.event('bot-orca', id, 'giao-may', { may: 'máy A', model: 'm1' }), refused('not_authorized'), 'one order is one decision')
  // The authority itself, and stopping, only on a direct order, also when the bot has the full authority.
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  for (const event of ['uy-quyen', 'dung']) assert.throws(() => team.event('bot-orca', id, event, { toan_bo: true, ly_do: 'x' }), refused('not_authorized'))
  assert.equal(team.event('bot-orca', id, 'thu-hoi').uy_quyen, 0)
  assert.equal(team.event('bot-orca', id, 'uy-quyen', { toan_bo: true, lenh: 'Cho em toàn quyền ticket này' }).uy_quyen, FULL)
  assert.equal(team.event('bot-orca', id, 'uy-quyen', { lenh: 'Chỉ merge thôi' }).uy_quyen, MERGE)
  assert.equal(team.event('bot-orca', id, 'dung', { ly_do: 'Owner đổi ý', lenh: 'Dừng ticket này' }).trang_thai, 'da-dung')
  // What was never the Owner's to say, no order makes possible.
  const working = toWork({ ...PLAN, tep: ['src/khac.tsx'] })
  for (const event of ['tra-ban-sua', 'nghiem-thu-dat', 'da-tao-pr', 'bat-dau-merge', 'da-merge']) assert.throws(() => team.event('bot-orca', working, event, { lenh: 'cứ làm đi' }))
})

test('with the full authority the bot answers a bot once, sends a proposal back twice, and leaves the limits to the Owner', t => {
  const { team, does, toApproval, toMerge } = given(t), id = toApproval(), bot = (event, data) => team.event('bot-orca', id, event, data)
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  for (let i = 0; i < 2; i++) { bot('tra-lai', { ly_do: 'Thiếu phạm vi' }); does('dev', 'de-xuat', PLAN) }
  assert.throws(() => bot('tra-lai', { ly_do: 'Lần nữa' }), refused('limit'))
  bot('duyet')
  const asks = { cau_hoi: 'Hết hạn mức, vẫn giao?' }, answer = { den: 'san-sang', noi_dung: 'Vẫn giao' }
  does('dieu-phoi', 'hoi-owner', asks)
  bot('tra-loi', answer)
  does('dieu-phoi', 'hoi-owner', asks)
  assert.throws(() => bot('tra-loi', answer), refused('limit'), 'the same bot asks again')
  assert.equal(team.botTurn(id, true), null)
  team.event('owner', id, 'tra-loi', answer)
  team.event('owner', id, 'uy-quyen', { toan_bo: true }) // given anew, it counts anew
  does('dieu-phoi', 'hoi-owner', asks)
  assert.equal(team.botTurn(id, true), 'tra-loi')
  assert.equal(bot('tra-loi', answer).trang_thai, 'san-sang')
  team.event('owner', id, 'dung', { ly_do: 'nhường' })
  // One repair is over: that is the Owner's, whatever the authority.
  const late = toMerge()
  team.event('owner', late, 'uy-quyen', { toan_bo: true })
  assert.equal(team.mayMerge(late), true, 'the merge is part of it')
  team.event('giao', late, 'merge-loi', { commit: 'abc', ly_do: 'Triển khai lỗi' })
  assert.equal(team.get(late).uy_quyen, 0)
  assert.throws(() => team.event('bot-orca', late, 'tra-loi', answer), refused('not_authorized'))
  team.event('owner', late, 'uy-quyen', { toan_bo: true })
  assert.throws(() => team.event('bot-orca', late, 'tra-loi', answer), refused('limit'))
  assert.equal(team.botTurn(late, true), null)
})

test('a machine is changed in one step: refused at the end, the ticket is where it was', t => {
  const { team, toWork, messages } = given(t), id = toWork(), busy = toWork({ ...PLAN, tep: ['src/khac.tsx'] }, 'máy B'), lenh = 'Chuyển máy đi'
  const move = may => team.events([['bot-orca', id, 'mat-may', { ly_do: 'chậm', lenh }], ['bot-orca', id, 'giao-may', { may, model: 'm1', ly_do: 'chậm', lenh }]])
  const version = team.version(id)
  assert.throws(() => team.event('bot-orca', id, 'mat-may', { ly_do: 'chậm', lenh }), refused('machine'))
  assert.throws(() => move('máy B'), refused('machine'))
  assert.equal(team.version(id), version)
  assert.deepEqual(messages('dieu-phoi'), ['can-duyet', 'can-duyet'], 'no lost or spurious notice on rollback')
  assert.deepEqual([team.get(id).trang_thai, team.get(id).may, team.get(id).chuyen], ['dang-lam', 'máy A', 0])
  assert.deepEqual([move('máy C').may, team.get(id).chuyen], ['máy C', 1])
  assert.deepEqual(messages('dieu-phoi'), ['bot-quyet'])
  move('máy D')
  assert.throws(() => move('máy E'), refused('state'), 'two moves are the limit (MM-24)')
  assert.equal(team.get(id).may, 'máy D')
  assert.ok(busy)
})

test('the program merges only with the permission of the Owner for this very ticket', t => {
  const { team, does, toApproval, toMerge } = given(t)
  const early = toApproval({ ...PLAN, tep: ['src/khac.tsx'] })
  assert.throws(() => team.event('owner', early, 'uy-quyen'), refused('not_approved'))
  const id = toMerge()
  const merge = () => team.event('giao', id, 'bat-dau-merge', { head: 'abc' })
  assert.equal(team.mayMerge(id), false)
  assert.throws(merge, refused('not_authorized'))
  team.event('owner', id, 'uy-quyen')
  assert.equal(team.mayMerge(id), true)
  team.event('listener', id, 'bo-sung', { noi_dung: 'Đổi cả màu nữa' }) // the scope may have changed
  assert.equal(team.mayMerge(id), false)
  team.event('owner', id, 'uy-quyen')
  team.setStopped('owner', 'tat-ca', true)
  assert.equal(team.mayMerge(id), false)
  assert.throws(merge, refused('stopped'))
  team.setStopped('owner', 'tat-ca', false)
  assert.equal(merge().trang_thai, 'cho-merge')
  // It is merged now. That is a fact, also when the Owner has just taken the permission back.
  team.event('owner', id, 'thu-hoi')
  assert.equal(team.event('giao', id, 'da-merge', { commit: 'abc', boi: 'chuong-trinh' }).trang_thai, 'da-trien-khai')
  // A new proposal takes the old approval and permission with it.
  team.event('owner', early, 'duyet')
  team.event('owner', early, 'uy-quyen')
  does('dieu-phoi', 'hoi-owner', { cau_hoi: 'Làm khác được không?' })
  team.event('owner', early, 'tra-loi', { den: 'dang-de-xuat' })
  const again = does('dev', 'de-xuat', PLAN)
  assert.deepEqual([again.duyet, again.uy_quyen], [0, 0])
})

test('DEV gets one return to each peer per ticket until the Owner answers', t => {
  const { team, add, does, messages } = given(t)
  const { id } = add(), q = { ly_do: 'Thiếu khung xem', cau_hoi: 'Ảnh trên khung nào?' }
  const bug = () => { does('ba', 'ro-loi', CLEAR); does('qa', 'tai-hien-duoc', { cach_tai_hien: 'Mở trang' }) }
  bug()
  const old = team.claim('dev', 'dev')
  assert.throws(() => team.event('dev', id, 'tra-ba', { ...q, cau_hoi: ' ? ' }, old.key), /cau_hoi/)
  assert.throws(() => team.event('dev', id, 'tra-ba', { ...q, ly_do: '' }, old.key), /ly_do/)
  assert.equal(team.event('dev', id, 'tra-ba', q, old.key).trang_thai, 'dang-lam-ro')
  assert.throws(() => team.event('dev', id, 'tra-ba', q, old.key), refused('stale'))
  bug()
  assert.equal(does('dev', 'tra-qa', q).trang_thai, 'dang-tai-hien')
  does('qa', 'tai-hien-duoc', { cach_tai_hien: 'Mở trên điện thoại' })
  team.event('owner', id, 'uu-tien', { uu_tien: 1 })
  assert.deepEqual(messages('dieu-phoi'), [])
  assert.equal(does('dev', 'tra-ba', q).trang_thai, 'cho-owner')
  const last = team.history(id).at(-1)
  assert.deepEqual([last.su_kien, last.du_lieu.tra, last.du_lieu.cau_hoi], ['hoi-owner', 'tra-ba', q.ly_do + '\n' + q.cau_hoi])
  assert.deepEqual(messages('dieu-phoi'), ['can-quyet'])
  team.event('owner', id, 'tra-loi', { den: 'dang-de-xuat', noi_dung: 'Điện thoại' })
  assert.equal(does('dev', 'tra-ba', q).trang_thai, 'dang-lam-ro')
  bug()
  assert.equal(does('dev', 'tra-qa', q).trang_thai, 'dang-tai-hien')
  does('qa', 'tai-hien-duoc', { cach_tai_hien: 'Mở ở khung 390' })
  assert.equal(does('dev', 'tra-qa', q).trang_thai, 'cho-owner')
  assert.deepEqual([team.get(id).vong_sua, team.get(id).chuyen], [0, 0])
})

test('only a bug can return to QA and an approved scope stays with the Owner', t => {
  const { team, add, does } = given(t), { id } = add()
  const q = { ly_do: 'Chưa rõ trang', cau_hoi: 'Cần mở trang nào?' }
  does('ba', 'ro-viec', CLEAR)
  assert.throws(() => does('dev', 'tra-qa', { ...q, loai: 'bug' }), refused('not_bug'))
  assert.equal(does('dev', 'tra-ba', q).trang_thai, 'dang-lam-ro')
  does('ba', 'ro-viec', CLEAR)
  does('dev', 'de-xuat', PLAN)
  team.event('owner', id, 'duyet')
  does('dieu-phoi', 'giao-may', { may: 'A', model: 'm' })
  assert.throws(() => does('dev', 'tra-ba', q, { may: 'A' }), refused('state'))
  does('dev', 'hoi-owner', q, { may: 'A' })
  team.event('owner', id, 'tra-loi', { den: 'dang-de-xuat', noi_dung: 'Xem lại cách sửa' })
  assert.equal(does('dev', 'tra-ba', q).trang_thai, 'cho-owner')
  assert.deepEqual(team.get(id).tieu_chi, CLEAR.tieu_chi)
})

test('new criteria end the approval and the permission to merge, the same criteria do not (EC-80)', t => {
  for (const [tieu_chi, kept] of [[['Ảnh vuông'], 0], [CLEAR.tieu_chi, 1]]) {
    const { team, does, toApproval } = given(t), id = toApproval()
    team.event('owner', id, 'duyet')
    team.event('owner', id, 'uy-quyen')
    does('dieu-phoi', 'hoi-owner', { cau_hoi: 'Hết quota' })
    team.event('owner', id, 'tra-loi', { den: 'dang-tai-hien', noi_dung: 'Tái hiện lại' })
    does('qa', 'khong-tai-hien', { ly_do: 'Không thấy' })
    does('ba', 'ro-viec', { ...CLEAR, tieu_chi })
    assert.deepEqual([team.get(id).duyet, team.get(id).uy_quyen], [kept, kept])
    does('dev', 'hoi-owner', { cau_hoi: 'Làm tiếp?' })
    const goOn = () => team.event('owner', id, 'tra-loi', { den: 'san-sang' })
    if (kept) assert.equal(goOn().trang_thai, 'san-sang')
    else assert.throws(goOn, refused('not_approved'))
  }
})

test('a customer reply after approval revokes automatic merge even with unchanged criteria', t => {
  const { team, toApproval, does, messages } = given(t), id = toApproval()
  team.event('owner', id, 'duyet')
  team.event('owner', id, 'uy-quyen')
  does('dieu-phoi', 'hoi-owner', { cau_hoi: 'Hỏi thêm?' })
  team.event('owner', id, 'tra-loi', { den: 'dang-lam-ro' })
  does('ba', 'hoi-khach', { cau_hoi: 'Khung nào?' })
  messages('dieu-phoi')
  team.event('listener', id, 'khach-tra-loi', { noi_dung: 'Chỉ máy tính' })
  does('ba', 'ro-viec', CLEAR)
  does('dev', 'hoi-owner', { cau_hoi: 'Dùng đề xuất cũ?' })
  const ready = team.event('owner', id, 'tra-loi', { den: 'san-sang' })
  assert.deepEqual([ready.duyet, ready.uy_quyen], [1, 0])
  const notice = team.takeMessage('dieu-phoi', 'dp')
  assert.deepEqual([notice.loai, notice.noi_dung], ['khach-bo-sung', 'Chỉ máy tính'])
})

test('the Owner must send a ticket without criteria to BA first', t => {
  const { team, add, does } = given(t), { id } = add()
  does('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
  const history = team.history(id)
  for (const den of ['dang-de-xuat', 'dang-tai-hien']) {
    assert.throws(() => team.event('owner', id, 'tra-loi', { den, noi_dung: 'Ảnh bìa' }), /tiêu chí/)
    assert.deepEqual(team.history(id), history)
  }
  assert.equal(team.queues().listener.tin_cho_gui, 1)
  team.event('owner', id, 'tra-loi', { den: 'dang-lam-ro', noi_dung: 'Ảnh bìa' })
  does('ba', 'ro-viec', CLEAR)
  assert.equal(does('dev', 'de-xuat', PLAN).trang_thai, 'cho-duyet')
})

test('a group of messages is decided at once, and an answer is used only once', t => {
  const { team, does, add } = given(t)
  team.setChannel('owner', { ma: 'tg:1', du_an: 'demo' })
  const take = (...list) => team.received('tg', list.map(ma => ({ kenh: 'tg:1', ma, nguoi: '7', noi_dung: 'Tin ' + ma, tra_loi: null, anh: [] })), list.at(-1))
  take('11', '12')
  assert.throws(() => team.sort('tg:1', ['11', {}], 'tao', { nhom: '11', tieu_de: 'A' }))
  assert.equal(team.incoming('tg:1', 'moi').length, 2, 'half a group is no decision')
  team.sort('tg:1', ['11', '12'], 'tao', { nhom: '11', tieu_de: 'A' })
  assert.equal(team.incoming('tg:1', 'tao').length, 2)
  const { id } = add()
  does('ba', 'hoi-khach', { cau_hoi: 'Máy gì?' })
  take('13')
  team.event('listener', id, 'khach-tra-loi', { noi_dung: 'iPhone' }, undefined, undefined, team.incoming('tg:1', 'moi'))
  assert.deepEqual([team.incoming('tg:1', 'moi').length, team.messagesOf(id).map(message => message.ma)], [0, ['13']])
  take('14')
  assert.throws(() => team.event('listener', id, 'khach-tra-loi', { noi_dung: 'x' }, undefined, undefined, team.incoming('tg:1', 'moi')), refused('state'))
  assert.equal(team.incoming('tg:1', 'moi').length, 1, 'refused: the message still waits')
})

test('one repair for each ticket, shared by the acceptance and CI', t => {
  const { team, does, toMerge } = given(t)
  const id = toMerge()
  assert.equal(team.event('giao', id, 'ci-loi', { ly_do: 'build đỏ' }).trang_thai, 'dang-lam')
  does('dev', 'tra-ban-sua', { checks, thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], ban_sua: 'cay-2' }, { may: 'máy A' })
  assert.equal(does('qa', 'khong-dat', { cach_thu: ['Xem ảnh'], criteria: [{ id: 'TC-1', ok: false, seen: 'méo' }], ly_do: 'vẫn méo' }).trang_thai, 'cho-owner')
  team.event('owner', id, 'tra-loi', { den: 'san-sang' }) // the Owner grants another try
  does('dieu-phoi', 'giao-may', { may: 'máy A', model: 'm1' })
  does('dev', 'tra-ban-sua', { checks, thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], ban_sua: 'cay-3' }, { may: 'máy A' })
  does('qa', 'nghiem-thu-dat', { criteria, ban_sua: 'cay-3', anh: 'cay-3-check.png', sha256: 'b'.repeat(64), bang_chung: 'ảnh' })
  const claim = team.claim('giao', 'giao-1')
  assert.throws(() => team.event('giao', id, 'da-tao-pr', { pr: 8 }, claim.key), refused('second_pr'))
  assert.equal(team.event('giao', id, 'da-tao-pr', { pr: 7 }, claim.key).trang_thai, 'cho-merge')
})

for (const from of ['qa', 'giao', 'ci']) test('a repair from ' + from + ' waits when the machine has taken other work', t => {
  const { team, does, toWork, toApproval } = given(t), may = 'máy A'
  const fix = { checks, thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], ban_sua: 'cay-1' }
  const reject = { cach_thu: ['Xem ảnh'], criteria: [{ id: 'TC-1', ok: false, seen: 'méo' }], ly_do: 'vẫn méo' }
  team.beat(may)
  const first = toWork()
  does('dev', 'tra-ban-sua', fix, { may })
  if (from !== 'qa') does('qa', 'nghiem-thu-dat', { criteria, ban_sua: 'cay-1', anh: 'cay-1-check.png', sha256: 'b'.repeat(64), bang_chung: 'ảnh' })
  if (from === 'ci') does('giao', 'da-tao-pr', { pr: 7 })
  const other = toWork({ ...PLAN, tep: ['src/b.tsx'] }), active = team.claim('dev', 'dev-A', { may })
  const same = toApproval()
  team.event('owner', same, 'duyet')
  const back = from === 'ci' ? team.event('giao', first, 'ci-loi', { ly_do: 'build' }) : does(from, 'khong-dat', reject)
  assert.deepEqual(team.list('dang-lam').map(t => t.id), [other])
  assert.equal(team.claim('dev', 'dev-A2', { may }), null)
  assert.ok(team.holds(active))
  assert.equal(team.machines()[0].dang_lam, team.get(other).so)
  assert.equal(back.trang_thai, 'san-sang')
  const claim = team.claim('dieu-phoi', 'dp')
  assert.equal(claim.id, first, 'the repair still holds its files')
  assert.throws(() => team.event('dieu-phoi', first, 'giao-may', { may, model: 'm1' }, claim.key), refused('machine'))
  const free = from === 'ci' ? may : 'máy B'
  if (free === may) team.event('dev', other, 'tra-ban-sua', fix, active.key)
  const assigned = team.event('dieu-phoi', first, 'giao-may', { may: free, model: 'm1' }, claim.key)
  assert.deepEqual([assigned.vong_sua, assigned.chuyen, assigned.pr], [1, free === may ? 0 : 1, from === 'ci' ? 7 : null], 'another machine is a move')
  assert.equal(does('dev', 'tra-ban-sua', { ...fix, ban_sua: 'cay-2' }, { may: free }).id, first)
  if (free === may) team.event('owner', other, 'dung', { ly_do: 'Hủy' })
  assert.equal(does('qa', 'khong-dat', reject).trang_thai, 'cho-owner')
})

test('a lost machine: at most two moves, and the old machine is not listened to', t => {
  const { team, does, toWork } = given(t)
  const id = toWork()
  const old = team.claim('dev', 'dev-A', { may: 'máy A' })
  for (const may of ['máy B', 'máy C']) {
    team.event('dieu-phoi', id, 'mat-may', { ly_do: 'mất kết nối' })
    does('dieu-phoi', 'giao-may', { may, model: 'm1', ly_do: 'máy trước mất kết nối' })
  }
  assert.throws(() => team.event('dev', id, 'tra-ban-sua', { checks, ban_sua: 'cũ' }, old.key), refused('stale'))
  assert.equal(team.claim('dev', 'dev-A', { may: 'máy A' }), null)
  assert.equal(team.claim('dev', 'dev-C', { may: 'máy C' }).id, id)
  assert.equal(team.event('dieu-phoi', id, 'mat-may', { ly_do: 'mất kết nối' }).trang_thai, 'cho-owner')
})

test('a bot that starts again goes on with its ticket, its old process is refused', t => {
  const { team, add } = given(t)
  const { id } = add(); add()
  const before = team.claim('ba', 'ba-1'), after = team.claim('ba', 'ba-1')
  assert.deepEqual([before.id, after.id, after.ticket.luot], [id, id, 2])
  assert.throws(() => team.event('ba', id, 'ro-viec', CLEAR, before.key), refused('stale'))
  assert.throws(() => team.event('ba', id, 'ro-viec', CLEAR), refused('stale'))
  assert.throws(() => team.check('ba', before), refused('stale'))
  assert.equal(team.event('ba', id, 'ro-viec', CLEAR, after.key).trang_thai, 'dang-de-xuat')
  assert.throws(() => team.event('ba', id, 'ro-viec', CLEAR, after.key), refused('stale'))
})

test('a deferred project yields to a different project without losing a current claim', t => {
  const { team, add } = given(t), first = add(), second = add({ du_an: 'other' })
  const take = (...skip) => team.claim('ba', 'worker', { skipProjects: new Set(skip) })
  const claimed = take('demo')
  assert.equal(claimed.id, second.id)
  const resumed = take('other')
  assert.equal(resumed.id, second.id)
  assert.equal(team.holds(claimed), false)
  team.release(resumed)
  assert.equal(take('demo', 'other'), null)
  assert.equal(take().id, first.id)
})

test('the Owner stops a ticket: the work on it is refused, and it can come back', t => {
  const { team, toWork } = given(t)
  const id = toWork(), claim = team.claim('dev', 'dev-A', { may: 'máy A' })
  team.event('owner', id, 'dung', { ly_do: 'không cần nữa' })
  assert.throws(() => team.event('dev', id, 'tra-ban-sua', { checks, ban_sua: 'x' }, claim.key), refused('stale'))
  assert.throws(() => team.event('listener', id, 'bo-sung', { noi_dung: 'x' }), refused('state'))
  assert.equal(team.event('owner', id, 'tra-loi', { den: 'san-sang' }).trang_thai, 'san-sang')
})

test('a page that is behind cannot approve a proposal it does not show', t => {
  const { team, does, toApproval } = given(t)
  const id = toApproval(), seen = team.history(id).at(-1).id
  team.event('owner', id, 'tra-lai', { ly_do: 'nhỏ hơn' }, undefined, seen)
  does('dev', 'de-xuat', { ...PLAN, tep: ['src/khac.tsx'] })
  assert.throws(() => team.event('owner', id, 'duyet', {}, undefined, seen), refused('behind'))
  assert.equal(team.event('owner', id, 'duyet', {}, undefined, team.history(id).at(-1).id).trang_thai, 'san-sang')
})

test('two tickets with a common file do not run together, the next free one goes first', t => {
  const { team, does, toWork, toApproval } = given(t)
  const first = toWork({ ...PLAN, tep: ['src/a.tsx'] })
  const same = toApproval({ ...PLAN, tep: ['.\\SRC\\A.tsx', 'src/b.tsx'] }), other = toApproval({ ...PLAN, tep: ['src/c.tsx'] })
  team.event('owner', same, 'duyet')
  team.event('owner', other, 'duyet')
  assert.throws(() => does('dieu-phoi', 'giao-may', { may: 'máy A', model: 'm1' }), refused('machine')) // one ticket for each machine
  assert.equal(does('dieu-phoi', 'giao-may', { may: 'máy B', model: 'm1' }).id, other)
  assert.equal(team.claim('dieu-phoi', 'dp-1'), null)
  team.event('owner', first, 'dung', { ly_do: 'x' })
  assert.equal(team.claim('dieu-phoi', 'dp-1').id, same)
})

test('two coordinators with a common file: the second one is refused and can go on with another ticket', t => {
  const { team, toApproval } = given(t)
  const ids = ['src/a.tsx', 'src/a.tsx', 'src/c.tsx'].map(path => toApproval({ ...PLAN, tep: [path] }))
  for (const id of ids) team.event('owner', id, 'duyet')
  const one = team.claim('dieu-phoi', 'dp-1'), two = team.claim('dieu-phoi', 'dp-2')
  assert.deepEqual([one.id, two.id], ids.slice(0, 2))
  team.event('dieu-phoi', one.id, 'giao-may', { may: 'máy A', model: 'm1' }, one.key)
  assert.throws(() => team.event('dieu-phoi', two.id, 'giao-may', { may: 'máy B', model: 'm1' }, two.key), refused('files'))
  team.release(two)
  assert.throws(() => team.release(two), refused('stale'))
  assert.equal(team.claim('dieu-phoi', 'dp-2').id, ids[2])
})

test('the priority of the Owner decides, then who came first', t => {
  const { team, add, does } = given(t)
  const ids = [add().id, add().id, add().id]
  team.event('owner', ids[2], 'uu-tien', { uu_tien: 1 })
  assert.deepEqual(team.list('dang-lam-ro').map(ticket => ticket.id), [ids[2], ids[0], ids[1]])
  assert.equal(does('ba', 'ro-viec', { ...CLEAR, uu_tien: 3 }).uu_tien, 1, 'BA không đổi được mức Owner đã đặt')
})

test('the same message makes one ticket', t => {
  const { team, add } = given(t)
  const first = add({ nguon: 'email:abc' }), again = add({ nguon: 'email:abc' })
  assert.deepEqual([again.id, again.da_co, team.list().length], [first.id, true, 1])
  assert.throws(() => add({ so: first.so }), refused('exists'))
})

test('what the customer adds has to be read before the ticket goes on', t => {
  const { team, add } = given(t)
  const { id } = add(), claim = team.claim('ba', 'ba-1')
  team.event('listener', id, 'bo-sung', { noi_dung: 'Chỉ trên điện thoại' })
  assert.throws(() => team.event('ba', id, 'ro-viec', CLEAR, claim.key), refused('changed'))
  assert.equal(team.read(claim).lich_su.at(-1).du_lieu.noi_dung, 'Chỉ trên điện thoại')
  assert.equal(team.event('ba', id, 'ro-viec', CLEAR, claim.key).trang_thai, 'dang-de-xuat')
})

test('a restart never sends a customer the same message twice, and never loses one for the Owner', t => {
  const { team, add, does } = given(t)
  add()
  does('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
  const sending = team.takeMessage('listener', 'gửi')
  assert.equal(team.takeMessage('listener', 'gửi'), null)
  assert.throws(() => team.messageSent('gửi', sending.id, 'muộn'), refused('stale'))
  const notice = team.takeMessage('dieu-phoi', 'báo')
  assert.equal(notice.loai, 'khong-ro-da-gui')
  assert.equal(team.takeMessage('dieu-phoi', 'báo').id, notice.id)
  assert.throws(() => team.settleMessage('listener', sending.id, false), refused('role'))
  team.settleMessage('owner', sending.id, false)
  const again = team.takeMessage('listener', 'gửi')
  assert.deepEqual({ ...again, id: 0 }, { ...sending, id: 0 })
  // The second try gets lost too. A page still open on the first one must not decide about it.
  assert.equal(team.takeMessage('listener', 'gửi'), null)
  assert.throws(() => team.settleMessage('owner', sending.id, false), refused('state'))
  assert.deepEqual(team.unclear().map(m => m.id), [again.id])
  team.settleMessage('owner', again.id, true)
  assert.equal(team.takeMessage('listener', 'gửi'), null)
})

test('a request to forward a question is dropped after a stop, even if the report was cut off while sending it', t => {
  const { team, add, does } = given(t), { id } = add()
  does('ba', 'hoi-khach', { cau_hoi: 'Khung nào?' })
  team.messageNotSent('l', team.takeMessage('listener', 'l').id, true)
  assert.equal(team.takeMessage('dieu-phoi', 'báo').loai, 'chuyen-khach')
  team.event('owner', id, 'dung', { ly_do: 'Thôi' })
  assert.equal(team.takeMessage('dieu-phoi', 'báo'), null)
})

test('the same notice is said once for each time a ticket enters a state', t => {
  const { team, add } = given(t), { id } = add()
  const told = () => { const m = team.takeMessage('dieu-phoi', 'báo'); if (m) team.messageSent('báo', m.id, 'x'); return m?.loai }
  for (let i = 0; i < 3; i++) team.notice(id, 'cho-may', 'Chưa có máy.')
  assert.deepEqual([told(), told()], ['cho-may', undefined])
  team.notice(id, 'cho-may', 'Chưa có máy.')
  assert.equal(told(), undefined, 'the bots look again every minute')
  team.event('owner', id, 'dung', { ly_do: 'Đợi' })
  team.event('owner', id, 'tra-loi', { den: 'dang-lam-ro' })
  team.notice(id, 'cho-may', 'Chưa có máy.')
  assert.equal(told(), 'cho-may')
})

test('an issue the Owner entered by its number takes over the messages it was made of', t => {
  const { team } = given(t), record = { du_an: 'demo', so: 17, tieu_de: 'Ảnh', noi_dung: 'Ảnh méo', nguon: 'tg:1/1' }
  team.setChannel('owner', { ma: 'tg:1', du_an: 'demo' })
  for (const [so, end] of [[17, false], [18, true]]) {
    const ma = String(so), nguon = 'tg:1/' + ma, { id } = team.create('owner', { ...record, so })
    if (end) team.event('owner', id, 'dung', { ly_do: 'Thôi' })
    team.received('tg', [{ kenh: 'tg:1', ma, nguoi: '7', noi_dung: 'Ảnh méo' }], ma)
    team.sort('tg:1', ma, 'tao', { nhom: ma, tieu_de: 'Ảnh' })
    assert.equal(team.create('listener', { ...record, so, nguon }, [ma]).id, id)
    assert.deepEqual([team.incoming('tg:1', 'tao').length, team.messagesOf(id).length, team.get(id).nguon], [0, 1, nguon])
    assert.equal(team.history(id).at(-1).su_kien, end ? 'dung' : 'bo-sung')
    assert.equal(team.ticketAt('tg:1', ma).id, id)
  }
  assert.throws(() => team.create('listener', { ...record, nguon: 'tg:1/99' }, ['99']), refused('exists'))
})

test('stop everything: no work, no PR, nothing to customers, but the Owner hears it', t => {
  const { team, add, does, toWork } = given(t)
  toWork()
  does('dev', 'tra-ban-sua', { checks, thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], ban_sua: 'cay-1' }, { may: 'máy A' })
  does('qa', 'nghiem-thu-dat', { criteria, ban_sua: 'cay-1', anh: 'cay-1-check.png', sha256: 'b'.repeat(64), bang_chung: 'ảnh' })
  const claim = team.claim('giao', 'giao-1')
  add()
  does('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
  team.setStopped('owner', 'tat-ca', true)
  assert.throws(() => team.check('giao', claim), refused('stopped'))
  for (const bot of ['ba', 'qa', 'giao', 'dieu-phoi']) assert.equal(team.claim(bot, 'mới'), null)
  assert.equal(team.takeMessage('listener', 'gửi'), null)
  assert.equal(team.takeMessage('dieu-phoi', 'báo').loai, 'can-duyet')
  assert.ok(add().id, 'vẫn nhận tin')
})

test('work that comes from the Owner has no customer to ask or to answer', t => {
  const { team, does, messages } = given(t)
  const { id } = team.create('owner', { du_an: 'demo', so: 1, tieu_de: 'Thêm trang', noi_dung: 'Trang mới' })
  assert.throws(() => does('ba', 'hoi-khach', { cau_hoi: 'x' }), refused('no_customer'))
  assert.equal(does('ba', 'hoi-owner', { cau_hoi: 'Trang nào?' }).trang_thai, 'cho-owner')
  assert.throws(() => team.event('owner', id, 'tra-loi', { den: 'san-sang' }), refused('not_approved'))
  assert.throws(() => team.event('owner', id, 'tra-loi', { den: 'hoan-thanh' }), refused('data'))
  assert.equal(team.event('owner', id, 'tra-loi', { den: 'dang-lam-ro', noi_dung: 'Trang chủ' }).trang_thai, 'dang-lam-ro')
  assert.deepEqual(messages('listener'), [])
})

test('files outside the repository and empty answers are refused', () => {
  const ticket = { trang_thai: 'dang-de-xuat' }
  for (const tep of [[], ['/etc/passwd'], ['C:\\a'], ['../a'], ['src/*'], ['src/'], [''], 'src/a']) assert.throws(() => next(ticket, 'dev', 'de-xuat', { ...PLAN, tep }), refused('data'))
  assert.throws(() => next(ticket, 'dev', 'de-xuat', { ...PLAN, nguyen_nhan: ' ' }), refused('data'))
  assert.throws(() => next(ticket, 'dev', 'constructor', {}), refused('state'))
  assert.throws(() => next(ticket, 'dev', 'de-xuat', null), refused('data'))
})

test('a refused event leaves nothing behind, and the history cannot be rewritten', t => {
  const { team, file, add } = given(t)
  const { id } = add(), before = [team.get(id), team.history(id)]
  assert.throws(() => team.event('owner', id, 'duyet'), refused('state'))
  assert.deepEqual([team.get(id), team.history(id)], before)
  const db = new DatabaseSync(file)
  try {
    assert.throws(() => db.exec("UPDATE su_kien SET vai = 'owner'"), /chi ghi them/)
    assert.throws(() => db.exec('DELETE FROM su_kien'), /chi ghi them/)
  } finally { db.close() }
})

function legacy(file, version) {
  const db = new DatabaseSync(file)
  try {
    db.exec('ALTER TABLE tin DROP COLUMN hoi; ALTER TABLE tin DROP COLUMN nguon;')
    if (version === 1) db.exec('ALTER TABLE tin_den DROP COLUMN luu_y;')
    db.exec('PRAGMA user_version = ' + version)
  } finally { db.close() }
}

test('a v1 queue retains pending messages and ticket history when opened with notes support', t => {
  const dir = mkdtempSync(join(tmpdir(), 'team-v1-')), file = join(dir, 'team.sqlite')
  t.after(() => rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }))
  const before = openTeam(file)
  before.setChannel('owner', { ma: 'tg:1', du_an: 'demo' })
  before.received('tg', [{ kenh: 'tg:1', ma: '8', nguoi: '2', noi_dung: 'Tin cũ' }], '8')
  before.sort('tg:1', '8', 'tao', { nhom: '8', tieu_de: 'Tin cũ' })
  const { id } = before.create('owner', { du_an: 'demo', so: 2, tieu_de: 'Ảnh', noi_dung: 'Ảnh nhỏ' })
  const history = before.history(id)
  before.close()
  legacy(file, 1)
  const migrated = openTeam(file)
  assert.deepEqual(migrated.history(id), history)
  assert.equal(migrated.incoming('tg:1', 'tao')[0].tieu_de, 'Tin cũ')
  migrated.sort('tg:1', '8', 'tao', { nhom: '8', tieu_de: 'Tin cũ', luu_y: ['Khung hẹp'] })
  migrated.close()
  const reopened = openTeam(file)
  try { assert.deepEqual(reopened.incoming('tg:1', 'tao')[0].luu_y, ['Khung hẹp']) } finally { reopened.close() }
})

test('many processes at once: no ticket is given twice', async t => {
  const { team, file, add } = given(t)
  for (let i = 0; i < 30; i++) add()
  const script = `import { openTeam } from ${JSON.stringify(pathToFileURL(join(CORE, 'team.mjs')).href)}
    const team = openTeam(process.argv[1]), done = []
    for (let c; (c = team.claim('ba', process.argv[2])); done.push(c.id)) team.event('ba', c.id, 'ro-viec', ${JSON.stringify(CLEAR)}, c.key)
    team.close(); console.log(JSON.stringify(done))`
  const runs = await Promise.all([1, 2, 3, 4, 5].map(n => new Promise((resolve, reject) =>
    execFile(process.execPath, ['--no-warnings', '--input-type=module', '-e', script, file, 'ba-' + n], (error, out) => error ? reject(error) : resolve(JSON.parse(out))))))
  assert.equal(runs.flat().length, 30)
  assert.equal(new Set(runs.flat()).size, 30)
  assert.equal(team.list('dang-de-xuat').length, 30)
})

test('every state can be reached and can be left', () => {
  const ticket = { tieu_chi: CLEAR.tieu_chi, nguon: 'telegram:1', duyet: 1, uy_quyen: 1, vong_sua: 0, chuyen: 0, pr: null }
  const data = { checks, criteria, thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], anh: 'x-check.png', sha256: 'b'.repeat(64), duyet: 1, main: 'x', cau_hoi: 'x', ly_do: 'x', noi_dung: 'x', cach_tai_hien: 'x', bang_chung: 'x', ban_sua: 'x', may: 'x', model: 'x', pr: 1, commit: 'x', head: 'x', boi: 'owner', den: 'san-sang', ...CLEAR, ...PLAN }
  const events = ['hoi-khach', 'hoi-owner', 'ro-loi', 'ro-viec', 'khach-tra-loi', 'tai-hien-duoc', 'khong-tai-hien', 'de-xuat', 'duyet', 'tra-lai', 'giao-may', 'bat-dau', 'tra-ban-sua', 'mat-may',
    'nghiem-thu-dat', 'khong-dat', 'da-tao-pr', 'ci-loi', 'bat-dau-merge', 'da-merge', 'merge-loi', 'kiem-dat', 'kiem-khong-dat', 'tra-loi', 'dung']
  const reached = new Set(['dang-lam-ro']), left = new Set()
  for (const state of reached) for (const by of Object.keys(ROLES)) for (const event of events) {
    try { const { trang_thai } = next({ ...ticket, trang_thai: state }, by, event, data).change; if (trang_thai) { reached.add(trang_thai); left.add(state) } } catch (error) { if (!error.code) throw error }
  }
  assert.deepEqual([...reached].sort(), Object.keys(STATES).sort())
  assert.deepEqual(Object.keys(STATES).filter(state => !left.has(state)), ['hoan-thanh'])
})

const status = (...args) => new Promise(done => execFile(process.execPath, ['--no-warnings', join(CORE, 'status.mjs'), ...args], (error, out, err) => done({ code: error?.code ?? 0, out, err })))

test('status shows the queues and one ticket', async t => {
  const { file, add } = given(t)
  const { id } = add()
  assert.match((await status(file)).out, /BA: 1 chờ, 0 đang làm/)
  assert.match((await status(file, String(id))).out, /Listener: tao {2}mới → dang-lam-ro/)
  assert.deepEqual([(await status(file, '99')).code, (await status(join(file, 'x'))).code], [1, 1])
})

for (const version of [1, 2, 3]) test('status leaves a closed v' + version + ' queue and its directory unchanged', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'status-')), file = join(dir, 'hàng chờ #1.sqlite')
  t.after(() => rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }))
  const team = openTeam(file)
  const { id } = team.create('owner', { du_an: 'demo', so: 1, tieu_de: 'Ảnh', noi_dung: 'Ảnh nhỏ' })
  team.close()
  if (version < 3) legacy(file, version)
  const before = readFileSync(file)
  assert.match((await status(file)).out, /BA: 1 chờ/)
  assert.match((await status(file, String(id))).out, /Owner: tao/)
  assert.equal((await status(join(dir, 'khac.sqlite'))).code, 1)
  assert.deepEqual(readdirSync(dir), ['hàng chờ #1.sqlite'])
  assert.ok(before.equals(readFileSync(file)), 'status must not upgrade the queue')
})

test('a merge that went wrong: the Owner decides, and the next fix gets a PR of its own', t => {
  const { team, toMerge } = given(t), id = toMerge()
  assert.equal(team.event('giao', id, 'merge-loi', { commit: 'abc', ly_do: 'Chưa lên trang thật' }).trang_thai, 'cho-owner')
  const back = team.event('owner', id, 'tra-loi', { den: 'san-sang' })
  assert.deepEqual([back.pr, back.commit_merge, back.uy_quyen], [null, null, 0])
})

for (const event of ['merge-loi', 'da-merge']) test('assignment after ' + event + ' cannot resume a pre-merge main', async t => {
  const { team, toMerge, does, file } = given(t), id = toMerge(), home = dirname(file)
  const ctx = { team, home, models: join(home, 'models.json'), quota: { codex: join(home, 'quota.json') } }
  team.event('giao', id, event, { commit: 'abc', ly_do: 'Chưa lên trang', boi: 'owner' })
  if (event === 'da-merge') does('qa', 'kiem-khong-dat', { ly_do: 'Trang chưa mở', chua_ket_luan: true })
  team.event('owner', id, 'tra-loi', { den: 'san-sang' })
  team.beat('A')
  await assign(ctx, team.claim('dieu-phoi', 'dp'))
  const history = team.history(id)
  assert.equal(history.at(-1).du_lieu.main, undefined)
  const duyet = history.findLast(e => e.su_kien === event).id
  does('dev', 'bat-dau', { main: 'mới', duyet }, { may: 'A' })
  team.event('dieu-phoi', id, 'mat-may', { ly_do: 'Đứt kết nối' })
  await assign(ctx, team.claim('dieu-phoi', 'dp'))
  assert.equal(team.history(id).at(-1).du_lieu.main, 'mới')
})

test('a new proposal after a failed live check can use a new PR', t => {
  const { team, toMerge, does } = given(t), id = toMerge()
  team.event('owner', id, 'uy-quyen')
  team.event('giao', id, 'da-merge', { commit: 'abc', boi: 'chuong-trinh' })
  does('qa', 'kiem-khong-dat', { ly_do: 'Chưa đúng', criteria: [{ id: 'TC-1', ok: false, seen: 'méo' }] })
  team.event('owner', id, 'tra-loi', { den: 'dang-de-xuat', noi_dung: 'Đề xuất lại' })
  does('dev', 'de-xuat', { ...PLAN, main: 'b'.repeat(40) })
  const ready = team.event('owner', id, 'duyet')
  assert.deepEqual([ready.pr, ready.commit_merge, ready.uy_quyen], [null, null, 0])
  does('dieu-phoi', 'giao-may', { may: 'máy A', model: 'm1' })
  does('dev', 'tra-ban-sua', { checks, thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], ban_sua: 'cay-2' }, { may: 'máy A' })
  does('qa', 'nghiem-thu-dat', { criteria, ban_sua: 'cay-2', anh: 'cay-2-check.png', sha256: 'b'.repeat(64), bang_chung: 'ảnh' })
  assert.equal(does('giao', 'da-tao-pr', { pr: 8 }).pr, 8)
})

const channel = (team, ma, more) => team.setChannel('owner', { ma, du_an: 'demo', ...more })
const message = (kenh, ma, more) => ({ kenh, ma, nguoi: '7', noi_dung: 'Ảnh méo', ...more })

test('opening a v2 queue preserves the current question and drops superseded ones with identical text', t => {
  const { team, add, does, file } = given(t)
  channel(team, 'tg:1')
  const { id } = add({ nguon: 'tg:1/1' })
  does('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
  team.event('owner', id, 'tra-loi', { den: 'dang-lam-ro', noi_dung: 'Ảnh thứ nhất' })
  does('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
  legacy(file, 2)
  const old = new DatabaseSync(file)
  try { old.exec("UPDATE tin SET trang_thai = 'cho'") } finally { old.close() }
  const reopened = openTeam(file)
  try {
    const next = reopened.takeMessage('listener', 'l')
    assert.deepEqual([next.id, next.ticket.nguon, next.noi_dung], [2, 'tg:1/1', 'Ảnh nào?'])
    reopened.messageSent('l', next.id, 'tg:1/99')
    assert.equal(reopened.takeMessage('listener', 'l'), null)
    assert.equal(reopened.ticketAt('tg:1', '99').id, id)
  } finally { reopened.close() }
})

for (const version of [1, 2]) test('v' + version + ' migration cancels only obsolete requests to forward a question', t => {
  const { team, add, does, file } = given(t)
  channel(team, 'tg:1', { chi_doc: true })
  for (const ma of ['1', '2']) {
    const { id } = add({ nguon: 'tg:1/' + ma })
    does('ba', 'hoi-khach', { cau_hoi: 'Ảnh ' + ma + '?' })
    team.messageNotSent('l', team.takeMessage('listener', 'l').id, true)
    if (ma === '1') team.event('owner', id, 'dung', { ly_do: 'Khách rút yêu cầu' })
  }
  legacy(file, version)
  // The old queue did not cancel a forwarded question when the ticket stopped.
  const old = new DatabaseSync(file)
  try { old.exec("UPDATE tin SET trang_thai = 'cho'") } finally { old.close() }
  const reopened = openTeam(file)
  try {
    const current = reopened.takeMessage('dieu-phoi', 'dp')
    assert.deepEqual([current.noi_dung, current.ticket.nguon], ['Ảnh 2?', 'tg:1/2'])
    reopened.messageSent('dp', current.id, 'x')
    assert.equal(reopened.takeMessage('dieu-phoi', 'dp'), null)
  } finally { reopened.close() }
})

test('a channel stays with the project of its open tickets and pending messages', t => {
  const { team, add, does } = given(t)
  const move = () => channel(team, 'tg:1', { du_an: 'khac' })
  channel(team, 'tg:1')
  const { id } = add({ nguon: 'tg:1/1' })
  assert.throws(move, refused('busy'))
  channel(team, 'tg:1', { chi_doc: true })
  assert.equal(team.channels()[0].chi_doc, true, 'settings of the same project may change')
  does('ba', 'hoi-khach', { cau_hoi: 'Máy nào?' })
  const sent = team.takeMessage('listener', 'l')
  team.messageSent('l', sent.id, 'tg:1/2')
  team.event('owner', id, 'dung', { ly_do: 'Ngừng' })
  team.received('tg', [message('tg:1', '3')], '3')
  team.sort('tg:1', '3', 'hoi-owner')
  assert.throws(move, refused('busy'))
  team.sort('tg:1', '3', 'bo-qua')
  move()
  assert.equal(team.ticketAt('tg:1', '2'), null, 'a receipt of the previous project cannot route a reply')
  assert.throws(() => add({ nguon: 'tg:1/4' }), refused('project'))
  team.received('tg', [message('tg:1', '5')], '5')
  assert.throws(() => team.sort('tg:1', '5', 'xong', { ticket: id }), refused('project'))
  team.event('owner', id, 'tra-loi', { den: 'dang-lam-ro', noi_dung: 'Hỏi lại' })
  assert.throws(() => team.event('listener', id, 'bo-sung', { noi_dung: 'Khác' }, undefined, undefined, team.incoming('tg:1', 'moi')), refused('project'))
  assert.equal(team.incoming('tg:1', 'moi').length, 1)
})

test('pending questions expire on an answer or a stop even if BA asks the same thing again', t => {
  const { team, add, does, file } = given(t)
  channel(team, 'tg:1')
  const { id } = add({ nguon: 'tg:1/1' })
  const ask = () => does('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
  ask()
  team.event('owner', id, 'tra-loi', { den: 'dang-lam-ro', noi_dung: 'Ảnh đầu' })
  assert.equal(team.queues().listener.tin_cho_gui, 0)
  ask()
  const other = openTeam(file)
  try {
    const next = other.takeMessage('listener', 'l')
    assert.equal(next.noi_dung, 'Ảnh nào?')
    other.messageSent('l', next.id, 'tg:1/90')
    assert.equal(other.takeMessage('listener', 'l'), null)
  } finally { other.close() }
  team.event('listener', id, 'khach-tra-loi', { noi_dung: 'Ảnh sau' })
  ask()
  team.event('owner', id, 'dung', { ly_do: 'Ngừng' })
  assert.equal(team.takeMessage('listener', 'l'), null)
  assert.equal(team.queues().listener.tin_cho_gui, 0)
})

test('a late refusal or a missing receipt cannot put a superseded question back on the queue', t => {
  const { team, add, does } = given(t)
  channel(team, 'tg:1')
  const { id } = add({ nguon: 'tg:1/1' })
  for (const lost of [false, true]) {
    does('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
    const out = team.takeMessage('listener', 'l')
    if (lost) assert.equal(team.takeMessage('listener', 'l'), null)
    team.event('owner', id, 'tra-loi', { den: 'dang-lam-ro', noi_dung: 'Ảnh đầu' })
    if (lost) team.settleMessage('owner', out.id, false)
    else team.messageNotSent('l', out.id)
    assert.equal(team.takeMessage('listener', 'l'), null)
  }
})

test('an Owner decision cancels a pending request to forward a question on a read-only channel', t => {
  const { team, add, does } = given(t)
  channel(team, 'tg:1', { chi_doc: true })
  const { id } = add({ nguon: 'tg:1/1' })
  does('ba', 'hoi-khach', { cau_hoi: 'Máy nào?' })
  team.messageNotSent('l', team.takeMessage('listener', 'l').id, true)
  team.event('owner', id, 'tra-loi', { den: 'dang-lam-ro', noi_dung: 'Máy bảng' })
  assert.equal(team.takeMessage('dieu-phoi', 'dp'), null)
})

test('a customer reply also cancels a pending request to forward the question', t => {
  const { team, add, does } = given(t)
  channel(team, 'tg:1', { chi_doc: true })
  channel(team, 'tg:2')
  const { id } = add({ nguon: 'tg:1/1' })
  team.received('tg', [message('tg:2', '8')], '8')
  team.sort('tg:2', '8', 'xong', { ticket: id })
  does('ba', 'hoi-khach', { cau_hoi: 'Máy nào?' })
  team.messageNotSent('l', team.takeMessage('listener', 'l').id, true)
  team.messageSent('l', team.takeMessage('listener', 'l').id, 'tg:2/9')
  team.event('listener', id, 'khach-tra-loi', { noi_dung: 'Máy bảng' })
  assert.equal(team.takeMessage('dieu-phoi', 'dp'), null)
})

test('a result forwarded by the Owner names the original message and includes the reply', async t => {
  const { team, toMerge, does, messages } = given(t), id = toMerge()
  channel(team, 'tg:2', { chi_doc: true })
  team.received('tg', [message('tg:2', '82')], '82')
  team.sort('tg:2', '82', 'xong', { ticket: id })
  team.event('giao', id, 'da-merge', { commit: 'abc', boi: 'owner' })
  does('qa', 'kiem-dat', { bang_chung: 'trang thật', criteria })
  messages('dieu-phoi')
  team.messageSent('l', team.takeMessage('listener', 'l').id, 'đã tới')
  const forward = team.takeMessage('listener', 'l')
  team.messageNotSent('l', forward.id, true)
  const sent = []
  await report({ team }, 'dp', async text => { sent.push(text); return 'đã tới' })
  assert.match(sent[0], /tg:2\/82/)
  assert.match(forward.noi_dung, /đã được xử lý xong/)
  assert.ok(sent[0].endsWith(forward.noi_dung))
})

test('a lost receipt keeps a channel assigned until the Owner settles the message', t => {
  const { team, add, does } = given(t)
  channel(team, 'tg:1')
  const { id } = add({ nguon: 'tg:1/1' })
  does('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
  const out = team.takeMessage('listener', 'l')
  team.event('owner', id, 'dung', { ly_do: 'Khách đã rút' })
  const move = () => channel(team, 'tg:1', { du_an: 'khac' })
  assert.throws(move, refused('busy'))
  assert.equal(team.takeMessage('listener', 'l'), null)
  assert.throws(move, refused('busy'))
  team.settleMessage('owner', out.id, true, '90')
  move()
  assert.equal(team.ticketAt('tg:1', '90'), null)
})

test('the Owner supplies a lost receipt only on its original channel and cannot steal another ticket’s reply', t => {
  const { team, add, does } = given(t)
  channel(team, 'tg:1')
  channel(team, 'tg:2')
  const first = add({ nguon: 'tg:1/1' }), second = add({ nguon: 'tg:1/2' })
  does('ba', 'hoi-khach', { cau_hoi: 'Máy nào?' })
  const sent = team.takeMessage('listener', 'l')
  team.messageSent('l', sent.id, 'tg:1/90')
  does('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
  const lost = team.takeMessage('listener', 'l')
  assert.equal(team.takeMessage('listener', 'l'), null)
  assert.throws(() => team.settleMessage('ba', lost.id, true, '91'), refused('role'))
  for (const value of [undefined, null, 0, 1, 'false', {}]) {
    assert.throws(() => team.settleMessage('owner', lost.id, value), refused('data'))
    assert.equal(team.unclear()[0].id, lost.id)
  }
  for (const ma of [' ', 'tg:2/91', '90']) assert.throws(() => team.settleMessage('owner', lost.id, true, ma), refused('data'))
  team.settleMessage('owner', lost.id, true, '91')
  assert.equal(team.ticketAt('tg:1', '90').id, first.id)
  assert.equal(team.ticketAt('tg:1', '91').id, second.id)
  assert.equal(team.ticketAt('tg:2', '91'), null)
  assert.throws(() => team.settleMessage('owner', lost.id, true, '92'), refused('state'))
})

test('only assigned channels and people who may ask are kept, each message once, with the place to go on from', t => {
  const { team } = given(t)
  assert.throws(() => team.setChannel('listener', { ma: 'tg:1', du_an: 'demo' }), refused('role'))
  assert.throws(() => channel(team, 'khong-co-id'), refused('data'))
  channel(team, 'tg:1'); channel(team, 'tg:2', { nguoi_gui: ['7'] }); channel(team, 'tg:3', { bat: false })
  const sent = [message('tg:1', '1'), message('tg:2', '1'), message('tg:2', '2', { nguoi: '8' }), message('tg:3', '1'), message('tg:4', '1'), message('khac:1', '1')]
  assert.equal(team.received('tg', sent, '10'), 2)
  assert.equal(team.received('tg', sent, '11'), 0)
  assert.equal(team.cursor('tg'), '11')
  assert.deepEqual(team.channels().map(({ ma, tin_cho }) => [ma, tin_cho]), [['tg:1', 1], ['tg:2', 1], ['tg:3', 0]])
  assert.throws(() => channel(team, 'tg:1', { du_an: 'khac' }), refused('busy'))
})

test('a connection that fails is reported once until it has worked again', t => {
  const { team } = given(t)
  const told = () => { const m = team.takeMessage('dieu-phoi', 'dp'); if (m) team.messageSent('dp', m.id, 'x'); return m?.noi_dung }
  team.connectionFailed('tg', '401'); team.connectionFailed('tg', '401')
  assert.deepEqual([told(), told()], ['tg: 401', undefined])
  team.received('tg', [], '1')
  team.connectionFailed('tg', '500')
  assert.equal(told(), 'tg: 500')
})

test('a channel that is off keeps its messages back and nobody else waits for it', t => {
  const { team, add } = given(t)
  channel(team, 'tg:1', { bat: false }); channel(team, 'tg:2')
  for (const nguon of ['tg:1/5', 'tg:2/5']) {
    const { id } = add({ nguon })
    const ba = team.claim('ba', 'ba-' + id)
    team.event('ba', id, 'hoi-khach', { cau_hoi: nguon }, ba.key)
  }
  const first = team.takeMessage('listener', 'l')
  assert.equal(first.noi_dung, 'tg:2/5')
  team.messageNotSent('l', first.id)
  assert.equal(team.takeMessage('listener', 'l').id, first.id, 'it was not sent, so it may be sent again')
  team.messageSent('l', first.id, 'tg:2/77')
  assert.equal(team.ticketAt('tg:2', '77').nguon, 'tg:2/5', 'an answer to our question finds its ticket')
  assert.equal(team.takeMessage('listener', 'l'), null)
  channel(team, 'tg:1', { bat: true })
  const second = team.takeMessage('listener', 'l')
  team.messageNotSent('l', second.id, true)
  const own = []
  for (let m; (m = team.takeMessage('dieu-phoi', 'dp')); team.messageSent('dp', m.id, 'x')) own.push([m.loai, m.noi_dung])
  assert.deepEqual(own.at(-1), ['chuyen-khach', 'tg:1/5'])
})

test('a message answers a question unless it still waits to be sent, by us or by the Owner', t => {
  const { team, add } = given(t)
  channel(team, 'tg:1'); channel(team, 'tg:2')
  const ask = nguon => { const { id } = add({ nguon }); team.event('ba', id, 'hoi-khach', { cau_hoi: nguon }, team.claim('ba', 'ba-' + id).key); return id }
  const id = ask('tg:1/5')
  assert.equal(team.answers(id), false, 'still to be sent')
  channel(team, 'tg:1', { bat: false })
  assert.equal(team.answers(id), true, 'it may never be sent')
  channel(team, 'tg:1')
  team.messageNotSent('l', team.takeMessage('listener', 'l').id, true)
  assert.equal(team.answers(id), false, 'the Owner has it to send')
  for (let m; (m = team.takeMessage('dieu-phoi', 'dp'));) team.messageSent('dp', m.id, 'x')
  assert.equal(team.answers(id), true)
  const other = ask('tg:2/5')
  team.messageSent('l', team.takeMessage('listener', 'l').id, 'tg:2/77')
  assert.equal(team.answers(other), true)
})

test('a machine is lost after 60 silent seconds, and gets work again when it has stayed for ten minutes', t => {
  const { team } = given(t), at = now => { const { noi, on_dinh } = team.machines(now)[0]; return [noi, on_dinh] }
  const start = 1e12
  team.beat('A', start)
  assert.deepEqual([at(start + 60000), at(start + 60001)], [[true, true], [false, false]])
  for (let now = start + 100000; now <= start + 700000; now += 50000) team.beat('A', now)
  assert.deepEqual([at(start + 690000), at(start + 700000)], [[true, false], [true, true]])
  team.restMachine('owner', 'A', true)
  assert.equal(team.machines(start)[0].nghi, true)
  assert.throws(() => team.restMachine('ba', 'A', true), refused('role'))
})

const rejectFix = (does, may) => {
  does('dev', 'tra-ban-sua', { checks, thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], ban_sua: 'cay-1' }, { may })
  return does('qa', 'khong-dat', { cach_thu: ['Xem ảnh'], criteria: [{ id: 'TC-1', ok: false, seen: 'méo' }], ly_do: 'vẫn méo' })
}

test('a repair does not go back to a machine that is gone or has only just come back, and neither takes a ticket', t => {
  t.mock.timers.enable({ apis: ['Date'], now: 1.8e12 })
  for (const back of [false, true]) {
    const { team, does, toWork } = given(t), id = toWork(), { may } = team.get(id)
    does('dev', 'tra-ban-sua', { checks, thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], ban_sua: 'cay-1' }, { may })
    t.mock.timers.tick(100000)
    if (back) team.beat(may)
    team.beat('máy rảnh')
    assert.deepEqual(team.machines().filter(machine => machine.ten === may).map(({ noi, on_dinh }) => [noi, on_dinh]), [[back, false]])
    assert.equal(does('qa', 'khong-dat', { cach_thu: ['Xem ảnh'], criteria: [{ id: 'TC-1', ok: false, seen: 'méo' }], ly_do: 'vẫn méo' }).trang_thai, 'san-sang')
    assert.deepEqual([team.history(id).some(event => event.su_kien === 'mat-may'), team.get(id).chuyen], [false, 0], 'nothing was lost')
    const claim = team.claim('dieu-phoi', 'dp')
    assert.throws(() => team.event('dieu-phoi', id, 'giao-may', { may, model: 'm1' }, claim.key), refused('machine'))
    assert.equal(team.places(id)[0].ten, 'máy rảnh')
    assert.equal(team.event('dieu-phoi', id, 'giao-may', { may: 'máy rảnh', model: 'm1' }, claim.key).trang_thai, 'dang-lam')
  }
})

test('legacy queues drop every grant once, including merge on a stopped ticket', t => {
  for (const old of ['absent', 'vao']) {
    const { team, file, toMerge, toApproval } = given(t), id = toMerge(), second = toApproval()
    team.event('owner', id, 'uy-quyen')
    team.event('owner', second, 'dung', { ly_do: 'Dừng' })
    const db = new DatabaseSync(file)
    db.exec('UPDATE ticket SET uy_quyen = 2 WHERE trang_thai = \'da-dung\'; DROP TABLE bot_viec')
    if (old === 'vao') db.exec('CREATE TABLE bot_viec(ticket INTEGER, vao INTEGER, luc INTEGER, PRIMARY KEY(ticket, vao)) STRICT')
    db.close()
    const upgraded = openTeam(file)
    try {
      assert.equal(upgraded.mayMerge(id), false)
      assert.equal(upgraded.event('owner', second, 'tra-loi', { den: 'dang-de-xuat' }).uy_quyen, 0)
      upgraded.event('owner', id, 'uy-quyen')
    } finally { upgraded.close() }
    const reopened = openTeam(file)
    try { assert.equal(reopened.mayMerge(id), true) } finally { reopened.close() }
  }
})

for (const change of ['bo-sung', 'khach-tra-loi', 'ro-viec', 'same']) test('approval survives reproposal for scope checks: ' + change, t => {
  const { team, does, toApproval, messages } = given(t), id = toApproval()
  const grant = () => team.event('owner', id, 'uy-quyen', { toan_bo: true })
  if (change === 'bo-sung') { team.event('owner', id, 'duyet'); grant() }
  else { grant(); team.event('bot-orca', id, 'duyet') }
  team.event('bot-orca', id, 'giao-may', { may: 'A', model: 'm' })
  does('dev', 'hoi-owner', { cau_hoi: 'Đề xuất lại?' }, { may: 'A' })
  team.event('bot-orca', id, 'tra-loi', { den: 'dang-de-xuat', noi_dung: 'Đồng ý' })
  assert.equal(does('dev', 'de-xuat', { ...PLAN, main: 'b'.repeat(40) }).uy_quyen, FULL)
  messages('dieu-phoi')
  if (change === 'bo-sung') team.event('listener', id, change, { noi_dung: 'Đổi kích thước' })
  else {
    team.event('bot-orca', id, 'tra-lai', { ly_do: 'Thiếu kích thước' })
    does('dev', 'tra-ba', { ly_do: 'Thiếu kích cỡ khung', cau_hoi: 'Khung ảnh phải rộng bao nhiêu?' })
    if (change === 'khach-tra-loi') {
      does('ba', 'hoi-khach', { cau_hoi: 'Khung nào?' })
      team.event('listener', id, change, { noi_dung: 'Khung 320' })
      assert.equal(team.get(id).uy_quyen, 0)
    }
    does('ba', 'ro-viec', change === 'ro-viec' ? { ...CLEAR, tieu_chi: ['Khung 320'] } : CLEAR)
    does('dev', 'de-xuat', PLAN)
  }
  assert.equal(messages('dieu-phoi').includes('khach-bo-sung'), ['bo-sung', 'khach-tra-loi'].includes(change))
  if (change === 'same') assert.equal(team.botTurn(id, true), 'duyet')
  else {
    assert.equal(team.get(id).uy_quyen, 0)
    assert.throws(() => team.event('bot-orca', id, 'duyet'), refused('not_authorized'))
    grant()
    assert.equal(team.event('listener', id, 'bo-sung', { noi_dung: 'Tin trước lần duyệt mới' }).uy_quyen, FULL)
  }
})

test('a bot answer or a second approval never restores the repair or the two moves', t => {
  const { team, toApproval, does } = given(t), id = toApproval()
  team.beat('C') // the repair can go back there after the last move
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  const bot = (event, data) => team.event('bot-orca', id, event, data)
  bot('duyet')
  bot('giao-may', { may: 'A', model: 'm' })
  for (const may of ['B', 'C']) team.events([['bot-orca', id, 'mat-may', { ly_do: 'chậm' }], ['bot-orca', id, 'giao-may', { may, model: 'm', ly_do: 'chậm' }]])
  assert.equal(rejectFix(does, 'C').vong_sua, 1)
  does('dev', 'hoi-owner', { cau_hoi: 'Giữ cách cũ?' }, { may: 'C' })
  const ready = bot('tra-loi', { den: 'san-sang', noi_dung: 'Giữ' })
  assert.deepEqual([ready.vong_sua, ready.chuyen], [1, 2])
  does('dieu-phoi', 'hoi-owner', { cau_hoi: 'Đề xuất lại?' })
  bot('tra-loi', { den: 'dang-de-xuat', noi_dung: 'Có' })
  does('dev', 'de-xuat', PLAN)
  const again = bot('duyet')
  assert.deepEqual([again.vong_sua, again.chuyen], [1, 2])
  bot('giao-may', { may: 'C', model: 'm' })
  assert.equal(rejectFix(does, 'C').trang_thai, 'cho-owner')
  assert.throws(() => bot('tra-loi', { den: 'san-sang' }), refused('limit'))
  const owner = bot('tra-loi', { den: 'san-sang', lenh: 'Cho làm tiếp' })
  assert.deepEqual([owner.vong_sua, owner.chuyen], [0, 0])
})

test('a bot resuming a repair cannot take the files away from a ticket already using them', t => {
  const { team, toWork, does } = given(t), id = toWork()
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  rejectFix(does, 'máy A')
  does('dev', 'hoi-owner', { cau_hoi: 'Làm tiếp?' }, { may: 'máy A' })
  const other = toWork(PLAN, 'máy B')
  team.event('bot-orca', id, 'tra-loi', { den: 'san-sang', noi_dung: 'Có' })
  assert.equal(team.botTurn(id, true), null)
  team.event('dieu-phoi', other, 'mat-may', { ly_do: 'Mất kết nối' })
  assert.equal(does('dieu-phoi', 'giao-may', { may: 'C', model: 'm', ly_do: 'Máy mới' }).id, other)
  team.event('owner', other, 'dung', { ly_do: 'Xong' })
  assert.equal(team.botTurn(id, true), 'giao-may')
})

test('foreign PR content ends the authority and only the Owner can answer', t => {
  const { team, toMerge } = given(t), id = toMerge()
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  team.event('giao', id, 'hoi-owner', { la: 'b'.repeat(40), cau_hoi: 'PR đã đổi nội dung.' })
  assert.equal(team.get(id).uy_quyen, 0)
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  assert.equal(team.botTurn(id, true), null)
  assert.throws(() => team.event('bot-orca', id, 'tra-loi', { den: 'san-sang' }), refused('limit'))
  assert.equal(team.event('owner', id, 'tra-loi', { den: 'dang-de-xuat' }).trang_thai, 'dang-de-xuat')
})

for (const event of ['merge-loi', 'da-merge']) test(event + ' ends the old grant immediately and keeps a later one', t => {
  const { team, toMerge, does } = given(t), id = toMerge()
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  const after = team.event('giao', id, event, { commit: 'abc', ly_do: 'Lỗi triển khai', boi: 'chuong-trinh' })
  assert.equal(after.uy_quyen, 0)
  if (event === 'da-merge') does('qa', 'kiem-khong-dat', { ly_do: 'Sai', chua_ket_luan: true })
  team.event('owner', id, 'tra-loi', { den: 'dang-de-xuat' })
  does('dev', 'de-xuat', PLAN)
  assert.equal(team.botTurn(id, true), null)
  assert.throws(() => team.event('bot-orca', id, 'duyet'), refused('not_authorized'))
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  const ready = team.event('bot-orca', id, 'duyet')
  assert.deepEqual([ready.uy_quyen, ready.pr, ready.commit_merge], [FULL, null, null])
})

test('stopping a ticket revokes both kinds of authority even after reopening', t => {
  const { team, toApproval } = given(t)
  for (const toan_bo of [true, false]) {
    const id = toApproval()
    team.event('owner', id, 'duyet')
    team.event('owner', id, 'uy-quyen', { toan_bo })
    assert.equal(team.event('owner', id, 'dung', { ly_do: 'Dừng' }).uy_quyen, 0)
    assert.equal(team.event('owner', id, 'tra-loi', { den: 'san-sang' }).uy_quyen, 0)
    assert.equal(team.botTurn(id, true), null)
  }
})

test('a substantive answer from Bot Orca lets DEV ask BA a new question', t => {
  const { team, add, does } = given(t), { id } = add()
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  const q = { ly_do: 'Thiếu khung xem', cau_hoi: 'Ảnh trên khung nào?' }
  does('ba', 'ro-viec', CLEAR)
  does('dev', 'tra-ba', q)
  does('ba', 'ro-viec', CLEAR)
  assert.equal(does('dev', 'tra-ba', q).trang_thai, 'cho-owner')
  assert.throws(() => team.event('bot-orca', id, 'tra-loi', { den: 'dang-de-xuat' }), refused('data'))
  team.event('bot-orca', id, 'tra-loi', { den: 'dang-de-xuat', noi_dung: 'Khung điện thoại' })
  assert.equal(does('dev', 'tra-ba', { ...q, cau_hoi: 'Tỷ lệ nào?' }).trang_thai, 'dang-lam-ro')
})

/** Machines that have been there for long. */
const steady = (team, ...names) => { for (const name of names) team.beat(name, Date.now()) }

test('every way to another machine is a move, the same machine is none, and after the last one the ticket stays or goes to the Owner', async t => {
  const { team, file, toApproval, does, messages } = given(t), id = toApproval(), ctx = { home: dirname(file), team, models: 'none', quota: {} }
  const bot = (event, data) => team.event('bot-orca', id, event, data), give = may => bot('giao-may', { may, model: 'm@low', ly_do: 'x' })
  const now = () => [team.get(id).trang_thai, team.get(id).may, team.get(id).chuyen]
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  steady(team, 'A', 'B', 'C', 'D')
  bot('duyet')
  give('A')
  does('dev', 'hoi-owner', { cau_hoi: 'Khung nào?' }, { may: 'A' })
  bot('tra-loi', { den: 'san-sang', noi_dung: 'Khung bìa' })
  assert.deepEqual(now(), ['san-sang', 'A', 0])
  give('B')
  assert.deepEqual(now(), ['dang-lam', 'B', 1], 'also when it was ready to be given out')
  team.event('dieu-phoi', id, 'mat-may', { ly_do: 'mất' })
  assert.equal(team.places(id)[0].ten, 'B', 'where its work is comes first')
  give('B')
  assert.equal(team.get(id).chuyen, 1, 'it came back')
  team.events([['bot-orca', id, 'mat-may', { ly_do: 'chậm' }], ['bot-orca', id, 'giao-may', { may: 'C', model: 'm', ly_do: 'chậm' }]])
  // The machine takes other work while QA looks, and QA sends the fix back.
  does('dev', 'tra-ban-sua', { checks, thay_doi: 'x', cac_buoc: ['x'], ban_sua: 'cay-1' }, { may: 'C' })
  const other = toApproval({ ...PLAN, tep: ['src/b.tsx'] })
  team.event('owner', other, 'duyet')
  team.event('dieu-phoi', other, 'giao-may', { may: 'C', model: 'm' }, team.claim('dieu-phoi', 'dp-2').key)
  does('qa', 'khong-dat', { cach_thu: ['x'], criteria: [{ id: 'TC-1', ok: false, seen: 'méo' }], ly_do: 'méo' })
  assert.deepEqual(now(), ['san-sang', 'C', 2])
  for (const who of ['bot', 'program']) {
    const claim = who === 'program' && team.claim('dieu-phoi', 'dp')
    assert.throws(() => claim ? team.event('dieu-phoi', id, 'giao-may', { may: 'D', model: 'm' }, claim.key) : give('D'), refused('limit'))
  }
  assert.deepEqual([team.places(id), team.botTurn(id)], [[], null], 'nothing the bot could do')
  messages('dieu-phoi')
  const go = () => assign(ctx, team.claim('dieu-phoi', 'dp'))
  await assert.rejects(go(), error => error.released === true)
  assert.deepEqual([now()[0], messages('dieu-phoi')], ['san-sang', ['cho-may']], 'a machine that only works on something else comes free')
  team.restMachine('owner', 'C', true)
  await go()
  assert.deepEqual([now()[0], team.history(id).at(-1).du_lieu.het_luot], ['cho-owner', true])
  assert.match(team.history(id).at(-1).du_lieu.cau_hoi, /2 lần và C đang nghỉ/)
  assert.throws(() => bot('tra-loi', { den: 'san-sang', noi_dung: 'Tiếp' }), refused('limit'))
  team.event('owner', id, 'tra-loi', { den: 'san-sang' })
  assert.deepEqual(now(), ['san-sang', 'C', 0])
  give('D')
  assert.deepEqual(now(), ['dang-lam', 'D', 1])
  // The numbers of the Owner say the same as the counter: two before their answer and one after it.
  assert.equal(kpi({ tickets: team.list(), events: team.history(id) }, 0, Date.now() + 1).may.reduce((sum, one) => sum + one.chuyen_di, 0), 3)
})

test('a new approval may start on any machine and gives no move back', t => {
  const { team, toWork, does } = given(t), id = toWork()
  does('dev', 'hoi-owner', { cau_hoi: 'Đề xuất lại?' }, { may: 'máy A' })
  team.event('owner', id, 'tra-loi', { den: 'dang-de-xuat', noi_dung: 'Có' })
  does('dev', 'de-xuat', PLAN)
  assert.equal(team.event('owner', id, 'duyet').may, null)
  assert.equal(does('dieu-phoi', 'giao-may', { may: 'máy B', model: 'm' }).chuyen, 0)
})

test('what a bot held before a restart is looked at again before it goes on', t => {
  const { team, toApproval } = given(t), id = toApproval()
  team.event('owner', id, 'duyet')
  const old = team.claim('dieu-phoi', 'dp')
  let checked = 0
  assert.equal(team.claim('dieu-phoi', 'dp', { leave: () => { checked++; return true } }), null)
  assert.equal(checked, 1)
  assert.deepEqual([team.holds(old), team.get(id).nguoi_giu], [false, null])
  assert.equal(team.claim('dieu-phoi', 'dp', { leave: () => false }).id, id)
})

test('a question reaches the Owner only while it is theirs to answer', t => {
  const { team, add, does, messages } = given(t), start = Date.now()
  t.mock.timers.enable({ apis: ['Date'], now: start })
  const ask = () => { const { id } = add(); team.event('owner', id, 'uy-quyen', { toan_bo: true }); team.event('ba', id, 'hoi-owner', { cau_hoi: 'Khung nào?' }, team.claim('ba', 'ba-' + id).key); return id }
  const answer = (by, id) => {
    team.event(by, id, 'tra-loi', { den: 'dang-lam-ro', noi_dung: 'Bìa' })
    team.event('owner', id, 'dung', { ly_do: 'Để lượt cho ticket sau' })
  }
  answer('owner', ask())
  assert.deepEqual(messages('dieu-phoi'), [], 'answered before it was sent')
  ask()
  assert.deepEqual(messages('dieu-phoi'), ['can-quyet'], 'no bot of Orca has ever been there')
  team.botHere()
  const id = ask()
  assert.deepEqual(messages('dieu-phoi'), [], 'the bot is told in a moment')
  team.botTold(id, team.botAsk(id))
  t.mock.timers.tick(300000)
  assert.deepEqual(messages('dieu-phoi'), [])
  t.mock.timers.tick(300000)
  assert.deepEqual(messages('dieu-phoi'), ['can-quyet'], 'it does not answer')
  const next = ask()
  team.botTold(next, team.botAsk(next))
  answer('bot-orca', next)
  assert.deepEqual(messages('dieu-phoi'), ['bot-quyet'])
  ask()
  t.mock.timers.tick(60000)
  assert.deepEqual(messages('dieu-phoi'), ['can-quyet'], 'nobody told the bot')
})

test('the order the bot passes on reaches the Owner whole, whatever its length', async t => {
  const { team, add, does } = given(t)
  for (const [size, count] of [[40, 1], [2300, 1], [3300, 1], [3900, 1], [4096, 2], [9000, 3]]) {
    const { id } = add(size === 9000 ? { tieu_de: 'X' + '😀'.repeat(200) } : {})
    does('ba', 'hoi-owner', { cau_hoi: 'Khung nào?' })
    while (await report({ team }, 'dp', async () => 'x')) {}
    const lenh = 'Đầu. ' + '😀'.repeat(size / 2) + ' Hết.', sent = []
    const channel = telegramBot('test', { token: '' }, { fetch: async (_, { body }) => {
      sent.push(JSON.parse(body).text)
      return { json: async () => ({ ok: true, result: { message_id: sent.length } }) }
    } })
    team.event('bot-orca', id, 'tra-loi', { den: 'dang-lam-ro', noi_dung: 'Trả lời dài. ' + '😀'.repeat(2500), lenh })
    while (await report({ team }, 'dp', text => channel.send('1', text))) {}
    assert.equal(sent.length, count)
    assert.ok(sent.every(text => text.length <= 4096 && text.isWellFormed()))
    assert.equal(sent.map(text => /“([^]*)”$/.exec(text)[1]).join(''), lenh)
    assert.match(sent[0], /Đã trả lời và cho làm tiếp/)
    team.event('owner', id, 'dung', { ly_do: 'x' })
  }
})

test('the permission read from the history is the one of the queue after every event', t => {
  const { team, toMerge, toApproval, does } = given(t), full = { toan_bo: true }
  const same = id => {
    const follow = permission()
    let read
    for (const event of team.history(id)) read = follow(event).given
    assert.equal(read, team.get(id).uy_quyen, team.history(id).map(event => event.su_kien).join(' '))
  }
  const go = (id, ...steps) => { for (const [by, event, data] of steps) { team.event(by, id, event, data); same(id) } }
  const a = toMerge()
  go(a, ['owner', 'uy-quyen'], ['listener', 'bo-sung', { noi_dung: 'x' }], ['owner', 'uy-quyen', full], ['giao', 'hoi-owner', { cau_hoi: 'x', la: 'b' }], ['owner', 'uy-quyen', full],
    ['owner', 'tra-loi', { den: 'dang-de-xuat' }], ['listener', 'bo-sung', { noi_dung: 'y' }], ['owner', 'uy-quyen', full], ['listener', 'bo-sung', { noi_dung: 'z' }])
  does('dev', 'de-xuat', PLAN); same(a)
  go(a, ['owner', 'duyet'], ['owner', 'dung', { ly_do: 'x' }])
  const b = toApproval()
  go(b, ['owner', 'uy-quyen', full], ['listener', 'bo-sung', { noi_dung: 'x' }], ['bot-orca', 'duyet'], ['owner', 'thu-hoi'], ['owner', 'uy-quyen'])
  does('dieu-phoi', 'hoi-owner', { cau_hoi: 'x' }); same(b)
  go(b, ['owner', 'tra-loi', { den: 'dang-lam-ro' }], ['owner', 'uy-quyen', full])
  does('ba', 'ro-viec', { ...CLEAR, tieu_chi: ['Khác'] }); same(b)
  go(b, ['owner', 'uy-quyen', full], ['listener', 'bo-sung', { noi_dung: 'trước lần duyệt mới' }])
  assert.equal(team.get(b).uy_quyen, FULL)
})
