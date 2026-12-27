// A real DEV turn with a local Git mirror, a saved journal and a simulated account limit.
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { fix } from '../../bots/dev.mjs'
import { turn } from '../../bots/run.mjs'
import { DONE, note, place, png, setup, wait } from '../../bots/test/support.mjs'
import { choose, usedOf } from '../accounts.mjs'
import { desk, tend } from '../gate.mjs'

const limits = {
  status: 'ok', session: { usedPercent: 100, resetsAt: 2e12 },
  weekly: { usedPercent: 97, resetsAt: 3e12 }, monthly: { usedPercent: 20, resetsAt: 4e12 },
}
const account = { hang: 'codex', id: 'one', ...usedOf(limits) }

test('26 wait for all full windows of each account, then pick the earliest eligible account', () => {
  assert.deepEqual(usedOf(limits), { dung: 100, moi: 3e12 })
  assert.deepEqual(usedOf({ ...limits, weekly: { usedPercent: 95 } }), { dung: 100, moi: null })
  assert.throws(() => choose([account, { ...account, id: 'two', moi: 2.5e12 }], 'codex'), { quota: true, resetAt: 2.5e12 })
  assert.throws(() => choose([account], 'codex'), { quota: true, resetAt: 3e12 })
})

test('16 and 26 removing a claimed DEV with no active job restores its saved step on B and preserves the quota notice', async t => {
  const code = 'const a = 9;\nconst b = 2;\n'
  let called = 0, restored, saved, why
  const s = await setup(t, { fix: async ({ ticketDir: dir, prompt }) => {
    if (++called === 1) {
      place(dir, { 'evidence/before.png': png(1), 'repo/src/a.tsx': code, 'journal/buoc-01.md': note('Bước trên máy A') })
      const mark = join(dir, 'journal/buoc-01.ok')
      for (let n = 0; !existsSync(mark) && n < 300; n++) await wait(100)
      saved = readFileSync(mark, 'utf8')
      try { choose([account], 'codex') } catch (error) { why = error.reason; throw error }
    }
    restored = [readFileSync(join(dir, 'repo/src/a.tsx'), 'utf8'), existsSync(join(dir, 'evidence/before.png')), prompt.includes('Bước trên máy A')]
    place(dir, { 'evidence/after.png': png(2), 'journal/buoc-02.md': note('Xong trên máy B'), 'RESULT.json': JSON.stringify(DONE) })
  } })
  const { team, ctx } = s, id = s.toFix()
  await turn({ team, of: () => ctx }, 'dev', 'dev-A', { may: 'A' })
  assert.match(saved, /bước 1/)
  assert.match(why, /làm mới lúc/)
  assert.ok(s.told().some(([kind, text]) => kind === 'het-quota' && text.includes(why)))
  assert.equal(team.get(id).nguoi_giu, null)
  const old = s.dev(), stopped = []
  let removed
  const machines = {
    list: () => [{ ten: 'A', trang_thai: 'dang-go', noi: true, luc: Date.now() }],
    leaving: () => [{ ten: 'A', go_ngay: false }], removed: name => { removed = name },
  }
  tend({ team, machines, desk: desk({ machines }), waits: new Map(), children: { has: () => true, stop: name => stopped.push(name) } })
  assert.deepEqual([removed, stopped, team.holds(old), team.get(id).trang_thai], ['A', ['A'], false, 'dang-chuyen'])
  team.beat('B')
  team.event('dieu-phoi', id, 'giao-may', { may: 'B', model: 'm@high', ly_do: 'Đã gỡ A' }, team.claim('dieu-phoi', 'dp').key)
  const last = await fix(ctx, team.claim('dev', 'dev-B', { may: 'B' }))
  assert.deepEqual(restored, [code, true, true])
  assert.deepEqual([called, last.trang_thai], [2, 'dang-kiem'])
})
