// The numbers against a history whose answers are counted by hand.
import assert from 'node:assert/strict'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { report } from '../../bots/coordinator.mjs'
import { dayText, lastDue, numbers, summarize, weekText } from '../../bots/summary.mjs'
import { kpi } from '../kpi.mjs'
import { openTeam } from '../team.mjs'

const T0 = Date.parse('2026-12-21T00:00:00Z'), MIN = 60000, DAY = 1440 * MIN
let id = 0
/** `steps`: [minute, bot, event, from, to, data]. */
const history = (ticket, steps) => steps.map(([minute, vai, su_kien, tu, den, du_lieu = {}]) => ({ id: ++id, ticket, luc: new Date(T0 + minute * MIN).toISOString(), vai, su_kien, tu, den, luot: 1, du_lieu }))
const ticket = (id, trang_thai, more = {}) => ({ id, du_an: 'demo', so: id + 100, tieu_de: 'Việc ' + id, trang_thai, do_kho: 'de', nguon: `tg:1/${id}`, uy_quyen: 0, ...more })
/** One ticket that goes all the way. Approved at 30, given at 40, fixed at 100, PR at 110, merged at 200, live at 210. */
const whole = (n, model = 'm@high') => history(n, [
  [0, 'listener', 'tao', null, 'dang-lam-ro', { nguon: `tg:1/${n}` }], [5, 'ba', 'ro-viec', 'dang-lam-ro', 'dang-de-xuat'], [10, 'dev', 'de-xuat', 'dang-de-xuat', 'cho-duyet'],
  [30, 'owner', 'duyet', 'cho-duyet', 'san-sang'], [40, 'dieu-phoi', 'giao-may', 'san-sang', 'dang-lam', { may: 'A', model }], [41, 'dev', 'bat-dau', 'dang-lam', 'dang-lam'],
  [101, 'dev', 'tra-ban-sua', 'dang-lam', 'dang-kiem'], [105, 'qa', 'nghiem-thu-dat', 'dang-kiem', 'dang-giao'], [111, 'giao', 'da-tao-pr', 'dang-giao', 'cho-merge'],
  [200, 'giao', 'da-merge', 'cho-merge', 'da-trien-khai'], [210, 'qa', 'kiem-dat', 'da-trien-khai', 'hoan-thanh']])

test('one finished ticket gives the times, the waiting of the Owner apart, and the tokens', () => {
  const usage = [{ ts: (T0 + 50 * MIN) / 1000, ticket_key: '1', provider: 'codex', model: 'm', tokens_in: 900, tokens_out: 100 }, { ts: (T0 + 50 * MIN) / 1000, ticket_key: '9', provider: 'claude', model: 'x', tokens_in: 5 }]
  const k = kpi({ tickets: [ticket(1, 'hoan-thanh')], events: whole(1), usage }, T0, T0 + DAY)
  assert.deepEqual(k.ticket, { moi: 1, xong: 1, dung: 0, dang_mo: 0 })
  assert.deepEqual(k.toc_do, { xep_hang: { n: 1, phut: 10 }, sua: { n: 1, phut: 60 }, giao: { n: 1, phut: 10 } })
  assert.deepEqual(k.owner, { duyet: { n: 1, phut: 20 }, quyet: { n: 0, phut: null }, merge: { n: 1, phut: 89 } })
  assert.equal(k.token_moi_ticket, 1000)
  assert.deepEqual(k.model.map(m => [m.model, m.giao, m.dat_lan_dau, m.token, m.du]), [['claude:x', 0, { dat: 0, tong: 0, ty_le: null }, 5, false], ['m', 1, { dat: 1, tong: 1, ty_le: 100 }, 1000, false]])
  assert.deepEqual(k.may, [{ may: 'A', giao: 1, ban_sua: 1, mat: 0, chuyen_di: 0, du: false }])
  assert.deepEqual(k.bot[0].theo_kenh, [{ kenh: 'tg:1', ticket: 1 }])
  assert.deepEqual(k.lap_lai, [])
})

