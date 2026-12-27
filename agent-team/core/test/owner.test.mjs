// The program behind the Admin page, started the way Admin starts it.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { newSecret, openMachines } from '../../machines/registry.mjs'
import { readProject } from '../projects.mjs'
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
  says('ba', 'ro-viec', { tom_tat: 'Giữ tỷ lệ', pham_vi: 'Ảnh bìa', tieu_chi: ['Đúng tỷ lệ'], uu_tien: 2, do_kho: 'de' })
  says('dev', 'de-xuat', { main: 'a'.repeat(40), ke_hoach: { checks: ['TC-1: Ảnh đúng tỷ lệ'] }, nguyen_nhan: 'Sai số', cach_sua: 'Đổi số', tep: ['a.tsx'] })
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
  says('ba', 'ro-viec', { tom_tat: 'Giữ tỷ lệ', pham_vi: 'Ảnh bìa', tieu_chi: ['Đúng tỷ lệ'], uu_tien: 2, do_kho: 'de', luu_y: ['Màn hẹp'] })
  says('dev', 'de-xuat', { main: 'a'.repeat(40), ke_hoach: { checks: ['TC-1: Xem ảnh'] }, nguyen_nhan: 'Sai số', cach_sua: 'Đổi số', tep: ['a.tsx'], luu_y: ['Màn hẹp', 'Ảnh cũ'] })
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

test('a concurrent proposal cannot advance the version or message count of the proposal on screen', t => {
  const f = given(t), kenh = 'telegram:nhom'
  toApproval(f)
  f.team.setChannel('owner', { ma: kenh, du_an: 'demo' })
  f.team.received('telegram', [{ kenh, ma: '9', nguoi: '7', noi_dung: 'Đổi màu' }], '9')
  const previous = f.team.history(f.id).at(-1)
  // Schedule a second connection between the two reads, keeping all SQL and the Admin program real.
  const script = `import { DatabaseSync } from 'node:sqlite'
    import { openTeam } from '${new URL('../team.mjs', import.meta.url).href}'
    const writer = openTeam(process.argv[2]), id = ${f.id}, prepare = DatabaseSync.prototype.prepare
    DatabaseSync.prototype.prepare = function(sql, ...args) {
      if (sql.startsWith('SELECT * FROM su_kien WHERE ticket')) {
        DatabaseSync.prototype.prepare = prepare
        writer.event('owner', id, 'tra-lai', { ly_do: 'Đổi tệp' })
        writer.event('dev', id, 'de-xuat', { ...writer.get(id).de_xuat, tep: ['b.tsx'] }, writer.claim('dev', 'd').key)
        writer.event('listener', id, 'bo-sung', { noi_dung: 'Đổi màu' }, undefined, undefined, writer.incoming('${kenh}', 'moi'))
      }
      return prepare.call(this, sql, ...args)
    }
    await import(process.argv[1])
    writer.close()`
  const child = spawnSync(process.execPath, ['--input-type=module', '-e', script, pathToFileURL(PROGRAM).href, join(f.dir, 'team.sqlite')],
    { input: JSON.stringify({ op: 'ticket', id: f.id }), encoding: 'utf8' })
  assert.equal(child.status, 0, child.stderr)
  const one = JSON.parse(child.stdout)
  assert.equal(one.ok, true, child.stderr)
  assert.deepEqual(f.team.get(f.id).de_xuat.tep, ['b.tsx'])
  assert.deepEqual([one.ticket.de_xuat.tep, one.da_xem, one.lich_su.at(-1).id, one.tin], [['a.tsx'], previous.id, previous.id, 0])
  assert.equal(f.decide('duyet', {}, one.da_xem).code, 'behind')
  const fresh = f.ask({ op: 'ticket', id: f.id })
  assert.deepEqual([fresh.ticket.de_xuat.tep, fresh.tin], [['b.tsx'], 1])
  assert.equal(f.decide('duyet', {}, fresh.da_xem).ok, true)
})

