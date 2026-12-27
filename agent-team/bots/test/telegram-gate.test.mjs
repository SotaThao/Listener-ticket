// Real Telegram accounts: the gate, its Python program and the connection Listener uses (#140, points 1 to 5 and 9).
import assert from 'node:assert/strict'
import { execFileSync, spawn } from 'node:child_process'
import { existsSync, readFileSync, statSync } from 'node:fs'
import { createConnection } from 'node:net'
import { join } from 'node:path'
import { test } from 'node:test'
import { setTimeout as wait } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { createReportChallenge, readOwnerSettings, updateOwnerSettings, writeOwnerSettings } from '../../core/settings.mjs'
import { openTeam } from '../../core/team.mjs'
import { readStates } from '../../core/telegram-user.mjs'
import { askGate, gateAddress, telegramUser } from '../channels/telegram-user.mjs'
import { context } from '../context.mjs'
import { receive } from '../listener.mjs'
import { connect } from '../run.mjs'
import { runTelegramGate } from '../telegram-gate.mjs'
import { png } from './support.mjs'
import { ACCOUNT, fakeTelegram, GROUP, holding, OTHER, PERSON, SECRETS, until, walk } from './telegram-user-support.mjs'

const RUN = fileURLToPath(new URL('../run.mjs', import.meta.url))
process.env.AGENT_TEAM_TG_POLL_SECONDS = '1'

/** One connected account `tg` with the group assigned, and the gate in this process. */
async function setup(t, { channels = [{ ma: `tg:${GROUP}`, du_an: 'demo', bat: true }] } = {}) {
  const tg = fakeTelegram(t), team = openTeam(join(tg.home, 'team.sqlite')), said = []
  tg.later(() => team.close())
  writeOwnerSettings(tg.home, { ket_noi: { tg: await tg.session('tg') } })
  for (const channel of channels) team.setChannel('owner', channel)
  const ctx = { home: tg.home, team }
  const start = async () => {
    const gate = await runTelegramGate({ file: tg.file, home: tg.home, team, log: text => said.push(text) })
    tg.later(() => gate.close())
    return gate
  }
  const connection = connect({ home: tg.home, ket_noi: readOwnerSettings(tg.home).data.ket_noi }, team).tg
  const queue = () => team.incoming(`tg:${GROUP}`, 'moi')
  /** Listener's own round, until `check` holds. */
  const listen = (check, label) => until(async () => { await receive(ctx, 'tg', connection); return check() }, label)
  return { ...tg, tg, team, ctx, said, start, connection, queue, listen }
}

test('messages of the assigned group reach the queue of Listener with picture and answer, and nothing else does', async t => {
  const f = await setup(t), picture = png(3, 8, 8)
  await f.start()
  f.tg.write('Ảnh sản phẩm bị méo')
  f.tg.write('Đây là ảnh', { anh: picture.toString('base64'), tra_loi: 101 })
  f.tg.write('Trong chủ đề', { tra_loi: 1, chu_de: true })
  f.tg.write('Xem trang này', { xem_truoc: true })
  f.tg.write('Tôi trả lời', { nguoi: ACCOUNT.id, ra: true })
  f.tg.write('Tin tự động', { nguoi: 990, bot: true })
  f.tg.write('Tin tự động chưa rõ người gửi', { nguoi: 990, bot: true, thieu: true })
  f.tg.write('Khách chưa rõ tên', { thieu: true })
  await f.listen(() => f.queue().length >= 5, 'five messages')
  assert.deepEqual(f.queue().map(({ noi_dung, tra_loi, nguoi, anh }) => [noi_dung, tra_loi, nguoi, anh.length]), [
    ['Ảnh sản phẩm bị méo', null, '4201', 0], ['Đây là ảnh', '101', '4201', 1], ['Trong chủ đề', null, '4201', 0], ['Xem trang này', null, '4201', 0], ['Khách chưa rõ tên', null, '4201', 0]])
  assert.ok(readFileSync(join(f.home, 'anh', f.queue()[1].anh[0])).equals(picture))
  // Taken over by Listener: the inbox of the gate is empty again.
  await receive(f.ctx, 'tg', f.connection)
  assert.deepEqual(holding(join(f.home, 'ket-noi'), ['Ảnh sản phẩm bị méo', 'Khách chưa rõ tên']), [])
  f.tg.clean()
})

