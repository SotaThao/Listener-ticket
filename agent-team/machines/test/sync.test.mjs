// The real packing and desk, with a controllable wire so a response can be lost after the write.
import assert from 'node:assert/strict'
import fs, { chmodSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, rmSync, utimesSync, writeFileSync } from 'node:fs'
import { syncBuiltinESMExports } from 'node:module'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { setTimeout as wait } from 'node:timers/promises'
import { readResult } from '../../bots/tg-triage.mjs'
import { desk as makeDesk } from '../gate.mjs'
import { changes, decode, encode, file, look, put } from '../pack.mjs'
import { work } from '../worker.mjs'

const data = value => Buffer.from(value).toString('base64')
function temp(t) {
  const dir = mkdtempSync(join(tmpdir(), 'dong-bo-'))
  t.after(() => rmSync(dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 }))
  return dir
}
const until = async check => {
  for (let n = 0; n < 400; n++) { if (check()) return; await wait(10) }
  throw new Error('waiting for the worker')
}
function pair(t) {
  const host = temp(t), dir = temp(t), desk = makeDesk({ machines: { working() {} } })
  put(host, { tep: [['repo/a.ts', data('initial'), 0]] })
  const f = { host, dir, desk, posts: [] }
  desk.give('A', { id: 'j', dir: host, bo_qua: '^(?:out|node_modules)$', prompt: 'test', chuan_bi: [] },
    { events() {}, answer: result => { f.result = result } })
  t.mock.method(globalThis, 'fetch', async (_, { method, body }) => {
    if (method === 'GET') return new Response(await encode(await desk.hand('A', 'j')))
    const packet = await decode(body)
    f.posts.push(packet)
    const response = f.before?.(packet)
    if (response) return response
    const reply = desk.take('A', 'j', packet)
    return f.after?.(packet, reply) || new Response(await encode(reply))
  })
  f.run = async agent => {
    const stop = new AbortController(), timer = setTimeout(() => stop.abort(), 10000)
    try {
      return await work({ url: 'http://mock' }, 'j', { every: 10, stop, hands: { open: async () => dir, agent, close: async () => {} } })
    } finally { clearTimeout(timer) }
  }
  return f
}

test('01 a lost receipt must not lose an undo, a deletion or a new file', async t => {
  const f = pair(t)
  put(f.host, { tep: [['repo/again.ts', data('keep'), 0]] })
  let lost = false
  f.after = p => {
    if (!lost && p.tep) { lost = true; throw new Error('lost after take') }
  }
  assert.ok(await f.run(async () => {
    put(f.dir, { tep: [['repo/a.ts', data('temporary')], ['repo/new.ts', data('extra')], ['evidence/1.png', data('image')]], xoa: ['repo/again.ts'] })
    await until(() => lost)
    put(f.dir, { tep: [['repo/a.ts', data('initial')], ['repo/again.ts', data('keep')]], xoa: ['repo/new.ts'] })
  }))
  assert.ok(f.result.ket_qua)
  assert.equal(readFileSync(join(f.host, 'repo/a.ts'), 'utf8'), 'initial')
  assert.equal(readFileSync(join(f.host, 'repo/again.ts'), 'utf8'), 'keep')
  assert.equal(existsSync(join(f.host, 'repo/new.ts')), false)
})

test('01 an uncertain note still waits for two equal looks, even while an image travels', async t => {
  const f = pair(t), note = 'journal/buoc-01.md', got = []
  let next = false
  f.before = () => { if (f.posts.length === 1) writeFileSync(join(f.dir, 'evidence/a.png'), 'photo') }
  f.after = p => {
    const sent = p.tep?.find(([path]) => path === note)
    if (sent) got.push(sent[1])
    if (got.length === 1 && sent) {
      writeFileSync(join(f.dir, note), 'half')
      next = true
      return new Response('truncated reply')
    }
    if (next) { next = false; writeFileSync(join(f.dir, note), 'finished') }
  }
  assert.ok(await f.run(async () => {
    writeFileSync(join(f.dir, note), 'first')
    await until(() => got.length >= 2)
  }))
  assert.ok(f.result.ket_qua)
  assert.deepEqual(got, [data('first'), data('finished')])
  assert.ok(f.posts.some(p => p.tep?.length === 1 && p.tep[0][0] === 'evidence/a.png'))
})

