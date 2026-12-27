// Logging a real Telegram account in and out on Admin, through owner.mjs, the supervisor and the gate (#140, points 6 to 9).
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { EventEmitter } from 'node:events'
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { setTimeout as wait } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { readOwnerSettings } from '../../core/settings.mjs'
import { openTeam } from '../../core/team.mjs'
import { startSupervisor } from '../supervisor.mjs'
import { ACCOUNT, fakeTelegram, GROUP, holding, PERSON, SECRETS, until } from './telegram-user-support.mjs'

const OWNER = fileURLToPath(new URL('../../core/owner.mjs', import.meta.url))
const REAL_BOTS = ['telegram', 'listener']
process.env.AGENT_TEAM_TG_POLL_SECONDS = '1'

/** The supervisor with a real gate and Listener. The other bots do nothing here. */
async function setup(t) {
  const tg = fakeTelegram(t), started = [], said = [], replies = []
  const spawner = (exec, args, options) => {
    started.push(args[2])
    if (REAL_BOTS.includes(args[2])) return spawn(exec, args, options)
    const child = new EventEmitter()
    child.connected = true
    child.send = child.kill = () => queueMicrotask(() => child.emit('exit', 0, null))
    return child
  }
  const start = async () => {
    const sup = await startSupervisor(tg.file, { spawn: spawner, pollReqMs: 25, watchMs: 300, heartbeatMs: 300, initialBackoffMs: 100, log: text => said.push(text) })
    tg.later(() => sup.close())
    return sup
  }
  const sup = await start(), team = openTeam(join(tg.home, 'team.sqlite'))
  tg.later(() => team.close())
  tg.account()
  const ask = request => new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [OWNER, join(tg.home, 'team.sqlite')], { windowsHide: true })
    let out = '', errors = ''
    child.stdout.setEncoding('utf8').on('data', data => { out += data })
    child.stderr.setEncoding('utf8').on('data', data => { errors += data })
    child.on('close', () => { replies.push(out, errors); try { resolve(JSON.parse(out)) } catch (error) { reject(error) } })
    child.stdin.end(JSON.stringify(request))
  })
  const act = async (action, data = {}) => { const { ok, ket_qua, code, message } = await ask({ op: 'do', action, id: null, seen: null, data, actor: 'admin' }); return { ok, code, message, ...ket_qua } }
  const view = async () => (await ask({ op: 'view' })).cai_dat
  const { phone: so, api_id, api_hash } = ACCOUNT
  const first = (ten = 'tg', more = {}) => act('tk-them', { ten, api_id: String(api_id), api_hash, so, ...more })
  const login = async (ten = 'tg', account = ACCOUNT) => {
    const { phien, message } = await first(ten, { so: account.phone, api_id: String(account.api_id), api_hash: account.api_hash })
    assert.ok(phien, message)
    const step = await act('tk-ma', { phien, ma: account.ma })
    return account.mat_khau ? act('tk-mat-khau', { phien, mat_khau: account.mat_khau }) : step
  }
  const dirs = () => existsSync(join(tg.home, 'ket-noi')) ? readdirSync(join(tg.home, 'ket-noi')).sort() : []
  return { ...tg, tg, sup, start, team, act, view, first, login, dirs, started, said, replies }
}

