// The Orca process is simulated. Every Git command targets a disposable project under the test home.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { play } from './play.mjs'

const open = (hands, ten = 'demo-7') => hands.open({ ten }, [['repo/a.txt', 'YQ==', 0]])
const git = (cwd, ...args) => execFileSync(process.env.MICROBIG_GIT || 'git', args, { cwd, windowsHide: true, encoding: 'utf8' }).trim()

test('23 and 24 Git records the original executable bit and never reuses the previous ticket mode', async t => {
  const f = play(t)
  for (const mode of [1, 0]) {
    const dir = await f.hands.open({ ten: 'demo-' + (10 + mode) }, [['repo/run.sh', 'YQ==', mode]])
    assert.equal(git(dir, 'ls-tree', 'HEAD', '--', 'repo/run.sh').slice(0, 6), mode ? '100755' : '100644')
    await f.hands.close()
  }
})

test('20 a lost worktree-create reply removes only the recorded branch and leaves other trees alone', async t => {
  const f = play(t, { faults: { 'worktree create': ['lost'] } })
  await assert.rejects(open(f.hands), { code: 'orca_missing' })
  const { kho, nhanh, cay } = f.saved().dang, owned = join(f.root, 'cay', nhanh), other = join(f.root, 'cây khác')
  assert.deepEqual(f.state().before[0][1].dang, { kho, nhanh: 'demo-7', goc: git(kho, 'rev-parse', 'HEAD') })
  assert.equal(cay, undefined)
  assert.ok(existsSync(owned))
  git(kho, 'worktree', 'add', '-q', '-b', 'another', other, 'HEAD')
  writeFileSync(join(other, 'keep.txt'), 'other project')
  await f.fresh().clean()
  assert.equal(existsSync(owned), false)
  assert.equal(git(kho, 'branch', '--list', nhanh), '')
  assert.equal(readFileSync(join(other, 'keep.txt'), 'utf8'), 'other project')
  assert.deepEqual(f.saved().con, [])

  // A pre-existing branch with the usual ticket name also belongs to someone else.
  git(kho, 'branch', nhanh)
  const head = git(kho, 'rev-parse', nhanh), next = f.fresh()
  await open(next)
  assert.notEqual(f.saved().dang.nhanh, nhanh)
  await next.close()
  assert.equal(git(kho, 'rev-parse', nhanh), head)
})

test('20 restarting after cleanup cannot delete a re-created branch at a different commit', async t => {
  const f = play(t)
  await open(f.hands)
  const { dang } = f.saved()
  await f.hands.close()
  git(dang.kho, 'branch', dang.nhanh, 'HEAD~1')
  const keep = git(dang.kho, 'rev-parse', dang.nhanh)
  assert.notEqual(keep, dang.goc)
  // Restore the book as if power was lost between the Git command and the next save.
  f.save({ ...f.saved(), dang })
  await f.fresh().clean()
  assert.equal(git(dang.kho, 'rev-parse', dang.nhanh), keep)
})

test('20 failed stop and removal are retried, even with a permanently damaged store in the queue', async t => {
  const f = play(t), dir = await open(f.hands), { dang } = f.saved(), bad = join(f.root, 'damaged')
  mkdirSync(join(bad, '.git'), { recursive: true })
  f.save({ ...f.saved(), dang: { ...dang, viec: 'work' }, con: [{ kho: bad, nhanh: 'other' }, { viec: 'after' }] })
  f.change({ faults: { 'orchestration worker-stop': ['offline'], 'worktree rm': ['offline'] } })
  await f.fresh().clean()
  assert.equal(existsSync(dir), false, 'remove customer files even while Orca is offline')
  assert.equal(git(dang.kho, 'branch', '--list', dang.nhanh), '')
  assert.equal(f.saved().dang, null)
  assert.deepEqual(f.state().stopped, ['after'])
  assert.equal(f.saved().con.length, 2)
  assert.equal(f.saved().con[0].viec, 'work')
  assert.equal(f.saved().con[0].cay, dir)
  await f.fresh().clean()
  assert.deepEqual(f.state().stopped, ['after', 'work'])
  assert.equal(f.state().log.filter(line => line.startsWith('worktree rm')).length, 2)
  assert.equal(f.saved().con.length, 1)
  assert.ok(f.saved().con[0].sau > Date.now())
  const next = f.fresh(), another = await open(next)
  assert.ok(existsSync(another))
  await next.close()
  assert.equal(f.saved().con[0].lan, 2, 'defer another retry without blocking the next job')
})

test('20 retry after an interrupted cleanup never deletes a reused directory', async t => {
  const f = play(t, { faults: { 'worktree rm': ['offline'] } }), dir = await open(f.hands)
  await f.hands.close()
  assert.equal(f.saved().con.length, 1)
  mkdirSync(dir)
  writeFileSync(join(dir, 'keep'), 'mine')
  await f.fresh().clean()
  assert.equal(readFileSync(join(dir, 'keep'), 'utf8'), 'mine')
  assert.deepEqual(f.saved().con, [])
})

test('19 and 20 removal while Orca is down retains the pending account, project and terminal operations', async t => {
  const f = play(t, { selected: 'a', faults: { 'account list': ['offline'], 'project setup-delete': ['offline'], 'terminal close': ['offline'] } })
  f.save({ kho: { demo: 'r1' }, cua_so: 'term', chon: { hang: 'codex', truoc: 'system', sau: 'a' } })
  await f.hands.forget()
  assert.equal(f.saved().con.length, 2)
  assert.equal(f.saved().chon.truoc, 'system')
  assert.deepEqual(f.saved().kho, {})
  await f.fresh().clean()
  assert.equal(f.state().selected, 'system')
  assert.deepEqual(f.saved().con, [])
  assert.equal(f.state().log.filter(line => line === 'project setup-delete').length, 2)
  assert.equal(f.state().log.filter(line => line === 'terminal close').length, 2)
})
