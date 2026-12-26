import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, readFileSync, rmSync, symlinkSync, writeFileSync, existsSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createHash } from 'node:crypto'
import { options } from '../gd2-runner.mjs'
import { planHooks, allowed, REPOS } from '../nexora.mjs'

const plan = { status: 'ready', summary: 'Thiếu lọc', findings: [
  { repo: 'fe', path: 'src/x.ts', observation: 'Thiếu điều kiện' },
  { repo: 'be', path: 'backend/X.cs', observation: 'Sai điều kiện' },
], proposed: ['Lọc'], checks: ['Xem lại'], questions: [], options: [] }
const sha = s => createHash('sha256').update(s).digest('hex')
function setup(t) {
  const dir = mkdtempSync(join(tmpdir(), 'nx-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  const write = (name, s) => writeFileSync(join(dir, name), typeof s === 'string' ? s : JSON.stringify(s), {mode: 0o600})
  const item = { ticketDir: dir, task: { issueNumber: 5, repo: REPOS.be.name, revSha: 'a'.repeat(64) } }
  const bases = { be: 'b'.repeat(40), fe: 'f'.repeat(40) }
  const hooks = planHooks(dir, () => ({ ...bases }), (_, f) => f.path !== 'src/missing.ts')
  write('start.json', {project_id:'legacy',repo:REPOS.be.id, generation:'b'.repeat(32), floor:4, groups:[-1],enabled_at:1})
  write('TASK.md','task')
  return { dir, item, write, hooks, bases, meta: () => existsSync(join(dir, 'plan-meta.json')) }
}

test('default native prompt is unchanged and no old ticket gets a plan request', async t => {
  assert.equal(options({}).beforeTicket, undefined)
  const { item, hooks } = setup(t)
  item.task.issueNumber = 4
  await hooks.beforeTicket(item)
  assert.equal(item.extraPrompt, undefined)
})

test('only this attempt and the same master tips can yield a checked plan', async t => {
  const { dir, write, hooks, item, bases, meta } = setup(t)
  for (const f of ['RESULT.md','PLAN.json','plan-meta.json']) write(f, 'old')
  await hooks.beforeTicket(item)
  assert.match(item.extraPrompt, /PLAN\.json/)
  for (const f of ['RESULT.md','PLAN.json','plan-meta.json']) assert.equal(existsSync(join(dir,f)),false)
  write('RESULT.md','report')
  write('PLAN.json',plan)
  await hooks.checkResult(item)
  assert.deepEqual(JSON.parse(readFileSync(join(dir,'plan-meta.json'))), {
    rev_sha:item.task.revSha, result_sha:sha('report'), plan_sha:sha(JSON.stringify(plan)), bases })
  await hooks.beforeTicket(item)
  write('RESULT.md','report')
  write('PLAN.json',plan)
  bases.fe = '0'.repeat(40)
  await hooks.checkResult(item)
  assert.equal(meta(), false)
})

test('bad, missing, oversized, linked or secret plan keeps a valid report but closes approval', async t => {
  const { dir, item, write, hooks, meta } = setup(t)
  const secret = 'ghp_' + 'a'.repeat(30)
  for (const change of [null, 'x', {summary:' '.repeat(65536)}, {summary:secret}, {questions:['?']},
    {findings:[]}, {findings:[...plan.findings,...plan.findings]}, {checks:[]}, {proposed:['']},
    {options:Array(5).fill('x')}, {checks:Array(13).fill('x')}, {status:'unclear',questions:['?']},
    ...[{repo:'be'}, {repo:'other'}, {path:'src/missing.ts'}].map(f=>({findings:[{...plan.findings[0],...f}]}))]) {
    await hooks.beforeTicket(item)
    write('RESULT.md','report')
    if (change) write('PLAN.json',typeof change==='string' ? change : {...plan,...change})
    await hooks.checkResult(item)
    assert.equal(meta(),false)
    assert.equal(readFileSync(join(dir,'RESULT.md'),'utf8'),'report')
  }
  rmSync(join(dir,'PLAN.json'), {force:true})
  symlinkSync('RESULT.md', join(dir,'PLAN.json'))
  await hooks.checkResult(item)
  write('RESULT.md',secret)
  await assert.rejects(async () => hooks.checkResult(item), /secret/)
})

test('only new answers or explicit refresh revise state.done for this ticket', t => {
  const { hooks, item, dir, write } = setup(t)
  mkdirSync(join(dir,'answers'))
  const revise = () => { const copy = structuredClone(item); hooks.revise(copy); return copy.task.revSha }
  assert.equal(revise(),item.task.revSha)
  write('answers/5.json',{number:5,items:[{note:'Bổ sung',at:1,revision:'a'.repeat(64)}]})
  const first = revise()
  assert.notEqual(first,item.task.revSha)
  assert.equal(revise(),first)
  write('answers/5.json',{number:5,items:[],refresh:'b'.repeat(64)})
  assert.notEqual(revise(),first)
  assert.notEqual(revise(),item.task.revSha)
})

test('path policy precedes extension allowlist', () => {
  for (const bad of ['../x','Migrations/x','A/mIgRaTions/File','XModelSnapshot','.env','appsettings.Test',
    'deploy/X','sql/X','Dockerfile','tests/X','Test.Tests/X','A//X','obj/a','bin/x','packages.lock','X\u202eY']) {
    assert.equal(allowed('be','backend/'+bad+'.cs'),false,bad)
  }
  for (const bad of ['.github/workflows/x','node_modules/x','a/../b','a/.env','a/docker/x','pnpm-lock','package-lock','settings','infra/x','x.sql']) {
    assert.equal(allowed('fe','src/'+bad+'.ts'),false,bad)
  }
  assert.ok(allowed('be','backend/Service/X.cs') && allowed('fe','src/app/[id]/index.tsx'))
})

test('published bytes are bound to the receipt, never mint one for an already present marker', async t => {
  const { publishTicketResult } = await import('../publish.mjs')
  const { item, write } = setup(t)
  write('RESULT.md','report')
  let body = '', writes = 0
  t.mock.method(globalThis,'fetch',async (_, options) => {
    if (options.method === 'PATCH') { body = JSON.parse(options.body).body; writes++ }
    return { ok:true, json:async () => ({body}) }
  })
  const publish = () => publishTicketResult({...item,ghToken:'fake',receipt:sha('task')})
  const receipt = await publish()
  assert.equal(receipt.body_sha,sha(body))
  assert.equal(receipt.task_sha,sha('task'))
  assert.equal((await publish()).body_sha,undefined)
  assert.equal(writes,1)
})