test('a question to the Owner in between is no time of the machine, and an authorized merge is no waiting for the Owner', () => {
  const k = kpi({ tickets: [ticket(1, 'hoan-thanh')], events: history(1, [
    [0, 'owner', 'duyet', 'cho-duyet', 'san-sang'], [1, 'owner', 'uy-quyen', 'san-sang', 'san-sang'], [2, 'dieu-phoi', 'hoi-owner', 'san-sang', 'cho-owner'], [62, 'owner', 'tra-loi', 'cho-owner', 'san-sang'],
    [65, 'dieu-phoi', 'giao-may', 'san-sang', 'dang-lam', { may: 'A', model: 'm@high' }], [66, 'dev', 'bat-dau', 'dang-lam', 'dang-lam'],
    [96, 'dev', 'tra-ban-sua', 'dang-lam', 'dang-kiem'], [97, 'qa', 'nghiem-thu-dat', 'dang-kiem', 'dang-giao'], [98, 'giao', 'da-tao-pr', 'dang-giao', 'cho-merge'], [108, 'giao', 'da-merge', 'cho-merge', 'da-trien-khai']]) }, T0, T0 + DAY)
  assert.deepEqual([k.toc_do.xep_hang.phut, k.toc_do.sua.phut, k.owner.quyet.phut, k.owner.merge.n], [5, 30, 60, 0])
})

test('a fix that comes back counts against the model once, also when the repair passes', () => {
  const k = kpi({ tickets: [ticket(1, 'cho-merge', { do_kho: 'kho' })], events: [...whole(1).slice(0, 7), ...history(1, [
    [110, 'qa', 'khong-dat', 'dang-kiem', 'dang-lam'], [130, 'dev', 'tra-ban-sua', 'dang-lam', 'dang-kiem'], [140, 'qa', 'nghiem-thu-dat', 'dang-kiem', 'dang-giao'],
    [150, 'giao', 'da-tao-pr', 'dang-giao', 'cho-merge'], [160, 'giao', 'da-merge', 'cho-merge', 'da-trien-khai']])] }, T0, T0 + DAY)
  assert.deepEqual(k.model[0].dat_lan_dau, { dat: 0, tong: 1, ty_le: 0 })
  assert.deepEqual(k.model[0].theo_do_kho, [{ do_kho: 'kho', dat: 0, tong: 1, ty_le: 0 }])
  assert.equal(k.toc_do.giao.phut, 49, 'from the first fix to the first PR')
  assert.deepEqual(k.toc_do.sua, { n: 2, phut: 40 }, 'the repair is timed from the moment it came back')
})

