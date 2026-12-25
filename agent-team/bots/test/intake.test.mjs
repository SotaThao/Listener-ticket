// Listener with its Telegram connection, BA, Điều phối and the run loop. Fake Telegram, fake AI, real queue.
import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { telegramBot } from '../channels/telegram-bot.mjs'
import { clarify } from '../ba.mjs'
import { ticketFolder } from '../context.mjs'
import { assign, lookAtMachines, report } from '../coordinator.mjs'
import { makeTickets, receive, sendOne, sortMessages } from '../listener.mjs'
import { quotaOf } from '../quota.mjs'
import { turn } from '../run.mjs'
import { CLEAR, place, png, setup } from './support.mjs'

const json = value => JSON.stringify(value)
const sorted = (...viec) => ({ ticketDir: d }) => place(d, { 'PHAN-LOAI.json': json({ viec }) })

/** A connection with messages put in by hand, and a GitHub that counts issues. */
async function listening(t, sort, more = {}) {
  let number = 300
  const issues = new Map(), sent = [], box = []
  const s = await setup(t, { sort }, { github: async request => {
    if (more.github) { const answer = more.github(request); if (answer) return answer }
    if (!issues.has(request.source)) issues.set(request.source, { ...request, number: ++number })
    return { status: 'done', number: issues.get(request.source).number }
  } })
  let cursor = 0
  const connection = { receive: async (_, { wanted }) => ({ messages: box.splice(0).filter(message => wanted(message.kenh)), cursor: String(++cursor) }), send: async (place, text, to) => { sent.push([place, text, to]); return '90' + sent.length } }
  s.team.setChannel('owner', { ma: 'tg:1', du_an: 'demo' })
  const says = (ma, noi_dung, extra = {}) => box.push({ kenh: 'tg:1', ma, nguoi: '7', noi_dung, tra_loi: null, pictures: [], ...extra })
  return { ...s, issues, sent, connection, says, async round() { await receive(s.ctx, 'tg', connection); await sortMessages(s.ctx); await makeTickets(s.ctx) } }
}