test('a private chat or broadcast channel nobody assigned leaves no trace anywhere, and a group only its names', async t => {
  const f = await setup(t, { channels: [] })
  const gate = await f.start()
  const secret = ['RIENG-NOI-DUNG', 'RIENG-TEN-NGUOI', String(PERSON), 'KENH-NOI-DUNG', 'KENH-PHAT-TEN', '1000000777', 'NHOM-NOI-DUNG']
  f.tg.write('RIENG-NOI-DUNG', { chat: PERSON, loai: 'rieng', nguoi: PERSON, ten_nguoi: 'RIENG-TEN-NGUOI', anh: png(1, 8, 8).toString('base64') })
  f.tg.write('RIENG-NOI-DUNG', { chat: PERSON, loai: 'rieng', nguoi: PERSON, ten_nguoi: 'RIENG-TEN-NGUOI', thieu: true })
  f.tg.write('KENH-NOI-DUNG', { chat: -1001000000777, loai: 'kenh', ten_chat: 'KENH-PHAT-TEN', nguoi: -1001000000777 })
  f.tg.write('KENH-NOI-DUNG', { chat: -1001000000777, loai: 'kenh', ten_chat: 'KENH-PHAT-TEN', nguoi: -1001000000777, thieu: true })
  f.tg.write('NHOM-NOI-DUNG', { chat: OTHER, ten_chat: 'Nhóm Lạ' })
  f.tg.write('NHOM-NOI-DUNG', { chat: -4400, ten_chat: 'Nhóm Nhỏ', nguoi: 4202, ten_nguoi: 'Khách B', thieu: true })
  await f.listen(() => f.team.unassignedChannels().length === 2, 'two groups')
  assert.deepEqual(f.team.unassignedChannels().map(({ ma, ten, loai, nguoi_thay }) => [ma, ten, loai, nguoi_thay]).sort(),
    [[`tg:${OTHER}`, 'Nhóm Lạ', 'nhom', [{ ma: '4201', ten: 'Khách A' }]], ['tg:-4400', 'Nhóm Nhỏ', 'nhom', [{ ma: '4202', ten: 'Khách B' }]]].sort())
  await wait(1200) // the library saves its session meanwhile
  assert.deepEqual(holding(f.home, secret), [])
  await gate.close()
  assert.deepEqual(holding(f.home, secret), [])
  assert.ok(!secret.some(text => f.said.join('\n').includes(text)))
  f.tg.clean()
})

test('a group counts within seconds after it was assigned, and no longer once it is switched off', async t => {
  const f = await setup(t, { channels: [] })
  await f.start()
  f.tg.write('Trước khi gán')
  await f.listen(() => f.team.unassignedChannels().length, 'the group is seen')
  f.team.setChannel('owner', { ma: `tg:${GROUP}`, du_an: 'demo', bat: true })
  await wait(1500)
  f.tg.write('Sau khi gán')
  await f.listen(() => f.queue().length, 'the first message')
  f.team.setChannel('owner', { ma: `tg:${GROUP}`, du_an: 'demo', bat: false })
  await wait(1500)
  f.tg.write('SAU-KHI-TAT')
  await receive(f.ctx, 'tg', f.connection)
  assert.deepEqual(f.queue().map(message => message.noi_dung), ['Sau khi gán'])
  assert.deepEqual(holding(f.home, ['SAU-KHI-TAT', 'Trước khi gán']), [])
})

test('what came while the program was gone or was cut off is neither lost nor doubled', async t => {
  const f = await setup(t)
  let gate = await f.start()
  f.tg.write('Tin 1')
  await f.listen(() => f.queue().length === 1, 'the first')
  await gate.close()
  f.tg.write('Tin 2 khi đang tắt')
  gate = await f.start()
  // Written down by the program and not asked for yet: it is still there for the next one.
  f.tg.write('Tin 3 chưa ai lấy')
  await until(() => holding(join(f.home, 'ket-noi'), ['Tin 3 chưa ai lấy']).length, 'in the inbox')
  await gate.close()
  // The library saves how far it got only now and then. After a hard end it brings some messages again.
  const { DatabaseSync } = await import('node:sqlite'), db = new DatabaseSync(join(f.home, 'ket-noi', 'tg', 'phien.session'))
  db.exec('UPDATE update_state SET pts = 0 WHERE id = 0')
  db.close()
  gate = await f.start()
  f.tg.write('Tin 4')
  await f.listen(() => f.queue().length >= 4, 'all of them')
  await wait(300)
  await receive(f.ctx, 'tg', f.connection)
  assert.deepEqual(f.queue().map(message => message.noi_dung), ['Tin 1', 'Tin 2 khi đang tắt', 'Tin 3 chưa ai lấy', 'Tin 4'])
  f.tg.clean()
})