test('01 a note changed between scanning and packing cannot travel under the old receipt', t => {
  const dir = temp(t), note = 'journal/buoc-01.md'
  put(dir, { tep: [[note, data('first')]] })
  const scanned = look(dir, () => true)
  writeFileSync(join(dir, note), 'second')
  assert.throws(() => changes(dir, new Map(), scanned), /vừa đổi/)
})

test('01 a locked file does not prevent a stop reaching the Agent', async t => {
  const f = pair(t), path = join(f.dir, 'repo/a.ts'), read = fs.readFileSync
  let locked = false, stopped = false
  const mock = t.mock.method(fs, 'readFileSync', (name, ...args) => {
    if (locked && name === path) throw new Error('locked')
    return read(name, ...args)
  })
  syncBuiltinESMExports()
  f.before = () => new Response('gone', { status: 410 })
  try {
    assert.equal(await f.run(async ({ signal }) => {
      writeFileSync(path, 'new')
      locked = true
      await until(() => signal.aborted)
      stopped = true
    }), false)
  } finally { mock.mock.restore(); syncBuiltinESMExports() }
  assert.ok(stopped)
  assert.equal(f.posts.length, 1)
})

for (const during of [true, false]) test('01 a refused package is reported once without files ' + (during ? 'during work' : 'at the end'), async t => {
  const f = pair(t)
  f.before = p => p.tep && new Response('refused', { status: 400 })
  assert.ok(await f.run(async ({ signal, onProgress }) => {
    onProgress({ action: 'work' })
    writeFileSync(join(f.dir, 'journal/buoc-01.md'), 'step')
    if (during) await until(() => signal.aborted)
  }))
  assert.equal(f.result.loi.message, 'machine_files')
  assert.deepEqual(Object.keys(f.posts.at(-1)).sort(), ['luot', 'so', 'xong'])
  assert.equal(f.posts.filter(p => p.tep).length, 1)
  assert.equal(existsSync(join(f.host, 'journal/buoc-01.md')), false)
})

for (const temporary of [true, false]) test('01 a ' + (temporary ? 'temporary' : 'persistent') + ' read error never deletes the host file', async t => {
  const f = pair(t), path = join(f.dir, 'repo/a.ts'), read = fs.readFileSync
  let count = 0
  const mock = t.mock.method(fs, 'readFileSync', (name, ...args) => {
    if (name === path && count && (++count < 4 || !temporary)) throw Object.assign(new Error('locked'), { code: 'EBUSY' })
    return read(name, ...args)
  })
  syncBuiltinESMExports()
  try {
    assert.ok(await f.run(async () => { writeFileSync(path, 'new'); count = 1 }))
  } finally { mock.mock.restore(); syncBuiltinESMExports() }
  if (temporary) assert.ok(f.result.ket_qua)
  else {
    assert.equal(f.result.loi.message, 'machine_files')
    assert.match(f.result.loi.reason, /locked/)
    assert.ok(count >= 7)
  }
  assert.equal(readFileSync(join(f.host, 'repo/a.ts'), 'utf8'), temporary ? 'new' : 'initial')
})

test('02 case-only rename, including its parent, survives a retry and two aliases are refused', t => {
  const dir = temp(t), a = 'repo/src/demo.ts', b = 'repo/Src/Demo.ts'
  put(dir, { tep: [[a, data('old'), 0]] })
  const delta = { tep: [[b, data('new'), 0]], xoa: [a] }
  put(dir, delta)
  put(dir, delta)
  assert.deepEqual([...look(dir, () => true).keys()], [b])
  assert.equal(readFileSync(join(dir, b), 'utf8'), 'new')
  assert.throws(() => put(dir, { tep: [[b, data('X')], [a, data('Y')]], xoa: [b] }), /chữ hoa/)
  assert.throws(() => put(dir, { tep: [['repo/src/a', data('X')], ['repo/Src/b', data('Y')]] }), /chữ hoa/)
  assert.equal(readFileSync(join(dir, b), 'utf8'), 'new')
})