const giao = (minute, model, may = 'A') => [minute, 'dieu-phoi', 'giao-may', 'san-sang', 'dang-lam', { may, model }]
test('going on with the approved plan is no second approval; a new approval and a try after the merge are', () => {
  const owner = (minute, su_kien, tu, den = 'san-sang') => [minute, 'owner', su_kien, tu, den]
  const start = [owner(0, 'duyet', 'cho-duyet'), giao(2, 'codex:m@high'), [10, 'dev', 'tra-ban-sua', 'dang-lam', 'dang-kiem'], [11, 'qa', 'khong-dat', 'dang-kiem', 'cho-owner'], owner(20, 'tra-loi', 'cho-owner'), giao(25, 'n@high', 'B'),
    [30, 'dev', 'tra-ban-sua', 'dang-lam', 'dang-kiem'], [31, 'qa', 'nghiem-thu-dat', 'dang-kiem', 'dang-giao'], [32, 'giao', 'da-tao-pr', 'dang-giao', 'cho-merge']]
  const of = steps => { const k = kpi({ tickets: [ticket(1, 'cho-owner')], events: history(1, steps) }, T0, T0 + DAY); return [k.model.map(m => [m.model, m.dat_lan_dau.dat, m.dat_lan_dau.tong]), k.toc_do.xep_hang.n] }
  assert.deepEqual(of([...start, [40, 'giao', 'da-merge', 'cho-merge', 'da-trien-khai']]), [[['m', 0, 1], ['n', 0, 0]], 1])
  // A pull request that was merged as accepted is good, whatever the deployment does. One with other content says nothing.
  const again = data => [...start.slice(0, 2), [10, 'dev', 'tra-ban-sua', 'dang-lam', 'dang-kiem'], [40, 'giao', 'merge-loi', 'cho-merge', 'cho-owner', data], owner(50, 'tra-loi', 'cho-owner'), giao(55, 'n@high'), [60, 'dev', 'tra-ban-sua', 'dang-lam', 'dang-kiem'], [61, 'qa', 'khong-dat', 'dang-kiem', 'dang-lam']]
  assert.deepEqual(of(again({ dung_ban: true })), [[['m', 1, 1], ['n', 0, 1]], 2])
  assert.deepEqual(of(again({})), [[['m', 0, 0], ['n', 0, 1]], 2])
  // The wait of a plan that was replaced before anybody got it is not the wait of the new one.
  const replaced = kpi({ tickets: [ticket(1, 'dang-lam')], events: history(1, [owner(0, 'duyet', 'cho-duyet'), [1, 'dieu-phoi', 'hoi-owner', 'san-sang', 'cho-owner'], owner(5, 'tra-loi', 'cho-owner', 'dang-de-xuat'), [30, 'dev', 'de-xuat', 'dang-de-xuat', 'cho-duyet'], owner(40, 'duyet', 'cho-duyet'), giao(42, 'm@high')]) }, T0, T0 + DAY)
  assert.deepEqual(replaced.toc_do.xep_hang, { n: 1, phut: 2 })
})

test('only the part of the wait for a merge in which the Owner was needed counts', () => {
  const merge = steps => kpi({ tickets: [ticket(1, 'da-trien-khai')], events: history(1, [[0, 'giao', 'da-tao-pr', 'dang-giao', 'cho-merge'], ...steps]) }, T0, T0 + DAY).owner.merge
  const same = (minute, su_kien) => [minute, 'owner', su_kien, 'cho-merge', 'cho-merge'], merged = minute => [minute, 'giao', 'da-merge', 'cho-merge', 'da-trien-khai']
  assert.deepEqual(merge([same(20, 'uy-quyen'), merged(50)]), { n: 1, phut: 20 })
  assert.deepEqual(merge([same(0, 'uy-quyen'), same(30, 'thu-hoi'), merged(35)]), { n: 1, phut: 5 })
  assert.deepEqual(merge([same(10, 'uy-quyen'), [30, 'listener', 'bo-sung', 'cho-merge', 'cho-merge'], merged(35)]), { n: 1, phut: 15 }, 'more from the customer takes the permission back')
})

test('the difficulty is the one of the approval, one ticket stopped twice is one, and missing proof is a trouble of its own', () => {
  const fixed = [[1, 'ba', 'ro-viec', 'dang-lam-ro', 'dang-de-xuat', { do_kho: 'kho' }], [2, 'owner', 'duyet', 'cho-duyet', 'san-sang'], giao(3, 'm@high'), [9, 'dev', 'tra-ban-sua', 'dang-lam', 'dang-kiem'], [10, 'qa', 'khong-dat', 'dang-kiem', 'dang-lam']]
  const k = kpi({ tickets: [ticket(1, 'da-dung')], events: history(1, [...fixed, [20, 'ba', 'ro-viec', 'dang-lam-ro', 'dang-de-xuat', { do_kho: 'de' }], [21, 'owner', 'dung', 'dang-de-xuat', 'da-dung'], [22, 'owner', 'tra-loi', 'da-dung', 'dang-lam-ro'], [23, 'owner', 'dung', 'dang-lam-ro', 'da-dung']]) }, T0, T0 + DAY)
  assert.deepEqual([k.model[0].theo_do_kho, k.ticket.dung], [[{ do_kho: 'kho', dat: 0, tong: 1, ty_le: 0 }], 1])
  const proof = kpi({ tickets: [1, 2, 3].map(n => ticket(n, 'dang-kiem')), events: [1, 2, 3].flatMap(n => history(n, [[1, 'giao', 'thieu-bang-chung', 'dang-giao', 'dang-kiem']])) }, T0, T0 + DAY)
  assert.deepEqual(proof.lap_lai.map(item => item.su_kien), ['thieu-bang-chung'])
})

