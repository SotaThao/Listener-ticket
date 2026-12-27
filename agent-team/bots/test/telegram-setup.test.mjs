// Telegram connections, unassigned chats, and report destination setup (#140 part C).
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { EventEmitter } from 'node:events'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { createReportChallenge, readOwnerSettings, reportPendingFile, verifyAndConsumeReportChallenge } from '../../core/settings.mjs'
import { openTeam } from '../../core/team.mjs'
import { telegramBot } from '../channels/telegram-bot.mjs'
import { context } from '../context.mjs'
import { receive } from '../listener.mjs'
import { startSupervisor } from '../supervisor.mjs'

const OWNER = fileURLToPath(new URL('../../core/owner.mjs', import.meta.url))

function noopSpawn() {
  const child = new EventEmitter()
  child.connected = true
  child.send = () => { queueMicrotask(() => child.emit('exit', 0, null)) }
  child.kill = () => { queueMicrotask(() => child.emit('exit', 0, 'SIGTERM')) }
  return child
}

async function fakeTelegramServer(t, handler) {
  const calls = []
  const server = createServer((req, res) => {
    let raw = ''
    req.setEncoding('utf8')
    req.on('data', d => { raw += d })
    req.on('end', () => {
      const match = /^\/bot([^/]+)\/(\w+)$/.exec(req.url || '')
      const body = raw ? JSON.parse(raw) : {}
      const info = { token: match?.[1] || '', method: match?.[2] || '', body }
      calls.push(info)
      const out = handler(info) || { status: 404, body: { ok: false } }
      res.writeHead(out.status ?? 200, { 'Content-Type': 'application/json' })
      res.end(JSON.stringify(out.body))
    })
  })
  await new Promise(done => server.listen(0, '127.0.0.1', done))
  t.after(() => { server.closeAllConnections(); server.close() })
  return { url: `http://127.0.0.1:${server.address().port}`, calls }
}

async function setupEnv(t, tgApiUrl) {
  const root = mkdtempSync(join(tmpdir(), 'tg-setup-'))
  const home = join(root, 'home')
  const settingsFile = join(root, 'settings.json')
  const dbFile = join(home, 'team.sqlite')
  mkdirSync(home, { recursive: true })
  writeFileSync(settingsFile, JSON.stringify({ home }))
  const prevApi = process.env.AGENT_TEAM_TELEGRAM_API
  process.env.AGENT_TEAM_TELEGRAM_API = tgApiUrl
  const sup = await startSupervisor(settingsFile, { spawn: noopSpawn, pollReqMs: 25, heartbeatMs: 1000, watchMs: 10000 })
  const team = openTeam(dbFile)
  t.after(async () => {
    if (prevApi === undefined) delete process.env.AGENT_TEAM_TELEGRAM_API
    else process.env.AGENT_TEAM_TELEGRAM_API = prevApi
    await sup.close()
    team.close()
    rmSync(root, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 })
  })
  const runOwner = request => new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [OWNER, dbFile], { windowsHide: true })
    let stdout = '', stderr = ''
    child.stdout.setEncoding('utf8').on('data', d => { stdout += d })
    child.stderr.setEncoding('utf8').on('data', d => { stderr += d })
    child.on('error', reject)
    child.on('close', status => {
      try {
        assert.equal(status, 0, stderr)
        resolve({ stdout, stderr, json: JSON.parse(stdout) })
      } catch (e) { reject(e) }
    })
    child.stdin.end(JSON.stringify(request))
  })
  const act = (action, data = {}) => runOwner({ op: 'do', action, id: null, seen: null, data, actor: 'admin' })
  return { root, home, dbFile, team, sup, runOwner, act }
}