test('a release profile cannot direct GitHub to a different repository than Admin', t => {
  const { dir, ask } = given(t), folder = join(dir, 'projects')
  mkdirSync(folder)
  const profile = JSON.parse(readFileSync(new URL('../../projects/microbig.json', import.meta.url)))
  profile.repo = 'local/demo'
  writeFileSync(join(folder, 'demo.md'), 'Demo')
  const save = repo => {
    profile.phat_hanh.repo = repo
    writeFileSync(join(folder, 'demo.json'), JSON.stringify(profile))
  }
  save('local/old')
  assert.throws(() => readProject(dir, 'demo'), /phat_hanh\.repo/)
  assert.match(ask({ op: 'view' }).du_an.find(p => p.ma === 'demo').loi, /phat_hanh\.repo/)
  save('local/demo')
  const project = readProject(dir, 'demo')
  assert.equal(project.github.repo, project.repo)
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
  for (const da_toi of [undefined, null, 0, 'false']) {
    assert.equal(act('tin', { tin: lost.id, da_toi }).code, 'data')
    assert.equal(team.unclear()[0].id, lost.id)
  }
  assert.equal(act('tin', { tin: lost.id, da_toi: false }).ok, true)
  assert.equal(team.takeMessage('listener', 'gửi').noi_dung, lost.noi_dung)
  assert.equal(act('tin', { tin: lost.id, da_toi: false }).code, 'state')
})

test('the Owner adds, approves, checks and removes a machine, and only the answer holds its command', t => {
  const { dir, team, ask, act } = given(t), file = join(dir, 'machines.sqlite')
  assert.deepEqual(ask({ op: 'view' }).may_tram, { cong: { dia_chi: null, chay: false }, ds: [] })
  assert.equal(existsSync(file), false, 'looking makes no file')
  assert.equal(act('may-them', { ten: 'Bàn 1', he: 'linux' }).code, 'gate')
  const gate = openMachines(file)
  try {
    gate.gateAt('http://100.64.0.1:8790')
    assert.equal(act('may-them', { ten: 'Bàn 1', he: 'dos' }).code, 'data')
    const { ket_qua } = act('may-them', { ten: 'Bàn 1', he: 'linux' }), code = ket_qua.lenh.match(/[\w-]{43}/)[0], key = newSecret()
    assert.ok(ket_qua.lenh.includes('http://100.64.0.1:8790/cai.mjs'))
    assert.equal(act('may-duyet', { may: 'Bàn 1' }).ok, false, 'nothing has connected yet')
    const real = { ten_may: 'pc', he: 'linux', he_dieu_hanh: 'Linux 6', tai_khoan: 'agent' }, check = dat => [{ ma: 'dia', ten: 'Ổ đĩa', dat, bat_buoc: true, ghi_chu: '' }]
    gate.enrol({ ma: code, khoa: key, that: real, kiem: check(false) })
    assert.equal(act('may-duyet', { may: 'Bàn 1' }).ok, false, 'a check is not good')
    gate.seen('Bàn 1', { that: real, kiem: check(true) })
    const seen = JSON.stringify(ask({ op: 'view' }))
    assert.ok(!seen.includes(key) && !seen.includes(code), 'no key on the page')
    assert.equal(act('may-duyet', { may: 'Bàn 1' }).ok, true)
    assert.equal(gate.list()[0].trang_thai, 'dang-thu')
    gate.tested('Bàn 1', { dat: true })
    assert.equal(act('may-kiem', { may: 'Bàn 1' }).ok, true)
    assert.equal(act('may-go', { may: 'Bàn 1', ngay: 'true' }).ok, true)
    assert.equal(act('may-go', { may: 'máy lạ' }).ok, false)
    assert.deepEqual([ask({ op: 'huong-dan', he: 'linux' }).muc.length, ask({ op: 'huong-dan', he: 'dos' }).code], [8, 'data'])
    assert.equal(team.list().length, 1)
  } finally { gate.close() }
})

