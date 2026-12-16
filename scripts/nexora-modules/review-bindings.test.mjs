import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, realpathSync, renameSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { applyReview as applyFE } from './fe/review-bindings.mjs'
import be from './be/review-bindings.js'

const cases = [
  { name: 'FE', apply: applyFE, rootKey: 'ROOT',
    pin: '00496d2b36d362b6129697ec5411871a7d2db070', first: 'src/constants/restaurantRoutes.ts' },
  { name: 'BE', apply: be.applyReview, rootKey: 'R',
    pin: 'd2f4102d72ef3e0ad88172ef20f4407fd78cf57a', first: 'backend/src/Application/Features/Restaurant/Access' },
]

function fixture(t, c) {
  const root = mkdtempSync(join(realpathSync(tmpdir()), 'nexora-review-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const first = join(root, c.first)
  mkdirSync(dirname(first), { recursive: true })
  const opts = { [c.rootKey]: root, BRANCH: 'master', COMMIT: c.pin }
  if (c.name === 'FE') opts.PLATFORM = 'webapp'

  function createFirst() {
    if (c.name === 'FE') writeFileSync(first, '')
    else mkdirSync(first)
  }
  function rejects(expected, overrides = {}, id = 'existing') {
    const rows = [{ id, actors: ['merchant'], related: [], rel: [] }]
    const before = structuredClone(rows)
    try {
      assert.throws(() => c.apply(rows, { ...opts, ...overrides }), expected)
    } finally {
      assert.deepStrictEqual(rows, before)
    }
  }
  return { first, createFirst, rejects }
}

for (const c of cases) {
  test(c.name + ' requires the full pin and master branch', t => {
    const { rejects } = fixture(t, c)
    rejects(/pinned master/i, { COMMIT: c.pin.slice(0, 7) })
    rejects(/pinned master/i, { COMMIT: '0'.repeat(40) })
    rejects(/pinned master/i, { BRANCH: 'main' })
    if (c.name === 'FE') rejects(/pinned master/i, { PLATFORM: 'app' })
  })
  test(c.name + ' rejects a missing source', t => {
    const { first, rejects } = fixture(t, c)
    rejects({ code: 'ENOENT', path: first })
  })
  test(c.name + ' rejects a source swapped for a symlink', t => {
    const { first, createFirst, rejects } = fixture(t, c)
    createFirst()
    renameSync(first, first + '.real')
    symlinkSync(first + '.real', first, c.name === 'FE' ? 'file' : 'dir')
    rejects(/unexpected review source/i)
  })
  test(c.name + ' rejects a symlink above the leaf', t => {
    const { createFirst, first, rejects } = fixture(t, c)
    createFirst()
    const parent = dirname(first)
    renameSync(parent, parent + '.real')
    symlinkSync(parent + '.real', parent, 'dir')
    rejects(/unexpected review source/i)
  })
  test(c.name + ' rejects a duplicate binding before extraction', t => {
    const { createFirst, rejects } = fixture(t, c)
    createFirst()
    rejects(/restaurant-management/, {}, 'restaurant-management')
  })
}