test('ket-noi-them validates token, webhook, privacy, duplicate bot, a name that stays with its bot, a busy Telegram, check, and remove', async t => {
  const tokA = '100001:AAFakeBotATokenSecret1234567890'
  const tokA2 = '100001:AAFakeBotANewTokenSecret98765432'
  const tokB = '200002:AAFakeBotBTokenSecret1234567890'
  const tokHook = '300003:AAFakeWebhookBotSecret123456789'
  const tokBad = '400004:AAFakeInvalidTokenSecret1234567'
  let botARevoked = false
  let busy = 0

  const tg = await fakeTelegramServer(t, ({ token, method }) => {
    if (busy) return { status: busy, body: { ok: false } }
    if (token === tokBad || (token === tokA2 && botARevoked)) return { status: 401, body: { ok: false } }
    if (token === tokHook) {
      if (method === 'getMe') return { body: { ok: true, result: { id: 300003, username: 'hook_bot', can_read_all_group_messages: true } } }
      if (method === 'getWebhookInfo') return { body: { ok: true, result: { url: 'https://other.example/hook' } } }
    }
    if (token === tokA || token === tokA2) {
      if (method === 'getMe') return { body: { ok: true, result: { id: 100001, username: 'alpha_bot', can_read_all_group_messages: false } } }
      if (method === 'getWebhookInfo') return { body: { ok: true, result: { url: '' } } }
    }
    if (token === tokB) {
      if (method === 'getMe') return { body: { ok: true, result: { id: 200002, username: 'beta_bot', can_read_all_group_messages: true } } }
      if (method === 'getWebhookInfo') return { body: { ok: true, result: { url: '' } } }
    }
    return { status: 404, body: { ok: false } }
  })

  const f = await setupEnv(t, tg.url)

  // Invalid token -> refused, nothing saved.
  const badRes = await f.act('ket-noi-them', { ten: 'tg-bad', token: tokBad })
  assert.equal(badRes.json.ok, false)
  assert.match(badRes.json.message, /Token Telegram không đúng/)
  assert.equal(existsSync(join(f.home, 'ket-noi', 'tg-bad.token')), false)

  // Webhook active -> refused, nothing saved.
  const hookRes = await f.act('ket-noi-them', { ten: 'tg-hook', token: tokHook })
  assert.equal(hookRes.json.ok, false)
  assert.match(hookRes.json.message, /webhook.*hệ thống khác dùng/)
  assert.equal(existsSync(join(f.home, 'ket-noi', 'tg-hook.token')), false)

  // Valid token with privacy still ON -> saved with 0600 and returns /setprivacy guide.
  const okA = await f.act('ket-noi-them', { ten: 'tg-chinh', token: tokA })
  assert.equal(okA.json.ok, true)
  assert.equal(okA.json.ket_qua.ten_bot, 'alpha_bot')
  assert.equal(okA.json.ket_qua.canh_bao_privacy, true)
  assert.match(okA.json.ket_qua.huong_dan_privacy, /\/setprivacy/)
  assert.ok(!okA.stdout.includes(tokA), 'token never appears in Admin response')
  const tokPath = join(f.home, 'ket-noi', 'tg-chinh.token')
  assert.equal(readFileSync(tokPath, 'utf8').trim(), tokA)
  if (process.platform !== 'win32') assert.equal(statSync(tokPath).mode & 0o777, 0o600)

  // Same bot cannot be connected twice under a second name.
  const dup = await f.act('ket-noi-them', { ten: 'tg-hai', token: tokA2 })
  assert.equal(dup.json.ok, false)
  assert.match(dup.json.message, /đã được kết nối dưới tên "tg-chinh"/)

  // Replacing token for same name & same bot succeeds directly.
  const sameBot = await f.act('ket-noi-them', { ten: 'tg-chinh', token: tokA2 })
  assert.equal(sameBot.json.ok, true)
  assert.equal(readFileSync(tokPath, 'utf8').trim(), tokA2)

  // Another bot numbers its messages for itself, so it never takes over a name. Nothing of the old one is touched.
  const diffBot = await f.act('ket-noi-them', { ten: 'tg-chinh', token: tokB })
  assert.equal(diffBot.json.ok, false)
  assert.match(diffBot.json.message, /đã dùng cho một bot khác/)
  assert.equal(readFileSync(tokPath, 'utf8').trim(), tokA2)

  // Telegram is busy or broken: the token is not called wrong, and the connection keeps working.
  busy = 429
  assert.match((await f.act('ket-noi-kiem', { ten: 'tg-chinh' })).json.message, /chưa trả lời được/)
  busy = 500
  assert.match((await f.act('ket-noi-them', { ten: 'tg-moi', token: tokB })).json.message, /chưa trả lời được/)
  busy = 0
  assert.equal(f.team.connectionError('tg-chinh'), null)

  // Check connection while token is revoked -> reports broken.
  botARevoked = true
  const brokenCheck = await f.act('ket-noi-kiem', { ten: 'tg-chinh' })
  assert.equal(brokenCheck.json.ok, true)
  assert.equal(brokenCheck.json.ket_qua.trang_thai, 'hong')
  assert.match(f.team.connectionError('tg-chinh'), /Token Telegram không đúng/)

  // The right token of the same bot repairs it.
  botARevoked = false
  const repaired = await f.act('ket-noi-them', { ten: 'tg-chinh', token: tokA })
  assert.equal(repaired.json.ok, true)
  assert.equal(f.team.connectionError('tg-chinh'), null)

  // Check connection OK.
  const goodCheck = await f.act('ket-noi-kiem', { ten: 'tg-chinh' })
  assert.deepEqual([goodCheck.json.ok, goodCheck.json.ket_qua.trang_thai], [true, 'ok'])

  // Assign a channel and report on tg-chinh, then remove tg-chinh -> token deleted, channel disabled, report cleared.
  f.team.setChannel('owner', { ma: 'tg-chinh:-1001', du_an: 'demo', bat: true })
  const link = await f.act('bao-cao-chon', { ket_noi: 'tg-chinh' })
  const code = new URL(link.json.ket_qua.url).searchParams.get('start')
  assert.equal(verifyAndConsumeReportChallenge(f.home, { ket_noi: 'tg-chinh', payload: code, chatId: '777', chatName: 'Owner' }), true)
  assert.equal(readOwnerSettings(f.home).data.bao_cao.den, '777')

  const removed = await f.act('ket-noi-go', { ten: 'tg-chinh' })
  assert.equal(removed.json.ok, true)
  assert.equal(removed.json.ket_qua.tat_bao_cao, true)
  assert.equal(existsSync(tokPath), false)
  assert.equal(f.team.channels().find(c => c.ma === 'tg-chinh:-1001').bat, false)
  assert.equal(readOwnerSettings(f.home).data.bao_cao, null)

  // Removed or not, the name stays with its bot.
  assert.match((await f.act('ket-noi-them', { ten: 'tg-chinh', token: tokB })).json.message, /đã dùng cho một bot khác/)
  assert.equal((await f.act('ket-noi-them', { ten: 'tg-chinh', token: tokA })).json.ok, true)
})