test('a wrong path makes no empty system, and bad input is an answer, not a crash', t => {
  const { dir, ask } = given(t), wrong = join(dir, 'khac.sqlite')
  assert.equal(ask({ op: 'view' }, wrong).code, 'missing')
  assert.equal(existsSync(wrong), false)
  assert.deepEqual([ask('{').ok, ask('null').ok, ask({ op: 'ticket', id: 99 }).code, ask({ op: 'ticket', id: 'x' }).ok], [false, false, 'ticket', false])
})

test('a repeated return needs an actual Owner answer, even after an unrelated update', t => {
  const { id, team, says, decide } = given(t)
  for (let i = 0; i < 2; i++) {
    says('ba', 'ro-viec', { tom_tat: 'Giữ tỷ lệ', pham_vi: 'Ảnh bìa', tieu_chi: ['Ảnh đẹp'], uu_tien: 2, do_kho: 'de' })
    says('dev', 'tra-ba', { ly_do: 'Thiếu tỷ lệ', cau_hoi: 'Dùng tỷ lệ nào?' })
  }
  assert.equal(decide('uu-tien', { uu_tien: 1 }).ok, true)
  const history = team.history(id)
  for (const noi_dung of [undefined, ' ', 1]) {
    const reply = decide('tra-loi', { den: 'dang-de-xuat', noi_dung })
    assert.equal(reply.code, 'data')
    assert.deepEqual(team.history(id), history)
  }
  assert.equal(decide('tra-loi', { den: 'dang-de-xuat', noi_dung: 'Theo ảnh gốc' }).ok, true)
  assert.equal(says('dev', 'tra-ba', { ly_do: 'Thiếu ảnh', cau_hoi: 'Dùng ảnh nào?' }).trang_thai, 'dang-lam-ro')
})

test('stopping in Admin immediately updates the ledger, notes and pending question', t => {
  const { dir, says, decide } = given(t)
  const context = join(dir, 'tickets/demo/ticket-5/context')
  mkdirSync(context, { recursive: true })
  writeFileSync(join(context, 'cau-hoi.md'), 'Câu cũ')
  says('ba', 'hoi-owner', { cau_hoi: 'Cần ảnh nào?', luu_y: ['Cần ảnh gốc'] })
  assert.equal(decide('dung', { ly_do: 'Khách đã rút yêu cầu' }).ok, true)
  assert.match(readFileSync(join(context, 'ban-giao/so-ban-giao.md'), 'utf8'), /dung.*Đã dừng.*Khách đã rút yêu cầu/)
  assert.match(readFileSync(join(context, 'luu-y.md'), 'utf8'), /Cần ảnh gốc/)
  assert.equal(existsSync(join(context, 'cau-hoi.md')), false)
})

test('a later Admin read repairs a failed export without repeating the decision', t => {
  const f = given(t), path = join(f.dir, 'tickets')
  toApproval(f)
  writeFileSync(path, 'Không phải thư mục')
  assert.equal(f.decide('duyet').ok, true)
  const before = f.team.history(f.id)
  rmSync(path)
  assert.equal(f.ask({ op: 'ticket', id: f.id }).ok, true)
  assert.match(readFileSync(join(path, 'demo/ticket-5/context/ban-giao/de-xuat.md'), 'utf8'), /Đổi số/)
  assert.deepEqual(f.team.history(f.id), before)
})

