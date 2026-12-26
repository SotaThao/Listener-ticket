// The program behind the Admin page, started the way Admin starts it.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { cpSync, existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { openTeam } from '../team.mjs'

const PROGRAM = join(dirname(fileURLToPath(import.meta.url)), '..', 'owner.mjs')

function given(t) {
  const dir = mkdtempSync(join(tmpdir(), 'team-owner-')), file = join(dir, 'team.sqlite'), team = openTeam(file)
  t.after(() => { team.close(); rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }) })
  const { id } = team.create('listener', { du_an: 'demo', so: 5, tieu_de: 'Ảnh méo', noi_dung: 'Ảnh bị méo', nguon: 'telegram:nhom/5' })
  const says = (bot, event, data) => { const claim = team.claim(bot, bot + '-1'); return team.event(bot, id, event, data, claim.key) }
  const ask = (request, at = file) => JSON.parse(spawnSync(process.execPath, [PROGRAM, at], { input: typeof request === 'string' ? request : JSON.stringify(request), encoding: 'utf8' }).stdout)
  const act = (action, data, more) => ask({ op: 'do', actor: 'admin', id: null, seen: null, action, data, ...more })
  return { dir, team, id, says, ask, act, decide: (action, data = {}, seen = team.history(id).at(-1).id) => act(action, data, { id, seen }) }
}
const toApproval = ({ says }) => {
  says('ba', 'ro-viec', { tieu_chi: ['Đúng tỷ lệ'], uu_tien: 2, do_kho: 'de' })
  says('dev', 'de-xuat', { ke_hoach: { checks: ['TC-1: Ảnh đúng tỷ lệ'] }, nguyen_nhan: 'Sai số', cach_sua: 'Đổi số', tep: ['a.tsx'] })
}

test('the page shows every ticket, bot, channel and machine, and no key of a bot', t => {
  const { team, id, ask } = given(t)
  team.claim('ba', 'ba-1')
  team.beat('máy A')
  team.setChannel('owner', { ma: 'telegram:nhom', du_an: 'demo' })
  const view = ask({ op: 'view' }), one = ask({ op: 'ticket', id })
  assert.equal(view.ok, true)
  assert.deepEqual(view.ticket.map(ticket => [ticket.so, ticket.nguoi_giu, ticket.uy_quyen]), [[5, 'ba-1', false]])
  assert.deepEqual(view.bot.map(bot => bot.ma), ['listener', 'ba', 'dev', 'qa', 'giao', 'dieu-phoi'])
  assert.deepEqual([view.may[0].ten, view.kenh[0].ma, view.dung_het], ['máy A', 'telegram:nhom', false])
  assert.equal(one.da_xem, team.history(id).at(-1).id)
  assert.ok(!JSON.stringify([view, one]).includes('khoa'), 'khóa của lượt không ra khỏi hàng chờ')
})

test('Admin and the approval notice show collected notes once without changing what DEV proposed', t => {
  const { id, team, says, ask } = given(t)
  says('ba', 'ro-viec', { tieu_chi: ['Đúng tỷ lệ'], uu_tien: 2, do_kho: 'de', luu_y: ['Màn hẹp'] })
  says('dev', 'de-xuat', { ke_hoach: { checks: ['TC-1: Xem ảnh'] }, nguyen_nhan: 'Sai số', cach_sua: 'Đổi số', tep: ['a.tsx'], luu_y: ['Màn hẹp', 'Ảnh cũ'] })
  const { ticket } = ask({ op: 'ticket', id })
  const text = 'Lưu ý\n- Màn hẹp\n- Ảnh cũ'
  assert.deepEqual(ticket.luu_y, ['Màn hẹp', 'Ảnh cũ'])
  assert.equal(ticket.de_xuat.cach_sua, 'Đổi số\n\n' + text)
  assert.equal(team.get(id).de_xuat.cach_sua, 'Đổi số')
  assert.equal(team.takeMessage('dieu-phoi', 'dp').noi_dung, text)
})