test('unassigned chats store metadata without message text, cap at 50 newest, and expose sender IDs', async t => {
  const tok = '500005:AAFakeListenerToken123456789012'
  const secretPhrase = 'NOI_DUNG_BI_MAT_KHONG_DUOC_LUU_998877'
  let updates = []
  const tg = await fakeTelegramServer(t, ({ method }) => {
    if (method === 'getUpdates') return { body: { ok: true, result: updates.splice(0) } }
    return { body: { ok: true, result: { message_id: 1 } } }
  })
  const f = await setupEnv(t, tg.url)
  const ctx = context({ home: f.home, team: f.team })
  const bot = telegramBot('tg', { token: tok }, { api: tg.url })

  // Send 55 messages from 55 distinct unassigned groups/private chats.
  for (let i = 1; i <= 55; i++) {
    updates.push({
      update_id: i,
      message: {
        message_id: i,
        chat: i % 2 === 0
          ? { id: -1000 - i, type: 'supergroup', title: `Nhóm ${i}` }
          : { id: 2000 + i, type: 'private' },
        from: { id: 9000 + i, first_name: `Người ${i}`, is_bot: false },
        text: `${secretPhrase} #${i}`,
      },
    })
  }
  await receive(ctx, 'tg', bot)

  const seen = f.team.unassignedChannels()
  assert.equal(seen.length, 50, 'caps unassigned places at 50, dropping oldest')
  assert.equal(seen.some(c => c.ma === 'tg:2001'), false, 'oldest entries dropped')
  const newest = seen.find(c => c.ma === 'tg:-1054')
  assert.equal(newest.ten, 'Nhóm 54')
  assert.equal(newest.loai, 'nhom')
  assert.deepEqual(newest.nguoi_thay, [{ ma: '9054', ten: 'Người 54' }])
  const priv = seen.find(c => c.ma === 'tg:2055')
  assert.equal(priv.loai, 'rieng')
  assert.equal(priv.ten, 'Người 55')

  // Verify message text was NEVER saved anywhere in SQLite!
  for (const name of ['team.sqlite', 'team.sqlite-wal']) {
    const p = join(f.home, name)
    if (existsSync(p)) assert.ok(!readFileSync(p).toString('utf8').includes(secretPhrase), `${name} must not store unassigned message content`)
  }

  // Once assigned, it disappears from unassigned list.
  f.team.setChannel('owner', { ma: 'tg:-1054', du_an: 'demo' })
  assert.equal(f.team.unassignedChannels().some(c => c.ma === 'tg:-1054'), false)
})