test('02 replacing a file by a folder and back does not leave an empty directory', t => {
  const dir = temp(t)
  put(dir, { tep: [['repo/item', data('a')]] })
  for (let i = 0; i < 2; i++) put(dir, { xoa: ['repo/item'], tep: [['repo/item/a', data('b')]] })
  for (let i = 0; i < 2; i++) put(dir, { xoa: ['repo/item/a'], tep: [['repo/item', data('c')]] })
  assert.equal(readFileSync(join(dir, 'repo/item'), 'utf8'), 'c')
})

test('02 writing a file must preserve a neighbouring file named like an old temporary file', t => {
  const dir = temp(t)
  put(dir, { tep: [['repo/a.dang-ghi', data('keep')], ['repo/a', data('new')]] })
  assert.equal(readFileSync(join(dir, 'repo/a.dang-ghi'), 'utf8'), 'keep')
})

test('13 a lost mark is repeated until acknowledged and counted only once', async t => {
  const f = pair(t), mark = 'journal/buoc-01.ok'
  mkdirSync(join(f.host, 'journal'))
  let replies = 0
  f.after = (_, reply) => {
    if (reply.tep.some(([path]) => path === mark) && ++replies === 1) throw new Error('lost mark')
  }
  assert.ok(await f.run(async () => {
    writeFileSync(join(f.host, mark), 'saved')
    await until(() => existsSync(join(f.dir, mark)))
    await until(() => f.posts.some(p => p.dau?.some(([path]) => path === mark)))
    f.saved = f.desk.of('A').saved
  }))
  assert.ok(f.result.ket_qua)
  assert.deepEqual([replies, f.saved], [2, 1])
})

test('24 the final scan reads equal-size, equal-time edits and preserves binary data', async t => {
  const f = pair(t), at = new Date(1700000000000), name = 'repo/ảnh.bin', bytes = Buffer.from([0, 255, 13, 10])
  assert.ok(await f.run(async () => {
    writeFileSync(join(f.dir, name), bytes)
    const path = join(f.dir, 'repo/a.ts')
    const write = text => { writeFileSync(path, text); utimesSync(path, at, at) }
    write('abc')
    writeFileSync(join(f.dir, 'evidence/a.png'), 'picture')
    await until(() => readFileSync(join(f.host, 'repo/a.ts'), 'utf8') === 'abc')
    write('xyz')
    put(f.dir, { tep: [['repo/out/cache', data('ignored')]] })
  }))
  assert.ok(f.result.ket_qua)
  assert.equal(readFileSync(join(f.host, 'repo/a.ts'), 'utf8'), 'xyz')
  assert.deepEqual(readFileSync(join(f.host, name)), bytes)
  assert.equal(existsSync(join(f.host, 'repo/out')), false)
})

test('24 the executable mark travels separately from content and an unknown mark keeps the old mode', t => {
  const dir = temp(t), path = 'repo/run', full = join(dir, path)
  put(dir, { tep: [[path, data('start'), 0]] })
  const before = look(dir, () => true)
  if (process.platform === 'win32') {
    assert.equal(file(dir, path)[2], null)
    const prior = new Map([[path, { ...before.get(path), sha: before.get(path).sha + '+x' }]])
    assert.equal(changes(dir, prior, look(dir, () => true, prior)).tep.length, 1)
    return
  }
  chmodSync(full, 0o755)
  assert.equal(changes(dir, before, look(dir, () => true, before)).tep[0][2], 1)
  put(dir, { tep: [[path, data('new'), null]] })
  assert.equal(lstatSync(full).mode & 0o111, 0o111)
  put(dir, { tep: [[path, data('new'), 0]] })
  assert.equal(lstatSync(full).mode & 0o111, 0)
})

test('25 the gate strips the PowerShell BOM only from RESULT.json for the real DEV reader', async t => {
  const f = pair(t), body = '\uFEFF' + JSON.stringify({ status: 'fixed', page: '/vi', steps: ['Đạt'] })
  assert.ok(await f.run(async () => {
    writeFileSync(join(f.dir, 'RESULT.json'), body)
    writeFileSync(join(f.dir, 'repo/a.ts'), body)
  }))
  assert.equal(readResult(f.host, 'fix').status, 'fixed')
  assert.equal(readFileSync(join(f.host, 'repo/a.ts'), 'utf8'), body)
})

