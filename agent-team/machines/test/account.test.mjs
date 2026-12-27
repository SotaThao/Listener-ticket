// Recovery at the boundaries of account select, worker start and account restore.
import assert from 'node:assert/strict'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { setTimeout as wait } from 'node:timers/promises'
import { play } from './play.mjs'

const chon = { hang: 'codex', truoc: 'system', sau: 'a' }
function start(t, given) {
  const f = play(t, given), ticketDir = join(f.root, 'ticket')
  mkdirSync(ticketDir)
  f.save({ dang: { cay: ticketDir } })
  return { ...f, ticketDir, go: (options = {}) => f.hands.agent({ ticketDir, model: 'gpt', prompt: 'test', ...options }) }
}

test('18 an old result cannot hide a quota stop and the next account resumes the same job', async t => {
  const f = start(t, { plays: [{ ends: 'failed', uses: 100, says: 'You have hit your usage limit', files: { 'journal/old.md': 'step' } },
    { ends: 'succeeded', files: { 'RESULT.json': '"fresh"' } }] })
  writeFileSync(join(f.ticketDir, 'RESULT.json'), 'stale')
  await f.go()
  assert.deepEqual(f.state().used.map(row => row[0]), ['a', 'b'])
  assert.equal(f.state().selected, 'system')
  assert.equal(JSON.parse(readFileSync(join(f.ticketDir, 'RESULT.json'), 'utf8')), 'fresh')
  assert.equal(readFileSync(join(f.ticketDir, 'journal/old.md'), 'utf8'), 'step')
})

test('19 restarting before or after selection, or after a manual change, preserves the human choice', async t => {
  const f = play(t)
  for (const [selected, want] of [['system', 'system'], ['a', 'system'], ['b', 'b']]) {
    f.save({ chon })
    f.change({ selected })
    writeFileSync(join(f.home, 'viec.md'), 'private')
    await f.fresh().clean()
    assert.equal(f.state().selected, want)
    assert.equal(f.saved().chon, null)
    assert.ok(!existsSync(join(f.home, 'viec.md')))
  }
  assert.equal(f.state().log.filter(command => command.startsWith('account select')).length, 1)
})

test('19 a lost account-select reply restores the old selection and removes the prompt', async t => {
  const f = start(t, { faults: { 'account select': ['lost'] } })
  await assert.rejects(f.go(), { code: 'orca_missing' })
  assert.deepEqual(f.state().before[0][1].chon, chon)
  assert.equal(f.state().selected, 'system')
  assert.equal(f.saved().chon, null)
  assert.ok(!existsSync(join(f.home, 'viec.md')))
  assert.ok(!f.state().used)
})

test('19 and 20 a dispatch is saved before returning the selection and a failed return is retried on restart', async t => {
  const f = start(t, { faults: { 'account select': [null, 'offline'], 'account list': [null, 'offline'] }, plays: [{ ends: 'succeeded', files: { 'RESULT.json': '{}' } }] })
  // First list is for choosing. The second is the interrupted return.
  await f.go()
  assert.equal(f.state().selected, 'a')
  assert.deepEqual(f.saved().chon, chon)
  await f.fresh().clean()
  assert.deepEqual(f.saved().chon, chon)
  await f.fresh().clean()
  assert.equal(f.state().selected, 'system')
  assert.equal(f.saved().chon, null)
  f.change({ plays: [{ ends: 'succeeded', files: { 'RESULT.json': '{}' } }] })
  f.save({ dang: { cay: f.ticketDir } })
  await f.go()
  const saved = f.state().before.at(-1)[1]
  assert.equal(saved.dang.viec, f.state().work.id)
  assert.deepEqual(saved.chon, chon)
})

test('20 a failed start still returns the choice and an unconfirmed stop never starts a second Agent', async t => {
  const f = start(t, { faults: { 'orchestration worker-start': ['offline'], 'orchestration worker-stop': ['offline'] },
    plays: [{ ends: 'failed', says: 'You have hit your usage limit', uses: 100 }] })
  await assert.rejects(f.go(), { code: 'offline' })
  assert.equal(f.state().selected, 'system')
  assert.equal(f.saved().chon, null)
  await assert.rejects(f.go(), { message: 'agent_stopped' })
  assert.equal(f.state().used.length, 1)
  assert.equal(f.saved().dang.viec, f.state().work.id)
  await f.fresh().clean()
  assert.deepEqual(f.state().stopped, [f.state().work.id])
})

test('20 a stop interrupts a worker-show command that never answers in time', async t => {
  const f = start(t, { waitFor: 'orchestration worker-show', plays: [{}] }), stop = new AbortController()
  const running = assert.rejects(f.go({ signal: stop.signal }), /cancelled/)
  const marker = join(f.home, 'waiting')
  for (let i = 0; !existsSync(marker) && i < 400; i++) await wait(50)
  const at = Date.now()
  stop.abort()
  await running
  assert.ok(existsSync(marker))
  assert.ok(Date.now() - at < 10000)
  assert.deepEqual(f.state().stopped, [f.state().work.id])
})

test('R12 partial JSON at quota resumes on another account and accepts a valid BOM result', async t => {
  const f = start(t, { plays: [
    { ends: 'failed', uses: 100, says: 'You have hit your usage limit', files: { 'RESULT.json': '{"status":' } },
    { ends: 'succeeded', files: { 'RESULT.json': '\uFEFF{"status":"fixed"}' } },
  ] })
  await f.go()
  assert.deepEqual(f.state().used.map(([id]) => id), ['a', 'b'])
  assert.equal(readFileSync(join(f.ticketDir, 'RESULT.json'), 'utf8'), '\uFEFF{"status":"fixed"}')
})

test('R12 a finished Agent with invalid JSON reports the file instead of waiting', async t => {
  const f = start(t, { plays: [{ ends: 'succeeded', files: { 'RESULT.json': '{' } }] })
  await assert.rejects(f.go(), { message: 'agent_stopped', reason: /RESULT.json.*JSON/ })
  assert.equal(f.state().used.length, 1)
})

test('R12 a stale question cannot keep a failed dispatch waiting on a partial result', async t => {
  const f = start(t, { plays: [{ ends: 'failed', asks: 'Old question', files: { 'RESULT.json': '{"value":' } }] })
  await assert.rejects(f.go({ signal: AbortSignal.timeout(10000) }), { message: 'agent_stopped', reason: /RESULT.json.*JSON/ })
  assert.equal(f.state().work.looks, 1)
})