test('report destination challenge is one-time hashed, rejects wrong/expired/reused/stranger starts, ignores /start as customer message, and supports hour/test/off', async t => {
  const tok = '600006:AAFakeReportBotToken12345678901'
  let updates = []
  const sentMessages = []
  const tg = await fakeTelegramServer(t, ({ method, body }) => {
    if (method === 'getMe') return { body: { ok: true, result: { id: 600006, username: 'bao_cao_bot', can_read_all_group_messages: true } } }
    if (method === 'getWebhookInfo') return { body: { ok: true, result: { url: '' } } }
    if (method === 'getUpdates') return { body: { ok: true, result: updates.splice(0) } }
    if (method === 'sendMessage') { sentMessages.push(body); return { body: { ok: true, result: { message_id: 500 + sentMessages.length } } } }
    return { status: 404, body: { ok: false } }
  })

  const f = await setupEnv(t, tg.url)
  await f.act('ket-noi-them', { ten: 'tg', token: tok })

  // Even if private chat is assigned as a channel, /start must NEVER become a customer message.
  f.team.setChannel('owner', { ma: 'tg:888', du_an: 'demo' })

  const linkRes = await f.act('bao-cao-chon', { ket_noi: 'tg' })
  assert.equal(linkRes.json.ok, true)
  const url = linkRes.json.ket_qua.url
  assert.match(url, /^https:\/\/t\.me\/bao_cao_bot\?start=[A-Za-z0-9_-]{20,}$/)
  const code = new URL(url).searchParams.get('start')

  // Plain code must NOT be stored on disk (only its hash).
  const pendingRaw = readFileSync(reportPendingFile(f.home), 'utf8')
  assert.ok(!pendingRaw.includes(code), 'challenge file stores hash only, never plaintext code')

  const ctx = context({ home: f.home, team: f.team })
  const bot = telegramBot('tg', { token: tok }, { api: tg.url })

  // Stranger messaging or sending wrong /start code is silently ignored.
  updates.push(
    { update_id: 1, message: { message_id: 10, chat: { id: 999, type: 'private' }, from: { id: 999, first_name: 'Stranger' }, text: 'hello' } },
    { update_id: 2, message: { message_id: 11, chat: { id: 999, type: 'private' }, from: { id: 999, first_name: 'Stranger' }, text: '/start wrongcode1234567890' } },
    { update_id: 3, message: { message_id: 12, chat: { id: -555, type: 'group', title: 'Group' }, from: { id: 888, first_name: 'Owner' }, text: `/start ${code}` } },
  )
  await receive(ctx, 'tg', bot)
  assert.equal(readOwnerSettings(f.home).data.bao_cao ?? null, null, 'wrong code and group /start must not set report destination')
  assert.equal(sentMessages.length, 0, 'invalid /start ignored silently')

  // Owner sends valid /start <code> in private chat -> sets bao_cao.den, sends confirmation, invalidates code, and is NOT saved as customer message.
  updates.push({
    update_id: 4,
    message: { message_id: 13, chat: { id: 888, type: 'private' }, from: { id: 888, first_name: 'Alex' }, text: `/start ${code}` },
  })
  await receive(ctx, 'tg', bot)
  assert.equal(readOwnerSettings(f.home).data.bao_cao.den, '888')
  assert.equal(existsSync(reportPendingFile(f.home)), false, 'challenge deleted after use')
  assert.equal(sentMessages.length, 1)
  assert.equal(sentMessages[0].chat_id, 888)
  assert.match(sentMessages[0].text, /xác nhận/i)
  assert.equal(f.team.incoming('tg:888', 'moi').length, 0, '/start must never become a customer message')

  // Reusing the same code from another user is ignored silently.
  updates.push({
    update_id: 5,
    message: { message_id: 14, chat: { id: 777, type: 'private' }, from: { id: 777, first_name: 'Attacker' }, text: `/start ${code}` },
  })
  await receive(ctx, 'tg', bot)
  assert.equal(readOwnerSettings(f.home).data.bao_cao.den, '888')
  assert.equal(sentMessages.length, 1)

  // Expired challenge is ignored silently.
  const exp = createReportChallenge(f.home, { ket_noi: 'tg', ten_bot: 'bao_cao_bot', now: Date.now() - 20 * 60 * 1000 })
  const expCode = new URL(exp.url).searchParams.get('start')
  assert.equal(verifyAndConsumeReportChallenge(f.home, { ket_noi: 'tg', payload: expCode, chatId: '777', now: Date.now() }), false)

  // bao-cao-gio: valid and invalid hours.
  assert.equal((await f.act('bao-cao-gio', { gio: 24 })).json.ok, false)
  assert.equal((await f.act('bao-cao-gio', { gio: -1 })).json.ok, false)
  assert.equal((await f.act('bao-cao-gio', { gio: 9 })).json.ok, true)
  assert.equal(readOwnerSettings(f.home).data.bao_cao.gio, 9)

  // bao-cao-thu: sends test message to 888.
  const testMsg = await f.act('bao-cao-thu', {})
  assert.equal(testMsg.json.ok, true)
  assert.equal(sentMessages.length, 2)
  assert.equal(sentMessages[1].chat_id, 888)
  assert.match(sentMessages[1].text, /Tin thử/)

  // bao-cao-tat: disables reports, subsequent bao-cao-thu refuses.
  assert.equal((await f.act('bao-cao-tat', {})).json.ok, true)
  assert.equal(readOwnerSettings(f.home).data.bao_cao, null)
  assert.equal((await f.act('bao-cao-thu', {})).json.ok, false)
})