test('a lost machine keeps its own numbers when the ticket moves', () => {
  const k = kpi({ tickets: [ticket(1, 'dang-lam')], events: [...whole(1).slice(0, 6), ...history(1, [
    [60, 'dieu-phoi', 'mat-may', 'dang-lam', 'dang-chuyen'], [61, 'dieu-phoi', 'giao-may', 'dang-chuyen', 'dang-lam', { may: 'B', model: 'm@high' }], [90, 'dev', 'tra-ban-sua', 'dang-lam', 'dang-kiem']])] }, T0, T0 + DAY)
  assert.deepEqual(k.may.map(({ du, ...m }) => m), [{ may: 'A', giao: 1, ban_sua: 0, mat: 1, chuyen_di: 1 }, { may: 'B', giao: 1, ban_sua: 1, mat: 0, chuyen_di: 0 }])
})

test('ten judged fixes are enough to compare, the same trouble on three tickets is pointed out, and only the period counts', () => {
  const tickets = Array.from({ length: 10 }, (_, i) => ticket(i + 1, 'hoan-thanh')), events = tickets.flatMap(t => whole(t.id))
  const bad = [1, 2, 3].flatMap(n => history(n, [[300, 'giao', 'ci-loi', 'cho-merge', 'dang-lam']])), unsure = history(4, [[300, 'qa', 'kiem-khong-dat', 'da-trien-khai', 'cho-owner', { chua_ket_luan: true }]])
  const k = kpi({ tickets, events: [...events, ...bad, ...unsure].sort((a, b) => a.ticket - b.ticket || a.id - b.id) }, T0, T0 + DAY)
  assert.equal(k.model[0].du, true)
  assert.deepEqual(k.lap_lai.map(({ su_kien, ticket }) => [su_kien, ticket.map(t => t.so)]), [['ci-loi', [101, 102, 103]]])
  assert.deepEqual(k.bot[3].kiem_trang, { dat: 10, tong: 10, ty_le: 100 }, 'no verdict is not a failure')
  const later = kpi({ tickets, events }, T0 + 205 * MIN, T0 + DAY)
  assert.deepEqual([later.ticket.moi, later.ticket.xong, later.model.length, later.toc_do.sua.n], [0, 10, 0, 0])
})

function queue(t) {
  const home = mkdtempSync(join(tmpdir(), 'kpi-')), file = join(home, 'team.sqlite'), team = openTeam(file)
  t.after(() => { team.close(); rmSync(home, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }) })
  const add = (so, at) => { // the history cannot be changed afterwards, so the clock is
    t.mock.timers.enable({ apis: ['Date'], now: at })
    try { return team.create('owner', { du_an: 'demo', so, tieu_de: 'Việc ' + so, noi_dung: 'a' }).id } finally { t.mock.timers.reset() }
  }
  const told = () => { const list = []; for (let m; (m = team.takeMessage('dieu-phoi', 'dp')); team.messageSent('dp', m.id, 'x')) list.push(m); return list }
  return { home, team, add, told, ctx: { home, team } }
}

test('the last six o\'clock in Vietnam, and the last Sunday', () => {
  const at = text => new Date(text).getTime()
  assert.equal(lastDue(at('2026-12-27T10:59:00Z'), 18), at('2026-12-26T11:00:00Z'))
  assert.equal(lastDue(at('2026-12-27T11:00:00Z'), 18), at('2026-12-27T11:00:00Z'))
  assert.equal(lastDue(at('2026-12-27T17:30:00Z'), 0), at('2026-12-27T17:00:00Z'), 'midnight of the 28th in Vietnam')
  assert.equal(lastDue(at('2026-12-27T11:00:00Z'), 18, true), at('2026-12-27T11:00:00Z'), 'the 27th is a Sunday')
  assert.equal(lastDue(at('2026-12-26T12:00:00Z'), 18, true), at('2026-12-20T11:00:00Z'))
})