test('an inbox made anew goes on above the number Listener already has', async t => {
  const f = await setup(t)
  let gate = await f.start()
  f.tg.write('Trước')
  await f.listen(() => f.queue().length === 1, 'the first')
  await gate.close()
  const { rmSync } = await import('node:fs')
  rmSync(join(f.home, 'ket-noi', 'tg', 'hop-thu.sqlite'))
  gate = await f.start()
  f.tg.write('Sau')
  await f.listen(() => f.queue().length === 2, 'the second')
})

test('a message whose picture takes long keeps its project, its place and its order', async t => {
  const f = await setup(t)
  await f.start()
  f.tg.hold(true)
  f.tg.write('Có ảnh', { anh: png(2, 8, 8).toString('base64') })
  f.tg.write('Đến sau')
  // Its address is told while the picture is still on the way, so where it belongs is decided now.
  await until(async () => { await receive(f.ctx, 'tg', f.connection); return Object.keys(f.team.cursor('tg', { withRetry: true }).retry?.projects ?? {}).length === 2 }, 'both are routed')
  assert.equal(f.queue().length, 0)
  f.team.setChannel('owner', { ma: `tg:${GROUP}`, du_an: 'demo', bat: false })
  await wait(1300)
  f.tg.hold(false)
  await f.listen(() => f.queue().length === 2, 'both')
  assert.deepEqual(f.queue().map(({ noi_dung, anh }) => [noi_dung, anh.length]), [['Có ảnh', 1], ['Đến sau', 0]])
})

test('a picture that cannot be fetched is said in the text after three tries', async t => {
  const f = await setup(t)
  f.tg.fail({ download: { loai: 'FileReferenceExpiredError', code: 400, lan: 9 } })
  await f.start()
  f.tg.write('Ảnh hỏng', { anh: 'AAAA' })
  f.tg.write('Quá lớn', { anh: 'AAAA', co: 11 << 20 })
  await f.listen(() => f.queue().length === 2, 'both')
  assert.deepEqual(f.queue().map(message => message.noi_dung), ['Ảnh hỏng\n(Thiếu ảnh: Không tải được ảnh)', 'Quá lớn\n(Thiếu ảnh: Ảnh không hợp lệ)'])
})

test('only an assigned chat or the place of the reports may be written to, whoever asks', async t => {
  const f = await setup(t, { channels: [{ ma: `tg:${GROUP}`, du_an: 'demo', bat: true }, { ma: `tg:${OTHER}`, du_an: 'demo', bat: true, chi_doc: true }] })
  await f.start()
  f.tg.write('Chào', {})
  f.tg.write('Chào', { chat: OTHER })
  f.tg.write('Chào', { chat: PERSON, loai: 'rieng', nguoi: PERSON })
  await f.listen(() => f.queue().length, 'the account knows the chats')

  assert.match(await f.connection.send(String(GROUP), '**Xong** https://vi-du.example', '101'), /^9\d+$/)
  await f.connection.send(String(GROUP), 'x'.repeat(5000))
  const [first, second] = f.tg.sent()
  assert.deepEqual(first, { chat: GROUP, noi_dung: '**Xong** https://vi-du.example', tra_loi: 101, parse_mode: null, link_preview: false })
  assert.equal(second.noi_dung.length, 4096)

  for (const place of [String(PERSON), String(OTHER), '-1001000000999', '@ai_do', '+84900000001', 'me', `${GROUP} `]) {
    await assert.rejects(f.connection.send(place, 'Không được'), error => error.sent === false && error.never === true && /không được gửi/.test(error.message), place)
  }
  // The place of the reports is allowed as soon as it is chosen, and only while it is.
  updateOwnerSettings(f.home, data => ({ ...data, bao_cao: { ket_noi: 'tg', den: String(PERSON), gio: 18 } }))
  await f.connection.send(String(PERSON), 'Báo cáo')
  updateOwnerSettings(f.home, data => ({ ...data, bao_cao: null }))
  await assert.rejects(f.connection.send(String(PERSON), 'Không được'), { sent: false, never: true })
  // Assigned by hand, but the account is not in it: nothing new is opened.
  f.team.setChannel('owner', { ma: 'tg:-1001000000888', du_an: 'demo', bat: true })
  await assert.rejects(f.connection.send('-1001000000888', 'Lạ'), { sent: false, never: true })
  assert.equal(f.tg.sent().length, 3)
})