test('an account is connected in three steps, every step can be shown again, and nothing secret is left anywhere', async t => {
  const f = await setup(t)
  assert.ok(!f.sup.bots.includes('telegram') && !f.started.includes('telegram'), 'no gate while there is no account')
  assert.equal((await f.view()).trang_api_telegram, 'https://my.telegram.org/apps')

  const one = await f.first('tg', { so: ' +84 (900) 112-233 ', api_hash: ACCOUNT.api_hash.toUpperCase() })
  assert.deepEqual([one.ok, one.ten, one.buoc, one.so_cuoi], [true, 'tg', 'ma', '33'], one.message)
  assert.match(one.phien, /^[0-9a-f]{32}$/)
  assert.ok(one.het_han > Date.now() + 9 * 60000 && one.het_han <= Date.now() + 10 * 60000)
  assert.deepEqual((await f.view()).dang_nhap_telegram, { phien: one.phien, ten: 'tg', buoc: 'ma', so_cuoi: '33', het_han: one.het_han, loi: null })
  if (process.platform !== 'win32') assert.equal(statSync(join(f.home, 'ket-noi', `.dang-nhap-${one.phien}`)).mode & 0o777, 0o700)

  // Only who began it goes on. A wrong code may be typed again.
  assert.match((await f.act('tk-ma', { phien: 'a'.repeat(32), ma: ACCOUNT.ma })).message, /hết hạn hoặc đã hủy/)
  assert.match((await f.act('tk-ma', { phien: 'x', ma: ACCOUNT.ma })).message, /Thiếu mã/)
  assert.match((await f.act('tk-ma', { phien: one.phien, ma: '99999' })).message, /Mã đăng nhập không đúng/)
  assert.match((await f.view()).dang_nhap_telegram.loi, /Mã đăng nhập không đúng/)
  const two = await f.act('tk-ma', { phien: one.phien, ma: ' 582-31 ' })
  assert.deepEqual([two.ok, two.buoc], [true, 'mat-khau'], two.message)
  assert.deepEqual([(await f.view()).dang_nhap_telegram.buoc, (await f.view()).dang_nhap_telegram.loi], ['mat-khau', null])
  assert.match((await f.act('tk-mat-khau', { phien: one.phien, mat_khau: 'sai mat khau' })).message, /Mật khẩu hai lớp không đúng/)
  const three = await f.act('tk-mat-khau', { phien: one.phien, mat_khau: ACCOUNT.mat_khau })
  assert.deepEqual([three.ok, three.buoc, three.ten_bot, three.ten_hien], [true, 'xong', 'chu_shop', 'Chủ Shop'], three.message)

  const { ket_noi: [shown], dang_nhap_telegram } = await f.view()
  assert.equal(dang_nhap_telegram, null)
  assert.deepEqual([shown.loai, shown.ten_bot, shown.ten_hien, shown.so_cuoi, shown.quyen_doc_nhom], ['telegram-user', 'chu_shop', 'Chủ Shop', '33', null])
  assert.deepEqual(f.dirs(), ['tg'])
  await until(async () => f.sup.status().bot.telegram?.trang_thai === 'dang-chay' && f.tg.did('mo').length, 'the gate has it open')
  // The program: the group is assigned, a message is queued.
  f.team.setChannel('owner', { ma: `tg:${GROUP}`, du_an: 'demo', bat: true })
  await wait(1300)
  f.tg.write('Khách nhắn')
  await until(() => f.team.incoming(`tg:${GROUP}`, 'moi').length === 1, 'queued')
  assert.equal((await f.act('ket-noi-kiem', { ten: 'tg' })).trang_thai, 'ok')

  await wait(400)
  assert.deepEqual(holding(f.home, SECRETS, file => /(phien\.session|khoa\.json)[^/\\]*$/.test(file)), [])
  const outside = f.replies.join('\n') + f.said.join('\n')
  assert.deepEqual(SECRETS.filter(secret => outside.includes(secret)), [])
  assert.ok(!outside.includes('LOI-CO-BI-MAT'))
  f.tg.clean()
})