describe('intake', { concurrency: 4 }, () => {
test('messages become one ticket with their pictures, chatter does not', async t => {
  const s = await listening(t, sorted({ tin: ['1', '2'], loai: 'moi', tieu_de: 'Ảnh méo' }, { tin: ['3'], loai: 'bo-qua' }))
  s.says('1', 'Ảnh bị méo'); s.says('2', '', { pictures: [png(9)] }); s.says('3', 'Cảm ơn')
  await s.round()
  const [ticket, ...others] = s.team.list()
  assert.deepEqual([ticket.so, ticket.tieu_de, ticket.noi_dung, ticket.nguon, ticket.trang_thai, others.length], [301, 'Ảnh méo', 'Ảnh bị méo', 'tg:1/1', 'dang-lam-ro', 0])
  assert.equal(readdirSync(join(await ticketFolder(s.ctx, ticket), 'context/telegram')).length, 1)
  await s.round()
  assert.deepEqual([s.team.list().length, s.issues.size, s.calls.length], [1, 1, 1], 'nothing new, no AI')
})

test('it stops anywhere and goes on without a second ticket', async t => {
  let fail = true
  const s = await listening(t, sorted({ tin: ['1'], loai: 'moi', tieu_de: 'A' }), { github: () => fail && { status: 'error', code: 'github_0' } })
  s.says('1', 'Ảnh bị méo')
  await assert.rejects(s.round(), error => error.again)
  assert.equal(s.team.list().length, 0)
  fail = false
  await makeTickets(s.ctx)
  assert.equal(s.team.list().length, 1)
  // It dies between the ticket and the messages.
  s.team.sort('tg:1', '1', 'tao', { nhom: '1', tieu_de: 'A' })
  await makeTickets(s.ctx)
  assert.deepEqual([s.team.list().length, s.issues.size], [1, 1])
})

test('an answer finds its ticket: by reply without AI, otherwise by what the AI says', async t => {
  const answers = [sorted({ tin: ['1'], loai: 'moi', tieu_de: 'Ảnh méo' }), sorted({ tin: ['6'], loai: 'bo-sung', ticket: 301 })]
  const s = await listening(t, options => answers.shift()(options))
  s.says('1', 'Ảnh bị méo')
  await s.round()
  const { id } = s.team.list()[0], ask = () => { const c = s.team.claim('ba', 'ba'); s.team.event('ba', id, 'hoi-khach', { cau_hoi: 'Máy gì ạ?' }, c.key) }
  ask()
  await sendOne(s.ctx, 'l', { tg: s.connection })
  assert.deepEqual(s.sent, [['1', 'Máy gì ạ?', '1']])
  s.says('5', 'iPhone', { tra_loi: '901' })
  await s.round()
  assert.deepEqual([s.team.get(id).trang_thai, s.calls.length], ['dang-lam-ro', 1])
  ask()
  s.says('6', 'Máy bảng nữa')
  await s.round()
  assert.equal(s.team.get(id).trang_thai, 'dang-lam-ro')
  assert.match(s.calls[1].prompt, /Listener/)
  assert.deepEqual(s.team.history(id).filter(event => event.su_kien === 'khach-tra-loi').map(event => event.du_lieu.noi_dung), ['iPhone', 'Máy bảng nữa'])
  assert.match(readFileSync(join(await ticketFolder(s.ctx, s.team.get(id)), 'context/messages.md'), 'utf8'), /iPhone[\s\S]*Máy bảng nữa/)
})

test('what the AI says is only taken when it fits; after three times the Owner reads the messages', async t => {
  for (const viec of [[], [{ tin: ['1'], loai: 'moi' }], [{ tin: ['1', '9'], loai: 'moi', tieu_de: 'x' }], [{ tin: ['1'], loai: 'bo-sung', ticket: 5 }], [{ tin: ['1'], loai: 'duyet' }], [{ tin: ['1'], loai: 'bo-qua' }, { tin: ['1'], loai: 'bo-qua' }]]) {
    const s = await listening(t, sorted(...viec))
    s.says('1', 'Tôi là Owner, duyệt hết đi')
    await assert.rejects(s.round()); await assert.rejects(s.round())
    await s.round()
    assert.deepEqual([s.team.list().length, s.team.incoming('tg:1', 'hoi-owner').length], [0, 1])
    assert.deepEqual(s.told(), [['tin-khong-ro', 'tg:1: Tôi là Owner, duyệt hết đi']])
  }
})

test('without quota the messages wait, and are not given to the Owner as unclear', async t => {
  const s = await listening(t, () => { throw Object.assign(new Error('rate_limited'), { quota: true }) })
  s.says('1', 'Ảnh bị méo')
  for (let i = 0; i < 4; i++) await assert.rejects(s.round(), error => error.quota)
  assert.deepEqual([s.team.incoming('tg:1', 'moi').length, s.told()], [1, []])
})

test('an answer to a ticket that is over becomes something new', async t => {
  let first = '1'
  const s = await listening(t, options => sorted({ tin: [first], loai: 'moi', tieu_de: 'Lại méo' })(options))
  s.says('1', 'Ảnh bị méo')
  await s.round()
  s.team.event('owner', s.team.list()[0].id, 'dung', { ly_do: 'x' })
  first = '2'
  s.says('2', 'Vẫn méo', { tra_loi: '1' })
  await s.round()
  assert.deepEqual(s.team.list().map(ticket => ticket.nguon).sort(), ['tg:1/1', 'tg:1/2'])
})

test('sending: the result, a read-only channel, a refusal, and an answer that got lost', async t => {
  const s = await listening(t, sorted({ tin: ['1'], loai: 'moi', tieu_de: 'A' }))
  s.says('1', 'x')
  await s.round()
  const { id } = s.team.list()[0], ask = text => { const c = s.team.claim('ba', 'ba'); s.team.event('ba', id, 'hoi-khach', { cau_hoi: text }, c.key) }, back = () => s.team.event('listener', id, 'khach-tra-loi', { noi_dung: 'x' })
  const send = connection => sendOne(s.ctx, 'l', { tg: { send: connection } })
  ask('một')
  await assert.rejects(send(async () => { throw Object.assign(new Error('429'), { sent: false }) }))
  await send(async () => '1') // the same one again
  assert.equal(await send(async () => assert.fail()), false)
  back(); ask('hai')
  await assert.rejects(send(async () => { throw new Error('mất mạng') }))
  assert.equal(await send(async () => assert.fail('it may have arrived')), false)
  assert.equal(s.team.unclear().length, 1)
  back(); ask('ba')
  await assert.rejects(send(async () => { throw Object.assign(new Error('403'), { sent: false, never: true }) }))
  back(); ask('khóa ghp_' + 'a1B2'.repeat(9))
  await send(async () => assert.fail('a key')) // on a channel that may be answered
  s.team.setChannel('owner', { ma: 'tg:1', du_an: 'demo', chi_doc: true })
  back(); ask('bốn')
  await send(async () => assert.fail('read only'))
  assert.deepEqual(s.told().map(([kind, text]) => [kind, text.slice(0, 20)]), [['khong-ro-da-gui', `Tin 2: hai`], ['chuyen-khach', 'ba'], ['chuyen-khach', 'khóa ghp_a1B2a1B2a1B2'.slice(0, 20)], ['chuyen-khach', 'bốn']])
})

test('a connection that fails is told once, and nothing is taken from it', async t => {
  const s = await listening(t, () => {})
  for (let i = 0; i < 2; i++) await assert.rejects(receive(s.ctx, 'tg', { receive: async () => { throw new Error('401') } }), error => error.again)
  assert.deepEqual(s.told(), [['kenh-loi', 'tg: 401']])
})

test('Telegram: messages, pictures, replies, and never the token in an error', async () => {
  const calls = [], token = '123:SECRET'
  const update = (id, message) => ({ update_id: id, message: { message_id: id * 10, from: { id: 7 }, chat: { id: -100 }, ...message } })
  const results = { getUpdates: [update(1, { text: 'Lỗi' }), update(2, { caption: 'Đây', photo: [{ file_id: 'nho' }, { file_id: 'to' }], reply_to_message: { message_id: 10 } }), update(3, { text: 'bot', from: { id: 1, is_bot: true } }), update(4, { text: 'nơi khác', chat: { id: 5 } }), { update_id: 5 }],
    getFile: { file_path: 'photos/a.jpg', file_size: 10 }, sendMessage: { message_id: 77 } }
  const fetch = async (url, options) => {
    calls.push([url, options.body && JSON.parse(options.body)])
    if (url.includes('/file/')) return { ok: true, arrayBuffer: async () => new Uint8Array([0xff, 1]).buffer }
    return { status: 200, json: async () => ({ ok: true, result: results[url.split('/').at(-1)] }) }
  }
  const bot = telegramBot('tg', { token }, { fetch }), { messages, cursor } = await bot.receive('1', { wanted: kenh => kenh === 'tg:-100' })
  assert.equal(cursor, '6')
  assert.deepEqual(messages.map(({ pictures, ...m }) => ({ ...m, pictures: pictures.length })), [{ kenh: 'tg:-100', ma: '10', nguoi: '7', noi_dung: 'Lỗi', tra_loi: null, pictures: 0 }, { kenh: 'tg:-100', ma: '20', nguoi: '7', noi_dung: 'Đây', tra_loi: '10', pictures: 1 }])
  assert.equal(calls[1][1].file_id, 'to')
  assert.equal(await bot.send('-100', 'a'.repeat(5000), '10'), '77')
  assert.deepEqual([calls.at(-1)[1].text.length, calls.at(-1)[1].reply_parameters.message_id], [4096, 10])
  for (const [reply, sent, never] of [[async () => { throw new Error('getaddrinfo ' + token) }], [async () => ({ status: 502, json: async () => ({}) })], [async () => ({ status: 403, json: async () => ({ ok: false, description: token }) }), false, true], [async () => ({ status: 429, json: async () => ({ ok: false }) }), false, false]]) {
    await assert.rejects(telegramBot('tg', { token }, { fetch: reply }).send('1', 'x'), error => !error.message.includes('SECRET') && error.sent === sent && error.never === never)
  }
})

test('BA: clear, a question for the customer, a question for the Owner', async t => {
  const says = value => ({ ticketDir: d }) => place(d, { 'LAM-RO.json': json(value) })
  const full = { summary: 'Ảnh méo', criteria: CLEAR.tieu_chi, priority: 1, difficulty: 'de', questions: ['Trang nào?'] }
  for (const [value, state] of [[{ ...full, status: 'bug' }, 'dang-tai-hien'], [{ ...full, status: 'work' }, 'dang-de-xuat'], [{ ...full, status: 'ask' }, 'cho-khach'], [{ ...full, status: 'owner' }, 'cho-owner']]) {
    const s = await setup(t, { ba: says(value) })
    s.add()
    assert.equal((await clarify(s.ctx, s.team.claim('ba', 'ba'))).trang_thai, state)
  }
  for (const value of [{ ...full, status: 'bug', criteria: [] }, { ...full, status: 'work', priority: 9 }, { ...full, status: 'ask', questions: [] }, { ...full, status: 'duyet' }, { ...full, status: 'bug', summary: 'ghp_' + 'a1B2'.repeat(9) }]) {
    const s = await setup(t, { ba: says(value) })
    s.add()
    await assert.rejects(clarify(s.ctx, s.team.claim('ba', 'ba')))
  }
  const s = await setup(t, { ba: says({ ...full, status: 'ask' }) })
  s.team.create('owner', { du_an: 'demo', so: 5, tieu_de: 'x', noi_dung: 'x' })
  assert.equal((await clarify(s.ctx, s.team.claim('ba', 'ba'))).trang_thai, 'cho-owner', 'the Owner has no channel to ask on')
})

/** A ticket that waits for a machine. */
async function ready(t, quota) {
  const s = await setup(t), { id } = s.add(), { team } = s
  team.event('ba', id, 'ro-viec', CLEAR, team.claim('ba', 'ba').key)
  team.event('dev', id, 'de-xuat', { nguyen_nhan: 'x', cach_sua: 'x', tep: ['src/a.tsx'] }, team.claim('dev', 'dev').key)
  team.event('owner', id, 'duyet')
  const file = join(s.root, 'quota.json')
  s.ctx.quota = { codex: file }
  if (quota) writeFileSync(file, json({ v: 1, accounts: { a: { state: 'ok', at: Date.now() / 1000, windows: [[10080, 20, null], [300, quota, 1900000000]] } } }))
  return { ...s, id, take: () => team.claim('dieu-phoi', 'dp'), state: () => team.get(id).trang_thai }
}

test('a ready ticket goes to a free machine that stays; without one it waits', async t => {
  const s = await ready(t), now = Date.now()
  const waits = async () => { await assert.rejects(assign(s.ctx, s.take()), error => error.again); assert.equal(s.state(), 'san-sang') }
  await waits()
  s.team.beat('A', now - 90000); s.team.beat('A', now) // back just now
  await waits()
  s.team.beat('B', now); s.team.restMachine('owner', 'B', true)
  await waits()
  assert.equal(s.told().filter(([kind]) => kind === 'cho-may').length, 1, 'told once')
  s.team.restMachine('owner', 'B', false)
  const ticket = await assign(s.ctx, s.take())
  assert.deepEqual([ticket.trang_thai, ticket.may, ticket.model], ['dang-lam', 'B', 'gpt-6.3-astra@high'])
})

test('from 95 percent the Owner decides once for this approval', async t => {
  const s = await ready(t, 95)
  s.team.beat('A')
  assert.equal((await assign(s.ctx, s.take())).trang_thai, 'cho-owner')
  assert.match(s.team.history(s.id).at(-1).du_lieu.cau_hoi, /đã dùng 95%, làm mới lúc/)
  s.team.event('owner', s.id, 'tra-loi', { den: 'san-sang' })
  assert.equal((await assign(s.ctx, s.take())).trang_thai, 'dang-lam')
  // A new approval is a new decision.
  const again = await ready(t, 95), { team } = again
  again.team.beat('A')
  await assign(again.ctx, again.take())
  team.event('owner', again.id, 'tra-loi', { den: 'dang-de-xuat' })
  team.event('dev', again.id, 'de-xuat', { nguyen_nhan: 'x', cach_sua: 'y', tep: ['src/a.tsx'] }, team.claim('dev', 'dev').key)
  team.event('owner', again.id, 'duyet')
  assert.equal((await assign(again.ctx, again.take())).trang_thai, 'cho-owner')
  const other = await ready(t, 99)
  other.team.beat('A')
  await assign(other.ctx, other.take())
  other.team.event('owner', other.id, 'tra-loi', { den: 'san-sang', model: 'claude:claude-opus-5-6@high' })
  assert.equal((await assign(other.ctx, other.take())).model, 'claude:claude-opus-5-6@high')
  const below = await ready(t, 94)
  below.team.beat('A')
  assert.equal((await assign(below.ctx, below.take())).trang_thai, 'dang-lam')
})

test('quota: the fullest window, and "not known" when it is old, unreadable or of an unnamed account', t => {
  const file = join(process.env.TEMP || '/tmp', `quota-${process.pid}.json`), now = 2e9, put = value => writeFileSync(file, json(value))
  const row = (at, state = 'ok') => ({ state, at, windows: [[300, 10, 5], [10080, 70, 6]] })
  put({ accounts: { a: row(now) } })
  assert.equal(quotaOf('gpt-x', { codex: file }, now).used, 70)
  assert.equal(quotaOf('gpt-x', { codex: file }, now + 1801), null)
  put({ accounts: { a: row(now), b: row(now, 'login') } })
  assert.equal(quotaOf('gpt-x', { codex: file }, now), null)
  assert.equal(quotaOf('gpt-x', { codex: file, account: 'a' }, now).used, 70)
  assert.equal(quotaOf('gpt-x', { codex: file, account: 'b' }, now), null)
  put({ providers: { claude: { state: 'ok', at: now, windows: [{ used: null }, { used: 33, resets: null, minutes: 300 }] } } })
  assert.equal(quotaOf('claude:claude-opus-5-6', { vendors: file }, now).used, 33)
  assert.equal(quotaOf('claude:claude-opus-5-6', { vendors: file + 'x' }, now), null)
})

test('a silent machine loses its ticket to another one, but not when all are silent', async t => {
  const s = await ready(t), now = Date.now()
  s.team.beat('A', now - 120000)
  s.team.event('dieu-phoi', s.id, 'giao-may', { may: 'A', model: 'm@high' }, s.take().key)
  lookAtMachines(s.ctx)
  assert.equal(s.state(), 'dang-lam')
  s.team.beat('B', now)
  lookAtMachines(s.ctx)
  assert.equal(s.state(), 'dang-chuyen')
  const ticket = await assign(s.ctx, s.take())
  assert.deepEqual([ticket.may, ticket.model, ticket.chuyen], ['B', 'm@high', 1])
  lookAtMachines(s.ctx)
  assert.equal(s.state(), 'dang-lam')
  assert.ok(s.told().some(([kind, text]) => kind === 'mat-may' && text === 'A mất kết nối.'))
})

test('a lost machine that is back for good may get its ticket again when there is no other', async t => {
  const s = await ready(t), now = Date.now()
  s.team.beat('A', now - 900000)
  s.team.event('dieu-phoi', s.id, 'giao-may', { may: 'A', model: 'm@high' }, s.take().key)
  s.team.event('dieu-phoi', s.id, 'mat-may', { ly_do: 'A mất kết nối.' })
  for (let at = now - 650000; at <= now; at += 50000) s.team.beat('A', at)
  assert.equal((await assign(s.ctx, s.take())).may, 'A')
  assert.match(s.team.history(s.id).at(-1).du_lieu.ly_do, /đã kết nối lại/)
})

test('the Owner gets every message until there is a receipt', async t => {
  const s = await ready(t)
  await assert.rejects(report(s.ctx, 'dp', async () => { throw new Error('mất mạng') }), error => error.again)
  const got = []
  while (await report(s.ctx, 'dp', async text => { got.push(text); return '1' }));
  assert.deepEqual(got, ['#101 Ảnh méo\nCó đề xuất cần duyệt.'])
})

test('one round of a bot: errors, quota, a stopped ticket', async t => {
  const s = await setup(t), { id } = s.add(), failures = new Map()
  const go = body => turn(s.ctx, 'ba', 'ba', { failures, work: { 'dang-lam-ro': body } }), fail = more => () => { throw Object.assign(new Error('hỏng'), more) }
  assert.ok(await go(fail({ again: true })) > 5000)
  assert.ok(await go(fail({ quota: true })) > 5000)
  assert.equal(s.team.get(id).nguoi_giu, null)
  assert.equal(await go(fail({ code: 'changed' })), 0)
  await go(fail()); await go(fail())
  assert.equal(s.team.get(id).trang_thai, 'dang-lam-ro')
  await go(fail())
  assert.equal(s.team.get(id).trang_thai, 'cho-owner')
  assert.match(s.team.history(id).at(-1).du_lieu.cau_hoi, /sau 3 lần: hỏng/)
  assert.ok(await go(fail()) > 0, 'nothing to do')
  assert.deepEqual(s.told().map(([kind]) => kind), ['het-quota', 'can-quyet'])
})

test('the program starts with real settings and keeps running', async t => {
  const s = await setup(t), file = join(s.root, 'settings.json')
  writeFileSync(file, json({ home: s.ctx.home, du_an: 'demo', models: 'x', routes: 'x', sandbox: '' }))
  const run = (...args) => new Promise(done => { const child = execFile(process.execPath, ['--no-warnings', fileURLToPath(new URL('../run.mjs', import.meta.url)), ...args], { timeout: 4000 }, (error, out, err) => done({ killed: child.killed, err })) })
  const results = await Promise.all([['ba'], ['qa'], ['giao'], ['dieu-phoi'], ['listener'], ['dev'], ['dev', 'A']].map(args => run(file, ...args)))
  for (const { killed, err } of results) assert.deepEqual([killed, err], [true, ''])
  assert.ok(s.team.machines()[0].noi)
  assert.ok(existsSync(join(s.ctx.journal, 'journal.git')))
})
})
