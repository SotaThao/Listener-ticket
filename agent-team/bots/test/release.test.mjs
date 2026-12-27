// The program half of QA & Release: what it decides from what GitHub says. The Python side has its own tests.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, test } from 'node:test'
import { crc32 } from 'node:zlib'
import { saveFix } from '../context.mjs'
import { fix } from '../dev.mjs'
import { askGitHub } from '../github.mjs'
import { accept, live, verifyAcceptance } from '../qa.mjs'
import { deliver, github, watch } from '../release.mjs'
import { turn } from '../run.mjs'
import { addProject, CLEAR, place, PLAN, png, setup } from './support.mjs'

/** `says`: the answers of GitHub by op, for every ticket alike or as a function of the request. */
async function released(t, says = {}, permit = false) {
  const asked = [], answers = { deliver: { status: 'done', pr: 9, head: 'h1' }, look: { status: 'open', head: 'h1', reasons: [] }, merge: { status: 'merged', head: 'h1', commit: 'c1', deployed: 'waiting' }, ...says }
  const s = await setup(t, {}, { github: async request => { asked.push(request); const a = answers[request.op]; return typeof a === 'function' ? a(request) : a } })
  const id = await s.toDeliver()
  await deliver(s.ctx, s.team.claim('giao', 'giao'))
  if (permit) s.team.event('owner', id, 'uy-quyen')
  return { ...s, id, asked, answers, state: () => s.team.get(id).trang_thai, ops: () => asked.map(request => request.op), last: () => s.team.history(id).at(-1) }
}

/** Start at the queue boundary, with a saved fix and an acceptance for these exact bytes. */
function queued(s, so, { du_an = 'demo', pr, image = png(3) } = {}) {
  const { team, ctx, main } = s, path = so % 2 ? 'src/a.tsx' : 'src/b.tsx'
  const { id } = team.create('owner', { du_an, so, tieu_de: 'Ảnh méo', noi_dung: 'Ảnh bị méo' })
  const say = (by, event, data) => team.event(by, id, event, data, team.claim(by, by).key)
  say('ba', 'ro-viec', CLEAR)
  say('dev', 'de-xuat', { main, nguyen_nhan: 'Sai tỷ lệ', cach_sua: 'Giữ tỷ lệ', tep: [path], ke_hoach: PLAN })
  team.event('owner', id, 'duyet')
  s.assign(id)
  team.event('owner', id, 'uy-quyen')
  const ref = so + '-fix-0000000000000000', anh = ref + '-check.png'
  const ban_sua = saveFix(ctx, { id: ref, main, files: { [path]: 'const c = 4;\n' }, checks: [], images: {}, result: { cause: 'Ảnh', change: 'Đổi tỷ lệ' } })
  team.event('dev', id, 'tra-ban-sua', { thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], checks: ['TC-1: Đã kiểm'], ban_sua }, s.dev().key)
  writeFileSync(join(ctx.cfg.jobs, anh), image)
  say('qa', 'nghiem-thu-dat', { ban_sua, anh, sha256: createHash('sha256').update(image).digest('hex'),
    criteria: [{ id: 'TC-1', ok: true, seen: 'Đạt' }], bang_chung: 'Ảnh' })
  if (pr) say('giao', 'da-tao-pr', { pr })
  return id
}

const ready = { status: 'open', head: 'h1', reasons: [] }
const merged = { status: 'merged', head: 'h1', commit: 'c1', deployed: 'waiting' }