test('the Owner decides on what was on the screen, and the history says who', t => {
  const f = given(t)
  toApproval(f)
  const old = f.team.history(f.id).at(-2).id
  assert.equal(f.decide('duyet', {}, old).code, 'behind')
  assert.equal(f.decide('duyet', {}, null).code, 'data', 'phải nói đang xem bản nào')
  assert.equal(f.team.get(f.id).trang_thai, 'cho-duyet')
  assert.equal(f.decide('duyet').ok, true)
  assert.equal(f.decide('uy-quyen').ok, true)
  assert.deepEqual([f.team.get(f.id).trang_thai, f.team.get(f.id).uy_quyen, f.team.history(f.id).at(-1).du_lieu.nguoi], ['san-sang', 1, 'admin'])
  assert.equal(f.decide('duyet').code, 'state', 'duyệt lần hai')
})

test('only what an Owner decides is possible from the page', t => {
  const f = given(t)
  for (const event of ['ro-viec', 'nghiem-thu-dat', 'da-merge', 'bat-dau-merge', 'bo-sung', 'toString', '__proto__']) assert.equal(f.decide(event, { noi_dung: 'x' }).code, 'data', event)
  for (const op of ['claim', 'constructor', undefined]) assert.equal(f.ask({ op }).code, 'data')
  assert.equal(f.act('duyet', null, { id: f.id, seen: 1 }).code, 'data')
  assert.equal(f.team.history(f.id).length, 1)
})

test('bots, channels, machines and unclear messages are changed from the page', t => {
  const { dir, team, ask, act, says } = given(t)
  assert.equal(act('tam-dung', { bot: 'giao' }).ok, true)
  assert.equal(team.stopped('giao'), true)
  assert.equal(act('chay-lai', { bot: 'giao' }).ok, true)
  assert.equal(team.stopped('giao'), false)
  assert.equal(act('tam-dung', { bot: 'owner' }).code, 'data')
  const kenh = { ma: 'telegram:nhom', du_an: 'demo', chi_doc: true, bat: true, nguoi_gui: ['7'] }, shipped = fileURLToPath(new URL('../../projects/', import.meta.url))
  assert.equal(act('kenh', kenh).code, 'project', 'nobody could work on it')
  assert.equal(act('tao', { du_an: 'demo', so: 8, tieu_de: 'x', noi_dung: 'x' }).code, 'project')
  mkdirSync(join(dir, 'projects'))
  for (const ending of ['.json', '.md']) cpSync(join(shipped, 'microbig' + ending), join(dir, 'projects', 'demo' + ending))
  assert.equal(act('tao', { du_an: 'demo', so: 8, tieu_de: 'x', noi_dung: 'x' }).ok, true)
  writeFileSync(join(dir, 'projects', 'hong.json'), '{')
  assert.deepEqual(ask({ op: 'view' }).du_an.map(({ ma, loi }) => [ma, Boolean(loi)]), [['demo', false], ['hong', true], ['microbig', false]])
  assert.equal(act('kenh', { ma: 'telegram:nhom', du_an: 'demo', chi_doc: true, bat: true, nguoi_gui: ['7'] }).ok, true)
  assert.deepEqual([team.channels()[0].chi_doc, team.channels()[0].nguoi_gui], [true, ['7']])
  assert.equal(act('may-nghi', { may: 'máy lạ', nghi: true }).code, 'data')
  team.beat('máy A')
  act('may-nghi', { may: 'máy A', nghi: true })
  assert.equal(team.machines()[0].nghi, true)
  says('ba', 'hoi-khach', { cau_hoi: 'Ảnh nào?' })
  team.takeMessage('listener', 'gửi')
  team.takeMessage('listener', 'gửi') // started again while it was sending
  const [lost] = team.unclear()
  assert.equal(act('tin', { tin: lost.id }).ok, true) // not said that it arrived: it is sent again
  assert.equal(team.takeMessage('listener', 'gửi').id, lost.id)
})

test('a wrong path makes no empty system, and bad input is an answer, not a crash', t => {
  const { dir, ask } = given(t), wrong = join(dir, 'khac.sqlite')
  assert.equal(ask({ op: 'view' }, wrong).code, 'missing')
  assert.equal(existsSync(wrong), false)
  assert.deepEqual([ask('{').ok, ask('null').ok, ask({ op: 'ticket', id: 99 }).code, ask({ op: 'ticket', id: 'x' }).ok], [false, false, 'ticket', false])
})