test('sending says what is sure: refused, not reached, or unclear, and FloodWait is waited out', async t => {
  const f = await setup(t)
  let gate = await f.start()
  f.tg.write('Chào')
  await f.listen(() => f.queue().length, 'connected')
  const send = () => f.connection.send(String(GROUP), 'Tin gửi')

  f.tg.fail({ send: { loai: 'ChatWriteForbiddenError', code: 403 } })
  await assert.rejects(send(), error => error.sent === false && error.never === true && !/LOI-CO-BI-MAT/.test(error.message))
  f.tg.fail({ get_me: { loai: 'ConnectionError' } })
  await assert.rejects(send(), error => error.sent === false && error.never === undefined)
  assert.equal(f.tg.sent().length, 0)
  // It went out and the answer was lost. Nobody may say that it did not arrive, and nobody sends it again.
  f.tg.fail({ sau_gui: { loai: 'ConnectionError' } })
  await assert.rejects(send(), error => error.sent === undefined && error.never === undefined && /Chưa rõ/.test(error.message))
  assert.equal(f.tg.sent().length, 1)
  // The message that is answered is gone: the text still arrives.
  f.tg.fail({ send: { loai: 'MessageIdInvalidError', code: 400 } })
  await f.connection.send(String(GROUP), 'Tin gửi', '5')
  assert.equal(f.tg.sent().at(-1).tra_loi, null)

  f.tg.fail({ send: { loai: 'FloodWaitError', giay: 6, code: 420 } })
  const from = Date.now()
  await assert.rejects(send(), error => error.sent === false && error.cho === 6 && /chờ 6 giây/.test(error.message))
  assert.ok(readStates(f.home).tg.cho_den > from + 5000, 'the page shows until when')
  await assert.rejects(send(), error => error.sent === false && error.cho > 0)
  await gate.close() // also after a restart nothing is tried early
  gate = await f.start()
  await until(async () => { try { await send(); return true } catch (error) { assert.equal(error.sent, false); return false } }, 'sent in the end')
  assert.ok(Date.now() - from >= 6000)
  assert.equal(f.tg.sent().length, 3)
})

test('Listener and Điều phối share one session, and no key or name of anybody is seen from outside', async t => {
  const f = await setup(t)
  await f.start()
  f.tg.write('Chào')
  // A second program, as Điều phối is one, sends while this one waits for messages.
  updateOwnerSettings(f.home, data => ({ ...data, bao_cao: { ket_noi: 'tg', den: String(GROUP), gio: 18 } }))
  await f.listen(() => f.queue().length, 'connected')
  const code = `import { telegramUser } from ${JSON.stringify(new URL('../channels/telegram-user.mjs', import.meta.url).href)}
    console.log(await telegramUser('tg', { home: process.argv[1] }).send('${GROUP}', 'Từ tiến trình khác'))`
  const waiting = f.connection.receive(f.team.cursor('tg'))
  const child = spawn(process.execPath, ['--input-type=module', '-e', code, f.home], { stdio: ['ignore', 'pipe', 'inherit'] })
  let out = ''
  child.stdout.on('data', data => { out += data })
  await new Promise(done => child.on('close', done))
  await waiting
  assert.match(out, /^9\d+\s*$/)
  assert.equal(new Set(f.tg.did('mo').map(line => line.tien_trinh)).size, 1)
  f.tg.clean()

  if (process.platform !== 'win32') {
    assert.equal(statSync(gateAddress(f.home)).mode & 0o777, 0o600)
    for (const file of walk(join(f.home, 'ket-noi'))) assert.equal(statSync(file).mode & 0o077, 0, file)
    assert.equal(statSync(join(f.home, 'ket-noi', 'tg')).mode & 0o777, 0o700)
    const processes = execFileSync('ps', ['-eo', 'args'], { encoding: 'utf8' })
    assert.ok(processes.includes('telegram_user.py') && !SECRETS.some(secret => processes.includes(secret)))
  }
})

test('the gate says no to anything it does not know, and a path too long for a socket is said clearly', async t => {
  const f = await setup(t)
  await f.start()
  await assert.rejects(askGate(f.home, { lenh: 'constructor' }), /không có lệnh này/)
  const raw = await new Promise(done => {
    let text = ''
    const socket = createConnection(gateAddress(f.home)).on('data', data => { text += data }).on('close', () => done(text))
    socket.write('khong phai json\n')
  })
  assert.equal(JSON.parse(raw).ok, false)
  if (process.platform !== 'win32') assert.throws(() => gateAddress('/' + 'd'.repeat(100)), /dài quá 100 byte/)
})

