// The numbers against a history whose answers are counted by hand.
import assert from 'node:assert/strict'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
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
  assert.deepEqual(told().map(m => [m.loai, m.noi_dung.split('\n')[0], /mới: 1|1 mới|2 mới/.exec(m.noi_dung)?.[0]]), [['bao-cao-ngay', '27/12/2026', 'mới: 1'], ['bao-cao-tuan', '21/12/2026 đến 27/12/2026', '2 mới']])
  summarize(ctx, 18, at('2026-12-27T13:00:00Z'))
  assert.deepEqual(told(), [])
  assert.throws(() => summarize(ctx, 24), /0 đến 23/)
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