test('the Owner places messages Listener could not, and names a message that did arrive', t => {
  const { team, id, act, ask } = given(t), kenh = 'telegram:nhom'
  team.setChannel('owner', { ma: kenh, du_an: 'demo' })
  const add = ma => { team.received('telegram', [{ kenh, ma, nguoi: 'khach', luc: 1, noi_dung: '', anh: ['a' + ma + '.png'] }], ma); team.sort(kenh, ma, 'hoi-owner', { nhom: ma }) }
  add('8')
  add('9')
  const view = ask({ op: 'view' })
  assert.deepEqual(view.nhom_cho.map(group => [group.nhom, group.anh]), [['8', 1], ['9', 1]])
  assert.equal(view.ticket[0].khach, true)
  assert.equal(act('nhom', { kenh, nhom: '8', tieu_de: ' ' }).code, 'data')
  assert.equal(act('nhom', { kenh, nhom: '8', tieu_de: 'Ảnh mờ' }).ok, true)
  assert.equal(act('nhom', { kenh, nhom: '9', ticket: id }).ok, true)
  assert.equal(act('nhom', { kenh, nhom: '9', ticket: id }).code, 'state')
  assert.deepEqual([ask({ op: 'view' }).nhom_cho, team.incoming(kenh, 'tao').map(m => m.tieu_de), team.history(id).at(-1).su_kien], [[], ['Ảnh mờ'], 'bo-sung'])
  const claim = team.claim('ba', 'ba-1')
  team.event('ba', id, 'hoi-khach', { cau_hoi: 'Ảnh nào?' }, claim.key)
  team.takeMessage('listener', 'gui')
  team.takeMessage('listener', 'gui') // the same sender again: it was cut off before the receipt
  assert.equal(act('tin', { tin: team.unclear()[0].id, da_toi: true, ma_tin: '91' }).ok, true)
  assert.equal(team.ticketAt(kenh, '91').id, id)
})

test('a ticket with hundreds of long answers can still be opened and decided on', t => {
  const { team, ask, id } = given(t), text = 'ỗ'.repeat(100000)
  for (let i = 0; i < 40; i++) team.event('listener', id, 'bo-sung', { noi_dung: text })
  const page = ask({ op: 'ticket', id })
  assert.equal(page.ok, true)
  assert.ok(Buffer.byteLength(JSON.stringify(page)) < 1 << 20)
  assert.ok(page.lich_su.at(-1).du_lieu.noi_dung.endsWith('…'))
  assert.equal(team.history(id).at(-1).du_lieu.noi_dung, text)
  assert.equal(page.da_xem, team.history(id).at(-1).id)
})

test('Admin distinguishes individual messages and skips only the selected conversation', t => {
  const { team, ask, act, id } = given(t), kenh = 'telegram:nhom', nhom = '11'
  team.setChannel('owner', { ma: kenh, du_an: 'demo' })
  const tin = ['11', '12', '13']
  team.received('telegram', tin.map(ma => ({ kenh, ma, nguoi: '7', noi_dung: 'Tin ' + ma, anh: ma === '12' ? ['a.png'] : [] })), '13')
  team.sort(kenh, tin, 'hoi-owner', { nhom })
  const view = () => ask({ op: 'view' }).nhom_cho
  assert.deepEqual(view()[0].chi_tiet.map(m => [m.ma, m.noi_dung, m.anh]), [['11', 'Tin 11', 0], ['12', 'Tin 12', 1], ['13', 'Tin 13', 0]])
  assert.equal(act('nhom', { kenh, nhom, tin: ['12'], bo_qua: true }).ok, true)
  assert.deepEqual(view()[0].tin, ['11', '13'])
  assert.equal(act('nhom', { kenh, nhom, tin: ['11'], ticket: id }).ok, true)
  assert.equal(act('nhom', { kenh, nhom, tin: ['13'], tieu_de: 'Việc khác' }).ok, true)
  assert.deepEqual(view(), [])
  assert.deepEqual(team.messagesOf(id).map(m => m.ma), ['11'])
  assert.deepEqual(team.incoming(kenh, 'tao').map(m => m.ma), ['13'])
  assert.deepEqual(team.incoming(kenh, 'bo-qua').map(m => m.ma), ['12'])
})

