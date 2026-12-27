import assert from 'node:assert/strict'
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, symlinkSync, utimesSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { dirname, join } from 'node:path'
import { quotaReset, runCodexAgent } from '../codex-agent.mjs'
import { describe, test } from 'node:test'
import { options as nexora, sweepOnce } from '../gd2-runner.mjs'
import { options, originalMessages, readPlan, refreshSource } from '../microbig-gd2.mjs'
import { pastUsage, processJob, processProbe, sweepJobs } from '../microbig-gd3.mjs'
import { projectToken } from '../microbig-workspace.mjs'
import { agent, DONE, fakes, fixture, git, job, MAIN, place, png } from './support.mjs'

describe('microbig', { concurrency: 6 }, () => {
const using = (name, body) => test(name, async () => { const f = fixture(); try { await body(f) } finally { f.close() } })
const progress = f => JSON.parse(readFileSync(join(f.cfg.progressDir, 'ticket-101.json'), 'utf8'))
const run = (f, more, spec) => processJob(job(f.main, spec), f.cfg, fakes(f, more))

using('a fix is delivered with its files, pictures, checks and reply', async f => {
  place(join(f.cfg.tickets, 'bug/ticket-101'), { 'context/request.md': '- Ảnh lệch', 'context/messages.md': '> https://drive.example/a_b', 'RESULT.md': 'GĐ2', 'evidence/01.png': png(), 'context/telegram/01.png': png() })
  const stages = [], deps = fakes(f)
  let seen
  const inner = deps.agent
  deps.agent = async o => {
    seen = [readFileSync(join(o.ticketDir, 'context/gd2/RESULT.md'), 'utf8'), existsSync(join(o.ticketDir, 'context/telegram/01.png')),
      existsSync(join(o.ticketDir, 'repo/node_modules/x/index.js')), JSON.parse(readFileSync(join(o.ticketDir, 'context/APPROVED.json'), 'utf8')).scope,
      git(join(o.ticketDir, 'repo'), 'status', '--porcelain'), o.prompt.includes('- Ảnh lệch'), o.prompt.includes('https://drive.example/a_b')]
    return inner({ ...o, onProgress: e => { o.onProgress(e); stages.push(progress(f).stage) } })
  }
  const out = await processJob(job(f.main), f.cfg, deps)
  assert.deepEqual(seen, ['GĐ2', true, true, ['src/a.tsx'], '', true, true])
  assert.equal(out.state, 'done', JSON.stringify(out))
  assert.deepEqual(out.files, { 'src/a.tsx': 'const a = 10;\nconst b = 2;\n' })
  assert.deepEqual(stages, ['reproduce', 'fix', 'prove'])
  assert.deepEqual(out.checks.map(c => [c.name, c.ok]), [['lint', true], ['typecheck', true], ['test:unit', true], ['build', true]])
  assert.deepEqual(deps.calls, ['node scripts/prototype/media.mjs', 'npm run lint', 'npm run typecheck', 'npm run test:unit', 'npm run build'])
  assert.deepEqual(Object.keys(out.images), ['before.png', 'after.png'])
  assert.deepEqual(out.result.reply, DONE.reply)
  assert.ok(existsSync(join(f.cfg.jobs, out.id + '-before.png')) && existsSync(join(f.cfg.jobs, out.id + '-after.png')))
  assert.deepEqual(readdirSync(join(f.cfg.data, 'work', out.id)).sort(), ['RESULT.json', 'logs'], 'only the result and the logs are kept')
  const p = progress(f)
  assert.deepEqual([p.status, p.stage, p.trace_steps.length, p.error], ['done', 'done', 3, null])
})

using('what next dev writes by itself is neither refused nor delivered', async f => {
  const out = await run(f, { agent: agent(w => place(w, { 'repo/AGENTS.md': 'next\n', 'repo/CLAUDE.md': '@AGENTS.md\n' })) })
  assert.deepEqual([out.state, Object.keys(out.files || {})], ['done', ['src/a.tsx']])
})

using('a new test may be added, anything else outside the scope is refused', async f => {
  const good = await run(f, { agent: agent(w => place(w, { 'repo/tests-unit/anh.test.mjs': 'test\n' })) })
  assert.deepEqual(Object.keys(good.files).sort(), ['src/a.tsx', 'tests-unit/anh.test.mjs'])
  const wrong = {
    other: w => place(w, { 'repo/src/b.tsx': 'x\n' }), old_test: w => place(w, { 'repo/tests-unit/old.test.mjs': '// skip\n' }),
    added: w => place(w, { 'repo/src/new.tsx': 'x\n' }), ci: w => place(w, { 'repo/.github/workflows/x.yml': 'x\n' }),
    deleted: w => rmSync(join(w, 'repo/src/b.tsx')),
  }
  for (const [name, spoil] of Object.entries(wrong)) {
    const deps = fakes(f, { agent: agent(spoil) })
    const out = await processJob(job(f.main), f.cfg, deps)
    assert.deepEqual([out.state, out.code, 'files' in out], ['failed', 'scope', false], name)
    assert.equal(deps.calls.length, 1, name + ': no check runs')
  }
})

using('output that proves nothing is refused', async f => {
  const cases = [
    ['evidence', w => rmSync(join(w, 'evidence/before.png'))], ['evidence', w => writeFileSync(join(w, 'evidence/after.png'), 'x'.repeat(4000))],
    ['evidence', w => writeFileSync(join(w, 'evidence/after.png'), png(1))], ['evidence', w => writeFileSync(join(w, 'evidence/after.png'), png(2, 390, 844))],
    ['result', w => rmSync(join(w, 'RESULT.json'))], ['result', w => writeFileSync(join(w, 'RESULT.json'), '{"status":"ok"}')],
    ['result', w => writeFileSync(join(w, 'RESULT.json'), JSON.stringify({ ...DONE, page: 'http://x' }))],
    ['no_change', w => writeFileSync(join(w, 'repo/src/a.tsx'), 'const a = 1;\nconst b = 2;\n')],
    ['secret', w => writeFileSync(join(w, 'repo/src/a.tsx'), `const t = "ghp_${'a1'.repeat(18)}";\n`)],
    ['secret', w => writeFileSync(join(w, 'RESULT.json'), JSON.stringify({ ...DONE, change: 'ghp_' + 'a1'.repeat(18) }))],
    ['file_content', w => writeFileSync(join(w, 'repo/src/a.tsx'), Buffer.from([1, 0, 255]))],
  ]
  for (const [code, spoil] of cases) {
    const out = await run(f, { agent: agent(spoil) })
    assert.deepEqual([out.state, out.code, 'files' in out], ['failed', code, false], String(spoil))
    assert.deepEqual([progress(f).status, Boolean(progress(f).error)], ['failed', true])
  }
})

using('the checks decide, not the Agent', async f => {
  const failing = await run(f, { run: async (w, c, command) => ({ code: command.includes('typecheck') ? 2 : 0, tail: 'TS2322' }) })
  assert.deepEqual([failing.state, failing.code, failing.reason, failing.checks.map(c => c.ok)], ['failed', 'checks', 'npm run typecheck không đạt', [true, false]])
  const writes = await run(f, { run: async (w, cwd, command) => { if (command.includes('build')) place(cwd, { 'src/a.tsx': 'const a = 11;\n' }); return { code: 0, tail: '' } } })
  assert.equal(writes.code, 'changed_by_checks')
})

using('unit tests that fail by chance get one more run, broken ones do not pass', async f => {
  const tail = '✔ x (1ms)\n✖ update replaces label (2.8ms)\n✖ failing tests:\n\n✖ update replaces label (2.8ms)\n'
  const failing = times => { let runs = 0; return { count: () => runs, run: async (w, c, command) => command.includes('test:unit') && ++runs <= times ? { code: 1, tail } : { code: 0, tail: '' } } }
  const chance = failing(1)
  const out = await run(f, { run: chance.run })
  assert.deepEqual([out.state, chance.count(), out.checks.map(c => c.ok)], ['done', 2, [true, true, true, true]])
  assert.equal(readFileSync(join(f.cfg.data, 'work', out.id, 'logs/check-test-unit-first.log'), 'utf8'), tail)
  const broken = failing(9)
  const refused = await run(f, { run: broken.run })
  assert.deepEqual([refused.state, broken.count(), refused.reason], ['failed', 2, 'npm run test:unit không đạt: update replaces label'])
})

using('the Agent may stop and say why', async f => {
  const blocked = await run(f, { agent: agent(undefined, { status: 'blocked', reason: 'Không thấy lỗi.' }) })
  assert.deepEqual([blocked.state, blocked.code, blocked.reason], ['stopped', 'blocked', 'Không thấy lỗi.'])
  const wider = await run(f, { agent: agent(undefined, { status: 'needs_scope', reason: 'Cần b.', paths: ['src/b.tsx'] }) })
  assert.deepEqual([wider.state, wider.code, wider.paths], ['stopped', 'needs_scope', ['src/b.tsx']])
  assert.equal((await run(f, { agent: agent(undefined, { status: 'blocked' }) })).code, 'result', 'without a reason it is no answer')
})

using('pictures that cannot be uploaded do not lose the fix', async f => {
  const out = await run(f, { upload: async () => { throw new Error('login') } })
  assert.deepEqual([out.state, out.images], ['done', {}])
})

using('a CI repair starts from the earlier fix', async f => {
  let start, ci
  const out = await run(f, { agent: async o => {
    start = readFileSync(join(o.ticketDir, 'repo/src/a.tsx'), 'utf8')
    ci = JSON.parse(readFileSync(join(o.ticketDir, 'context/CI.json'), 'utf8'))
    place(o.ticketDir, { 'repo/src/a.tsx': 'const a = 12;\nconst b = 2;\n', 'RESULT.json': JSON.stringify({ status: 'fixed' }) })
    return {}
  } }, { id: '101-repair-0123456789abcdef', kind: 'repair', files: { 'src/a.tsx': 'const a = 11;\nconst b = 2;\n' }, ci: { step: 'lint', log: 'x' } })
  assert.deepEqual([start, ci.step], ['const a = 11;\nconst b = 2;\n', 'lint'])
  assert.deepEqual([out.state, out.files, out.evidence], ['done', { 'src/a.tsx': 'const a = 12;\nconst b = 2;\n' }, []], JSON.stringify(out))
})

using('the live check brings a verdict and a picture', async f => {
  writeFileSync(join(f.cfg.jobs, '101-fix-0123456789abcdef-before.png'), png())
  const live = { id: '101-live-0123456789abcdef', kind: 'live', source: '101-fix-0123456789abcdef', page: '/x', steps: ['a'], cause: 'c', change: 'd' }
  const look = status => async o => {
    assert.ok(existsSync(join(o.ticketDir, 'context/before.png')) && !existsSync(join(o.ticketDir, 'repo')))
    place(o.ticketDir, { 'evidence/live.png': png(3), 'RESULT.json': JSON.stringify({ status, note: 'Đã thấy' }) })
    return {}
  }
  for (const status of ['fixed', 'still', 'unsure']) assert.deepEqual((await run(f, { agent: look(status) }, live)).result, { status, note: 'Đã thấy' })
  const blind = await run(f, { agent: async o => { place(o.ticketDir, { 'RESULT.json': '{"status":"fixed"}' }); return {} } }, live)
  assert.equal(blind.code, 'evidence', 'fixed without a picture is not believed')
})

using('every session of GĐ3 leaves its tokens for the costs, a refused one too', async f => {
  const lines = file => readFileSync(file, 'utf8').trim().split('\n').map(JSON.parse)
  f.cfg.usage = join(f.root, 'state', 'gd3-usage.jsonl')
  const tokens = { model_calls: 1, tokens_in: 900, cache_hit_tokens: 600, tokens_out: 70, reasoning_tokens: 20 }
  const works = after => async o => { await agent()(o); o.onProgress({ stage: 'codex', action: 'turn_completed', usage: tokens }); return after() }
  await run(f, { agent: works(() => ({ usage: tokens })) }, { model: 'google:gemini-4-neon' })
  await run(f, { agent: works(() => { throw new Error('codex_timeout') }) })
  await run(f, { agent: async () => { throw new Error('codex_exit_1') } })
  const [good, bad, ...none] = lines(f.cfg.usage)
  assert.deepEqual([good.phase, good.provider, good.model, good.ticket_ref, good.tokens_in, good.cache_hit_tokens, good.tokens_out, good.state],
    ['gd3_fix', 'google', 'gemini-4-neon', 'PersonalProjectJob/microbig#101', 900, 600, 70, 'done'])
  assert.deepEqual([bad.provider, bad.model, bad.tokens_in, bad.state, none], ['codex', 'm', 900, 'failed', []], 'a session without tokens is no line')

  rmSync(f.cfg.usage)
  const id = '101-fix-0123456789abcdef'
  place(f.cfg.jobs, { [id + '.json']: JSON.stringify(job(f.main)), [id + '.started']: '', [id + '.result']: JSON.stringify({ state: 'done', usage: tokens }),
    '102-fix-0123456789abcdef.result': JSON.stringify({ state: 'done', usage: tokens }), '103-fix-0123456789abcdef.result': 'not json' })
  utimesSync(join(f.cfg.jobs, id + '.started'), 1000, 1000)
  utimesSync(join(f.cfg.jobs, id + '.result'), 1600, 1600)
  pastUsage(f.cfg)
  pastUsage(f.cfg)
  const past = lines(f.cfg.usage)
  assert.deepEqual(past.map(line => [line.ticket_key, line.ts, line.latency_ms, line.tokens_in]), [[id, 1600, 600000, 900]], 'once, and only what is known')
})

using('a job runs once, whatever happens', async f => {
  const id = '101-fix-0123456789abcdef'
  const put = (key, more) => writeFileSync(join(f.cfg.jobs, key + '.json'), JSON.stringify(job(f.main, { id: key, ...more })))
  const read = key => JSON.parse(readFileSync(join(f.cfg.jobs, key + '.result'), 'utf8'))
  put(id)
  assert.equal(await sweepJobs(f.cfg, fakes(f)), 1)
  assert.equal(await sweepJobs(f.cfg, fakes(f)), 0)
  assert.equal(read(id).state, 'done')
  const crashed = '102-fix-0123456789abcdef', stopped = '103-fix-0123456789abcdef', forged = '104-fix-0123456789abcdef'
  place(join(f.cfg.data, 'work', crashed), { 'repo/a.txt': 'x', 'evidence/b.txt': 'x', 'logs/c.log': 'x' })
  put(crashed, { number: 102 }); writeFileSync(join(f.cfg.jobs, crashed + '.started'), '')
  put(stopped, { number: 103 }); writeFileSync(join(f.cfg.jobs, stopped + '.cancel'), '')
  put(forged)
  await sweepJobs(f.cfg, fakes(f, { agent: () => assert.fail('must not run') }))
  assert.deepEqual([crashed, stopped, forged].map(key => read(key).code), ['interrupted', 'cancelled', 'job'])
  assert.deepEqual(readdirSync(join(f.cfg.data, 'work', crashed)), ['logs'])
})

using('the Agents take the tickets in the order of the Owner, then the oldest', async f => {
  const state = dirname(f.cfg.jobs), sort = order => place(state, { 'decisions/queue-order.json': typeof order === 'string' ? order : JSON.stringify({ order }) })
  const key = (n, kind = 'fix') => `${n}-${kind}-0123456789abcdef`
  const add = n => writeFileSync(join(f.cfg.jobs, key(n) + '.json'), JSON.stringify(job(f.main, { id: key(n), number: n })))
  const ran = []
  const works = meanwhile => fakes(f, { agent: async o => { const n = Number(o.ticketDir.match(/(\d+)-fix/)[1]); ran.push(n); meanwhile?.(n); throw new Error('stop') } })
  for (const n of [99, 100, 101, 102]) add(n)
  // 102 is moved up while 101 runs, and 98 arrives: both count for the next pick.
  sort([101])
  assert.equal(await sweepJobs(f.cfg, works(n => { if (n === 101) { sort([102, 101]); add(98) } })), 5)
  assert.deepEqual(ran, [101, 102, 98, 99, 100])

  for (const [kind, n] of [['bug', 100], ['bug', 99], ['task', 98], ['feedback', 97]]) {
    place(join(f.cfg.tickets, `${kind}/ticket-${n}`), { 'TASK.md': `# PersonalProjectJob/microbig · ${kind} · #${n} · v1\n\n<!-- ${'a'.repeat(64)} -->\n` })
  }
  const base = options({ MICROBIG_DATA: f.cfg.data, MICROBIG_ROUTES: f.cfg.routes, MICROBIG_STATE: state })
  const look = async meanwhile => {
    const seen = []
    await sweepOnce({ ...base, ticketsRoot: f.cfg.tickets, stateFile: join(f.root, `${Math.random()}.json`), usageFile: join(f.root, 'u.jsonl'), progressDir: join(f.root, 'gd2'),
      beforeTicket: ({ task }) => { seen.push(task.issueNumber); meanwhile?.(task.issueNumber); throw new Error('stop') } })
    return seen
  }
  sort([99])
  assert.deepEqual(await look(n => { if (n === 99) sort([100, 98]) }), [99, 100, 98, 97], 'each ticket once')
  for (const broken of ['{', '[]', '{"order":7}']) { sort(broken); assert.deepEqual(await look(), [97, 98, 99, 100], broken) }
})

using('stopping the ticket stops the Agent', async f => {
  const out = await run(f, { agent: o => new Promise((_, reject) => {
    o.signal.addEventListener('abort', () => reject(new Error('cancelled')))
    writeFileSync(join(f.cfg.jobs, '101-fix-0123456789abcdef.cancel'), '')
  }) })
  assert.deepEqual([out.state, out.code], ['failed', 'cancelled'])
})

const cancelTicket = f => place(dirname(f.cfg.jobs), { 'decisions/101.cancel.json': JSON.stringify({ number: 101, action: 'cancel' }) })

using('a cancelled ticket cannot start a GĐ3 fix or repair under a new job id', async f => {
  cancelTicket(f)
  for (const kind of ['fix', 'repair']) {
    const id = '101-' + kind + '-0123456789abcdef'
    place(f.cfg.jobs, { [id + '.json']: JSON.stringify(job(f.main, { id, kind })) })
    assert.equal(await sweepJobs(f.cfg, fakes(f)), 0)
    assert.equal(existsSync(join(f.cfg.jobs, id + '.started')), false)
    assert.equal(JSON.parse(readFileSync(join(f.cfg.jobs, id + '.result'))).code, 'cancelled')
  }
})

using('a ticket-wide cancellation interrupts the running GĐ3 Agent before its job marker arrives', async f => {
  let aborted = false, uploaded = false
  const out = await run(f, {
    agent: ({ signal }) => new Promise((_, reject) => {
      signal.addEventListener('abort', () => { aborted = true; reject(new Error('cancelled')) })
      cancelTicket(f)
    }),
    upload: async () => { uploaded = true },
  })
  assert.deepEqual([aborted, uploaded, out.code, out.files], [true, false, 'cancelled', undefined])
})

using('GĐ3 does not upload evidence or deliver files if cancelled during the last check', async f => {
  const sent = []
  const out = await run(f, {
    run: async (work, cwd, command) => {
      if (command.join(' ') === 'npm run build') cancelTicket(f)
      return { code: 0 }
    },
    upload: async () => { sent.push('upload'); return [] },
  })
  assert.deepEqual([sent, out.code, out.files], [[], 'cancelled', undefined])
})

using('dependencies are installed once and never shared', async f => {
  let installs = 0
  const install = async (w, folder) => { installs += 1; place(folder, { 'node_modules/x/index.js': 'x' }) }
  await run(f, { install, agent: agent(w => writeFileSync(join(w, 'repo/node_modules/x/index.js'), 'changed')) })
  let clean
  await run(f, { install, agent: agent(w => { clean = readFileSync(join(w, 'repo/node_modules/x/index.js'), 'utf8') }) })
  assert.deepEqual([installs, clean], [1, 'x'])
})

using('a model check uses each model once and wants a real command', async f => {
  const spec = { schema: 1, id: '0-probe-' + 'a'.repeat(16), number: 0, kind: 'probe',
    choices: [{ model: 'm1', effort: 'high' }, { model: 'm2', effort: 'medium' }] }
  const seen = []
  const works = async o => { seen.push([o.model, o.effort]); place(o.ticketDir, { 'RESULT.txt': 'OK\n' }) }
  assert.equal((await processProbe(spec, f.cfg, { agent: works })).state, 'done')
  assert.deepEqual(seen, [['m1', 'high'], ['m2', 'medium']])
  assert.equal(existsSync(join(f.cfg.data, 'work', spec.id)), false)
  const second = async o => { if (o.model === 'm1') await works(o) }
  assert.deepEqual([(await processProbe(spec, f.cfg, { agent: second })).code], ['result'])
  assert.equal((await processProbe(spec, f.cfg, { agent: async () => { throw new Error('codex_exit_1') } })).code, 'codex_exit_1')
  // A vendor is saved without a trial, so this is where its browser and pictures are tried, and it says what is missing.
  const other = { ...spec, choices: [{ model: 'claude:claude-opus-5-6', effort: 'low' }] }
  const picture = async o => { await works(o); place(o.ticketDir, { 'evidence/page.png': 'x'.repeat(2000) }) }
  const say = async agent => { const { state, code, model, reason } = await processProbe(other, f.cfg, { agent }); return [state, code, model, reason] }
  const fails = fields => async () => { throw Object.assign(new Error('x'), fields) }
  assert.deepEqual(await say(picture), ['done', '', undefined, ''])
  for (const [agent, code] of [[works, 'picture'], [async () => {}, 'result'], [fails({ quota: true }), 'quota'], [fails({ message: 'claude_timeout' }), 'timeout'],
    [fails({ reason: 'Claude: Invalid API key · Fix external API key' }), 'login'], [fails({ reason: 'Claude: model not found' }), 'x']]) {
    assert.deepEqual(await say(agent), ['failed', code, 'claude:claude-opus-5-6', ''])
  }
  // A model without quota does not hide what the one behind it says.
  const pair = { ...spec, choices: [{ model: 'm1', effort: 'high' }, { model: 'claude:o', effort: 'low' }] }
  const empty = next => async o => { if (o.model === 'm1') throw Object.assign(new Error('rate_limited'), { quota: true }); await next(o) }
  for (const [next, code, model] of [[picture, 'quota', 'm1'], [works, 'picture', 'claude:o']]) {
    const out = await processProbe(pair, f.cfg, { agent: empty(next) })
    assert.deepEqual([out.state, out.code, out.model], ['failed', code, model])
  }
  // It has its own queue, so a long fix does not hold it up.
  writeFileSync(join(f.cfg.jobs, spec.id + '.json'), JSON.stringify(spec))
  assert.equal(await sweepJobs(f.cfg, { agent: works }, kind => kind !== 'probe'), 0)
  assert.equal(await sweepJobs(f.cfg, { agent: works }, kind => kind === 'probe'), 1)
  assert.equal(JSON.parse(readFileSync(join(f.cfg.jobs, spec.id + '.result'), 'utf8')).state, 'done')
})

using('a cancelled run whose folder is gone does not bring the service down', async f => {
  const abort = new AbortController(), dir = join(f.root, 'gone')
  mkdirSync(dir)
  const run = runCodexAgent({ ticketDir: dir, prompt: 'x', codexBin: process.execPath, codexHome: dir, signal: abort.signal, timeoutMs: 20000 })
  abort.abort()
  await assert.rejects(run, /cancelled|codex_exit/)
  rmSync(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 })
  await new Promise(r => setTimeout(r, 1500))
})

test('a symlink is never followed', { skip: process.platform === 'win32' }, async () => {
  const f = fixture()
  try {
    const out = await run(f, { agent: agent(w => { rmSync(join(w, 'repo/src/a.tsx')); symlinkSync('/etc/passwd', join(w, 'repo/src/a.tsx')) }) })
    assert.equal(out.code, 'file_type')
  } finally { f.close() }
})

const PLAN = { status: 'ready', summary: 's', findings: [{ path: 'src/a.tsx', observation: 'o' }], proposed: ['p'], checks: ['c'], questions: [] }
const RESULT = '### 1. Tóm tắt\n- **Trạng thái GĐ2:** Đã tái hiện\n'

function gd2Case(f, number = 101, version = 1) {
  const ticket = join(f.cfg.tickets, 'bug/ticket-' + number)
  place(ticket, { 'TASK.md': '# PersonalProjectJob/microbig · bug · #' + number + ' · v' + version + '\n' })
  return { ...options({ MICROBIG_STATE: dirname(f.cfg.jobs) }), ticketsRoot: f.cfg.tickets, stateFile: join(f.root, 's.json'),
    usageFile: join(f.root, 'u.jsonl'), progressDir: join(f.root, 'gd2'), beforeTicket() {}, ghToken: 'fake',
    githubApiBase: 'http://127.0.0.1:1', agent: async ({ ticketDir }) => {
      place(ticketDir, { 'PLAN.json': JSON.stringify(PLAN), 'RESULT.md': RESULT })
      return { provider: 'codex', model: 'fake' }
    } }
}

using('GĐ2 skips new revisions of cancelled tickets and moves on to the next one', async f => {
  const seen = []
  cancelTicket(f)
  gd2Case(f, 102)
  for (const version of [1, 2]) {
    const opts = gd2Case(f, 101, version)
    await sweepOnce({ ...opts, skipPublish: true, beforeTicket: ({ task }) => { seen.push(task.issueNumber) } })
  }
  assert.deepEqual(seen, [102])
})

using('GĐ2 aborts a running Agent without fallback, publishing or retrying', async f => {
  const seen = []
  const opts = { ...gd2Case(f),
    routing: { primary: { connection: 'app_server', model: 'one' }, fallback: { connection: 'app_server', model: 'two' } },
    agent: ({ signal, model }) => new Promise((_, reject) => {
      seen.push(model)
      signal.addEventListener('abort', () => { seen.push('abort'); reject(new Error('cancelled')) })
      cancelTicket(f)
    }), checkResult: () => seen.push('publish') }
  assert.equal(await sweepOnce(opts), 0)
  assert.equal(await sweepOnce(opts), 0)
  assert.deepEqual(seen, ['one', 'abort'])
  assert.equal(existsSync(opts.stateFile), false)
})

using('GĐ2 picks up the new queue order after a cancellation interrupts a ticket', async f => {
  const opts = gd2Case(f), seen = []
  for (const number of [102, 103]) gd2Case(f, number)
  const processed = await sweepOnce({ ...opts, skipPublish: true, beforeTicket: ({ task }) => {
    seen.push(task.issueNumber)
    if (task.issueNumber === 101) {
      cancelTicket(f)
      place(dirname(f.cfg.jobs), { 'decisions/queue-order.json': JSON.stringify({ order: [103, 102] }) })
    }
  } })
  assert.deepEqual([processed, seen], [2, [101, 103, 102]])
})

using('GĐ2 checks for cancellation again between reading the issue and patching it', async f => {
  const seen = []
  const server = createServer((request, response) => {
    seen.push(request.method)
    cancelTicket(f)
    response.end(JSON.stringify({ body: 'existing' }))
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  try {
    const opts = { ...gd2Case(f), githubApiBase: 'http://127.0.0.1:' + server.address().port }
    assert.equal(await sweepOnce(opts), 0)
    assert.deepEqual(seen, ['GET'])
  } finally { server.closeAllConnections(); server.close() }
})

using('GĐ2 publishes only a usable report, with the source of the newest main', async f => {
  writeFileSync(f.cfg.routes, JSON.stringify({ projects: [{ id: 1498903305, mode: 'live', repo: 'PersonalProjectJob/microbig', token: 't' }] }))
  assert.equal(projectToken(f.cfg.routes), 't')
  const ticket = join(f.cfg.tickets, 'bug/ticket-101')
  place(ticket, { 'TASK.md': `# PersonalProjectJob/microbig · bug · #101 · v1\n\n<!-- ${'a'.repeat(64)} -->\n`, 'PLAN.json': JSON.stringify(PLAN) })
  const base = options({ MICROBIG_DATA: f.cfg.data, MICROBIG_ROUTES: f.cfg.routes, MICROBIG_MODELS: join(f.root, 'none'), MICROBIG_STATE: f.root })
  assert.deepEqual(base.routing().primary, { connection: 'app_server', model: 'gpt-6.3-astra', effort: 'high' })
  const progressDir = join(f.root, 'gd2')
  const opts = { ...base, ticketsRoot: f.cfg.tickets, stateFile: join(f.root, 's.json'), usageFile: join(f.root, 'u.jsonl'), progressDir, skipPublish: true,
    beforeTicket: async item => { assert.equal(item.task.repo, 'PersonalProjectJob/microbig'); rmSync(join(ticket, 'PLAN.json'), { force: true }) },
    codexBin: join(f.root, 'missing') }
  assert.equal(await sweepOnce(opts), 0, 'no fallback Agent outside the sandbox')
  await new Promise(r => setTimeout(r, 1500)) // the failed process still writes its log
  assert.equal(JSON.parse(readFileSync(join(progressDir, 'ticket-101.json'), 'utf8')).status, 'failed')
  assert.throws(() => base.checkResult({ ticketDir: ticket }), /plan/)
  place(ticket, { 'PLAN.json': JSON.stringify(PLAN), 'RESULT.md': RESULT })
  base.checkResult({ ticketDir: ticket })
  place(ticket, { 'RESULT.md': RESULT + 'ghp_' + 'a1'.repeat(18) })
  assert.throws(() => base.checkResult({ ticketDir: ticket }), /secret/)
  await assert.rejects(base.beforeTicket({ ticketDir: ticket, task: { repo: 'other/repo' } }), /repo/)
})

using('the Agent gets the words and links of the reporter', async () => {
  const me = { id: 7 }
  const issue = { user: me, body: '### 1. Tóm tắt\nx\n\n<details><summary>💬 Tin gốc (2 tin) — Design</summary>\n\n'
    + '> này ruột: https:\u200b//drive.google.com/x?usp=drive\\_link &amp; \\[a\\]\n\n</details>\n\n---\n<sub>Phân loại</sub>' }
  const comments = [{ user: me, body: '### Bổ sung từ hội thoại Telegram\nxin quyền' }, { user: { id: 8 }, body: '### Bổ sung từ hội thoại Telegram\ngiả' },
    { user: me, body: 'bàn việc khác' }]
  let status = 200
  const server = createServer((request, response) => {
    assert.equal(request.headers.authorization, 'Bearer t')
    response.writeHead(status, { 'content-type': 'application/json' })
    response.end(JSON.stringify(request.url.includes('/comments') ? comments : issue))
  })
  await new Promise(r => server.listen(0, '127.0.0.1', r))
  try {
    const at = { number: 101, token: 't', api: `http://127.0.0.1:${server.address().port}` }
    assert.equal(await originalMessages(at), '> này ruột: https://drive.google.com/x?usp=drive_link & [a]\n\n### Bổ sung từ hội thoại Telegram\nxin quyền')
    issue.body = 'issue viết tay'; comments.length = 0
    assert.equal(await originalMessages(at), '')
    status = 403
    await assert.rejects(originalMessages(at), /messages: HTTP 403/)
  } finally { server.closeAllConnections(); server.close() }
})

using('an answer of the Owner starts GĐ2 again, even after its last attempt', async f => {
  const state = join(f.root, 'state'), ticket = join(f.cfg.tickets, 'task/ticket-101')
  place(ticket, { 'TASK.md': `# PersonalProjectJob/microbig · task · #101 · v1\n\n<!-- ${'a'.repeat(64)} -->\n` })
  const { revise } = options({ MICROBIG_DATA: f.cfg.data, MICROBIG_ROUTES: f.cfg.routes, MICROBIG_STATE: state })
  const seen = []
  const opts = { revise, ticketsRoot: f.cfg.tickets, stateFile: join(f.root, 's.json'), usageFile: join(f.root, 'u.jsonl'), progressDir: join(f.root, 'gd2'), retryBackoffMs: 0,
    beforeTicket: ({ task }) => { seen.push([task.answers?.map(a => a.note), task.revSha]); throw new Error('stop') } }
  for (let i = 0; i < 4; i++) await sweepOnce(opts)
  assert.deepEqual(seen.map(s => s[0]), [undefined, undefined])
  const say = (...notes) => place(state, { 'answers/101.json': JSON.stringify({ number: 101, items: notes.map(note => ({ note })) }) })
  say('Gỡ hết'); for (let i = 0; i < 3; i++) await sweepOnce(opts)
  say('Gỡ hết', 'Giữ sản phẩm'); await sweepOnce(opts)
  assert.deepEqual(seen.slice(2).map(s => s[0]), [['Gỡ hết'], ['Gỡ hết'], ['Gỡ hết', 'Giữ sản phẩm']])
  assert.equal(new Set(seen.map(s => s[1])).size, 3)
  assert.ok(seen.every(s => /^[0-9a-f]{64}$/.test(s[1])))
  place(state, { 'answers/101.json': '{' })
  await sweepOnce(opts)
  assert.equal(seen.length, 5)
})

// The real messages of Codex 0.180.0. Node runs the file `exec` of the ticket folder in place of the CLI.
const LIMIT = 'You’ve hit your usage limit. Visit https://chatgpt.com/settings/usage to purchase more credits or try again at '
const cli = (...events) => `for (const e of ${JSON.stringify(events)}) console.log(JSON.stringify(e)); process.exitCode = 1`
const said = message => [{ type: 'error', message }, { type: 'turn.failed', error: { message } }]

using('without quota GĐ2 waits, keeps its attempts and goes on by itself', async f => {
  for (const [kind, n] of [['bug', 101], ['task', 102]]) {
    place(join(f.cfg.tickets, `${kind}/ticket-${n}`), { 'TASK.md': `# PersonalProjectJob/microbig · ${kind} · #${n} · v1\n\n<!-- ${'a'.repeat(64)} -->\n`,
      exec: cli(...said(LIMIT + 'Dec 25th, 2096 3:05 PM.')) })
  }
  const stateFile = join(f.root, 's.json'), progressDir = join(f.root, 'gd2'), started = []
  let account = 'a'
  const opts = { ...options({ MICROBIG_DATA: f.cfg.data, MICROBIG_ROUTES: f.cfg.routes, MICROBIG_STATE: f.root, MICROBIG_MODELS: join(f.root, 'models.json') }), account: () => account, ticketsRoot: f.cfg.tickets, stateFile,
    usageFile: join(f.root, 'u.jsonl'), progressDir, skipPublish: true, codexBin: process.execPath, codexHome: f.root, retryBackoffMs: 0,
    beforeTicket: ({ task }) => { started.push(task.issueNumber) } }
  const state = () => JSON.parse(readFileSync(stateFile, 'utf8'))
  const shown = n => { const p = JSON.parse(readFileSync(join(progressDir, `ticket-${n}.json`), 'utf8')); return [p.status, p.error, p.last_detail] }
  const waits = ['queued', null, 'Hết hạn mức Codex, dùng lại được từ 15:05 ngày 25/12. GĐ2 tự chạy lại khi có hạn mức hoặc khi bạn đổi tài khoản, đổi model.']
  for (let i = 0; i < 3; i++) assert.equal(await sweepOnce(opts), 0)
  assert.deepEqual([started, state().failed, shown(101), shown(102)], [[101], {}, waits, waits], 'one try, both tickets say why')
  await sweepOnce({ ...opts, quotaWaitMs: 1 })
  assert.deepEqual(started, [101], 'not before its time')
  account = 'b'
  await sweepOnce({ ...opts, quotaWaitMs: 0 })
  assert.deepEqual(started, [101, 101, 102], 'another account is tried at once')
  await new Promise(r => setTimeout(r, 20))
  place(join(f.cfg.tickets, 'bug/ticket-101'), { exec: '', 'PLAN.json': JSON.stringify(PLAN), 'RESULT.md': RESULT })
  assert.equal(await sweepOnce(opts), 1)
  assert.deepEqual([started.slice(3), Object.keys(state().done), state().failed, shown(101)[0], shown(102)], [[101, 102], ['bug/ticket-101'], {}, 'done', waits])
})

using('only what Codex reports as its error is a quota', async f => {
  const ticket = join(f.cfg.tickets, 'bug/ticket-101')
  const page = { type: 'item.completed', item: { id: 'i', type: 'command_execution', command: 'curl', aggregated_output: 'HTTP 429: usage limit, quota exceeded', exit_code: 0 } }
  const run = async (...events) => {
    place(ticket, { exec: cli(...events) })
    return runCodexAgent({ ticketDir: ticket, prompt: 'x', codexBin: process.execPath, codexHome: f.root, timeoutMs: 20000 }).then(() => null, e => [e.message, Boolean(e.quota)])
  }
  assert.deepEqual(await run(page), ['codex_exit_1', false])
  assert.deepEqual(await run(page, ...said('stream disconnected before completion')), ['codex_exit_1', false])
  for (const words of [LIMIT + '9:05 PM.', 'Your workspace is out of credits. Add credits to continue.', 'exceeded retry limit, last status: 429 Too Many Requests, request id: x']) {
    assert.deepEqual(await run(page, ...said(words)), ['rate_limited', true], words)
  }
  const now = new Date(2026, 11, 24, 17, 12)
  assert.deepEqual([LIMIT + '9:05 PM.', LIMIT + 'Jan 2nd, 2027 12:30 AM.', 'Try again later.'].map(words => quotaReset(words, now)),
    [new Date(2026, 11, 24, 21, 5).getTime(), new Date(2027, 0, 2, 0, 30).getTime(), null])
})

using('another account or model on Admin ends the wait', async f => {
  const files = { CODEX_LOGIN: join(f.root, 'auth.json'), MICROBIG_MODELS: join(f.root, 'models.json') }
  const { account } = options({ MICROBIG_DATA: f.cfg.data, MICROBIG_ROUTES: f.cfg.routes, ...files })
  const seen = [account()]
  for (const [i, file] of [files.CODEX_LOGIN, files.MICROBIG_MODELS, files.CODEX_LOGIN].entries()) { writeFileSync(file, '{}'); utimesSync(file, 1000 + i, 1000 + i); seen.push(account()) }
  assert.equal(new Set(seen).size, 4)
  assert.equal(account(), seen.at(-1))
})

using('the plan has one shape', async f => {
  const good = [PLAN, { ...PLAN, status: 'unclear', findings: [], proposed: [], checks: [], questions: ['q'] },
    { ...PLAN, findings: [{ path: 'src/app/[[...slug]]/page.tsx', observation: 'o' }] },
    { ...PLAN, findings: [], proposed: [], checks: [], options: ['a'] }]
  const bad = [null, { ...PLAN, status: 'x' }, { ...PLAN, checks: [] }, { ...PLAN, findings: [{ path: '../x', observation: 'o' }] }, { ...PLAN, findings: [{ path: 'src/../x', observation: 'o' }] },
    { ...PLAN, findings: [{ path: '/etc/x', observation: 'o' }] }, { ...PLAN, proposed: 'p' }, { ...PLAN, status: 'unclear' }, { ...PLAN, summary: '' }]
  for (const plan of good) { place(f.root, { 'PLAN.json': JSON.stringify(plan) }); assert.ok(readPlan(f.root)) }
  for (const plan of bad) { place(f.root, { 'PLAN.json': JSON.stringify(plan) }); assert.throws(() => readPlan(f.root), /plan: \S/, JSON.stringify(plan)) }
})

using('the source follows main and old copies go away', async f => {
  const at = { mirror: join(f.cfg.data, 'main.git'), sources: join(f.cfg.data, 'source'), token: '', remote: f.remote }
  mkdirSync(at.sources)
  assert.equal(await refreshSource(at), f.main)
  place(f.remote, { 'src/b.tsx': 'mới\n' })
  git(f.remote, 'commit', '-qam', 'next')
  const next = await refreshSource(at)
  assert.notEqual(next, f.main)
  assert.equal(readFileSync(join(at.sources, 'current/src/b.tsx'), 'utf8'), 'mới\n')
  assert.deepEqual(readdirSync(at.sources).sort(), [next, 'current'].sort())
})

const choice = (model, effort = 'low') => ({ model, effort })
const decide = (state, name, value) => place(state, { ['decisions/' + name]: typeof value === 'string' ? value : JSON.stringify(value) })

using('GĐ3 gives the ticket to the second model, on a clean copy', async f => {
  const state = dirname(f.cfg.jobs), cfg = { ...f.cfg, usage: join(state, 'gd3-usage.jsonl'), models: join(state, 'decisions/microbig-models.json') }
  const chosen = execution_fallback => decide(state, 'microbig-models.json', { selected: { analysis: choice('m'), execution: choice('m'), analysis_fallback: null, execution_fallback } })
  const asked = [], good = agent()
  const work = failure => fakes(f, { agent: async o => {
    asked.push([o.model, o.effort])
    if (o.model !== 'm') { assert.ok(!existsSync(join(o.ticketDir, 'RESULT.json')) && readFileSync(join(o.ticketDir, 'repo/src/b.tsx'), 'utf8') === MAIN['src/b.tsx']); return good(o) }
    o.onProgress({ usage: { tokens_in: 7 } })
    place(o.ticketDir, { 'repo/src/b.tsx': 'half', 'RESULT.json': '{}' })
    throw Object.assign(new Error('rate_limited'), { quota: true }, failure)
  } })
  const lines = () => readFileSync(cfg.usage, 'utf8').trim().split('\n').map(JSON.parse).map(l => [l.provider, l.model, l.state, l.tokens_in])
  chosen(choice('kia:n'))
  assert.equal((await processJob(job(f.main), cfg, work())).state, 'done')
  assert.deepEqual(asked, [['m', 'high'], ['kia:n', 'low']])
  assert.deepEqual(lines(), [['codex', 'm', 'failed', 7], ['kia', 'n', 'done', 5]])
  const shown = JSON.parse(readFileSync(join(cfg.progressDir, 'ticket-101.json'), 'utf8'))
  assert.ok(shown.recent_steps.some(s => s.action === 'fallback' && s.detail === 'Codex hết hạn mức → chuyển sang n'))
  // None chosen, one of the same provider, work that took all its time, or no saved choice at all: the first answer stands.
  for (const [spare, failure] of [[null], [choice('m2')], [choice('kia:n'), { message: 'codex_timeout', quota: false }]]) {
    chosen(spare); asked.length = 0
    assert.equal((await processJob(job(f.main), cfg, work(failure))).state, 'failed')
    assert.equal(asked.length, 1)
  }
  decide(state, 'microbig-models.json', { selected: { analysis: choice('m'), execution: choice('m') } })
  assert.equal((await processJob(job(f.main), cfg, work())).state, 'failed')
})

using('a stage that is switched off starts nothing new', async f => {
  const state = dirname(f.cfg.jobs), cfg = { ...f.cfg, switches: join(state, 'decisions/stage-switches.json') }
  const id = '101-fix-0123456789abcdef', file = join(cfg.jobs, id + '.json'), live = '102-live-0123456789abcdef'
  writeFileSync(file, JSON.stringify(job(f.main)))
  writeFileSync(join(cfg.jobs, live + '.json'), JSON.stringify(job(f.main, { id: live, number: 102, kind: 'live' })))
  utimesSync(file, 1000, 1000)
  decide(state, 'stage-switches.json', { off: { 1498903305: ['gd3'], legacy: ['gd2'] } })
  assert.equal(await sweepJobs(cfg, fakes(f)), 1, 'what has begun is brought to its end')
  assert.ok(!existsSync(join(cfg.jobs, id + '.started')) && statSync(file).mtimeMs > 1e6, 'waiting does not use up its time')
  decide(state, 'stage-switches.json', '{')
  assert.equal(await sweepJobs(cfg, fakes(f)), 0, 'a switch that cannot be read may be off')
  decide(state, 'stage-switches.json', { off: { 1498903305: ['gd2'] } })
  assert.equal(await sweepJobs(cfg, fakes(f)), 1)

  place(join(f.cfg.tickets, 'bug/ticket-101'), { 'TASK.md': `# PersonalProjectJob/microbig · bug · #101 · v1\n\n<!-- ${'a'.repeat(64)} -->\n` })
  const microbig = options({ MICROBIG_DATA: f.cfg.data, MICROBIG_ROUTES: f.cfg.routes, MICROBIG_STATE: state }), first = nexora({ GD2_SETTINGS: join(state, 'decisions') })
  const look = async base => {
    let seen = 0
    await sweepOnce({ ...base, ticketsRoot: f.cfg.tickets, stateFile: join(f.root, `${Math.random()}.json`), usageFile: join(f.root, 'u.jsonl'), progressDir: join(f.root, 'gd2'),
      beforeTicket: () => { seen++; throw new Error('stop') } })
    return seen
  }
  assert.deepEqual([await look(microbig), await look(first)], [0, 1])
  decide(state, 'stage-switches.json', { off: { legacy: ['gd2'] } })
  assert.deepEqual([await look(microbig), await look(first)], [1, 0])
  rmSync(join(state, 'decisions/stage-switches.json'))
  assert.deepEqual([await look(microbig), await look(first)], [1, 1])
})

using('both projects take the common models once they are saved', async f => {
  const state = join(f.root, 'state'), secrets = join(f.root, 'secrets'), own = { primary: { connection: 'app_server', model: 'cu', effort: 'medium' }, fallback: null }
  place(secrets, { 'assistant-models': JSON.stringify(own) })
  const first = nexora({ GD2_SETTINGS: join(state, 'decisions'), GD2_SECRETS_DIR: secrets })
  const microbig = options({ MICROBIG_DATA: f.cfg.data, MICROBIG_ROUTES: f.cfg.routes, MICROBIG_STATE: state })
  const save = more => decide(state, 'microbig-models.json', { selected: { analysis: choice('m', 'high'), execution: choice('x'), ...more } })
  save({})
  assert.deepEqual(first.routing(), own, 'nothing changes before the first save')
  assert.deepEqual(microbig.routing(), { primary: { connection: 'app_server', ...choice('m', 'high') }, fallback: null, shared: true })
  save({ analysis_fallback: choice('kia:n'), execution_fallback: null })
  const waits = first.account()
  assert.deepEqual(first.routing(), { primary: { connection: 'app_server', ...choice('m', 'high') }, fallback: { connection: 'vendor', ...choice('kia:n') }, shared: true })
  assert.deepEqual(microbig.routing().fallback, { connection: 'app_server', ...choice('kia:n') })
  utimesSync(join(state, 'decisions/microbig-models.json'), 1000, 1000)
  assert.notEqual(first.account(), waits, 'another model ends a wait for quota')
})

using('GĐ2 waits only when neither model has quota', async f => {
  const ticket = join(f.cfg.tickets, 'bug/ticket-101'), stateFile = join(f.root, 's.json'), asked = []
  place(ticket, { 'TASK.md': `# PersonalProjectJob/microbig · bug · #101 · v1\n\n<!-- ${'a'.repeat(64)} -->\n` })
  const none = (provider, resetAt) => Object.assign(new Error('rate_limited'), { quota: true, provider, resetAt })
  const now = Date.now(), late = now + 9e6, soon = now + 7e6
  const go = async (second, fallback = { connection: 'app_server', ...choice('kia:n') }) => {
    rmSync(stateFile, { force: true }); asked.length = 0
    await sweepOnce({ ticketsRoot: f.cfg.tickets, stateFile, usageFile: join(f.root, 'u.jsonl'), progressDir: join(f.root, 'gd2'), skipPublish: true, agentMd: join(f.root, 'A.md'),
      routing: { primary: { connection: 'app_server', ...choice('m') }, fallback, shared: true },
      agent: async o => {
        asked.push(o.model)
        if (o.model === 'm') { place(o.ticketDir, { 'RESULT.md': 'dở' }); throw none('codex', late) }
        assert.ok(!existsSync(join(o.ticketDir, 'RESULT.md')))
        if (second) throw second
        place(o.ticketDir, { 'RESULT.md': RESULT }); return { provider: 'kia', model: 'n' }
      } })
    const s = JSON.parse(readFileSync(stateFile, 'utf8'))
    return [Object.keys(s.done).length, Object.keys(s.failed).length, s.quota?.provider, s.quota?.resetAt]
  }
  writeFileSync(join(f.root, 'A.md'), 'Vai trò')
  assert.deepEqual([await go(), asked], [[1, 0, undefined, undefined], ['m', 'kia:n']])
  assert.deepEqual(await go(none('kia', soon)), [0, 0, 'kia', soon], 'whichever is back first')
  assert.deepEqual(await go(none('kia', null)), [0, 0, 'codex', late])
  assert.deepEqual(await go(Object.assign(new Error('x'), { reason: 'Kia: Invalid API key' })), [0, 0, 'codex', late])
  assert.deepEqual(await go(new Error('kia_timeout')), [0, 1, undefined, undefined], 'it had its try')
  assert.deepEqual([await go(null, null), asked], [[0, 0, 'codex', late], ['m']])
})

using('GĐ2 skips an already closed issue without running the agent, retrying, or failing', async f => {
  writeFileSync(f.cfg.routes, JSON.stringify({ projects: [{ id: 1498903305, mode: 'live', repo: 'PersonalProjectJob/microbig', token: 't' }] }))
  for (const n of [101, 102, 103]) {
    place(join(f.cfg.tickets, `bug/ticket-${n}`), { 'TASK.md': `# PersonalProjectJob/microbig · bug · #${n} · v1\n\n<!-- ${'a'.repeat(64)} -->\n` })
  }
  const seenHttp = [], ranAgent = []
  const server = createServer((req, res) => {
    seenHttp.push(`${req.method} ${req.url}`)
    if (req.url.includes('/issues/103')) { res.writeHead(500); res.end('err'); return }
    const is101 = req.url.includes('/issues/101')
    res.writeHead(200, { 'content-type': 'application/json' })
    if (req.url.includes('/comments')) { res.end('[]'); return }
    res.end(JSON.stringify({ state: is101 ? 'closed' : 'open', user: { id: 7 }, body: '### 1. Tóm tắt\nx' }))
  })
  await new Promise(r => server.listen(0, '127.0.0.1', r))
  try {
    const api = `http://127.0.0.1:${server.address().port}`
    const stateFile = join(f.root, 'closed-state.json'), progressDir = join(f.root, 'closed-gd2')
    const base = options({ MICROBIG_DATA: f.cfg.data, MICROBIG_ROUTES: f.cfg.routes, MICROBIG_STATE: f.root, GD2_GITHUB_API_BASE: api })
    const opts = {
      ...base,
      ticketsRoot: f.cfg.tickets, stateFile, usageFile: join(f.root, 'u.jsonl'), progressDir, skipPublish: true,
      beforeTicket: async ({ ticketDir, task }, signal) => {
        await originalMessages({ number: task.issueNumber, token: 't', api, signal })
      },
      agent: async ({ ticketDir }) => {
        const m = ticketDir.match(/ticket-(\d+)/)
        ranAgent.push(Number(m[1]))
        place(ticketDir, { 'PLAN.json': JSON.stringify(PLAN), 'RESULT.md': RESULT })
        return { provider: 'codex', model: 'fake' }
      },
    }
    assert.equal(await sweepOnce(opts), 1)
    assert.deepEqual(ranAgent, [102], 'only open issue runs agent')
    assert.ok(!seenHttp.some(h => !h.startsWith('GET ')), 'no writes to GitHub')
    const state = JSON.parse(readFileSync(stateFile, 'utf8'))
    assert.ok('bug/ticket-101' in state.done, 'closed issue marked done so it does not retry')
    assert.ok(!('bug/ticket-101' in state.failed), 'closed issue is not a failure')
    assert.ok(!existsSync(join(progressDir, 'ticket-101.json')), 'closed issue has no failed progress')
    assert.ok('bug/ticket-103' in state.failed && !('bug/ticket-103' in state.done), 'unreadable state is not closed')
    seenHttp.length = 0
    assert.equal(await sweepOnce(opts), 0)
    assert.ok(!seenHttp.some(h => h.includes('/issues/101')), 'closed issue not fetched again')
  } finally { server.closeAllConnections(); server.close() }
})
})