test('01 a corrected note with the same size and time is delivered before the Agent exits', async t => {
  const f = pair(t), path = 'journal/buoc-01.md', at = new Date(1700000000000)
  const write = text => { const full = join(f.dir, path); writeFileSync(full, text); utimesSync(full, at, at) }
  const arrived = text => f.posts.some(p => !p.xong && p.tep?.some(([name, value]) => name === path && value === data(text)))
  assert.ok(await f.run(async () => {
    write('first')
    await until(() => arrived('first'))
    write('fixed')
    await until(() => arrived('fixed'))
  }))
  assert.ok(f.result.ket_qua)
  assert.equal(readFileSync(join(f.host, path), 'utf8'), 'fixed')
})

for (const applied of [true, false]) test('R1 late ' + (applied ? 'duplicate' : 'delivery') + ' cannot undo a newer packet or finish the job', async t => {
  const f = pair(t), path = 'repo/a.ts', value = () => readFileSync(join(f.host, path), 'utf8')
  let held, replayed = false
  f.before = packet => {
    if (!held && packet.tep) {
      held = packet
      if (!applied) throw new Error('delivery delayed')
    }
  }
  f.after = packet => {
    if (packet === held) throw new Error('receipt lost')
    if (!replayed && value() === 'final') {
      for (const so of [held.so, packet.so]) {
        f.desk.take('A', 'j', { ...held, so, xong: { ket_qua: {} } })
      }
      replayed = true
    }
  }
  assert.ok(await f.run(async () => {
    for (const text of ['draft', 'final']) {
      writeFileSync(join(f.dir, path), text)
      writeFileSync(join(f.dir, 'evidence/a'), text)
      await until(() => text === 'draft' ? held : replayed)
    }
    assert.equal(f.result, undefined)
  }))
  assert.ok(f.result.ket_qua)
  assert.equal(value(), 'final')
  assert.deepEqual(f.posts.map(p => p.so), f.posts.map((_, i) => i + 1))
})

test('R1 a lost final receipt is acknowledged once without applying the retry', async t => {
  const f = pair(t), path = 'repo/a.ts'
  let first
  f.after = packet => {
    if (packet.xong && !first) {
      first = f.result
      writeFileSync(join(f.host, path), 'after delivery')
      throw new Error('final receipt lost')
    }
  }
  assert.ok(await f.run(async () => { writeFileSync(join(f.dir, path), 'final') }))
  assert.ok(first.ket_qua)
  assert.equal(first, f.result)
  assert.equal(readFileSync(join(f.host, path), 'utf8'), 'after delivery')
  assert.deepEqual(f.posts.filter(p => p.xong).map(p => p.so), [1, 2])
})

test('R3 a note travels with equal-time equal-size code before the last scan', async t => {
  const f = pair(t), path = 'repo/a.ts', name = join(f.dir, path), note = 'journal/buoc-01.md'
  let snapshot
  f.after = p => { if (!p.xong && p.tep?.some(([x]) => x === note)) snapshot = readFileSync(join(f.host, path), 'utf8') }
  assert.ok(await f.run(async () => {
    utimesSync(name, 1700000000, 1700000000)
    await until(() => f.posts.length > 1)
    const time = lstatSync(name).mtimeMs
    writeFileSync(name, 'changed')
    utimesSync(name, time / 1000, time / 1000)
    assert.equal(lstatSync(name).mtimeMs, time)
    writeFileSync(join(f.dir, note), 'step')
    await until(() => snapshot)
  }))
  assert.equal(snapshot, 'changed')
})

test('R8 a lost correction is restored from disk and removed when the host replaces it', async t => {
  const f = pair(t), mark = 'journal/buoc-01.sua', ok = 'journal/buoc-01.ok'
  assert.ok(await f.run(async () => {
    put(f.host, { tep: [[mark, data('redo')]] })
    await until(() => existsSync(join(f.dir, mark)))
    await until(() => f.posts.at(-1).dau.some(([path]) => path === mark))
    rmSync(join(f.dir, mark))
    await until(() => existsSync(join(f.dir, mark)))
    put(f.host, { tep: [[ok, data('saved')]], xoa: [mark] })
    await until(() => existsSync(join(f.dir, ok)))
  }))
  assert.equal(existsSync(join(f.dir, mark)), false)
  assert.equal(readFileSync(join(f.dir, ok), 'utf8'), 'saved')
})

