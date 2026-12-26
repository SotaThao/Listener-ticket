// The program half of QA & Release: what it decides from what GitHub says. The Python side has its own tests.
import assert from 'node:assert/strict'
import { rmSync } from 'node:fs'
import { join } from 'node:path'
import { describe, test } from 'node:test'
import { askGitHub } from '../github.mjs'
import { accept } from '../qa.mjs'
import { deliver, watch } from '../release.mjs'
import { turn } from '../run.mjs'
import { setup } from './support.mjs'

/** `says`: the answers of GitHub by op, for every ticket alike or as a function of the request. */
async function released(t, says = {}, permit = false) {
  const asked = [], answers = { deliver: { status: 'done', pr: 9, head: 'h1' }, look: { status: 'open', head: 'h1', reasons: [] }, merge: { status: 'merged', head: 'h1', commit: 'c1', deployed: 'waiting' }, ...says }
  const s = await setup(t, {}, { github: async request => { asked.push(request); const a = answers[request.op]; return typeof a === 'function' ? a(request) : a } })
  const id = await s.toDeliver()
  await deliver(s.ctx, s.team.claim('giao', 'giao'))
  if (permit) s.team.event('owner', id, 'uy-quyen')
  return { ...s, id, asked, answers, state: () => s.team.get(id).trang_thai, ops: () => asked.map(request => request.op), last: () => s.team.history(id).at(-1) }
}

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
    [{ status: 'merged', head: 'h1', commit: 'c1', deployed: 'unverified', proofs: { run: 'fail', version: 'wait' } }, 'cho-owner', { commit: 'c1', ly_do: 'PR #9 đã merge nhưng chưa lên trang thật: run.' }],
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
  const other = s.team.create('listener', { du_an: 'demo', so: 200, tieu_de: 'x', noi_dung: 'x', nguon: 'tg:1/200' }).id
  s.team.event('ba', other, 'ro-viec', { tom_tat: 'Giữ tỷ lệ', pham_vi: 'Ảnh bìa', tieu_chi: ['x'], uu_tien: 2, do_kho: 'de' }, s.team.claim('ba', 'ba').key)
  s.team.event('dev', other, 'de-xuat', { main: s.main, nguyen_nhan: 'x', cach_sua: 'x', tep: ['src/b.tsx'], ke_hoach: { checks: ['TC-1: Kiểm tra'] } }, s.team.claim('dev', 'dev').key)
  s.team.event('owner', other, 'duyet'); s.assign(other); s.team.event('owner', other, 'uy-quyen')
  s.team.event('dev', other, 'tra-ban-sua', { thay_doi: 'Giữ tỷ lệ', cac_buoc: ['Mở ảnh'], checks: ['TC-1: Đã kiểm'], ban_sua: s.team.get(s.id).ban_sua }, s.dev().key)
  s.team.event('qa', other, 'nghiem-thu-dat', { ban_sua: s.team.get(s.id).ban_sua, anh: s.team.get(s.id).ban_sua.split('@')[0] + '-check.png', sha256: 'b'.repeat(64), criteria: [{ id: 'TC-1', ok: true, seen: 'Đạt' }], bang_chung: 'x' }, s.team.claim('qa', 'qa').key)
  s.team.event('giao', other, 'da-tao-pr', { pr: 10 }, s.team.claim('giao', 'giao').key)
  await watch(s.ctx)
  assert.equal(s.ops().filter(op => op === 'merge').length, 1)
  s.answers.look = request => request.pr === 9 ? { status: 'merged', head: 'h1', commit: 'c1', deployed: 'waiting' } : { status: 'open', head: 'h1', reasons: [] }
  await watch(s.ctx)
  assert.equal(s.ops().filter(op => op === 'merge').length, 1)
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

test('the real program starts, and answers also when it is asked nonsense', async () => {
  assert.deepEqual(await askGitHub({ op: 'khong-co' }, 'x'), { status: 'error', code: 'KeyError' })
})
})