describe('release', { concurrency: 4 }, () => {
test('an unexpected manual merge goes to the Owner with the actual commit, even when deployment succeeded', async t => {
  const s = await released(t, { look: { status: 'merged', head: 'h2', commit: 'c2', deployed: 'verified', reasons: ['other_content'] } })
  await watch(s.ctx)
  assert.deepEqual([s.state(), s.last().su_kien, s.team.get(s.id).commit_merge], ['cho-owner', 'merge-loi', 'c2'])
  assert.match(s.last().du_lieu.ly_do, /khác bản đã nghiệm thu/)
  assert.equal(s.team.claim('qa', 'qa'), null)
})

test('repeated GitHub 422 yields the delivery queue to the next ticket while a temporary error retries', async t => {
  let code = 'github_503'
  const s = await setup(t, {}, { github: async () => ({ status: 'error', code }) })
  const id = await s.toDeliver(), failures = new Map()
  const run = () => turn(s.ctx, 'giao', 'giao', { failures })
  for (let i = 0; i < 3; i++) await run()
  assert.equal(s.team.get(id).trang_thai, 'dang-giao')
  code = 'github_422'
  await run()
  assert.equal(s.team.get(id).trang_thai, 'dang-giao', 'a single refusal can recover')
  await run()
  await run()
  assert.deepEqual([s.team.get(id).trang_thai, s.team.get(id).nguoi_giu], ['cho-owner', null])
  assert.match(s.team.history(id).at(-1).du_lieu.cau_hoi, /422/)
  const next = await s.toDeliver()
  assert.equal(s.team.claim('giao', 'giao').id, next)
})

test('a 422 of an earlier fix or text does not count for the next one', async t => {
  const s = await setup(t, {}, { github: async () => ({ status: 'error', code: 'github_422' }) }), { ctx, team } = s
  const id = queued(s, 11, { pr: 111 }), { ban_sua } = team.get(id), proof = team.history(id).findLast(e => e.su_kien === 'nghiem-thu-dat').du_lieu
  await watch(ctx)
  await watch(ctx)
  team.event('owner', id, 'dung', { ly_do: 'Sửa lại' })
  team.event('owner', id, 'tra-loi', { den: 'san-sang', noi_dung: 'Làm lại' })
  s.assign(id)
  team.event('dev', id, 'tra-ban-sua', { thay_doi: 'x', cac_buoc: ['x'], checks: ['TC-1: x'], ban_sua }, s.dev().key)
  team.event('qa', id, 'nghiem-thu-dat', proof, team.claim('qa', 'qa').key)
  team.event('giao', id, 'da-tao-pr', { pr: 111 }, team.claim('giao', 'giao').key)
  await watch(ctx)
  assert.equal(team.get(id).trang_thai, 'cho-merge')
  team.setChannel('owner', { ma: 'tg:1', du_an: 'demo' })
  const issue = title => github(ctx, { op: 'issue', source: 'tg:1/4', title, messages: ['Ảnh'] })
  for (const title of ['Ảnh', 'Ảnh', 'Ảnh lớn', 'Ảnh', 'Ảnh']) await assert.rejects(issue(title), /422/)
  assert.deepEqual(await issue('Ảnh'), { status: 'refused', code: 'github_422' })
})

test('repeated 422 during PR watching also reaches the Owner', async t => {
  for (const op of ['look', 'merge']) {
    const s = await released(t, { [op]: { status: 'error', code: 'github_422' } }, true)
    await watch(s.ctx)
    assert.equal(s.state(), 'cho-merge')
    await watch(s.ctx)
    await watch(s.ctx)
    assert.equal(s.state(), 'cho-owner', op)
    assert.match(s.last().du_lieu.cau_hoi, /422/)
  }
})

test('without the picture QA judged by, nothing reaches GitHub and QA looks again', async t => {
  const asked = [], s = await setup(t, {}, { github: async request => { asked.push(request.op); return { status: 'done', pr: 9, head: 'h1' } } })
  const id = await s.toDeliver()
  rmSync(join(s.ctx.cfg.jobs, s.team.history(id).at(-1).du_lieu.anh))
  await deliver(s.ctx, s.team.claim('giao', 'giao'))
  assert.deepEqual([asked, s.team.get(id).trang_thai, s.team.get(id).vong_sua], [[], 'dang-kiem', 0])
  await accept(s.ctx, s.team.claim('qa', 'qa'))
  await deliver(s.ctx, s.team.claim('giao', 'giao'))
  assert.deepEqual([asked, s.team.get(id).trang_thai], [['deliver'], 'cho-merge'])
})

test('an accepted fix is checked again on a clean copy and becomes a pull request', async t => {
  const s = await released(t)
  assert.deepEqual([s.state(), s.team.get(s.id).pr], ['cho-merge', 9])
  assert.equal(s.commands.filter(command => command === 'npm run build').length, 2, 'once for DEV, once here')
  const [request] = s.asked
  assert.deepEqual([request.project.repo, request.project.phien_ban], ['To-Chuc/demo', 'https://demo.example/version.txt'])
  assert.deepEqual([request.number, request.files, request.scope, request.main, request.report.changed], [101, { 'src/a.tsx': 'const a = 10;\nconst b = 2;\n' }, ['src/a.tsx'], s.main, ['src/a.tsx']])
})

test('a check that fails here sends it back to DEV, and nothing reaches GitHub', async t => {
  let build = 0
  const asked = [], s = await setup(t, {}, { github: async request => { asked.push(request) } })
  const id = await s.toDeliver(), { run } = s.ctx.deps
  s.ctx.deps.run = (work, cwd, command, extra) => command.join(' ') === 'npm run build' ? { code: 1, tail: 'x' + build++ } : run(work, cwd, command, extra)
  assert.equal((await deliver(s.ctx, s.team.claim('giao', 'giao'))).trang_thai, 'dang-lam')
  assert.match(s.team.history(id).at(-1).du_lieu.ly_do, /npm run build/)
  assert.deepEqual([build, asked], [1, []])
})

test('nothing goes to GitHub after the Owner stopped the bot or the ticket', async t => {
  const asked = []
  for (const stop of [s => s.team.setStopped('owner', 'giao', true), (s, id) => s.team.event('owner', id, 'dung', { ly_do: 'x' })]) {
    const s = await setup(t, {}, { github: async request => { asked.push(request) } })
    const id = await s.toDeliver(), claim = s.team.claim('giao', 'giao')
    stop(s, id)
    await assert.rejects(deliver(s.ctx, claim), error => ['stopped', 'stale'].includes(error.code))
  }
  assert.deepEqual(asked, [])
})

test('what GitHub refuses goes to the Owner, a lost answer is asked again', async t => {
  for (const [says, text] of [[{ status: 'main_changed', files: ['src/a.tsx'] }, /main đã đổi tệp src\/a\.tsx/], [{ status: 'foreign', head: 'abcdef1234' }, /abcdef1/], [{ status: 'refused', code: 'scope' }, /ngoài phạm vi/]]) {
    const s = await released(t, { deliver: says })
    assert.equal(s.state(), 'cho-owner')
    assert.match(s.last().du_lieu.cau_hoi, text)
  }
  const s = await setup(t, {}, { github: async () => ({ status: 'error', code: 'github_401' }) }), id = await s.toDeliver()
  await assert.rejects(deliver(s.ctx, s.team.claim('giao', 'giao')), error => error.again === true)
  assert.equal(s.team.get(id).trang_thai, 'dang-giao')
  assert.match(s.told().at(-1)[1], /github demo: 401/)
})

test('after the Owner has heard of a foreign commit the next fix may go on top of it', async t => {
  let first = true
  const s = await released(t, { deliver: request => first ? (first = false, { status: 'foreign', head: 'abcdef1234' }) : { status: 'done', pr: 9, head: request.over } })
  assert.equal(s.asked[0].over, undefined)
  const { fix } = await import('../dev.mjs'), { accept } = await import('../qa.mjs')
  s.team.event('owner', s.id, 'tra-loi', { den: 'san-sang' })
  s.assign(s.id)
  await fix(s.ctx, s.dev())
  await accept(s.ctx, s.team.claim('qa', 'qa'))
  await deliver(s.ctx, s.team.claim('giao', 'giao'))
  assert.equal(s.asked.at(-1).over, 'abcdef1234')
  assert.equal(s.state(), 'cho-merge')
})

test('without permission it never merges, with it the merge is announced first', async t => {
  const s = await released(t)
  await watch(s.ctx)
  assert.deepEqual([s.ops(), s.state()], [['deliver', 'look'], 'cho-merge'])
  s.team.event('owner', s.id, 'uy-quyen')
  s.answers.merge = () => { assert.equal(s.last().su_kien, 'bat-dau-merge'); return { status: 'merged', head: 'h1', commit: 'c1', deployed: 'waiting' } }
  await watch(s.ctx)
  assert.equal(s.asked.at(-1).head, 'h1')
  s.answers.look = { status: 'merged', head: 'h1', commit: 'c1', deployed: 'waiting' }
  await watch(s.ctx)
  assert.equal(s.state(), 'cho-merge', 'merged is not yet live')
  s.answers.look = { ...s.answers.look, deployed: 'verified' }
  await watch(s.ctx)
  assert.deepEqual([s.state(), s.last().du_lieu], ['da-trien-khai', { commit: 'c1', boi: 'chuong-trinh' }])
  assert.equal(s.ops().filter(op => op === 'merge').length, 1)
})

test('it waits, and does not merge, for every other reason', async t => {
  const s = await released(t, {}, true)
  for (const reasons of [['ci_running'], ['ci_missing'], ['mergeable_unknown'], ['draft'], ['changes_requested'], ['other_check'], ['cai-moi']]) {
    s.answers.look = { status: 'open', head: 'h1', reasons }
    await watch(s.ctx)
    assert.deepEqual([s.state(), s.ops().includes('merge')], ['cho-merge', false], reasons[0])
  }
  s.answers.look = { status: 'open', head: 'h1', reasons: [] }
  s.team.setStopped('owner', 'giao', true)
  await watch(s.ctx)
  assert.ok(!s.ops().includes('merge'))
  assert.ok(s.told().some(([, text]) => /yêu cầu sửa/.test(text)))
})

test('merged by the Owner, closed, changed by hand, or merged and not live', async t => {
  for (const [look, state, data] of [
    [{ status: 'merged', head: 'h1', commit: 'c1', deployed: 'verified' }, 'da-trien-khai', { commit: 'c1', boi: 'owner' }],
    [{ status: 'closed', head: 'h1' }, 'cho-owner'],
    [{ status: 'open', head: 'h2', reasons: ['other_content'] }, 'cho-owner'],
    [{ status: 'merged', head: 'h1', commit: 'c1', deployed: 'unverified', proofs: { run: 'fail', version: 'wait' } }, 'cho-owner', { commit: 'c1', dung_ban: true, ly_do: 'PR #9 đã merge nhưng chưa lên trang thật: run.' }],
  ]) {
    const s = await released(t, { look })
    await watch(s.ctx)
    assert.equal(s.state(), state)
    if (data) assert.deepEqual(s.last().du_lieu, data)
  }
})

test('a red CI goes back to DEV with the log, without what looks like a key', async t => {
  for (const [log, shown] of [['##[error]lỗi', true], ['token ghp_' + 'a1B2'.repeat(9), false]]) {
    const s = await released(t, { look: { status: 'open', head: 'h1', reasons: ['ci_failed'], step: 'Unit tests', log } })
    await watch(s.ctx)
    assert.equal(s.state(), 'dang-lam')
    assert.equal(s.last().du_lieu.ly_do.includes(log), shown)
    assert.match(s.last().du_lieu.ly_do, /Unit tests/)
  }
})

test('main moved: brought up to date only for a merge of its own, or when there is a conflict', async t => {
  const s = await released(t, { look: { status: 'open', head: 'h1', reasons: ['behind_main'] } })
  await watch(s.ctx)
  assert.equal(s.ops().filter(op => op === 'deliver').length, 1)
  s.team.event('owner', s.id, 'uy-quyen')
  s.team.setStopped('owner', 'giao', true)
  await watch(s.ctx)
  assert.equal(s.ops().filter(op => op === 'deliver').length, 1, 'stopped: the branch is not touched')
  s.team.setStopped('owner', 'giao', false)
  await watch(s.ctx)
  assert.deepEqual([s.ops().filter(op => op === 'deliver').length, s.state()], [2, 'cho-merge'])
  s.team.event('owner', s.id, 'thu-hoi')
  s.answers.look = { status: 'open', head: 'h1', reasons: ['not_mergeable'], conflict: true }
  s.answers.deliver = { status: 'main_changed', files: ['src/a.tsx'] }
  await watch(s.ctx)
  assert.equal(s.state(), 'cho-owner')
})

test('one merge at a time, also when another one is still being deployed', async t => {
  const s = await released(t, {}, true)
  queued(s, 200, { pr: 10 })
  await watch(s.ctx)
  assert.equal(s.ops().filter(op => op === 'merge').length, 1)
  s.answers.look = request => request.pr === 9 ? { status: 'merged', head: 'h1', commit: 'c1', deployed: 'waiting' } : { status: 'open', head: 'h1', reasons: [] }
  await watch(s.ctx)
  assert.equal(s.ops().filter(op => op === 'merge').length, 1)
})

for (const [why, first, then, blocks] of [
  ['stopped by the Owner while it is being deployed', merged, merged, true],
  ['stopped and then done again while it is being deployed', merged, merged, true],
  ['whose deployment failed', { ...merged, deployed: 'unverified', proofs: { version: 'fail' } }, { ...merged, deployed: 'unverified', proofs: { version: 'fail' } }, true],
  ['whose merge nobody can confirm', { status: 'error', code: 'github_422' }, { status: 'error', code: 'github_422' }, true],
  ['that was closed', { status: 'closed', head: 'h1' }, { status: 'closed', head: 'h1' }, false],
  ['that is live by now', merged, { ...merged, deployed: 'verified' }, false],
]) test('the next merge ' + (blocks ? 'waits for' : 'does not wait for') + ' a pull request ' + why, async t => {
  let answer = first
  const merges = [], looks = [], s = await setup(t, {}, { github: async ({ op, pr }) => {
    if (op === 'merge') merges.push(pr)
    if (pr === 111) { looks.push(op); return answer }
    return op === 'look' ? { ...ready, reasons: waiting ? ['ci_running'] : [] } : merged
  } })
  let waiting = true
  const id = queued(s, 11, { pr: 111 }), next = queued(s, 12, { pr: 112 })
  for (let i = 0; i < 3; i++) await watch(s.ctx)
  if (first === merged) s.team.event('owner', id, 'dung', { ly_do: 'Dừng' })
  if (why.includes('done again')) s.team.event('owner', id, 'tra-loi', { den: 'dang-de-xuat', noi_dung: 'Làm lại' })
  assert.notEqual(s.team.get(id).trang_thai, 'cho-merge')
  waiting = false
  answer = then
  await watch(s.ctx)
  await watch(s.ctx)
  assert.equal(merges.length > 0, !blocks)
  if (why === 'whose deployment failed') {
    s.team.event('owner', id, 'tra-loi', { den: 'san-sang', noi_dung: 'Làm lại' })
    await watch(s.ctx)
    assert.deepEqual(merges, [112], 'the Owner has decided')
  }
  if (!blocks) {
    const before = looks.length
    await watch(s.ctx)
    // A closed one can be opened and merged by somebody, so it is asked again, but only right before a merge.
    assert.equal(looks.length, before + (why === 'that was closed' ? 1 : 0), 'a settled one is not asked again')
  }
  assert.equal(s.team.get(next).trang_thai, 'cho-merge')
})

test('the next merge waits when our request for a stopped ticket may have arrived and GitHub cannot say', async t => {
  let answer = ready
  const merges = [], error = code => ({ status: 'error', code }), s = await setup(t, {}, { github: async ({ op, pr }) => {
    if (op === 'merge') { merges.push(pr); return error('github_0') }
    return pr === 111 ? answer : ready
  } })
  const id = queued(s, 11, { pr: 111 })
  queued(s, 12, { pr: 112 })
  await watch(s.ctx)
  s.team.event('owner', id, 'dung', { ly_do: 'Dừng' })
  answer = error('github_422')
  for (let i = 0; i < 4; i++) await watch(s.ctx)
  assert.deepEqual(merges, [111])
})

test('the next merge waits for a pull request that was merged by hand after its ticket was stopped', async t => {
  let answer = ready, waiting = true
  const merges = [], s = await setup(t, {}, { github: async ({ op, pr }) => {
    if (op === 'merge') merges.push(pr)
    return pr === 111 ? answer : op === 'look' ? { ...ready, reasons: waiting ? ['ci_running'] : [] } : merged
  } })
  const id = queued(s, 11, { pr: 111 })
  queued(s, 12, { pr: 112 })
  s.team.event('owner', id, 'dung', { ly_do: 'Dừng' })
  await watch(s.ctx)
  answer = merged
  waiting = false
  await watch(s.ctx)
  assert.deepEqual(merges, [])
  answer = { ...merged, deployed: 'verified' }
  await watch(s.ctx)
  assert.deepEqual(merges, [112])
})

test('the next merge waits for a closed pull request that somebody opened again and merged', async t => {
  let answer = { status: 'closed', head: 'h1' }, waiting = true
  const merges = [], looks = [], s = await setup(t, {}, { github: async ({ op, pr }) => {
    if (op === 'merge') merges.push(pr)
    if (pr === 111) { looks.push(op); return answer }
    return op === 'look' ? { ...ready, reasons: waiting ? ['ci_running'] : [] } : merged
  } })
  const id = queued(s, 11, { pr: 111 })
  queued(s, 12, { pr: 112 })
  s.team.event('owner', id, 'dung', { ly_do: 'Dừng' })
  await watch(s.ctx)
  await watch(s.ctx)
  assert.equal(looks.length, 1, 'not asked every round')
  answer = merged
  waiting = false
  await watch(s.ctx)
  await watch(s.ctx)
  assert.deepEqual(merges, [])
  answer = { ...merged, deployed: 'verified' }
  await watch(s.ctx)
  assert.deepEqual(merges, [112])
})

test('the next merge waits for the earlier pull request of a ticket that was started again', async t => {
  let answer = { ...merged, deployed: 'unverified', reasons: ['other_content'], proofs: { content: 'fail' } }, waiting = true
  const merges = [], s = await setup(t, {}, { github: async ({ op, pr }) => {
    if (op === 'merge') merges.push(pr)
    return pr === 111 ? answer : op === 'look' ? { ...ready, reasons: waiting ? ['ci_running'] : [] } : merged
  } })
  const id = queued(s, 11, { pr: 111 })
  queued(s, 12, { pr: 112 })
  await watch(s.ctx)
  s.team.event('owner', id, 'tra-loi', { den: 'san-sang', noi_dung: 'Làm lại' })
  assert.equal(s.team.get(id).pr, null)
  answer = merged
  waiting = false
  await watch(s.ctx)
  assert.deepEqual(merges, [])
  answer = { ...merged, deployed: 'verified' }
  await watch(s.ctx)
  assert.deepEqual(merges, [112])
})

test('a failed deployment of a stopped ticket is told to the Owner, holds nobody up, and waits again when it is run again', async t => {
  let answer = merged, waiting = true
  const merges = [], s = await setup(t, {}, { github: async ({ op, pr }) => {
    if (op === 'merge') merges.push(pr)
    if (op === 'look' && pr === 113 && waiting) return { ...ready, reasons: ['ci_running'] }
    return pr === 111 ? answer : merges.includes(pr) ? { ...merged, deployed: 'verified' } : ready
  } })
  const id = queued(s, 11, { pr: 111 })
  s.team.event('owner', id, 'dung', { ly_do: 'Dừng' })
  queued(s, 12, { pr: 112 })
  queued(s, 13, { pr: 113 })
  await watch(s.ctx)
  assert.deepEqual(merges, [], 'still going online')
  answer = { ...merged, deployed: 'unverified' }
  await watch(s.ctx)
  await watch(s.ctx)
  assert.deepEqual(merges, [112])
  answer = merged
  waiting = false
  await watch(s.ctx)
  assert.deepEqual(merges, [112], 'it is run again')
  answer = { ...merged, deployed: 'verified' }
  await watch(s.ctx)
  assert.deepEqual(merges, [112, 113])
  const told = []
  for (let m; (m = s.team.takeMessage('dieu-phoi', 'o')); s.team.messageSent('o', m.id, 'x')) told.push(m.noi_dung)
  assert.equal(told.filter(text => /PR #111 đã merge nhưng chưa lên trang thật/.test(text)).length, 1)
})

test('a new fix says which pull requests its ticket had, and other pictures of an issue are another request', async t => {
  const asked = [], s = await setup(t, {}, { github: async request => { asked.push(request); return request.op === 'issue' ? { status: 'error', code: 'github_422' } : { status: 'done', pr: 9, head: 'h1' } } })
  const { team } = s, id = await s.toDeliver(), { ban_sua } = team.get(id), proof = team.history(id).findLast(e => e.su_kien === 'nghiem-thu-dat').du_lieu
  await deliver(s.ctx, team.claim('giao', 'giao'))
  assert.deepEqual(asked.at(-1).known, [])
  team.event('owner', id, 'dung', { ly_do: 'Sửa lại' })
  team.event('owner', id, 'tra-loi', { den: 'san-sang', noi_dung: 'Làm lại' })
  s.assign(id)
  team.event('dev', id, 'tra-ban-sua', { thay_doi: 'x', cac_buoc: ['x'], checks: ['TC-1: x'], ban_sua }, s.dev().key)
  team.event('qa', id, 'nghiem-thu-dat', proof, team.claim('qa', 'qa').key)
  await deliver(s.ctx, team.claim('giao', 'giao'))
  assert.deepEqual(asked.at(-1).known, [9])
  s.team.setChannel('owner', { ma: 'tg:1', du_an: 'demo' })
  const issue = pictures => github(s.ctx, { op: 'issue', source: 'tg:1/5', title: 'Ảnh', messages: ['Ảnh'], pictures })
  for (const pictures of [1, 1, 2, 1, 1]) await assert.rejects(issue(pictures), /422/)
  assert.deepEqual(await issue(1), { status: 'refused', code: 'github_422' })
})

test('the next merge waits, and the Owner hears why, when GitHub keeps refusing to show the pull request of a stopped ticket', async t => {
  const merges = [], s = await setup(t, {}, { github: async ({ op, pr }) => {
    if (op === 'merge') merges.push(pr)
    return pr === 111 ? { status: 'error', code: 'github_422' } : op === 'look' ? ready : merged
  } })
  const id = queued(s, 11, { pr: 111 })
  queued(s, 12, { pr: 112 })
  s.team.event('owner', id, 'dung', { ly_do: 'Dừng' })
  for (let i = 0; i < 7; i++) await watch(s.ctx)
  assert.deepEqual(merges, [])
  const told = []
  for (let m; (m = s.team.takeMessage('dieu-phoi', 'o')); s.team.messageSent('o', m.id, 'x')) told.push(m.noi_dung)
  assert.equal(told.filter(text => /PR #111/.test(text)).length, 1)
})

for (const reasons of [['behind_main'], []]) test('the program neither updates nor merges a pull request without its evidence: ' + (reasons[0] || 'ready'), async t => {
  const ops = [], s = await setup(t, {}, { github: async ({ op }) => { ops.push(op); return op === 'look' ? { ...ready, reasons } : merged } })
  const id = queued(s, 11, { pr: 111 }), { anh } = s.team.history(id).findLast(e => e.su_kien === 'nghiem-thu-dat').du_lieu
  writeFileSync(join(s.ctx.cfg.jobs, anh), png(9))
  await watch(s.ctx)
  assert.deepEqual([ops, s.team.get(id).trang_thai, s.team.get(id).vong_sua, s.team.get(id).pr], [['look'], 'dang-kiem', 0, 111])
})

for (const old of [{ ...ready, reasons: ['ci_failed'] }, { ...merged, commit: 'old', deployed: 'verified' }]) test('what was seen of an older fix is not said of the new one: ' + old.status, async t => {
  const s = await setup(t, {}, { github: async ({ op, pr }) => {
    if (pr === 112) again()
    return op === 'look' && pr === 111 ? old : ready
  } })
  const id = queued(s, 11, { pr: 111 }), { ban_sua } = s.team.get(id)
  queued(s, 12, { pr: 112 })
  let done = false
  function again() { // while the second pull request is looked at, the first one gets a new fix
    if (done) return
    done = true
    const { team } = s, proof = team.history(id).findLast(e => e.su_kien === 'nghiem-thu-dat').du_lieu
    team.event('owner', id, 'dung', { ly_do: 'Sửa lại' })
    team.event('owner', id, 'tra-loi', { den: 'san-sang', noi_dung: 'Làm lại' })
    s.assign(id)
    team.event('dev', id, 'tra-ban-sua', { thay_doi: 'x', cac_buoc: ['x'], checks: ['TC-1: x'], ban_sua }, s.dev().key)
    team.event('qa', id, 'nghiem-thu-dat', proof, team.claim('qa', 'qa').key)
    team.event('giao', id, 'da-tao-pr', { pr: 111 }, team.claim('giao', 'giao').key)
  }
  await watch(s.ctx)
  assert.deepEqual([s.team.get(id).trang_thai, s.team.get(id).vong_sua, s.team.history(id).at(-1).su_kien], ['cho-merge', 0, 'da-tao-pr'])
})

test('GitHub does not answer: everything stays as it is', async t => {
  const s = await released(t, { look: { status: 'error', code: 'github_0' } }, true)
  await watch(s.ctx)
  s.answers.look = { status: 'open', head: 'h1', reasons: [] }
  s.answers.merge = { status: 'error', code: 'github_0' }
  await watch(s.ctx)
  assert.equal(s.state(), 'cho-merge')
  s.answers.look = { status: 'merged', head: 'h1', commit: 'c1', deployed: 'verified' }
  await watch(s.ctx)
  assert.deepEqual(s.last().du_lieu, { commit: 'c1', boi: 'chuong-trinh' })
})

for (const when of ['look', 'merge']) test('a changed approved file at ' + when + ' goes straight to the Owner', async t => {
  const ops = [], s = await setup(t, {}, { github: async ({ op }) => {
    ops.push(op)
    return op === when ? { status: 'main_changed', files: ['src/a.tsx'] } : ready
  } })
  const id = queued(s, 11, { pr: 111 })
  await watch(s.ctx)
  assert.deepEqual(ops, when === 'look' ? ['look'] : ['look', 'merge'])
  assert.equal(s.team.get(id).trang_thai, 'cho-owner')
  const { cau_hoi, den } = s.team.history(id).at(-1).du_lieu
  assert.match(cau_hoi, /main đã đổi tệp src\/a\.tsx/)
  assert.equal(den, 'dang-de-xuat')
})

for (const stop of ['ticket', 'role', 'revoke', 'customer']) test('recheck before updating a branch after ' + stop, async t => {
  const ops = [], s = await setup(t, {}, { github: async ({ op }) => {
    ops.push(op)
    if (op !== 'look') return { status: 'done', pr: 111 }
    if (stop === 'ticket') s.team.event('owner', id, 'dung', { ly_do: 'Đợi' })
    if (stop === 'role') s.team.setStopped('owner', 'giao', true)
    if (stop === 'revoke') s.team.event('owner', id, 'thu-hoi')
    if (stop === 'customer') s.team.event('listener', id, 'bo-sung', { noi_dung: 'Thêm ảnh' })
    return { ...ready, reasons: ['behind_main'] }
  } })
  const id = queued(s, 11, { pr: 111 })
  await watch(s.ctx)
  assert.deepEqual(ops, ['look'])
  assert.equal(s.team.get(id).trang_thai, stop === 'ticket' ? 'da-dung' : 'cho-merge')
})

test('withdrawal after the merge announcement stops the actual request', async t => {
  const ops = [], s = await setup(t, {}, { github: async ({ op }) => { ops.push(op); return op === 'look' ? ready : merged } })
  const id = queued(s, 11, { pr: 111 }), event = s.team.event
  s.team.event = (...args) => {
    const after = event(...args)
    if (args[2] === 'bat-dau-merge') event('owner', id, 'thu-hoi')
    return after
  }
  await watch(s.ctx)
  assert.deepEqual(ops, ['look'])
  assert.equal(s.team.get(id).trang_thai, 'cho-merge')
})

test('the common GitHub call checks Listener and its channel before opening an issue', async t => {
  const ops = [], s = await setup(t, {}, { github: async ({ op }) => { ops.push(op); return { status: 'done', number: 21 } } })
  s.team.setChannel('owner', { ma: 'tg:1', du_an: 'demo' })
  const issue = () => github(s.ctx, { op: 'issue', source: 'tg:1/4', title: 'Ảnh', messages: ['Ảnh'] })
  s.team.setStopped('owner', 'tat-ca', true)
  await assert.rejects(issue(), { code: 'stopped' })
  s.team.setStopped('owner', 'tat-ca', false)
  s.team.setChannel('owner', { ma: 'tg:1', du_an: 'khac' })
  await assert.rejects(issue(), { code: 'stale' })
  assert.deepEqual(ops, [])
  const find = () => github(s.ctx, { op: 'find', source: 'tg:1/4' })
  await assert.rejects(find(), { code: 'stale' })
  s.team.setChannel('owner', { ma: 'tg:1', du_an: 'demo', bat: false })
  await assert.rejects(issue(), { code: 'stale' })
  await find() // only reads
  assert.deepEqual(ops, ['find'])
})

for (const lost of ['look', 'merge']) test('an unknown ' + lost + ' blocks only its project until the next look', async t => {
  let offline = true
  const merges = [], s = await setup(t, {}, { github: async ({ op, pr }) => {
    if (op === 'merge') merges.push(pr)
    if (pr === 111 && op === lost && offline) return { status: 'error', code: 'github_503' }
    if (pr === 111 && !offline) return { ...merged, deployed: 'verified' }
    return op === 'look' ? ready : merged
  } })
  addProject(s.ctx.home, 'khac')
  queued(s, 11, { pr: 111 })
  queued(s, 12, { pr: 112 })
  queued(s, 13, { du_an: 'khac', pr: 113 })
  await watch(s.ctx)
  assert.deepEqual(merges, lost === 'look' ? [113] : [111, 113])
  offline = false
  await watch(s.ctx)
  assert.equal(merges.filter(pr => pr === 112).length, 1)
})

test('a GitHub outage yields to another project and retries the same delivery afterwards', async t => {
  let offline = true
  const ops = [], s = await setup(t, {}, { github: async ({ number }) => {
    ops.push(number)
    return number === 11 && offline ? { status: 'error', code: 'github_401' } : { status: 'done', pr: number + 100, head: 'h1' }
  } })
  addProject(s.ctx.home, 'khac')
  const first = queued(s, 11), other = queued(s, 12, { du_an: 'khac' }), failures = new Map()
  const run = () => turn(s.ctx, 'giao', 'giao', { failures })
  for (let i = 0; i < 3 && s.team.get(other).trang_thai === 'dang-giao'; i++) assert.equal(await run(), 0)
  assert.deepEqual([ops, s.team.get(other).trang_thai], [[11, 12], 'cho-merge'])
  assert.deepEqual([s.team.get(first).trang_thai, s.team.get(first).nguoi_giu, failures.size], ['dang-giao', null, 0])
  assert.equal(await run(), 60000, 'only the unreachable project remains')
  offline = false
  await run()
  assert.deepEqual([ops, s.team.get(first).trang_thai], [[11, 12, 11, 11], 'cho-merge'])
})

test('QA refuses an image with only a PNG header even if every criterion passed', async t => {
  const s = await setup(t, { accept: ({ ticketDir }) => place(ticketDir, {
    'evidence/check.png': Buffer.concat([png().subarray(0, 33), Buffer.alloc(4000)]),
    'NGHIEM-THU.json': JSON.stringify({ status: 'pass', note: 'Ảnh', criteria: [{ id: 'TC-1', ok: true, seen: 'Đúng' }] }),
  }) })
  const id = s.toFix()
  await fix(s.ctx, s.dev())
  await assert.rejects(accept(s.ctx, s.team.claim('qa', 'qa')), { code: 'evidence' })
  assert.equal(s.team.get(id).trang_thai, 'dang-kiem')
})

test('matching hashes cannot make a corrupt PNG deliverable', async t => {
  const ops = [], s = await setup(t, {}, { github: async ({ op }) => { ops.push(op); return { status: 'done', pr: 9, head: 'h1' } } })
  const good = png(), badCrc = Buffer.from(good), broken = Buffer.from(good), wrongSize = Buffer.from(good)
  badCrc[badCrc.length - 1] ^= 1
  broken[41] ^= 1 // break the compressed stream and repair its CRC
  broken.writeUInt32BE(crc32(broken.subarray(37, -16)), broken.length - 16)
  wrongSize.writeUInt32BE(1000, 16)
  wrongSize.writeUInt32BE(crc32(wrongSize.subarray(12, 29)), 29)
  for (const [i, image] of [badCrc, broken, wrongSize, good.subarray(0, -12), Buffer.concat([good.subarray(0, 33), Buffer.alloc(4000)])].entries()) {
    const id = queued(s, 51 + i, { image })
    assert.equal(verifyAcceptance(s.ctx, s.team.get(id)), false, 'image ' + i)
    await deliver(s.ctx, s.team.claim('giao', 'giao'))
    assert.deepEqual([s.team.get(id).trang_thai, s.team.get(id).vong_sua], ['dang-kiem', 0])
    s.team.event('owner', id, 'dung', { ly_do: 'Đã thử' })
  }
  assert.deepEqual(ops, [])
})

test('a truncated live screenshot cannot confirm deployment', async t => {
  const s = await setup(t, { live: ({ ticketDir }) => place(ticketDir, {
    'evidence/live.png': png().subarray(0, -12),
    'RESULT.json': JSON.stringify({ status: 'fixed', note: 'Ảnh', criteria: [{ id: 'TC-1', ok: true, seen: 'Đúng' }] }),
  }) })
  const id = queued(s, 11, { pr: 111 })
  s.team.event('giao', id, 'da-merge', { commit: 'c1', boi: 'owner' })
  await assert.rejects(live(s.ctx, s.team.claim('qa', 'qa')), { code: 'evidence' })
  assert.equal(s.team.get(id).trang_thai, 'da-trien-khai')
})

test('the real program starts, and answers also when it is asked nonsense', async () => {
  assert.deepEqual(await askGitHub({ op: 'khong-co' }, 'x'), { status: 'error', code: 'KeyError' })
})
})