test('quick delegation checks every displayed version before granting any ticket the right to merge', t => {
  const f = given(t), { team, id, says, ask, act } = f
  toApproval(f)
  team.event('owner', id, 'duyet')
  team.beat('A')
  says('dieu-phoi', 'giao-may', { may: 'A', model: 'm' })
  const dev = team.claim('dev', 'dev-A', { may: 'A' })
  team.event('dev', id, 'tra-ban-sua', { checks: ['TC-1: Ảnh đúng tỷ lệ'], thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Xem ảnh'], ban_sua: 'abc' }, dev.key)
  says('qa', 'nghiem-thu-dat', { criteria: [{ id: 'TC-1', ok: true, seen: 'Đúng' }], ban_sua: 'abc', anh: 'abc-check.png', sha256: 'b'.repeat(64), bang_chung: 'ảnh' })
  says('giao', 'da-tao-pr', { pr: 7 })
  const other = team.create('owner', { du_an: 'demo', so: 6, tieu_de: 'Màu', noi_dung: 'Đổi màu' }).id
  const list = () => ask({ op: 'view' }).ticket.map(({ id, da_xem }) => ({ id, da_xem })).reverse()
  const give = ds => act('uy-quyen-nhanh', { ds })
  const before = list()
  assert.deepEqual(before.map(item => item.id), [other, id])
  for (const bad of [[id], [{ id }], [before[0], before[0]]]) assert.equal(give(bad).code, 'data')
  team.event('listener', id, 'bo-sung', { noi_dung: 'Đổi yêu cầu' })
  const result = give(before)
  assert.equal(result.code, 'behind')
  assert.match(result.message, /Chưa cấp quyền cho ticket nào/)
  assert.deepEqual([team.get(other).uy_quyen, team.version(other), team.get(id).uy_quyen, team.mayMerge(id)], [0, before[0].da_xem, 0, false])
  assert.equal(give(list()).ok, true)
  assert.equal(team.mayMerge(id), true)
  assert.ok(ask({ op: 'view' }).ticket.every(item => item.toan_bo))
})

test('Admin creation cannot smuggle a grant, and the bot order stays complete in history', t => {
  const { dir, team, act, ask } = given(t)
  mkdirSync(join(dir, 'projects'))
  for (const ending of ['.json', '.md']) cpSync(new URL('../../projects/microbig' + ending, import.meta.url), join(dir, 'projects', 'demo' + ending))
  const { id } = act('tao', { du_an: 'demo', so: 8, tieu_de: 'Ảnh', noi_dung: 'Ảnh méo', toan_bo: true })
  assert.equal(team.get(id).uy_quyen, 0)
  assert.equal(team.history(id)[0].du_lieu.toan_bo, undefined)
  const lenh = 'Chỉ dùng bản thử. '.repeat(300) + 'Hết.'
  team.event('bot-orca', id, 'uy-quyen', { toan_bo: true, lenh })
  assert.equal(ask({ op: 'ticket', id }).lich_su.at(-1).du_lieu.lenh, lenh)
  assert.equal(team.create('owner', { du_an: 'demo', so: 9, tieu_de: 'Ảnh', noi_dung: 'Ảnh méo', toan_bo: true }).uy_quyen, 2)
})

test('Admin only marks a delivered current request as being decided by Bot Orca', t => {
  const f = given(t), { team, id, ask } = f, busy = () => ask({ op: 'view' }).ticket[0].bot
  toApproval(f)
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  assert.equal(busy(), false)
  team.botTold(id, team.botAsk(id))
  assert.equal(busy(), true)
  team.setStopped('owner', 'bot-orca', true)
  assert.equal(busy(), false)
  team.setStopped('owner', 'bot-orca', false)
  team.event('owner', id, 'thu-hoi')
  assert.equal(busy(), false)
  team.event('owner', id, 'uy-quyen', { toan_bo: true })
  assert.equal(busy(), false)
  team.botTold(id, team.botAsk(id), Date.now() - 600001)
  assert.equal(busy(), false)
})