test('the day and the week are reported once each, also after a restart, and a stop leaves out no day', t => {
  const { team, add, told, ctx } = queue(t), at = text => new Date(text).getTime()
  add(1, at('2026-12-25T03:00:00Z'))
  summarize(ctx, 18, at('2026-12-25T10:00:00Z'))
  assert.deepEqual(told(), [], 'nothing existed yet at six o\'clock of the day before')
  summarize(ctx, 18, at('2026-12-25T11:30:00Z'))
  summarize(ctx, 18, at('2026-12-26T10:00:00Z'))
  const [first, ...rest] = told()
  assert.deepEqual([first.loai, first.noi_dung.split('\n')[0], first.ticket, rest.length], ['bao-cao-ngay', '25/12/2026', null, 0])
  assert.match(first.noi_dung, /Ticket mới: 1 · Bot đang xử lý: 1 · Chờ khách: 0/)
  add(2, at('2026-12-26T03:00:00Z'))
  summarize(ctx, 18, at('2026-12-27T12:00:00Z')) // the 26th was not said because the bots stood still
  assert.deepEqual(told().map(m => [m.loai, m.noi_dung.split('\n')[0], /mới: 1|1 mới|2 mới/.exec(m.noi_dung)?.[0]]), [['bao-cao-ngay', '18:00 25/12/2026 đến 18:00 27/12/2026', 'mới: 1'], ['bao-cao-tuan', '18:00 20/12/2026 đến 18:00 27/12/2026', '2 mới']])
  summarize(ctx, 18, at('2026-12-27T13:00:00Z'))
  assert.deepEqual(told(), [])
  assert.throws(() => summarize(ctx, 24), /0 đến 23/)
})

test('every moment is in one report: another hour, work after the hour, and a stop before the first report', t => {
  const { team, add, told, ctx } = queue(t), at = text => new Date(text).getTime(), count = () => told().filter(m => m.loai === 'bao-cao-ngay').map(m => /mới: (\d)/.exec(m.noi_dung)[1])
  add(1, at('2026-12-21T03:00:00Z'))
  summarize(ctx, 18, at('2026-12-23T11:00:00Z'))
  assert.deepEqual(count(), ['1'], 'the bots stood still at six o\'clock of the first day')
  add(2, at('2026-12-23T12:00:00Z'))
  add(3, at('2026-12-24T12:00:00Z'))
  summarize(ctx, 20, at('2026-12-24T13:00:00Z'))
  summarize(ctx, 18, at('2026-12-25T11:00:00Z'))
  assert.deepEqual(count(), ['2', '0'], 'two hours later and two hours earlier again')
  const other = queue(t)
  summarize(other.ctx, 18, at('2026-12-27T11:00:00Z'))
  other.add(1, at('2026-12-27T11:01:00Z'))
  summarize(other.ctx, 18, at('2026-12-27T11:03:00Z'))
  assert.deepEqual(other.told(), [], 'what came after six o\'clock makes no report of the day before it')
})