test('every reason a login fails is said, and a login that is over leaves no file', async t => {
  const f = await setup(t)
  for (const [given, why] of [
    [{ ten: 'Sai Ten' }, /Tên kết nối/], [{ api_id: 'abc' }, /api_id/], [{ api_hash: '123' }, /api_hash gồm/], [{ so: '0900112233' }, /mã quốc gia/],
    [{ so: '+84900000009' }, /Số điện thoại không đúng/], [{ api_id: '1' }, /api_id hoặc api_hash không đúng/],
  ]) assert.match((await f.first(given.ten ?? 'tg', given)).message, why)
  f.tg.fail({ send_code: { loai: 'FloodWaitError', giay: 7200, code: 420 } })
  assert.match((await f.first()).message, /chờ 120 phút/)
  f.tg.fail({ connect: { loai: 'ConnectionError' } })
  assert.match((await f.first()).message, /Không kết nối được tới Telegram/)
  assert.deepEqual([f.dirs(), (await f.view()).dang_nhap_telegram], [[], null])

  // Expired: from the beginning. Waiting: the same step again, but not before the time is over.
  let { phien } = await f.first()
  f.tg.fail({ sign_in: { loai: 'PhoneCodeExpiredError', code: 400 } })
  assert.match((await f.act('tk-ma', { phien, ma: ACCOUNT.ma })).message, /hết hạn/)
  assert.deepEqual([f.dirs(), (await f.view()).dang_nhap_telegram], [[], null]);
  ({ phien } = await f.first())
  f.tg.fail({ sign_in: { loai: 'FloodWaitError', giay: 2, code: 420 } })
  assert.match((await f.act('tk-ma', { phien, ma: ACCOUNT.ma })).message, /chờ 2 giây/)
  assert.match((await f.act('tk-ma', { phien, ma: ACCOUNT.ma })).message, /yêu cầu chờ/)
  await wait(2100)
  assert.equal((await f.act('tk-ma', { phien, ma: ACCOUNT.ma })).buoc, 'mat-khau')
  // Cancelled by the Owner.
  assert.equal((await f.act('tk-huy', { phien })).da_huy, true)
  assert.deepEqual([f.dirs(), (await f.view()).dang_nhap_telegram], [[], null])
  assert.match((await f.act('tk-mat-khau', { phien, mat_khau: ACCOUNT.mat_khau })).message, /hết hạn hoặc đã hủy/)
  await until(() => !f.sup.bots.includes('telegram'), 'the gate goes when nobody needs it')
  assert.deepEqual(readOwnerSettings(f.home).data, {})

  // Cut off in the middle: the next start clears it away.
  await f.first()
  assert.equal(f.dirs().length, 1)
  const file = join(f.home, 'telegram-dang-nhap.json'), step = readFileSync(file)
  await f.sup.close()
  writeFileSync(file, step)
  await f.start()
  assert.deepEqual([f.dirs(), existsSync(file)], [[], false])
})

test('an account is never connected twice and a name stays with its account', async t => {
  const f = await setup(t), other = { ...ACCOUNT, id: 700200, username: '', ten: 'Tài khoản hai', phone: '+84900445566', mat_khau: null }
  f.tg.account(other)
  assert.equal((await f.login()).buoc, 'xong')
  const twice = await f.login('tg-hai')
  assert.match(twice.message, /@chu_shop đã được kết nối dưới tên "tg"/)
  assert.equal(f.tg.did('dang-xuat').length, 1, 'the login that is not wanted is ended at Telegram')
  assert.match((await f.login('tg', other)).message, /đã dùng cho một tài khoản hoặc bot khác/)
  assert.deepEqual([f.dirs(), Object.keys(readOwnerSettings(f.home).data.ket_noi)], [['tg'], ['tg']])
  // The same account again, for example after Telegram ended the session: the inbox stays, the old session goes.
  const inbox = statSync(join(f.home, 'ket-noi', 'tg', 'hop-thu.sqlite')).ino
  assert.equal((await f.login()).buoc, 'xong')
  assert.equal(statSync(join(f.home, 'ket-noi', 'tg', 'hop-thu.sqlite')).ino, inbox)
  assert.equal(f.tg.did('dang-xuat').length, 3)
  assert.equal((await f.act('ket-noi-kiem', { ten: 'tg' })).trang_thai, 'ok')
  // An account without a username has a code to send and no link.
  assert.equal((await f.login('tg-hai', other)).buoc, 'xong')
  const report = await f.act('bao-cao-chon', { ket_noi: 'tg-hai' })
  assert.equal(report.url, null)
  assert.ok(report.ma.length >= 16)
  f.tg.clean()
})

