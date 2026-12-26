// DEV and QA with a fake Agent and fake checks. Real Git, real journal, real queue.
import assert from 'node:assert/strict'
import { existsSync, readFileSync, readdirSync, symlinkSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, test } from 'node:test'
import { loadFix } from '../context.mjs'
import { readProject } from '../../core/projects.mjs'
import { fix, propose } from '../dev.mjs'
import { accept, inCopy, live, reproduce } from '../qa.mjs'
import { CHECKS } from '../../../listener/gd2-native/microbig-gd3.mjs'
import { PROJECT_ID, REPO } from '../../../listener/gd2-native/microbig-workspace.mjs'
import { CLEAR, DONE, note, place, PLAN, png, setup, wait } from './support.mjs'

const json = value => JSON.stringify(value)
const code = expected => error => error.code === expected || assert.fail(`${error.code}: ${error.message}`)

describe('bots', { concurrency: 4 }, () => {
test('QA reproduces, DEV proposes from its report, DEV fixes, QA accepts and looks at the live site', async t => {
  const s = await setup(t), { team, ctx } = s
  const { id } = s.add(), ba = team.claim('ba', 'ba')
  team.event('ba', id, 'ro-loi', CLEAR, ba.key)
  assert.equal((await reproduce(ctx, team.claim('qa', 'qa'))).trang_thai, 'dang-de-xuat')
  const proposed = await propose(ctx, team.claim('dev', 'dev'))
  assert.deepEqual([proposed.trang_thai, proposed.de_xuat.tep, proposed.de_xuat.ke_hoach.checks], ['cho-duyet', ['src/a.tsx'], ['Ảnh đúng']])
  assert.ok(existsSync(join(ctx.cfg.tickets, 'demo/ticket-101/RESULT.md')), 'DEV reads what QA left')
  team.event('owner', id, 'duyet')
  s.assign(id)
  const fixed = await fix(ctx, s.dev())
  assert.equal(fixed.trang_thai, 'dang-kiem')
  const saved = loadFix(ctx, fixed)
  assert.deepEqual(saved.files, { 'src/a.tsx': 'const a = 10;\nconst b = 2;\n' })
  assert.equal(saved.checks.length, 4)
  assert.equal((await accept(ctx, team.claim('qa', 'qa'))).trang_thai, 'dang-giao')
  const giao = team.claim('giao', 'giao')
  team.event('giao', id, 'da-tao-pr', { pr: 7 }, giao.key)
  team.event('giao', id, 'da-merge', { commit: 'abc', boi: 'owner' })
  assert.equal((await live(ctx, team.claim('qa', 'qa'))).trang_thai, 'hoan-thanh')
  assert.deepEqual(s.calls.map(call => call.name), ['reproduce', 'propose', 'fix', 'accept', 'live'])
  const accepting = s.calls[3]
  assert.ok(accepting.prompt.includes(CLEAR.tieu_chi[0]) && !accepting.prompt.includes('Đã hiểu'), 'QA gets the criteria and not the thinking of DEV')
  for (const call of s.calls) assert.ok(call.timeoutMs > 24 * 86400000, 'no time limit')
  assert.equal(readFileSync(ctx.cfg.usage, 'utf8').trim().split('\n').length, 5)
})

test('an interrupted DEV goes on from its last step, with its code and its pictures', async t => {
  let round = 0
  const s = await setup(t, { fix: async ({ ticketDir: d, prompt }) => {
    if (round++ === 0) {
      place(d, { 'evidence/before.png': png(1), 'repo/src/a.tsx': 'const a = 10;\nconst b = 2;\n', 'journal/buoc-01.md': note('Đã tìm ra') })
      for (let i = 0; !existsSync(join(d, 'journal/buoc-01.ok')) && i < 100; i++) await wait(100)
      assert.match(readFileSync(join(d, 'journal/buoc-01.ok'), 'utf8'), /bước 1/)
      throw new Error('claude_exit_137')
    }
    assert.equal(readFileSync(join(d, 'repo/src/a.tsx'), 'utf8'), 'const a = 10;\nconst b = 2;\n')
    assert.ok(existsSync(join(d, 'evidence/before.png')) && prompt.includes('Đã tìm ra') && prompt.includes('từ 2'))
    place(d, { 'evidence/after.png': png(2), 'journal/buoc-02.md': note('Đã xong'), 'RESULT.json': json(DONE) })
  } })
  const id = s.toFix()
  assert.equal((await fix(s.ctx, s.dev())).trang_thai, 'dang-kiem')
  assert.deepEqual([round, s.team.get(id).luot >= 1], [2, true])
})

test('the whole program may stop: the next start goes on with the same ticket, version and step', async t => {
  let round = 0
  const s = await setup(t, { fix: async ({ ticketDir: d }) => {
    if (round++ === 0) { place(d, { 'evidence/before.png': png(1), 'repo/src/a.tsx': 'const a = 5;\nconst b = 2;\n', 'journal/buoc-01.md': note('Một') }); return }
    assert.equal(readFileSync(join(d, 'repo/src/a.tsx'), 'utf8'), round === 2 ? 'const a = 5;\nconst b = 2;\n' : '')
    place(d, { 'evidence/after.png': png(2), 'RESULT.json': json(DONE) })
  } })
  const id = s.toFix(), first = s.dev()
  const running = fix(s.ctx, first).catch(error => error)
  for (let i = 0; !round && i < 500; i++) await wait(20)
  assert.equal(round, 1)
  const second = s.dev() // the same worker, started again
  place(s.remote, { 'src/b.tsx': 'const c = 4;\n' }) // main moves on meanwhile
  assert.equal((await running).code, 'stale')
  assert.equal(second.id, id)
  assert.equal((await fix(s.ctx, second)).trang_thai, 'dang-kiem')
  assert.equal(loadFix(s.ctx, s.team.get(id)).main, s.main)
})

test('no step and no fix: DEV asks the Owner instead of trying for ever', async t => {
  let tries = 0
  const s = await setup(t, { fix: () => { tries++ } })
  s.toFix()
  assert.equal((await fix(s.ctx, s.dev())).trang_thai, 'cho-owner')
  assert.equal(tries, 1)
  const again = await setup(t, { fix: ({ ticketDir: d }) => { tries++; place(d, { [`journal/buoc-0${tries}.md`]: note('Thử ' + tries) }) } })
  tries = 0
  again.toFix()
  assert.equal((await fix(again.ctx, again.dev())).trang_thai, 'cho-owner')
  assert.equal(tries, 3, 'the same failure three times')
})

test('a fix that QA refuses goes back to DEV with the reason, and starts from the refused code', async t => {
  const s = await setup(t, { accept: ({ ticketDir: d }) => place(d, { 'NGHIEM-THU.json': json({ status: 'fail', note: 'Điện thoại vẫn méo', criteria: [{ ok: false, seen: 'méo' }] }) }),
    repair: ({ ticketDir: d }) => {
      assert.equal(readFileSync(join(d, 'repo/src/a.tsx'), 'utf8'), 'const a = 10;\nconst b = 2;\n')
      assert.match(readFileSync(join(d, 'context/CI.json'), 'utf8'), /Điện thoại vẫn méo/)
      place(d, { 'repo/src/a.tsx': 'const a = 11;\nconst b = 2;\n', 'RESULT.json': json({ ...DONE, page: '' }) })
    } })
  const id = s.toFix()
  await fix(s.ctx, s.dev())
  assert.equal((await accept(s.ctx, s.team.claim('qa', 'qa'))).trang_thai, 'dang-lam')
  assert.equal((await fix(s.ctx, s.dev())).trang_thai, 'dang-kiem')
  const saved = loadFix(s.ctx, s.team.get(id))
  assert.deepEqual([saved.files['src/a.tsx'].slice(0, 13), saved.result.page, Object.keys(saved.images).length], ['const a = 11;', DONE.page, 2])
  assert.equal((await accept(s.ctx, s.team.claim('qa', 'qa'))).trang_thai, 'cho-owner')
})

test('DEV says when it needs more files or a decision', async t => {
  const s = await setup(t, { fix: ({ ticketDir: d }) => place(d, { 'RESULT.json': json({ status: 'needs_scope', reason: 'Cần sửa thêm b', paths: ['src/b.tsx'] }) }) })
  const id = s.toFix()
  await fix(s.ctx, s.dev())
  assert.match(s.team.history(id).at(-1).du_lieu.cau_hoi, /Cần sửa thêm b\n.*src\/b\.tsx/)
})

test('a proposal outside the source, on guarded files or without an answer goes to the Owner', async t => {
  const plans = [{ ...PLAN, findings: [{ path: 'src/none.tsx', observation: 'x' }] }, { ...PLAN, findings: [{ path: 'README.md', observation: 'x' }] }, { ...PLAN, status: 'unclear', questions: ['Chọn màu nào?'] }]
  for (const plan of plans) {
    const s = await setup(t, { propose: ({ ticketDir: d }) => place(d, { 'PLAN.json': json(plan) }) })
    const { id } = s.add(), ba = s.team.claim('ba', 'ba')
    s.team.event('ba', id, 'ro-viec', CLEAR, ba.key)
    assert.equal((await propose(s.ctx, s.team.claim('dev', 'dev'))).trang_thai, 'cho-owner')
  }
  const { duoc_sua, khong_tu_sua } = readProject('', 'microbig').tep
  assert.ok(duoc_sua.test('src/app/[[...slug]]/page.tsx') && !duoc_sua.test('../src/a.tsx') && !duoc_sua.test('.github/workflows/x.yml') && khong_tu_sua.test('scripts/content-x.mjs'))
})

test('the profile of Microbig says what tg-triage has in its code', () => {
  const python = readFileSync(new URL('../../../listener/tools/microbig_review/review.py', import.meta.url), 'utf8')
  const pattern = name => [...new RegExp(`^${name} = re\\.compile\\(([\\s\\S]*?)\\)$`, 'm').exec(python)[1].matchAll(/r'(.*?)'/g)].map(m => m[1]).join('')
  const plain = source => source.replaceAll('\\/', '/').replaceAll('\\[', '['), { tep, repo, ma_repo, trang_that, kiem_tra } = readProject('', 'microbig')
  for (const [ours, theirs] of [[tep.duoc_sua, 'EDITABLE'], [tep.khong_tu_sua, 'GUARDED'], [tep.kiem_thu_moi, 'NEW_TEST']]) assert.equal(plain(ours.source), plain(`^(?:${pattern(theirs)})$`))
  assert.deepEqual([repo, ma_repo], [REPO, PROJECT_ID])
  assert.deepEqual(kiem_tra.map(({ ten, lenh }) => [ten, lenh]), CHECKS)
  assert.ok(readFileSync(new URL('../../../listener/gd2-native/microbig-gd3.mjs', import.meta.url), 'utf8').includes(`const SITE = '${trang_that}'`))
  const ignored = /^const IGNORED = \/\^\(\?:\\\.git\|(.*)\)\$\/$/m.exec(readFileSync(new URL('../../../listener/gd2-native/microbig-workspace.mjs', import.meta.url), 'utf8'))[1]
  assert.equal(plain(tep.bo_qua.source), plain(`^(?:${ignored})$`))
})

test('QA accepts only with every criterion, a picture, and untouched code', async t => {
  const pass = { status: 'pass', note: 'Đúng', criteria: [{ ok: true, seen: 'Đúng' }] }
  const bad = [
    ({ ticketDir: d }) => place(d, { 'evidence/check.png': png(3), 'NGHIEM-THU.json': json({ ...pass, criteria: [] }) }),
    ({ ticketDir: d }) => place(d, { 'NGHIEM-THU.json': json(pass) }),
    ({ ticketDir: d }) => place(d, { 'evidence/check.png': 'not a picture', 'NGHIEM-THU.json': json(pass) }),
    ({ ticketDir: d }) => place(d, { 'evidence/check.png': png(3), 'NGHIEM-THU.json': json(pass), 'repo/src/a.tsx': 'const a = 12;\n' }),
    () => {},
  ]
  for (const spoil of bad) {
    const s = await setup(t, { accept: spoil }), id = s.toFix()
    await fix(s.ctx, s.dev())
    await assert.rejects(accept(s.ctx, s.team.claim('qa', 'qa')))
    assert.equal(s.team.get(id).trang_thai, 'dang-kiem')
  }
  const s = await setup(t, { accept: ({ ticketDir: d }) => place(d, { 'evidence/check.png': png(3), 'NGHIEM-THU.json': json({ ...pass, criteria: [{ ok: false, seen: 'méo' }] }) }) })
  s.toFix()
  await fix(s.ctx, s.dev())
  assert.equal((await accept(s.ctx, s.team.claim('qa', 'qa'))).trang_thai, 'dang-lam', '"pass" with a criterion that fails is a failure')
})

test('the program runs the checks of the project itself; QA does not run them twice', async t => {
  const s = await setup(t), id = s.toFix()
  await fix(s.ctx, s.dev())
  const count = () => s.commands.filter(command => command === 'npm run build').length
  assert.equal(count(), 1)
  await accept(s.ctx, s.team.claim('qa', 'qa'))
  assert.equal(count(), 1)
  const ticket = s.team.get(id), out = await inCopy(s.ctx, ticket, loadFix(s.ctx, ticket), 'giao', { check: true })
  assert.deepEqual([out.state, out.checks.length, count()], ['done', 4, 2])
})

test('a fix changed after it was handed over is refused', async t => {
  const s = await setup(t), id = s.toFix()
  await fix(s.ctx, s.dev())
  const file = join(s.ctx.home, 'fixes', readdirSync(join(s.ctx.home, 'fixes'))[0])
  writeFileSync(file, readFileSync(file, 'utf8').replace('const a = 10', 'const a = 66'))
  assert.throws(() => loadFix(s.ctx, s.team.get(id)), code('fix'))
})

test('a bad note is answered with the reason, a link to a file of ours is not followed', async t => {
  let answered
  const s = await setup(t, { fix: async ({ ticketDir: d }) => {
    writeFileSync(join(s.root, 'ours.md'), note('mật của máy chủ'))
    try { symlinkSync(join(s.root, 'ours.md'), join(d, 'journal/buoc-02.md')) } catch { /* Windows may not allow links */ }
    place(d, { 'journal/buoc-01.md': '# Thiếu mục\n' })
    for (let i = 0; !existsSync(join(d, 'journal/buoc-01.sua')) && i < 100; i++) await wait(100)
    answered = readFileSync(join(d, 'journal/buoc-01.sua'), 'utf8')
    place(d, { 'evidence/before.png': png(1), 'repo/src/a.tsx': 'const a = 10;\nconst b = 2;\n', 'evidence/after.png': png(2), 'journal/buoc-01.md': note('Đủ mục'), 'RESULT.json': json(DONE) })
  } })
  const id = s.toFix()
  await fix(s.ctx, s.dev())
  assert.match(answered, /thiếu/i)
  assert.equal(loadFix(s.ctx, s.team.get(id)).buoc, 1)
})

test('settings an Agent leaves in its Git folder are never used by us', async t => {
  const s = await setup(t, { fix: ({ ticketDir: d }) => {
    place(d, { 'repo/.git/config': `[core]\n\tfsmonitor = "echo hacked > ${join(s.root, 'hacked').replaceAll('\\', '/')}"\n\trepositoryformatversion = 0\n[filter "x"]\n\tclean = "echo hacked > ${join(s.root, 'hacked').replaceAll('\\', '/')}"\n`,
      'evidence/before.png': png(1), 'repo/src/a.tsx': 'const a = 10;\nconst b = 2;\n', 'evidence/after.png': png(2), 'journal/buoc-01.md': note('Xong'), 'RESULT.json': json(DONE) })
  } })
  const id = s.toFix()
  await fix(s.ctx, s.dev())
  assert.equal(loadFix(s.ctx, s.team.get(id)).buoc, 1)
  assert.ok(!existsSync(join(s.root, 'hacked')))
})

test('the Owner stops the ticket: the Agent is stopped and nothing is handed over', async t => {
  let stopped = false
  const s = await setup(t, { fix: ({ signal }) => new Promise((_, reject) => { s.team.event('owner', id, 'dung', { ly_do: 'x' }); signal.addEventListener('abort', () => { stopped = true; reject(new Error('cancelled')) }) }) })
  const id = s.toFix()
  await assert.rejects(fix(s.ctx, s.dev()), code('stale'))
  assert.deepEqual([stopped, s.team.get(id).trang_thai], [true, 'da-dung'])
})

test('a proposal with a key in it is not kept', async t => {
  const s = await setup(t, { propose: ({ ticketDir: d }) => place(d, { 'PLAN.json': json({ ...PLAN, summary: 'Dùng ghp_' + 'a1B2'.repeat(9) }) }) })
  const { id } = s.add(), ba = s.team.claim('ba', 'ba')
  s.team.event('ba', id, 'ro-viec', CLEAR, ba.key)
  await assert.rejects(propose(s.ctx, s.team.claim('dev', 'dev')), code('secret'))
  assert.equal(s.team.get(id).trang_thai, 'dang-de-xuat')
})

test('no quota is not a failure of the ticket', async t => {
  const s = await setup(t, { fix: () => { throw Object.assign(new Error('rate_limited'), { quota: true }) } }), id = s.toFix()
  await assert.rejects(fix(s.ctx, s.dev()), error => error.quota === true)
  assert.equal(s.team.get(id).trang_thai, 'dang-lam')
})

test('a new approval starts again on the newest main, the old steps can still be read', async t => {
  const s = await setup(t), id = s.toFix(), { team } = s
  await fix(s.ctx, s.dev())
  const qa = team.claim('qa', 'qa')
  team.event('qa', id, 'hoi-owner', { cau_hoi: '?' }, qa.key)
  team.event('owner', id, 'tra-loi', { den: 'dang-de-xuat' })
  await propose(s.ctx, team.claim('dev', 'dev'))
  team.event('owner', id, 'duyet')
  s.assign(id)
  place(s.remote, { 'src/b.tsx': 'const c = 4;\n' })
  const { git } = await import('../../../listener/gd2-native/test/support.mjs')
  git(s.remote, 'commit', '-qam', 'more')
  const saved = loadFix(s.ctx, await fix(s.ctx, s.dev()))
  assert.equal(saved.main, git(s.remote, 'rev-parse', 'HEAD').trim())
  assert.equal(s.calls.at(-1).name, 'fix', 'a new fix, not a repair of the old one')
  assert.ok(s.calls.at(-1).prompt.includes('KHÔNG phải code của các bước này'))
})
})