test('a week in which a ticket was only stopped, trouble before the first ticket, and a page nobody could check', t => {
  const { team, add, told, ctx } = queue(t), at = text => new Date(text).getTime(), id = add(1, at('2026-12-15T03:00:00Z'))
  summarize(ctx, 18, at('2026-12-20T11:00:00Z'))
  told()
  t.mock.timers.enable({ apis: ['Date'], now: at('2026-12-21T03:00:00Z') })
  team.event('owner', id, 'dung', { ly_do: 'Không cần nữa' })
  t.mock.timers.reset()
  summarize(ctx, 18, at('2026-12-27T11:00:00Z'))
  assert.match(told().find(m => m.loai === 'bao-cao-tuan').noi_dung, /0 mới, 0 xong, 1 dừng, 0 đang mở/)
  const quiet = queue(t)
  quiet.team.connectionFailed('tg', 'mất mạng')
  quiet.team.setChannel('owner', { ma: 'tg:1', du_an: 'demo' })
  assert.match(dayText(quiet.ctx, 0, Date.now()), /Kênh lỗi: tg:1/)
  const from = T0, history = [{ ticket: 1, su_kien: 'kiem-khong-dat', luc: new Date(T0 + MIN).toISOString(), du_lieu: { chua_ket_luan: true } }]
  const text = dayText({ team: { ...team, since: () => history } }, from, T0 + DAY)
  assert.match(text, /Chưa kiểm được trang thật: 1 lần/)
  assert.doesNotMatch(text, /Sự cố/)
})