test('removing logs out of Telegram first; when that fails the files still go and the Owner is told', async t => {
  const f = await setup(t)
  await f.login()
  f.team.setChannel('owner', { ma: `tg:${GROUP}`, du_an: 'demo', bat: true })
  f.tg.write('Chào', { chat: PERSON, loai: 'rieng', nguoi: PERSON })
  const { ma } = await f.act('bao-cao-chon', { ket_noi: 'tg' })
  await wait(1300)
  f.tg.write(ma, { chat: PERSON, loai: 'rieng', nguoi: PERSON })
  await until(async () => (await f.view()).bao_cao, 'the reports have a place')
  const report = await f.act('bao-cao-thu')
  assert.equal(report.da_gui, true, report.message)
  assert.match(f.tg.sent().at(-1).noi_dung, /Tin thử/)

  const gone = await f.act('ket-noi-go', { ten: 'tg' })
  assert.deepEqual([gone.ok, gone.da_dang_xuat, gone.tat_bao_cao, gone.huong_dan], [true, true, true, null], gone.message)
  assert.equal(f.tg.did('dang-xuat').length, 1)
  assert.deepEqual([f.dirs(), (await f.view()).ket_noi, (await f.view()).bao_cao, f.team.channels()[0].bat], [[], [], null, false])
  await until(() => !f.sup.bots.includes('telegram'), 'the gate is gone')

  await f.login()
  await until(async () => (await f.act('ket-noi-kiem', { ten: 'tg' })).trang_thai === 'ok', 'connected again')
  f.tg.fail({ log_out: { loai: 'ConnectionError', lan: 9 } })
  const left = await f.act('ket-noi-go', { ten: 'tg' })
  assert.equal(left.da_dang_xuat, false, left.message)
  assert.match(left.huong_dan, /Thiết bị/)
  assert.deepEqual([f.dirs(), (await f.view()).ket_noi], [[], []])
  assert.match((await f.act('ket-noi-go', { ten: 'tg' })).message, /Không tìm thấy/)
  f.tg.clean()
})

test('kenh-quet scans real Telegram groups only, excludes private chats and broadcast channels, and records unassigned groups', async t => {
  const f = await setup(t)
  assert.match((await f.act('kenh-quet')).message, /Chưa có tài khoản Telegram thật/)
  await f.login()
  await until(async () => (await f.act('ket-noi-kiem', { ten: 'tg' })).trang_thai === 'ok', 'connected')
  f.team.setChannel('owner', { ma: `tg:${GROUP}`, du_an: 'demo', bat: true })
  writeFileSync(join(f.tg.host, 'nhom.json'), JSON.stringify([
    { cua: ACCOUNT.id, chat: GROUP, ten: 'Nhóm Đã Gán', loai: 'nhom' },
    { cua: ACCOUNT.id, chat: -1001000000999, ten: 'Nhóm Thử Microbig', loai: 'nhom' },
    { cua: ACCOUNT.id, chat: -4400, ten: 'Nhóm Nhỏ Nội Bộ', loai: 'nhom' },
    { cua: ACCOUNT.id, chat: PERSON, ten: 'RIENG-KHONG-DUOC-LO', loai: 'rieng' },
    { cua: ACCOUNT.id, chat: -1001000000888, ten: 'KENH-PHAT-KHONG-DUOC-LO', loai: 'kenh' },
  ]))
  const scanned = await f.act('kenh-quet')
  assert.equal(scanned.ok, true, scanned.message)
  assert.deepEqual(scanned.loi, [])
  assert.deepEqual(scanned.nhom, [
    { ma: 'tg:-4400', ten: 'Nhóm Nhỏ Nội Bộ', ket_noi: 'tg', da_gan: false },
    { ma: 'tg:-1001000000999', ten: 'Nhóm Thử Microbig', ket_noi: 'tg', da_gan: false },
    { ma: `tg:${GROUP}`, ten: 'Nhóm Đã Gán', ket_noi: 'tg', da_gan: true },
  ])
  const unseen = f.team.unassignedChannels().map(({ ma, ten }) => ({ ma, ten })).sort((a, b) => a.ma.localeCompare(b.ma))
  assert.deepEqual(unseen, [
    { ma: 'tg:-1001000000999', ten: 'Nhóm Thử Microbig' },
    { ma: 'tg:-4400', ten: 'Nhóm Nhỏ Nội Bộ' },
  ])
  assert.deepEqual(holding(f.home, ['RIENG-KHONG-DUOC-LO', 'KENH-PHAT-KHONG-DUOC-LO']), [])
  const outside = f.replies.join('\n') + f.said.join('\n')
  assert.ok(!outside.includes('RIENG-KHONG-DUOC-LO') && !outside.includes('KENH-PHAT-KHONG-DUOC-LO'))
  f.tg.clean()
})