test('when the Python program dies the gate ends too, and nothing is left running', async t => {
  const f = await setup(t), pids = () => f.tg.did('mo').map(line => line.tien_trinh)
  const start = () => {
    const child = spawn(process.execPath, [RUN, f.file, 'telegram'], { stdio: ['ignore', 'pipe', 'pipe', 'ipc'], env: { ...process.env, AGENT_TEAM_SUPERVISED: '1' } })
    let said = ''
    child.stderr.on('data', data => { said += data })
    child.over = new Promise(done => child.on('exit', code => done({ code, said })))
    f.tg.later(() => { child.kill('SIGKILL') })
    return child
  }
  // One that has ended and that nobody has asked about yet still has its number on Linux.
  const alive = pid => { try { process.kill(pid, 0); return !(process.platform === 'linux' && /\) Z /.test(readFileSync(`/proc/${pid}/stat`, 'utf8'))) } catch { return false } }
  let gate = start()
  await until(() => pids().length === 1, 'the session is open')
  process.kill(pids()[0], 'SIGKILL')
  const { code, said } = await gate.over
  assert.equal(code, 1)
  assert.match(said, /Chương trình Telegram kết thúc/)
  // The gate is cut off: the program sees its stdin close and goes as well. The next one waits for that and never opens it twice.
  gate = start()
  await until(() => pids().length === 2, 'open again')
  gate.kill('SIGKILL')
  gate = start()
  await until(() => pids().length === 3, 'and once more')
  await until(() => !alive(pids()[1]), 'the one before is gone')
  // Told to stop, as the supervisor does it.
  gate.send({ lenh: 'dung' })
  assert.equal((await gate.over).code, 0)
  await until(() => !alive(pids()[2]), 'the last is gone')
  assert.equal(existsSync(gateAddress(f.home) ?? join(f.home, 'khong-co')), false)
  f.tg.clean()
})

test('a session Telegram has ended is said on the page and holds up no other connection', async t => {
  const f = await setup(t), { rmSync } = await import('node:fs')
  await f.start()
  f.tg.write('Chào')
  await f.listen(() => f.queue().length, 'connected')
  rmSync(join(f.host, 'phien'), { recursive: true })
  await until(() => /đăng xuất hoặc thu hồi/.test(readStates(f.home).tg?.loi ?? ''), 'said')
  await assert.rejects(receive(f.ctx, 'tg', f.connection), /đăng xuất hoặc thu hồi/)
  assert.match(f.team.connectionError('tg'), /đăng xuất hoặc thu hồi/)
  await assert.rejects(f.connection.send(String(GROUP), 'Tin'), { sent: false, ma: 'mat-phien' })
})

test('a private chat is only read to compare a waiting code, and the right one becomes the place of the reports', async t => {
  const f = await setup(t)
  await f.start()
  const say = text => f.tg.write(text, { chat: PERSON, loai: 'rieng', nguoi: PERSON, ten_nguoi: 'Chủ hằng ngày' })
  say('KHONG-CO-MA-NAO-DANG-CHO')
  const made = createReportChallenge(f.home, { ket_noi: 'tg', ten_bot: 'chu_shop', loai: 'telegram-user' })
  assert.equal(made.url, `https://t.me/chu_shop?text=${made.ma}`)
  assert.equal(createReportChallenge(f.home, { ket_noi: 'tg', ten_bot: '', loai: 'telegram-user' }).url, null)
  assert.throws(() => createReportChallenge(f.home, { ket_noi: 'tg', ten_bot: '' }), /Chưa rõ tên bot/)
  const { ma } = createReportChallenge(f.home, { ket_noi: 'tg', ten_bot: 'chu_shop', loai: 'telegram-user' })
  await wait(1500)
  say('SAI-MA-HOAN-TOAN-1234567')
  say(made.ma) // of before: only the last one counts
  await receive(f.ctx, 'tg', f.connection)
  assert.equal(readOwnerSettings(f.home).data.bao_cao, undefined)
  assert.deepEqual(holding(f.home, ['KHONG-CO-MA', 'SAI-MA-HOAN', made.ma, 'Chủ hằng ngày', String(PERSON)]), [])
  say(` ${ma}\n`)
  await f.listen(() => readOwnerSettings(f.home).data.bao_cao, 'chosen')
  assert.deepEqual(readOwnerSettings(f.home).data.bao_cao, { ket_noi: 'tg', den: String(PERSON), gio: 18, ten_den: 'Chủ hằng ngày' })
  assert.deepEqual(f.tg.sent().map(message => [message.chat, message.noi_dung]), [[PERSON, 'Đã xác nhận: cuộc trò chuyện này sẽ nhận báo cáo từ Agent system.']])
  assert.deepEqual(holding(f.home, [ma]), [])
  assert.equal(f.team.incoming(`tg:${PERSON}`, 'moi').length, 0)
})