test('R9 a late path conflict leaves the entire package untouched', t => {
  const dir = temp(t)
  put(dir, { tep: [['repo/old', data('keep')], ['repo/Demo.ts', data('old')], ['repo/file', data('x')]] })
  for (const path of ['repo/demo.ts', 'repo/file/child', 'repo/FILE']) {
    assert.throws(() => put(dir, { xoa: ['repo/old'], tep: [['repo/new', data('new')], [path, data('bad')]] }), { code: 'pack' })
    assert.equal(readFileSync(join(dir, 'repo/old'), 'utf8'), 'keep')
    assert.equal(existsSync(join(dir, 'repo/new')), false)
    assert.equal(readFileSync(join(dir, 'repo/Demo.ts'), 'utf8'), 'old')
  }
})

test('R9 an interrupted write restores old bytes and the same package can be retried', t => {
  const dir = temp(t), rename = fs.renameSync, target = join(dir, 'repo/new')
  put(dir, { tep: [['repo/src/a', data('keep')], ['repo/b', data('old')]] })
  const delta = { xoa: ['repo/src/a'], tep: [['repo/b', data('updated')], ['repo/new', data('added')]] }
  const mock = t.mock.method(fs, 'renameSync', (from, to) => {
    if (to === target) throw new Error('locked')
    return rename(from, to)
  })
  syncBuiltinESMExports()
  try { assert.throws(() => put(dir, delta), /locked/) } finally { mock.mock.restore(); syncBuiltinESMExports() }
  assert.equal(readFileSync(join(dir, 'repo/src/a'), 'utf8'), 'keep')
  assert.equal(readFileSync(join(dir, 'repo/b'), 'utf8'), 'old')
  put(dir, delta)
  assert.equal(readFileSync(target, 'utf8'), 'added')
  assert.equal(readFileSync(join(dir, 'repo/b'), 'utf8'), 'updated')
  assert.equal(existsSync(join(dir, 'repo/src')), false)
})

test('R15 only generated temporary names are excluded from handoff', async t => {
  const f = pair(t), ours = 'repo/a.dang-ghi', tmp = 'repo/' + 'f'.repeat(24) + '.dang-ghi'
  put(f.host, { tep: [[ours, data('real')], [tmp, data('temp')]] })
  assert.ok(await f.run(async () => {
    assert.equal(readFileSync(join(f.dir, ours), 'utf8'), 'real')
    assert.equal(existsSync(join(f.dir, tmp)), false)
    writeFileSync(join(f.dir, ours), 'edit')
  }))
  assert.equal(readFileSync(join(f.host, ours), 'utf8'), 'edit')
  assert.equal(readFileSync(join(f.host, tmp), 'utf8'), 'temp')
})

test('R8 an unreadable mark neither acknowledges itself nor blocks a stop', async t => {
  const f = pair(t), path = 'journal/buoc-01.ok', read = fs.readFileSync
  let locked = false
  const mock = t.mock.method(fs, 'readFileSync', (name, ...args) => {
    if (locked && name === join(f.dir, path)) throw new Error('locked')
    return read(name, ...args)
  })
  syncBuiltinESMExports()
  f.before = () => new Response('gone', { status: 410 })
  try {
    assert.equal(await f.run(async ({ signal }) => {
      writeFileSync(join(f.dir, path), 'old')
      locked = true
      await until(() => signal.aborted)
    }), false)
  } finally { mock.mock.restore(); syncBuiltinESMExports() }
  assert.equal(f.posts.length, 1)
  assert.deepEqual(f.posts[0].dau, [])
})

test('R9 malformed file bytes or mode never consume an earlier deletion', t => {
  const dir = temp(t), path = 'repo/keep'
  put(dir, { tep: [[path, data('keep')]] })
  for (const bad of [['repo/a', '?!@='], ['repo/a', 'YQ'], ['repo/a', data('a'), 2]]) {
    assert.throws(() => put(dir, { tep: [['repo/b', data('b')], bad], xoa: [path] }), { code: 'pack' })
    assert.equal(readFileSync(join(dir, path), 'utf8'), 'keep')
    assert.equal(existsSync(join(dir, 'repo/b')), false)
  }
})