test('a report that is refused lets a decision for the Owner pass, and the title of a ticket is one line', async t => {
  const { team, add, ctx } = queue(t), now = Date.now(), id = add(1, now - MIN), sent = []
  team.summary('bao-cao-ngay', now, 'bị từ chối')
  const claim = team.claim('ba', 'ba')
  team.event('ba', id, 'hoi-owner', { cau_hoi: 'Làm trang nào?' }, claim.key)
  const send = async text => { if (text.includes('từ chối')) throw Object.assign(new Error('400'), { sent: false, never: true }); sent.push(text); return '1' }
  await assert.rejects(report(ctx, 'dp', send), error => error.more === true)
  assert.equal(await report(ctx, 'dp', send), true)
  assert.match(sent[0], /Làm trang nào/)
  await assert.rejects(report(ctx, 'dp', send), error => error.more === false, 'it stays, and is tried again after a pause')
  const { du_an, tieu_de } = team.get(id), list = team.list().map(item => ({ ...item, tieu_de: tieu_de + '\nĐã xong: 99' }))
  assert.equal(du_an, 'demo')
  assert.match(dayText({ team: { ...team, list: () => list } }, now - DAY, now + MIN), /#1 Việc 1 Đã xong: 99: Chờ Owner/)
})

test('the report names what waits for the Owner, stays short, and is silent when there is nothing', t => {
  const { home, team, add, ctx } = queue(t), now = Date.now()
  assert.equal(dayText(ctx, now - DAY, now), null)
  assert.equal(weekText(ctx, now - 7 * DAY, now), null)
  for (let so = 1; so <= 40; so++) {
    add(so, now - MIN)
    const claim = team.claim('ba', 'ba')
    team.event('ba', claim.id, 'hoi-owner', { cau_hoi: 'Làm trang nào?' }, claim.key)
  }
  team.beat('A')
  team.connectionFailed('tg', 'mất mạng')
  const text = dayText(ctx, now - DAY, now + MIN)
  assert.match(text, /Chờ bạn: 40\n- \[demo\] #1 Việc 1: Chờ Owner/)
  assert.match(text, /và 32 việc khác/)
  assert.match(text, /Máy: A: rảnh/)
  assert.ok(text.length < 3600)
  writeFileSync(join(home, 'usage.jsonl'), 'null\n{"ts":1,"ticket_key":"1","model":"m","tokens_in":5}\n{"ts":')
  assert.equal(numbers(ctx, 0, now + MIN).model[0].token, 5, 'a line that is still being written is left out')
})

test('Owner wait adds the separate intervals between grants and revocations in one step', () => {
  const full = { toan_bo: true }
  for (const [state, kind, enter, leave] of [
    ['cho-duyet', 'duyet', 'de-xuat', 'duyet'],
    ['cho-owner', 'quyet', 'hoi-owner', 'tra-loi'],
    ['cho-merge', 'merge', 'da-tao-pr', 'da-merge'],
  ]) {
    const change = (minute, event) => [minute, 'owner', event, state, state, event === 'uy-quyen' ? full : {}]
    const events = history(1, [
      [0, 'owner', 'tao', null, 'dang-lam-ro', full],
      [1, 'dev', enter, 'dang-de-xuat', state],
      change(2, 'thu-hoi'), change(3, 'uy-quyen'), change(5, 'thu-hoi'), change(6, 'uu-tien'),
      change(8, 'uy-quyen'), change(9, 'thu-hoi'), [11, 'owner', leave, state, 'san-sang'],
    ])
    assert.deepEqual(kpi({ tickets: [], events }, T0, T0 + DAY).owner[kind], { n: 1, phut: 6 })
  }
})

test('KPI counts a repeated question, a foreign commit and changed criteria as Owner decisions', () => {
  const full = { toan_bo: true }, wait = steps => kpi({ tickets: [], events: history(1, [
    [0, 'owner', 'tao', null, 'dang-lam-ro', full], ...steps,
  ]) }, T0, T0 + DAY).owner
  assert.deepEqual(wait([
    [1, 'ba', 'hoi-owner', 'dang-lam-ro', 'cho-owner'], [2, 'bot-orca', 'tra-loi', 'cho-owner', 'dang-lam-ro'],
    [3, 'ba', 'hoi-owner', 'dang-lam-ro', 'cho-owner'], [8, 'owner', 'tra-loi', 'cho-owner', 'dang-lam-ro'],
  ]).quyet, { n: 1, phut: 5 })
  assert.deepEqual(wait([
    [1, 'giao', 'hoi-owner', 'cho-merge', 'cho-owner', { la: 'abc' }], [2, 'owner', 'uy-quyen', 'cho-owner', 'cho-owner', full],
    [5, 'owner', 'tra-loi', 'cho-owner', 'dang-de-xuat'],
  ]).quyet, { n: 1, phut: 4 })
  const plan = criteria => wait([
    [1, 'ba', 'ro-viec', 'dang-lam-ro', 'dang-de-xuat', { tieu_chi: ['A'] }],
    [2, 'dev', 'de-xuat', 'dang-de-xuat', 'cho-duyet'], [3, 'bot-orca', 'duyet', 'cho-duyet', 'san-sang'],
    [4, 'dieu-phoi', 'hoi-owner', 'san-sang', 'cho-owner'], [5, 'bot-orca', 'tra-loi', 'cho-owner', 'dang-lam-ro'],
    [6, 'ba', 'ro-viec', 'dang-lam-ro', 'dang-de-xuat', { tieu_chi: criteria }],
    [7, 'dev', 'de-xuat', 'dang-de-xuat', 'cho-duyet'], [10, 'owner', 'duyet', 'cho-duyet', 'san-sang'],
  ]).duyet
  assert.deepEqual(plan(['A']), { n: 0, phut: null })
  assert.deepEqual(plan(['B']), { n: 1, phut: 3 })
})

test('revoking a grant one minute before approval counts exactly that minute in real history', t => {
  const { team, add } = queue(t), id = add(1, T0)
  t.mock.timers.enable({ apis: ['Date'], now: T0 + MIN })
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  const ba = team.claim('ba', 'ba')
  team.event('ba', id, 'ro-viec', { tom_tat: 'Giữ tỷ lệ', pham_vi: 'Ảnh bìa', tieu_chi: ['Đúng tỷ lệ'], uu_tien: 2, do_kho: 'de' }, ba.key)
  const dev = team.claim('dev', 'dev')
  team.event('dev', id, 'de-xuat', { main: 'a'.repeat(40), ke_hoach: { checks: ['TC-1: Ảnh đúng tỷ lệ'] }, nguyen_nhan: 'Sai số', cach_sua: 'Đổi số', tep: ['a.tsx'] }, dev.key)
  t.mock.timers.tick(5 * MIN)
  team.event('owner', id, 'thu-hoi')
  t.mock.timers.tick(MIN)
  team.event('owner', id, 'duyet')
  assert.deepEqual(kpi({ tickets: team.list(), events: team.history(id) }, T0, T0 + DAY).owner.duyet, { n: 1, phut: 1 })
})
